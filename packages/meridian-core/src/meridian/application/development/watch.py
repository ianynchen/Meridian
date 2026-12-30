"""One poll of one open PR: its state on GitHub, a head pushed from outside, the merge of the base,
CI, the decisions that changed, and the verdict with its commit status and PR comment; a merged or
closed PR goes to its end step (`PrEnd`). The PR of a `stopped` run is read only for its end. Each
text from the host or from git is cleaned before it reaches a finding or an event: a CI log and a PR
are data, never instructions."""

import asyncio
from collections.abc import Callable, Mapping, Sequence

from meridian.application.development.decisionchanges import DecisionChanges
from meridian.application.development.findings import sync_findings
from meridian.application.development.integration import at_head
from meridian.application.development.ports import (
    CodeHost,
    DevelopmentStore,
    DevRunRow,
    NewEvent,
    NewFinding,
    PullState,
    RunState,
)
from meridian.application.development.prend import PrEnd
from meridian.application.development.readiness import repo_path
from meridian.application.development.report import clean, test_paths
from meridian.application.development.verdict import (
    GOOD,
    OWN_STATUS,
    SERVICES,
    Ci,
    ci_of,
    comment_of,
    decide,
    log_tail,
    status_of,
)
from meridian.application.development.workspace import Workspaces, hide_of
from meridian.application.ports import RepoRow

NO_LOG = "The log is not available."
#: A merge press reads a PR again, this often and after this wait, while GitHub has not computed
#: `mergeable` (it starts again when another PR of the repo merged).
SETTLE_TRIES = 5
SETTLE_SECONDS = 2.0


def _is_conflict(source: str) -> bool:
    return source == "conflict"


def _is_ci(source: str) -> bool:
    return source == "ci"


