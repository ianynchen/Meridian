"""The review before the PR (development stage spec, "The review before the PR" to "Push and
PR"): a `coded` run goes from the review through the fix rounds and the gate to an open pull
request. This part holds the order of the steps; each step is its own part (review, coding,
gate, publish). The service writes the last state change.

The state of the run says which step goes: `review` (the review, a re-review and the findings
of code), `fixing` (a fix round of the coding agent) and `gate`. A step's own events are the
trail; a state change between two steps writes no event of its own.

In an integration run the system tests run first, and after each round. The reviewer comes when
they are green, and each round belongs to one of the two agents.

The guard for the tests of earlier scenarios runs before the first review and after each round."""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, dataclass, replace
from types import MappingProxyType
from typing import Literal, cast
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, size_for
from meridian.application.development.agentround import ProtectedChanged, next_turn
from meridian.application.development.appserve import app_tests_open
from meridian.application.development.coding import (
    CodingRun,
    Job,
    RunGone,
    first_line,
)
from meridian.application.development.decisionchanges import DecisionChanges
from meridian.application.development.decisionstep import DecisionStep
from meridian.application.development.earlierguard import EarlierGuard
from meridian.application.development.earlierrules import EarlierQuestion
from meridian.application.development.findings import (
    KNOWN,
    add_reviewer_findings,
    check_quotes,
    is_outside,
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
    EARLIER_TEST,
    JUDGED_BY_CHANGE,
    PLANTED_BUG,
    SCENARIO_BREAK,
    CodeHost,
    DevelopmentDocuments,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    PullRequest,
    RunState,
)
from meridian.application.development.publish import publish
from meridian.application.development.readiness import no_code_host, repo_path, ssh_host
from meridian.application.development.redproof import proof_tests
from meridian.application.development.report import FixOutcome, clean, merge_round
from meridian.application.development.review import (
    Review,
    Reviewer,
    SpecEntry,
    spec_findings,
)
from meridian.application.development.reviewers import make_reviewer
from meridian.application.development.reviewsession import ReviewFailed
from meridian.application.development.sandbox import NO_CAP
from meridian.application.development.scenariodisputes import dispute_gap, with_answers
from meridian.application.development.scenariostep import ServicesMissing
from meridian.application.development.systemtests import SystemTests, is_scenario
from meridian.application.development.workspace import hide_of
from meridian.application.docmodel.queue import Tier
from meridian.application.docmodel.work_orders import refs
from meridian.application.ports import RepoRow, TicketLinkRow
from meridian.application.tickets.service import TicketService
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)


class _Stop(Exception):
    """The run fails with this line."""


class _Disputed(Exception):
    """An agent disputes a red system test: the owner decides."""

    def __init__(self, gap: dict[str, str]) -> None:
        super().__init__(gap["question"])
        self.gap = gap


class _Changed(Exception):
    """The change has another rule than an earlier scenario: the owner decides."""

    def __init__(self, question: EarlierQuestion) -> None:
        super().__init__(question.question)
        self.question = question


@dataclass(frozen=True)
class LoopOutcome:
    """`pr_open` with its `pull`, `failed` with one clean line, or `stopped` with the question for
    the owner in `gap` or `question`. `expect`: the state that the run is in now, which the last write
    expects."""

    state: Literal["pr_open", "failed", "stopped"]
    reason: str | None
    expect: RunState
    pull: PullRequest | None = None
    opened: NewEvent | None = None  # the `pr_opened` event, written with `pr_open`
    tier: Tier | None = None  # of `pr_open`: the run's tier then, after a round's bump
    gap: dict[str, str] | None = None
    question: EarlierQuestion | None = None  # about an earlier scenario


