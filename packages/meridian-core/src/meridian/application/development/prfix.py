"""One fix round after the PR (MERIDIAN-173, "One round"): the clone at the PR head, the base
merge of a due conflict, the coding session's fix and its answers, the checks of the round's own
commits and of the tests of earlier scenarios, the gate of a repo with no CI, and the push. In an
integration run the round belongs to one of its two agents, and the system tests run before the
push, with and without CI. Each end, also a failure, puts the run back in `pr_open`: a run with a
PR is never `failed` or `interrupted`, so the poll keeps reading it."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, replace
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, size_for
from meridian.application.development.agentround import ProtectedChanged, next_turn
from meridian.application.development.appserve import app_tests_open
from meridian.application.development.coding import (
    Brief,
    CodingRun,
    Job,
    RunGone,
    first_line,
)
from meridian.application.development.decisionstep import DecisionStep
from meridian.application.development.earlierguard import Checked, EarlierGuard
from meridian.application.development.earlierpr import EarlierRecord
from meridian.application.development.findings import (
    add_reviewer_findings,
    check_quotes,
    end_hand_over,
    is_outside,
    keyed,
    lines_at,
    merge_same,
    record_answers,
    sync_findings,
    weakened_findings,
)
from meridian.application.development.gate import GateUnavailable, run_gate
from meridian.application.development.integration import Taker, is_integration
from meridian.application.development.planted_metrics import planted_ended
from meridian.application.development.ports import (
    CAP,
    DECISION,
    JUDGED_BY_CHANGE,
    PLANTED_BUG,
    SCENARIO_BREAK,
    DevelopmentDocuments,
    DevelopmentStore,
    DevEventRow,
    DevRunRow,
    FindingRow,
    NewEvent,
)
from meridian.application.development.redproof import proof_tests
from meridian.application.development.report import FixOutcome, clean, merge_round
from meridian.application.development.reviewers import make_reviewer
from meridian.application.development.reviewsession import ReviewFailed
from meridian.application.development.sandbox import NO_CAP
from meridian.application.development.scenariodisputes import with_answers
from meridian.application.development.scenariostep import ServicesMissing
from meridian.application.development.systemtests import SystemTests, is_scenario
from meridian.application.development.verdict import SERVICES
from meridian.application.development.workspace import hide_of
from meridian.application.docmodel.work_orders import refs
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

#: The re-review's report when Meridian made the round's one commit: a base merge with no conflict.
_MERGED = "Meridian merged the base; the merge had no conflict."


class _Stop(Exception):
    """The round fails with this line."""


def _without_services(run: DevRunRow) -> list[dict[str, str]]:
    return [r for r in run.verdict_reasons if r["kind"] != SERVICES]


def _answered(events: Sequence[DevEventRow]) -> set[str]:
    """The ids of the findings that an agent answered after the last word of the owner."""
    ids: set[str] = set()
    for e in events:
        if e.kind in ("fix", "dispute"):
            ids.add(str(e.detail.get("finding")))
        elif e.kind == "again":
            ids.discard(str(e.detail.get("finding")))
    return ids


class PrFixLoop:
    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        declaration: Declaration,
        run: DevRunRow,
        repo: Callable[[], Awaitable[RepoRow]],
        job: Job,
        *,
        pr_head: str,
    ) -> None:
        """`run` is `fixing`, as `take_waiting` gave it (its `rounds_post` already counts this
        round); `repo` reads the run's repo, the round's first step (its failure ends the round
        as any other); `pr_head`: the run's `head_sha` then, the head of the PR."""
        self._store, self._documents, self._declaration = store, documents, declaration
        self._run, self._read_repo, self._job = run, repo, job
        self._repo: RepoRow  # read by `_round`
        self._pr_head = pr_head
        self._ws = job.workspaces
        self._hide = hide_of(self._ws.folder(run.id))
        self._n = run.rounds_post
        self._round_no: int | None = run.rounds_post  # None: the gate-only pass, not a round
        #: The findings that the checks of the round close: `fixed` only when its head is the PR's.
        self._closing: list[UUID] = []
        self._system: SystemTests | None = None  # of an integration run
        #: The round waits for a service that a system test needs: only the next poll tries again.
        self.waits = False
        self._prompt_chars = (
            size_for(job.limits, "code-review", "prompt_chars", DEFAULT_PROMPT_CHARS)
            or DEFAULT_PROMPT_CHARS
        )

    @property
    def gate_only(self) -> bool:
        """The pass that runs only the gate on a new head: no session, and not a round."""
        return self._round_no is None

    async def drive(self) -> bool:
        """The round, back to `pr_open`; False when it failed. Raises `RunGone` when another
        serve changed the run (no write); a cancel goes through."""
        try:
            await self._round()
            return True
        except RunGone:
            raise
        except _Stop as stop:
            reason = str(stop)
        except ReviewFailed as error:
            reason = f"The reviewer gave no answer: {first_line(error)}"
        except ServicesMissing as error:
            self.waits = True
            await self._failed(first_line(error))
            return False
        except (GateUnavailable, GitError, ProtectedChanged, TimeoutError) as error:
            reason = first_line(error)
        except Exception as error:
            logger.exception("fix round %d of run %s stopped on an error", self._n, self._run.id)
            reason = f"The round stopped on an error: {first_line(error)}"
        await self._failed(reason)
        return False

    async def _failed(self, reason: str) -> None:
        """The failure end: the merge aborted, the run back at the PR head; the round counts. One that
        waits for a service does not count, and the same reason again writes no event."""
        try:
            await self._ws.abort_merge(self._run)
        except Exception as error:  # noqa: BLE001 - the next round's reset ends the merge
            logger.warning("fix round of run %s: the merge stays: %s", self._run.id, error)
        detail = {"round": self._round_no, "reason": clean(reason, self._hide)}
        # the gate-only pass's head: the taker tries it once for each head
        sha = self._pr_head if self._round_no is None else None
        event = NewEvent("meridian", "failed", sha, detail)
        try:
            if self.waits:
                await self._wait(str(detail["reason"]))
                return
            await self._end(event, head_sha=self._pr_head, verdict_sha=None)
        except Exception:
            logger.exception("fix round of run %s: the end cannot be written", self._run.id)

    async def _wait(self, reason: str) -> None:
        run = await self._fresh()
        fields: dict[str, object] = {}
        if self._round_no is not None:
            fields["rounds_post"] = self._n - 1
            if self._n > CAP:
                fields["asked"] = True  # the take cleared it
        last = next(
            (e for e in reversed(await self._store.dev_events(run.id))
             if e.kind in ("started", "failed")), None,
        )  # fmt: skip
        if last is not None and last.kind == "started" and last.detail.get("round") == self._n:
            fields["verdict_sha"] = None  # an agent worked: its answers can change the verdict
        detail = {"round": None, "reason": reason}
        same = last is not None and last.kind == "failed" and dict(last.detail) == detail
        # no sha: a failed pass on a head is not tried again there
        event = None if same else NewEvent("meridian", "failed", None, detail)
        reasons = [{"kind": SERVICES, "text": reason}, *_without_services(run)]
        await self._end(event, verdict_reasons=reasons, **fields)

    async def _round(self) -> None:
        self._repo = await self._read_repo()
        run, repo, ws = self._run, self._repo, self._ws
        due = [
            f for f in await self._store.findings(run.id)
            if f.state == "open" and f.severity == "important" and f.stage == "pr"
            and "not_tried" not in f.detail  # it waits for its check or for the owner
        ]  # fmt: skip
        if not due:
            self._round_no = None
        coder = CodingRun(
            self._store, self._documents, self._declaration, run, repo, self._job,
            state="fixing",
        )  # fmt: skip
        if is_integration(run):  # what a round that failed or was cut left
            await coder.put_back(self._pr_head)
            run = await self._fresh()  # possibly with no session of the correction agent now
        if await ws.reset(run, repo, self._pr_head) != self._pr_head:
            # the owner pushed after the take: the next poll judges the new head first
            fields: dict[str, object] = {"verdict_sha": None}
            if self._round_no is not None:
                fields["rounds_post"] = self._n - 1  # no session: not a round
                if self._n > CAP:
                    fields["asked"] = True  # the take cleared it: the new head gets the round
            await self._end(None, **fields)
            return
        brief = await coder.read_brief(decisions=False)
        if is_integration(run):
            self._system = SystemTests(self._job, refs(brief.order, "proof"))
            await self._system.check_services(run, self._pr_head)  # before an agent works
            if (reasons := _without_services(run)) != run.verdict_reasons:  # it goes on now
                await self._store.change_run(
                    run.id, "fixing", "fixing", None, verdict_reasons=reasons
                )
        # a base merge: each commit of the round ends it, so a new head holds a merge commit
        merged = any(f.source == "conflict" for f in due)
        files = await ws.merge_base(run, repo, keep=True) if merged else []
        # no conflict now (the base changed again): the merge commit stays, the finding's next
        # poll syncs it away
        if not files:
            due = [f for f in due if f.source != "conflict"]
        # the owner asked for this round, or it is the last one for the owner's findings
        owners = [f for f in due if f.source == "owner" or f.detail.get("refused")]
        last = self._n > CAP or self._n == CAP and bool(owners)
        # each one gets one round: else one that stays open would ask for rounds without an end
        answered = _answered(await self._store.dev_events(run.id))
        unanswered = [f for f in owners if str(f.id) not in answered]
        waits = False  # a finding for another round: of the other agent, or after a merge
        left: list[FindingRow] = []  # of the owner, with no round yet
        fixed: set[UUID] | None = None  # None: no session (the gate-only pass)
        stored: dict[str, object] = {}
        if due:
            base_tier = run.tier_pr or run.tier_now
            fork = await ws.fork(run, repo)
            taker, due = await self._turn(
                run, due, files, fork, first=(unanswered or owners) if last else []
            )
            left = [f for f in unanswered if f not in due]
            outcome = await coder.fix(
                self._n, due, base_tier=base_tier, base=fork, proof=refs(brief.order, "proof"),
                taker=taker,
            )  # fmt: skip
            if outcome.failed is not None:
                raise _Stop(f"The fix round {self._n} gave no answer: {outcome.failed}")
            run = await self._fresh()  # the tier and the session of the round
            if (report := merge_round(run.report, outcome)) is not None:
                stored["report"] = report
                run = replace(run, report=report)  # the gate below reads the new list
            if outcome.integration is not None:
                run = replace(run, integration=outcome.integration)
            waits = waits or any(a == "other_agent" for a, _ in outcome.answers.values())
            async with self._app_tests():
                fixed = await self._answers(run, outcome, due, brief, taker)
            # a merge the agent left: the conflict stays open
            if taker and await ws.merging(run):  # its edits can stop `git merge --abort`
                await ws.put_back(run, await ws.head(run))
            await ws.abort_merge(run)
        head = await ws.head(run)
        if self._system:
            async with self._app_tests():
                await self._scenarios(self._system, run, head)
        # the run's own change starts here: the base commits that a merge brought are before it
        fork = await ws.fork(run, repo)
        if repo.has_ci is False:
            await self._gate(run, brief, head, fork)
        missing, earlier = False, Checked()
        if head != self._pr_head:
            said = _MERGED if coder.report is None else json.dumps(coder.report, indent=2)
            decided = [f for f in due if f.source == DECISION and f.id in (fixed or ())]
            async with self._app_tests():
                earlier = await self._earlier(run, brief, fork, head)
                missing = await self._checks(run, brief, fork, head, said, decided, merged=merged)
        # nothing pushed: the head waits for the poll's verdict before a slot takes it again
        fields = {"head_sha": self._pr_head, "verdict_sha": None}
        if fixed is not None and not fixed:
            fields["rounds_post"] = self._n - 1  # each answer a dispute: not a round
        event, in_pr = None, head == self._pr_head
        if not in_pr:
            if await ws.push(run, repo) == "pushed":
                event, in_pr = NewEvent("meridian", "push", head, {"branch": run.branch}), True
                fields["head_sha"] = head
                if missing:  # that check runs before a round of its finding; one for each push
                    fields["check_asked"] = True
                del fields["verdict_sha"]  # the new head is unjudged: it is not due anyway
            else:  # the owner pushed meanwhile: the next round starts from the PR head
                event = NewEvent("meridian", "push", head, {"rejected": True})
                waits = True
        waits = waits or any(f.id not in self._closing for f in left)
        if waits and last:  # the take cleared the ask; what is open gets that round
            fields["asked"] = True
        if in_pr:
            # else the report and the protected files would name a test that the PR does not have
            fields |= stored
            if head != self._pr_head:
                record = EarlierRecord(
                    self._store, self._documents, self._declaration, run, self._hide
                )
                await record.write(earlier, head, round=self._n, closing=self._closing)
            if self._system and run.integration:
                fields["integration"] = self._system.kept(replace(run.integration, head=head))
            for fid in self._closing:
                await self._store.set_finding(fid, "fixed", closed_sha=head)
            if self._system:
                for f in await self._store.findings(run.id):
                    if f.id in (fixed or ()):
                        await end_hand_over(self._store, f)
        await self._end(event, **fields)

    async def _turn(
        self, run: DevRunRow, due: list[FindingRow], files: Sequence[str], fork: str, *,
        first: list[FindingRow],
    ) -> tuple[Taker | None, list[FindingRow]]:  # fmt: skip
        """The agent of the round and its findings: None and all of them in a component run. A merge
        with conflicts in `files` is a round of its own: a protected file among them gives it to the
        test agent. `first`: the findings that choose the agent in the last round."""
        if run.integration is None:
            return None, due
        if not files:
            return await next_turn(self._ws, run, due, base=fork, first=first)
        taker: Taker = "corrector" if set(files).isdisjoint(run.integration.protected) else "tester"
        return taker, [f for f in due if f.source == "conflict"]

    async def _scenarios(self, system: SystemTests, run: DevRunRow, head: str) -> None:
        """The scenario step before the push. A dispute about a red test does not stop the run now:
        the owner sees it on the page of the pull request."""
        found, keep = await system.check(run, head, await self._store.findings(run.id))
        await sync_findings(
            self._store, run.id, found, is_scenario, head=head, round=self._n, stage="pr",
            settled=True, closing=self._closing, keep=keep,
        )  # fmt: skip

    async def _earlier(self, run: DevRunRow, brief: Brief, fork: str, head: str) -> Checked:
        """The tests of the earlier scenarios on the run's own change; nothing is written before the
        push."""
        guard = EarlierGuard(
            self._store, self._documents, self._declaration, self._job, self._repo,
            proof=refs(brief.order, "proof"), brief=brief.text,
            instructions=await self._ws.instructions(run),
        )  # fmt: skip
        try:
            return await guard.check(run, base=fork, head=head, before=None)
        except ReviewFailed as error:  # its line says which check it was
            line = first_line(error)
            raise _Stop(line[:1].upper() + line[1:]) from error

    def _app_tests(self) -> AbstractAsyncContextManager[None]:
        """For the reviews of the round, or for its gate; the coding session opens its own."""
        return app_tests_open(self._job.app_tests, self._ws, self._store, self._run)

    async def _answers(
        self, run: DevRunRow, outcome: FixOutcome, due: list[FindingRow], brief: Brief,
        taker: Taker | None,
    ) -> set[UUID]:  # fmt: skip
        head = await self._ws.head(run)
        instructions = await self._ws.instructions(run)

        async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
            reviewer, actor = make_reviewer(
                self._job, self._repo, run, head, brief=brief.for_review, instructions=instructions
            )
            package = ""
            if f.source in JUDGED_BY_CHANGE:
                fork = await self._ws.fork(run, self._repo)  # after the round's base merge
                package = await self._ws.package(run, fork, head, limit=self._prompt_chars)
            accepted, reason = await reviewer.answer(f, text, package)
            return accepted, reason, actor

        return await record_answers(
            self._store, run.id, outcome, due, head,
            actor=f"agent:{self._job.settings.coder[run.tier_now]}", round=self._n,
            clean=self._clean, answer=answer, other="corrector" if taker == "tester" else "tester",
            hand_back=False,
        )  # fmt: skip

    async def _gate(self, run: DevRunRow, brief: Brief, head: str, fork: str) -> None:
        """The gate of a repo with no CI on the round's head; the verdict reads its event."""
        cap = limits_for(self._job.limits, "code").time_cap_seconds
        rows = await self._store.findings(run.id)
        result = await run_gate(
            run=run, folder=self._ws.folder(run.id), workspaces=self._ws,
            settings=self._job.settings, check_command=self._repo.check_command or "",
            plan_checks=brief.checks, head=head,
            deadline=asyncio.get_running_loop().time() + (cap or NO_CAP),
            base=fork, tests=proof_tests(run.report, refs(brief.order, "proof")),
            known=[f for f in rows if f.source in (PLANTED_BUG, SCENARIO_BREAK)],
            scenarios=await self._system.scenarios(run, head) if self._system else None,
            adapters=self._job.adapters, app_tests=self._app_tests(),
            access=lambda: self._job.access(run.id), fresh=lambda: self._job.clean(run.id),
        )  # fmt: skip
        new, _ = await sync_findings(
            self._store, run.id, with_answers(result.findings, rows),
            lambda s: s.startswith("gate:") and s != "gate:push", head=head, round=self._n,
            stage="pr", settled=True, closing=self._closing, keep=result.untried,
        )  # fmt: skip
        inside = sum(not is_outside(f) for f in new)  # the brief prompt reads this count
        detail: dict[str, object] = {"round": self._round_no, "findings": inside}
        detail["notes"] = result.notes
        if result.planted:
            detail["planted"] = [asdict(s) for s in result.planted]
        await self._store.add_event(run.id, NewEvent("meridian", "gate", head, detail))
        planted_ended(result.planted)

    async def _checks(
        self, run: DevRunRow, brief: Brief, fork: str, head: str, report: str,
        decided: list[FindingRow], *, merged: bool,
    ) -> bool:  # fmt: skip
        """The weakened checks of the run's own change (`fork..head`) that the PR head did not
        hold (the owner's commits on the branch are not the agent's): an open one still in it
        stays, one undone is fixed. The scoped re-review of the reviewers' open findings and the
        owner's open notes, on the round's commits, or on the run's own change when the round holds
        a base merge (the base's diff is not the agent's work). The check of `decided`, the
        decision findings that the round answered `fixed`, on the run's own change: True when it
        left something with no answer."""
        already = {k for k, _ in keyed(await weakened_findings(self._ws, run, fork, self._pr_head))}
        rows = await self._store.findings(run.id)
        opened = [f for f in rows if f.source == "weakened-check" and f.state == "open"]
        open_now = {k for k, _ in keyed(opened)}
        found = [
            f for k, f in keyed(await weakened_findings(self._ws, run, fork, head))
            if k not in already or k in open_now
        ]  # fmt: skip
        await sync_findings(
            self._store, run.id, found, lambda s: s == "weakened-check", head=head,
            round=self._n, stage="pr", closing=self._closing,
        )  # fmt: skip
        todo = [
            f for f in await self._store.findings(run.id)
            if (f.source.startswith("reviewer") or f.source == "owner")
            and f.stage == "pr" and f.state == "open" and f.severity != "pre_existing"
        ]  # fmt: skip
        instructions = await self._ws.instructions(run)
        reviewer, actor = make_reviewer(
            self._job, self._repo, run, head,
            brief=brief.for_review + (self._system.tried if self._system else ""),
            instructions=instructions,
        )  # fmt: skip
        since = fork if merged else self._pr_head
        package = await self._ws.package(run, since, head, limit=self._prompt_chars)
        result = await reviewer.re_review(todo, package, report)
        missing = None
        if decided:  # before the first write of the re-review: no answer here ends the round
            step = DecisionStep(
                self._store, self._job, run, self._repo, brief=brief.text,
                instructions=instructions,
            )  # fmt: skip
            whole = await self._ws.package(run, fork, head, limit=self._prompt_chars)
            _, missing = await step.of_findings(
                decided, whole, head, round=self._n, stage="pr", closing=self._closing
            )
        self._closing += result.addressed
        kept, dropped = check_quotes(result.new, await lines_at(self._ws, run, result.new, head))
        kept = merge_same(kept)
        await add_reviewer_findings(
            self._store, run.id, kept, dropped, head=head, round=self._n, actor=actor,
            clean=self._clean, stage="pr",
        )  # fmt: skip
        detail = {
            "round": self._n, "addressed": [str(i) for i in result.addressed],
            "not_addressed": [str(i) for i in result.not_addressed], "findings": len(kept),
            "dropped": len(dropped),
        }  # fmt: skip
        await self._store.add_event(run.id, NewEvent("meridian", "review", head, detail))
        return missing is not None

    async def _end(self, event: NewEvent | None, **fields: object) -> None:
        if not await self._store.change_run(self._run.id, "fixing", "pr_open", event, **fields):
            logger.warning("fix round of run %s: the run is not fixing at its end", self._run.id)

    async def _fresh(self) -> DevRunRow:
        run = await self._store.dev_run(self._run.id)
        if run is None:
            raise RunGone
        self._run = run
        return run

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)