class PrWatch:
    def __init__(
        self, store: DevelopmentStore, host: CodeHost, workspaces: Workspaces, run: DevRunRow,
        repo: RepoRow, *, proof: Sequence[str], link: str, end: PrEnd,
        changes: DecisionChanges,
    ) -> None:  # fmt: skip
        self._store = store
        self._host = host
        self._ws = workspaces
        self._run = run
        self._repo = repo
        self._proof = proof
        self._link = link
        self._end = end
        self._changes = changes
        self._owner, self._name = repo_path(repo.url)
        self._hide = hide_of(workspaces.folder(run.id))

    def _clean(self, text: str) -> str:
        return clean(text, self._hide)

    async def _change(self, state: RunState, event: NewEvent, **fields: object) -> bool:
        return await self._store.change_run(self._run.id, "pr_open", state, event, **fields)

    async def poll(self, *, settle: bool = False) -> None:
        """`settle`: wait some seconds for GitHub's `mergeable` before the verdict is written."""
        run = self._run
        assert run.pr_number is not None  # a polled run has its PR
        pull = await self._host.pull(self._owner, self._name, run.pr_number)
        for _ in range(SETTLE_TRIES if settle else 0):
            if pull.state == "closed" or pull.mergeable is not None:
                break
            await asyncio.sleep(SETTLE_SECONDS)
            pull = await self._host.pull(self._owner, self._name, run.pr_number)
        if pull.state == "closed":
            await self._end.end(pull)
            return
        if run.state == "stopped":  # its work order left the plan
            return
        head = pull.head_sha
        if head != run.head_sha:
            fast_forward = await self._ws.follow(run, self._repo, head)
            detail = {"outside": True, "fast_forward": fast_forward}
            if not await self._change(
                "pr_open",
                NewEvent("meridian", "push", head, detail),
                head_sha=head,
                **at_head(run, head),
            ):
                return
        if pull.mergeable is not None and pull.mergeable_state in ("dirty", "behind"):
            # a clone that is not at the head (a rewrite, a rejected push) gets no merge: the
            # verdict gives the reason
            if await self._ws.head(run) == head:
                if files := await self._ws.merge_base(run, self._repo):
                    names = [self._clean(f) for f in files]
                    scenario = f"The branch conflicts with {run.base_ref} in: {', '.join(names)}"
                    found = [NewFinding("conflict", "important", scenario, detail={"files": names})]
                    await self._sync(found, _is_conflict, head)
                elif (new := await self._ws.head(run)) != head:
                    if await self._ws.push(run, self._repo) == "pushed":
                        event = NewEvent("meridian", "push", new, {"branch": run.branch})
                        await self._change("pr_open", event, head_sha=new, **at_head(run, new))
                    return  # the new head has no CI yet; a rejected push: the next poll reads it
        elif pull.mergeable:
            await self._sync([], _is_conflict, head)
        ci = await self._ci(head) if self._repo.has_ci is not False else None
        await self._decisions(head)
        await self._verdict(pull, head, ci)

    async def _decisions(self, head: str) -> None:
        """The findings of a decision that is gone are fixed; for a decision that changed in
        another way a check is asked."""
        changed = await self._changes.of(self._run, await self._store.findings(self._run.id))
        for finding_id in changed.gone:
            await self._store.set_finding(finding_id, "fixed", closed_sha=head)
        if changed.ask:
            await self._store.ask_decision_check(self._run.id, changed.ask)

    async def _sync(
        self, found: Sequence[NewFinding], own: Callable[[str], bool], head: str
    ) -> None:
        await sync_findings(
            self._store, self._run.id, found, own, head=head, round=0, stage="pr", refresh=True,
            settled=True,
        )  # fmt: skip

    async def _ci(self, head: str) -> Ci:
        o, n = self._owner, self._name
        runs = await self._host.ci_runs(o, n, head)
        statuses = await self._host.statuses(o, n, head)
        ci = ci_of(runs, statuses)
        ci = Ci(ci.result, tuple(self._clean(x) for x in ci.failed))
        detail = {"result": ci.result, "failed": list(ci.failed)}
        events = await self._store.dev_events(self._run.id)
        last = [e.detail for e in events if e.kind == "ci" and e.sha == head]
        # an open job finding whose log was not there: the log is read again once (the sync
        # refreshes a kept finding's detail on a new head, so the detail is this head's)
        stale = [
            f for f in await self._store.findings(self._run.id)
            if f.source == "ci" and f.state == "open"
            and f.scenario.startswith("The CI job ")
            and f.detail.get("log") == NO_LOG and not f.detail.get("retried")
        ]  # fmt: skip
        # the `ci` event is written after the sync: the same result on this head is recorded
        same = bool(last) and dict(last[-1]) == detail
        if same and not stale:
            return ci
        if ci.result == "red":
            found: list[NewFinding] = []
            for r in (r for r in runs if r.conclusion not in GOOD):
                jobs = await self._host.failed_jobs(o, n, r.id)
                if not jobs:
                    found.append(
                        NewFinding(
                            "ci", "important",
                            self._clean(f"The CI run {r.name} ended {r.conclusion}"),
                            detail={"url": self._clean(r.url), "log": NO_LOG},
                        )
                    )  # fmt: skip
                for job in jobs:
                    text = await self._host.job_log(o, n, job.id)
                    found.append(
                        NewFinding(
                            "ci", "important",
                            self._clean(f"The CI job {r.name} / {job.name} failed"),
                            detail={"url": self._clean(job.url), "log": self._tail(text)},
                        )
                    )  # fmt: skip
            found += [
                NewFinding("ci", "important", self._clean(f"The status {c} is {s}"))
                for c, s in statuses.items()
                if c != OWN_STATUS and s != "success"
            ]
            # a workflow `on: [push, pull_request]` runs twice on one head: one finding per job
            found = list({f.scenario: f for f in found}.values())
            await self._sync(found, _is_ci, head)
            now = {f.scenario: f.detail for f in found}
            for f in stale:
                if new := now.get(f.scenario):
                    # a log still missing after the one re-read stays missing (GitHub expired it)
                    await self._store.set_finding_detail(
                        f.id, f.scenario,
                        new if new.get("log") != NO_LOG else {**new, "retried": True},
                    )  # fmt: skip
        elif ci.result == "green":
            await self._sync([], _is_ci, head)
        if not same:
            await self._store.add_event(self._run.id, NewEvent("meridian", "ci", head, detail))
        return ci

    def _tail(self, text: str | None) -> str:
        if text is None:
            return NO_LOG
        # each line cleaned keeps the lines; the second cut holds the limits after the cleaning
        lines = log_tail(text).splitlines()
        return log_tail("\n".join(clean(x, self._hide, limit=None) for x in lines))

    async def _verdict(self, pull: PullState, head: str, ci: Ci | None) -> None:
        run, o, n = self._run, self._owner, self._name
        events = await self._store.dev_events(run.id)
        findings = await self._store.findings(run.id)
        report = run.report if isinstance(run.report, Mapping) else {}
        raw = report.get("tests")
        tests = [t for t in raw if isinstance(t, Mapping)] if isinstance(raw, list) else []
        present = {p for p in test_paths(report) if await self._ws.has_file(run, p, ref=head)}
        failed = [
            str(e.detail.get("reason", ""))
            for e in events
            if e.kind == "failed" and e.sha == head and e.detail.get("pr_review")
        ]
        decision = decide(
            reviewed=run.pr_review_sha is not None,
            review_failed=failed[-1] if failed else None,
            ci=ci,
            gate_passed=any(e.kind == "gate" and e.sha == head for e in events),
            findings=findings,
            proof=self._proof,
            tests=tests,
            present=present,
            mergeable=pull.mergeable,
            mergeable_state=self._clean(pull.mergeable_state),
        )
        if (decision.value, head, decision.reasons) == (
            run.verdict, run.verdict_sha,
            [r for r in run.verdict_reasons if r["kind"] != SERVICES],
        ):  # fmt: skip
            return
        state, description = status_of(decision)
        await self._host.set_status(
            o, n, head, state=state, description=description, target_url=self._link
        )
        body = comment_of(decision, sha=head, findings=findings, link=self._link)
        comment_id = run.verdict_comment_id
        if comment_id is None or not await self._host.edit_comment(o, n, comment_id, body):
            assert run.pr_number is not None
            comment_id = await self._host.add_comment(o, n, run.pr_number, body)
        detail = {"verdict": decision.value, "reasons": decision.reasons}
        await self._change(
            "pr_open", NewEvent("meridian", "verdict", head, detail),
            verdict=decision.value, verdict_sha=head, verdict_reasons=decision.reasons,
            verdict_comment_id=comment_id,
        )  # fmt: skip