class ReviewLoop:
    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        declaration: Declaration,
        tickets: TicketService,
        hosts: Mapping[str, CodeHost],
        run: DevRunRow,
        repo: RepoRow,
        job: Job,
        *,
        link: str,
        ticket: TicketLinkRow | None,
    ) -> None:
        """`link`: the Plans page in the portal; `ticket`: the made ticket of the work order."""
        self._store, self._documents, self._declaration = store, documents, declaration
        self._tickets, self._hosts, self._run, self._repo, self._job = (
            tickets,
            hosts,
            run,
            repo,
            job,
        )
        self._link, self._ticket = link, ticket
        self._ws = job.workspaces
        self._folder = self._ws.folder(run.id)
        self._hide = hide_of(self._folder)
        self._state: RunState = run.state
        self._rounds = run.rounds_pre
        self._notes: list[str] = []  # of the last gate
        #: Findings of code or of the decision check answered `fixed`: no round gets them until
        #: their check runs again.
        self._waiting: set[UUID] = set()
        self._reviewer_actor = "agent:reviewer"
        self._system: SystemTests | None = None  # of an integration run
        self._prompt_chars = (
            size_for(job.limits, "code-review", "prompt_chars", DEFAULT_PROMPT_CHARS)
            or DEFAULT_PROMPT_CHARS
        )

    async def drive(self) -> LoopOutcome:
        """The steps to an open PR, or the clean line of the failure. Raises `RunGone` when
        another serve changed the run; a cancel goes through."""
        try:
            return await self._steps()
        except RunGone:
            raise
        except _Stop as stop:
            return self._failed(str(stop))
        except _Disputed as disputed:
            return LoopOutcome("stopped", None, self._state, gap=disputed.gap)
        except _Changed as changed:
            return LoopOutcome("stopped", None, self._state, question=changed.question)
        except ReviewFailed as error:
            return self._failed(f"The reviewer gave no answer: {first_line(error)}")
        except (GateUnavailable, ProtectedChanged, ServicesMissing, TimeoutError) as error:
            return self._failed(first_line(error))
        except Exception as error:
            logger.exception("review loop of run %s stopped on an error", self._run.id)
            return self._failed(f"The run stopped on an error: {first_line(error)}")

    def _failed(self, reason: str) -> LoopOutcome:
        return LoopOutcome("failed", clean(reason, self._hide), self._state)

    async def _steps(self) -> LoopOutcome:
        coder = CodingRun(
            self._store, self._documents, self._declaration, self._run, self._repo, self._job,
            state=self._state,
        )  # fmt: skip
        self._brief = await coder.read_brief(decisions=False)
        self._instructions = await self._ws.instructions(self._run)
        self._guard = EarlierGuard(
            self._store, self._documents, self._declaration, self._job, self._repo,
            proof=refs(self._brief.order, "proof"), brief=self._brief.text,
            instructions=self._instructions,
        )  # fmt: skip
        # after Start again: an open gate finding waits for the gate, which checks it first; no
        # round is for a finding whose decision is gone
        left = await self._store.findings(self._run.id)
        self._waiting = {f.id for f in left if f.state == "open" and f.source.startswith("gate:")}
        if gone := (await DecisionChanges(self._job).of(self._run, left)).gone:
            head = await self._ws.head(self._run)
            for finding_id in gone:
                await self._store.set_finding(finding_id, "fixed", closed_sha=head)
        if is_integration(self._run):
            self._system = SystemTests(self._job, refs(self._brief.order, "proof"))
            async with self._app_tests():
                await self._scenarios()
            if self._run.reviewed_sha is None:  # a reviewer reads tests that are right first
                await self._fix_rounds()
        async with self._app_tests():
            await self._earlier()
            await self._review()
        while True:
            await self._fix_rounds()
            if await self._gate():
                continue  # an Important gate finding goes into a round, then the gate again
            pushed = await self._publish()
            if not isinstance(pushed, NewFinding):
                return LoopOutcome("pr_open", None, self._state, *pushed, tier=self._run.tier_now)
            if not (await self._due())[1]:
                raise _Stop(f"The push was refused: {pushed.scenario}")

    # -- the steps

    async def _scenarios(self) -> None:
        """The scenario step of an integration run at the head. A dispute about a red test stops
        the run first: the owner decides before a test runs again."""
        if self._system is None:
            return
        run = await self._fresh()
        rows = await self._store.findings(run.id)
        if gap := dispute_gap(rows):
            raise _Disputed(gap)
        head = await self._ws.head(run)
        found, keep = await self._system.check(run, head, rows)
        await self._sync(found, is_scenario, head, keep=keep)
        assert run.integration is not None  # the first accepted report made it
        await self._move("review", integration=self._system.kept(run.integration))

    async def _earlier(self) -> None:
        """The tests of the earlier scenarios at the head. A changed rule stops the run before the
        reviews use time."""
        run = await self._fresh()
        head = await self._ws.head(run)
        assert run.base_sha is not None  # a coded run has its base
        try:
            checked = await self._guard.check(
                run, base=run.base_sha, head=head, before=run.started_at
            )
        except ReviewFailed as error:  # its line says which check it was
            line = first_line(error)
            raise _Stop(line[:1].upper() + line[1:]) from error
        await self._sync(checked.findings, lambda s: s == EARLIER_TEST, head)
        if checked.event is not None:
            await self._store.add_event(run.id, checked.event)
        if checked.question is not None:
            raise _Changed(checked.question)

    async def _review(self) -> None:
        """Step 1: the findings of code, then the full review and at the same time the full check
        against the decisions; after Start again, that check when the head is not the one of the
        last, and a re-review of the commits since the last review, with the reviewer's findings
        still open."""
        run = self._run
        head = await self._ws.head(run)
        await self._weakened(head)
        if run.reviewed_sha is not None:
            if run.decisions_sha != head:
                await self._decisions().full(
                    await self._change(head), head, round=self._rounds, stage="pre_pr"
                )
                await self._move("review", decisions_sha=head)
            todo = [
                f for f in await self._store.findings(run.id)
                if f.source == "reviewer" and f.state == "open" and not is_outside(f)
            ]  # fmt: skip
            await self._re_review(todo, run.reviewed_sha, head, _text(run.report))
            return
        known = [  # not those of the decision check: the reviewer does not judge the decisions
            f for f in await self._store.findings(run.id)
            if f.source not in ("reviewer", DECISION) and f.state in KNOWN
        ]  # fmt: skip
        package = await self._change(head)
        reviewer = await self._reviewer()
        try:
            async with asyncio.TaskGroup() as group:  # a failure cancels the other one
                reading = group.create_task(reviewer.review(_text(run.report), known, package))
                group.create_task(
                    self._decisions().full(package, head, round=self._rounds, stage="pre_pr")
                )
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        review = reading.result()
        spec = [
            replace(
                e, ref=self._clean(e.ref), where=e.where and self._clean(e.where),
                note=self._clean(e.note),
            )
            for e in review.spec
        ]  # fmt: skip
        kept, dropped = check_quotes(
            review.findings, await lines_at(self._ws, self._run, review.findings, head)
        )
        lost = [f for f, _ in dropped]
        # `where` of a spec entry can have the number that the reviewer gave, before its correction
        given = [f for f in review.findings if f not in lost]
        kept = merge_same(kept + spec_findings(Review(spec, [*given, *kept])))
        await self._add_reviewers(kept, dropped, head)
        unmet = [e.ref for e in spec if not e.met]
        detail = {
            "spec": {"met": len(spec) - len(unmet), "not_met": len(unmet)}, "unmet": unmet,
            "entries": [asdict(e) for e in spec], "findings": len(kept), "dropped": len(dropped),
        }  # fmt: skip
        event = NewEvent("meridian", "review", head, detail)
        await self._move("review", event, reviewed_sha=head, decisions_sha=head)

    async def _fix_rounds(self) -> None:
        """Step 2: a fix round while an Important finding is open, up to the cap. A round with
        no fix (each answer a dispute, or for the other agent) is not a round."""
        while (due := await self._due())[1]:
            taker, todo = due
            n = self._rounds + 1
            await self._move("fixing", rounds_pre=n)
            self._rounds = n
            coding = CodingRun(
                self._store, self._documents, self._declaration, await self._fresh(),
                self._repo, self._job, state="fixing",
            )  # fmt: skip
            outcome = await coding.fix(n, todo, proof=refs(self._brief.order, "proof"), taker=taker)
            if outcome.failed is not None:
                raise _Stop(f"The fix round {n} gave no answer: {outcome.failed}")
            async with self._app_tests():
                await self._after_round(coding, outcome, todo, taker)

    async def _after_round(
        self, coding: CodingRun, outcome: FixOutcome, todo: Sequence[FindingRow],
        taker: Taker | None,
    ) -> None:  # fmt: skip
        """The answers of the round `self._rounds`, and the reviews of its commits."""
        n = self._rounds
        run = await self._fresh()  # the tier and the session of the round
        head = await self._ws.head(run)
        # the entries of the round replace those of their scenarios in the report
        report = merge_round(run.report, outcome)
        stored: dict[str, object] = {} if report is None else {"report": report}
        if outcome.integration is not None:
            # before the reviewer answers: a start after a stop goes back to the head in it
            await self._move("fixing", integration=outcome.integration, **stored)
            stored = {}
            run = await self._fresh()
        fixed = await self._answers(outcome, todo, head, taker)
        if not fixed:
            self._rounds = n - 1
            await self._move("review", rounds_pre=n - 1, **stored)
        else:
            await self._move("review", **stored)
        await self._scenarios()
        await self._earlier()
        if run.reviewed_sha is None:  # an integration run whose tests are not right yet
            return
        # also a round of disputes only: a dispute can come with a commit (a test)
        await self._re_review(
            [f for f in todo if f.id in fixed and f.source == "reviewer"],
            run.reviewed_sha, head, _text(coding.report),
        )  # fmt: skip
        if rows := [f for f in todo if f.id in fixed and f.source == DECISION]:
            judged, _ = await self._decisions().of_findings(
                rows, await self._change(head), head, round=self._rounds, stage="pre_pr"
            )
            self._waiting -= judged
        await self._weakened(head)

    async def _gate(self) -> bool:
        """Step 3: the gate at the head; True when its Important finding goes into a round."""
        await self._move("gate")
        run = await self._fresh()  # a fix round can have changed the report's tests
        head = await self._ws.head(run)
        cap = limits_for(self._job.limits, "code").time_cap_seconds
        rows = await self._store.findings(run.id)
        result = await run_gate(
            run=run, folder=self._folder, workspaces=self._ws, settings=self._job.settings,
            check_command=self._repo.check_command or "", plan_checks=self._brief.checks,
            head=head, deadline=asyncio.get_running_loop().time() + (cap or NO_CAP),
            tests=proof_tests(run.report, refs(self._brief.order, "proof")),
            known=[f for f in rows if f.source in (PLANTED_BUG, SCENARIO_BREAK)],
            scenarios=await self._system.scenarios(run, head) if self._system else None,
            adapters=self._job.adapters, app_tests=self._app_tests(),
            access=lambda: self._job.access(run.id), fresh=lambda: self._job.clean(run.id),
        )  # fmt: skip
        new = await self._sync(
            with_answers(result.findings, rows),
            lambda s: s.startswith("gate:") and s != "gate:push", head, keep=result.untried,
        )  # fmt: skip
        self._notes = result.notes
        inside = sum(not is_outside(f) for f in new)  # the brief prompt reads this count
        detail = {"round": self._rounds, "findings": inside, "notes": result.notes}
        if result.planted:
            detail["planted"] = [asdict(s) for s in result.planted]
        await self._store.add_event(run.id, NewEvent("meridian", "gate", head, detail))
        planted_ended(result.planted)
        return bool((await self._due())[1])

    async def _publish(self) -> tuple[PullRequest, NewEvent] | NewFinding:
        """Step 4: push and the PR. A refused push is a `gate:push` finding."""
        run = await self._fresh()
        name = ssh_host(self._repo.url) or self._repo.url
        host = self._hosts.get(name)
        if host is None:
            raise _Stop(no_code_host(name))
        findings = await self._store.findings(run.id)
        spec = await self._spec(findings)
        pushed = await publish(
            store=self._store, tickets=self._tickets, host=host, run=run, repo=self._repo,
            owner_repo=repo_path(self._repo.url), workspaces=self._ws, order=self._brief.order,
            proof=self._brief.proof,
            report=run.report if isinstance(run.report, Mapping) else {},
            review=self._summary(spec, findings), spec=spec, findings=findings, link=self._link,
            ticket=self._ticket,
        )  # fmt: skip
        found = [pushed] if isinstance(pushed, NewFinding) else []
        await self._sync(found, lambda s: s == "gate:push", await self._ws.head(run))
        return pushed

    # -- the parts of the steps

    def _app_tests(self) -> AbstractAsyncContextManager[None]:
        """For the reviews of a step, or for the gate; a coding session opens its own."""
        return app_tests_open(self._job.app_tests, self._ws, self._store, self._run)

    async def _re_review(
        self, todo: Sequence[FindingRow], since: str, head: str, report: str
    ) -> None:
        """A scoped re-review of `since..head`: an addressed finding is fixed; a new one is
        checked and added. No new commit and no finding to judge: no session."""
        if since == head and not todo:
            return
        package = await self._ws.package(self._run, since, head, limit=self._prompt_chars)
        result = await (await self._reviewer()).re_review(todo, package, report)
        for fid in result.addressed:
            await self._store.set_finding(fid, "fixed", closed_sha=head)
        kept, dropped = check_quotes(
            result.new, await lines_at(self._ws, self._run, result.new, head)
        )
        await self._add_reviewers(merge_same(kept), dropped, head)
        detail = {
            "round": self._rounds, "addressed": [str(i) for i in result.addressed],
            "not_addressed": [str(i) for i in result.not_addressed], "findings": len(kept),
            "dropped": len(dropped),
        }  # fmt: skip
        await self._move("review", NewEvent("meridian", "review", head, detail), reviewed_sha=head)

    async def _change(self, head: str) -> str:
        """The review package of the whole change, `base..head`."""
        assert self._run.base_sha is not None  # a coded run has its base
        return await self._ws.package(self._run, self._run.base_sha, head, limit=self._prompt_chars)

    def _decisions(self) -> DecisionStep:
        return DecisionStep(
            self._store, self._job, self._run, self._repo, brief=self._brief.text,
            instructions=self._instructions,
        )  # fmt: skip

    async def _answers(
        self, outcome: FixOutcome, todo: Sequence[FindingRow], head: str, taker: Taker | None
    ) -> set[UUID]:
        """The events of the fix answers, and the reviewer's one answer to each dispute of its
        own finding, of one in `JUDGED_BY_CHANGE` or of a decision finding; a dispute of another
        finding of code goes to the owner. Returns the fixed ids."""

        async def answer(f: FindingRow, text: str) -> tuple[bool, str, str]:
            package = ""
            if f.source in JUDGED_BY_CHANGE:
                package = await self._change(head)
            accepted, reason = await (await self._reviewer()).answer(f, text, package)
            return accepted, reason, self._reviewer_actor

        fixed = await record_answers(
            self._store, self._run.id, outcome, todo, head,
            actor=f"agent:{self._job.settings.coder[self._run.tier_now]}", round=self._rounds,
            clean=self._clean, answer=answer,
            other="corrector" if taker == "tester" else "tester",
        )  # fmt: skip
        self._waiting |= {f.id for f in todo if f.id in fixed and f.source != "reviewer"}
        return fixed

    async def _weakened(self, head: str) -> None:
        """The weakened checks of `base..head`: a new one is added, one that is gone is fixed."""
        assert self._run.base_sha is not None
        found = await weakened_findings(self._ws, self._run, self._run.base_sha, head)
        await self._sync(found, lambda s: s == "weakened-check", head)

    async def _sync(
        self, found: Sequence[NewFinding], own: Callable[[str], bool], head: str,
        keep: Mapping[UUID, str] = MappingProxyType({}),
    ) -> list[NewFinding]:  # fmt: skip
        """The findings of one check of code: an open one that the check no longer gives is
        fixed; a known one is not added again; one in `keep` was not tested, so it still waits.
        Returns the new ones."""
        new, read = await sync_findings(
            self._store, self._run.id, found, own, head=head, round=self._rounds, stage="pre_pr",
            keep=keep,
        )  # fmt: skip
        self._waiting -= read
        return new

    async def _add_reviewers(
        self, kept: Sequence[NewFinding], dropped: Sequence[tuple[NewFinding, str]], head: str
    ) -> None:
        """The reviewer's findings, cleaned; a dropped one is stored `dropped` with its reason."""
        await add_reviewer_findings(
            self._store, self._run.id, kept, dropped, head=head, round=self._rounds,
            actor=self._reviewer_actor, clean=self._clean, stage="pre_pr",
        )  # fmt: skip

    async def _reviewer(self) -> Reviewer:
        """A reviewer one tier above the coder. `head` checks the clone first: the coder's
        session is closed now."""
        run = self._run
        reviewer, self._reviewer_actor = make_reviewer(
            self._job, self._repo, run, await self._ws.head(run),
            brief=self._brief.for_review + (self._system.tried if self._system else ""),
            instructions=self._instructions,
        )  # fmt: skip
        return reviewer

    async def _due(self) -> tuple[Taker | None, list[FindingRow]]:
        """The open Important findings that the next round takes, when one can still start, and
        its agent in an integration run."""
        if self._rounds >= CAP:
            return None, []
        rows = [
            f for f in await self._store.findings(self._run.id)
            if f.state == "open" and f.severity == "important" and f.id not in self._waiting
        ]  # fmt: skip
        return await next_turn(self._ws, self._run, rows)

    async def _spec(self, findings: Sequence[FindingRow]) -> list[SpecEntry]:
        """The spec entries of the last full review (also of an earlier drive of the run). An
        entry is met now when its spec finding is fixed or its dispute was accepted."""
        done = {f.detail.get("spec") for f in findings if f.state in ("fixed", "dispute_accepted")}
        for e in reversed(await self._store.dev_events(self._run.id)):
            if e.kind == "review" and isinstance(entries := e.detail.get("entries"), list):
                return [
                    SpecEntry(str(x["ref"]), bool(x["met"]) or x["ref"] in done, cast("str | None", x["where"]), str(x["note"]))
                    for x in cast(list[dict[str, object]], entries)
                ]  # fmt: skip
        return []

    def _summary(self, spec: Sequence[SpecEntry], findings: Sequence[FindingRow]) -> str:
        """The pre-PR review for the PR body, from Meridian's own record."""
        findings = [f for f in findings if not is_outside(f)]
        unmet = [e.ref for e in spec if not e.met]
        met = f"Spec: {len(spec) - len(unmet)} of {len(spec)} entries met"
        states = ", ".join(
            f"{n} {s}" for s, n in sorted(Counter(f.state for f in findings).items())
        )
        lines = [
            met + (f"; not met: {', '.join(unmet)}." if unmet else "."),
            f"Findings: {states or 'none'}.", f"Fix rounds: {self._rounds} of {CAP}.", *self._notes,
        ]  # fmt: skip
        return "\n".join(f"- {x}" for x in lines)

    async def _move(
        self, state: RunState, event: NewEvent | None = None, /, **fields: object
    ) -> None:
        if not await self._store.change_run(self._run.id, self._state, state, event, **fields):
            raise RunGone
        self._state = state

    async def _fresh(self) -> DevRunRow:
        run = await self._store.dev_run(self._run.id)
        if run is None:
            raise RunGone
        self._run = run
        return run

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)


def _text(report: object) -> str:
    return json.dumps(report, indent=2)
