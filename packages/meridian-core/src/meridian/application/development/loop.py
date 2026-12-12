"""The review before the PR (development stage spec, "The review before the PR" to "Push and
PR"): a `coded` run goes from the review through the fix rounds and the gate to an open pull
request. This part holds the order of the steps; each step is its own part (review, coding,
gate, publish). The service writes the last state change.

The state of the run says which step goes: `review` (the review, a re-review and the findings
of code), `fixing` (a fix round of the coding agent) and `gate`. A step's own events are the
trail; a state change between two steps writes no event of its own."""

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from fnmatch import fnmatch
from typing import Literal, cast
from uuid import UUID

from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    limits_for,
    size_for,
)
from meridian.application.assistants.sources import SourceReads, normalize_remote
from meridian.application.authoring import AuthoringService
from meridian.application.development.coding import (
    CAP,
    CodingRun,
    FixOutcome,
    Job,
    RunGone,
    first_line,
    hide_of,
)
from meridian.application.development.findings import (
    CONFIG_FILES,
    check_quotes,
    merge_same,
    weakened_checks,
)
from meridian.application.development.gate import GateUnavailable, run_gate
from meridian.application.development.ports import (
    CodeHost,
    DevelopmentStore,
    DevRunRow,
    FindingRow,
    FindingState,
    NewEvent,
    NewFinding,
    PullRequest,
    RunState,
)
from meridian.application.development.publish import publish
from meridian.application.development.readiness import repo_path, ssh_host
from meridian.application.development.report import clean
from meridian.application.development.review import (
    Review,
    Reviewer,
    ReviewFailed,
    SpecEntry,
    spec_findings,
)
from meridian.application.development.settings import reviewer_tier
from meridian.application.ports import RepoRow, TicketLinkRow
from meridian.application.tickets.service import TicketService
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

_DIFF_FILE = re.compile(r"^diff --git a/.* b/(.+)$", re.MULTILINE)
#: A finding of code in these states is known: a later check never raises it again.
_KNOWN: frozenset[FindingState] = frozenset({"open", "disputed"})
#: The gate's deadline when the verb `code` has no time cap.
_NO_CAP = 365 * 86400.0
type _Side = Literal["base", "head"]


class _Stop(Exception):
    """The run fails with this line."""


@dataclass(frozen=True)
class LoopOutcome:
    """`pr_open` with its `pull`, or `failed` with one clean line. `expect`: the state that the
    run is in now, which the last write expects."""

    state: Literal["pr_open", "failed"]
    reason: str | None
    expect: RunState
    pull: PullRequest | None = None
    opened: NewEvent | None = None  # the `pr_opened` event, written with `pr_open`


def _key(f: NewFinding | FindingRow) -> tuple[object, ...]:
    """A finding of code on a later head: its line moves, its quote (or first line) stays."""
    return (f.source, f.path, f.quote or f.scenario.split("\n", 1)[0])


def _keyed[F: (NewFinding, FindingRow)](
    findings: Sequence[F],
) -> list[tuple[tuple[object, ...], F]]:
    """Each finding with its key and its count among equal keys: two equal lines in one file
    (two `# noqa` lines) are two findings, and a moved line still keeps its finding."""
    seen: Counter[tuple[object, ...]] = Counter()
    out: list[tuple[tuple[object, ...], F]] = []
    for f in findings:
        key: tuple[object, ...] = _key(f)
        seen[key] += 1
        out.append(((*key, seen[key]), f))
    return out


class ReviewLoop:
    def __init__(
        self,
        store: DevelopmentStore,
        authoring: AuthoringService,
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
        self._store, self._authoring, self._declaration = store, authoring, declaration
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
        #: Findings of code answered `fixed`: no round gets them until their check runs again.
        self._waiting: set[UUID] = set()
        self._reviewer_actor = "agent:reviewer"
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
        except ReviewFailed as error:
            return self._failed(f"The reviewer gave no answer: {first_line(error)}")
        except (GateUnavailable, TimeoutError) as error:
            return self._failed(first_line(error))
        except Exception as error:
            logger.exception("review loop of run %s stopped on an error", self._run.id)
            return self._failed(f"The run stopped on an error: {first_line(error)}")

    def _failed(self, reason: str) -> LoopOutcome:
        return LoopOutcome("failed", clean(reason, self._hide), self._state)

    async def _steps(self) -> LoopOutcome:
        coder = CodingRun(
            self._store, self._authoring, self._declaration, self._run, self._repo, self._job,
            state=self._state,
        )  # fmt: skip
        self._brief = await coder.read_brief()
        self._instructions = await self._ws.instructions(self._run)
        # after Start again: an open gate finding waits for the gate, which checks it first
        self._waiting = {
            f.id for f in await self._store.findings(self._run.id)
            if f.state == "open" and f.source.startswith("gate:")
        }  # fmt: skip
        await self._review()
        while True:
            await self._fix_rounds()
            if await self._gate():
                continue  # an Important gate finding goes into a round, then the gate again
            pushed = await self._publish()
            if not isinstance(pushed, NewFinding):
                return LoopOutcome("pr_open", None, self._state, *pushed)
            if not await self._due():
                raise _Stop(f"The push was refused: {pushed.scenario}")

    # -- the steps

    async def _review(self) -> None:
        """Step 1: the findings of code, then the full review; after Start again, a re-review
        of the commits since the last review, with the reviewer's findings still open."""
        run = self._run
        head = await self._ws.head(run)
        await self._weakened(head)
        if run.reviewed_sha is not None:
            todo = [
                f for f in await self._store.findings(run.id)
                if f.source == "reviewer" and f.state == "open"
            ]  # fmt: skip
            await self._re_review(todo, run.reviewed_sha, head, _text(run.report))
            return
        assert run.base_sha is not None  # a coded run has its base
        known = [
            f for f in await self._store.findings(run.id)
            if f.source != "reviewer" and f.state in _KNOWN
        ]  # fmt: skip
        package = await self._ws.package(run, run.base_sha, head, limit=self._prompt_chars)
        review = await (await self._reviewer()).review(_text(run.report), known, package)
        spec = [
            replace(
                e, ref=self._clean(e.ref), where=e.where and self._clean(e.where),
                note=self._clean(e.note),
            )
            for e in review.spec
        ]  # fmt: skip
        kept, dropped = check_quotes(review.findings, await self._lines(review.findings, head))
        kept = merge_same(kept + spec_findings(Review(spec, kept)))
        await self._add_reviewers(kept, dropped, head)
        unmet = [e.ref for e in spec if not e.met]
        detail = {
            "spec": {"met": len(spec) - len(unmet), "not_met": len(unmet)}, "unmet": unmet,
            "entries": [asdict(e) for e in spec], "findings": len(kept), "dropped": len(dropped),
        }  # fmt: skip
        await self._move("review", NewEvent("meridian", "review", head, detail), reviewed_sha=head)

    async def _fix_rounds(self) -> None:
        """Step 2: a fix round while an Important finding is open, up to the cap. A round with
        no fix (each answer a dispute) is not a round."""
        while todo := await self._due():
            n = self._rounds + 1
            await self._move("fixing", rounds_pre=n)
            self._rounds = n
            coding = CodingRun(
                self._store, self._authoring, self._declaration, await self._fresh(),
                self._repo, self._job, state="fixing",
            )  # fmt: skip
            outcome = await coding.fix(n, todo)
            if outcome.failed is not None:
                raise _Stop(f"The fix round {n} gave no answer: {outcome.failed}")
            run = await self._fresh()  # the tier and the session of the round
            head = await self._ws.head(run)
            fixed = await self._answers(outcome, todo, head)
            if not fixed:
                self._rounds = n - 1
                await self._move("review", rounds_pre=n - 1)
            else:
                await self._move("review")
            assert run.reviewed_sha is not None  # step 1 set it
            # also a round of disputes only: a dispute can come with a commit (a test)
            await self._re_review(
                [f for f in todo if f.id in fixed and f.source == "reviewer"],
                run.reviewed_sha, head, _text(coding.report),
            )  # fmt: skip
            await self._weakened(head)

    async def _gate(self) -> bool:
        """Step 3: the gate at the head; True when its Important finding goes into a round."""
        await self._move("gate")
        run = self._run
        head = await self._ws.head(run)
        cap = limits_for(self._job.limits, "code").time_cap_seconds
        result = await run_gate(
            run=run, folder=self._folder, workspaces=self._ws, settings=self._job.settings,
            check_command=self._repo.check_command or "", plan_checks=self._brief.checks,
            head=head, deadline=asyncio.get_running_loop().time() + (cap or _NO_CAP),
        )  # fmt: skip
        new = await self._sync(
            result.findings, lambda s: s.startswith("gate:") and s != "gate:push", head
        )
        self._notes = result.notes
        detail = {"round": self._rounds, "findings": len(new), "notes": result.notes}
        await self._store.add_event(run.id, NewEvent("meridian", "gate", head, detail))
        return bool(await self._due())

    async def _publish(self) -> tuple[PullRequest, NewEvent] | NewFinding:
        """Step 4: push and the PR. A refused push is a `gate:push` finding."""
        run = await self._fresh()
        name = ssh_host(self._repo.url) or self._repo.url
        host = self._hosts.get(name)
        if host is None:
            raise _Stop(f"No GitHub token for {name}")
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
        kept, dropped = check_quotes(result.new, await self._lines(result.new, head))
        await self._add_reviewers(merge_same(kept), dropped, head)
        detail = {
            "round": self._rounds, "addressed": [str(i) for i in result.addressed],
            "not_addressed": [str(i) for i in result.not_addressed], "findings": len(kept),
            "dropped": len(dropped),
        }  # fmt: skip
        await self._move("review", NewEvent("meridian", "review", head, detail), reviewed_sha=head)

    async def _answers(
        self, outcome: FixOutcome, todo: Sequence[FindingRow], head: str
    ) -> set[UUID]:
        """The events of the fix answers, and the reviewer's one answer to each dispute of its
        own finding; a dispute of a finding of code goes to the owner. Returns the fixed ids."""
        actor = f"agent:{self._job.settings.coder[self._run.tier_now]}"
        rows, fixed = {f.id: f for f in todo}, set[UUID]()
        for fid, (action, said) in outcome.answers.items():
            if (f := rows.get(fid)) is None:
                continue
            text = self._clean(said)
            detail: dict[str, object] = {"finding": str(fid), "round": self._rounds}
            if action == "fixed":
                fixed.add(fid)
                if f.source != "reviewer":
                    self._waiting.add(fid)
                await self._store.add_event(
                    self._run.id, NewEvent(actor, "fix", head, detail | {"commit": text})
                )
                continue
            await self._store.add_event(
                self._run.id, NewEvent(actor, "dispute", head, detail | {"evidence": text})
            )
            if f.source != "reviewer":
                await self._store.set_finding(fid, "disputed", dispute=text)
                continue
            accepted, reason = await (await self._reviewer()).answer(f, text)
            reason = self._clean(reason)
            state: FindingState = "dispute_accepted" if accepted else "dispute_rejected"
            await self._store.set_finding(fid, state, dispute=text, answer=reason)
            answer = detail | {"accepted": accepted, "reason": reason}
            await self._store.add_event(
                self._run.id, NewEvent(self._reviewer_actor, "dispute_answer", head, answer)
            )
        return fixed

    async def _weakened(self, head: str) -> None:
        """The weakened checks of `base..head`: a new one is added, one that is gone is fixed."""
        run = self._run
        assert run.base_sha is not None
        diff = await self._ws.diff0(run, run.base_sha, head)
        text_at: dict[tuple[_Side, str], str] = {}
        for path in _DIFF_FILE.findall(diff):
            if any(fnmatch(path.rsplit("/", 1)[-1], p) for p in CONFIG_FILES):
                text_at[("base", path)] = await self._ws.text_at(run, run.base_sha, path) or ""
                text_at[("head", path)] = await self._ws.text_at(run, head, path) or ""
        await self._sync(weakened_checks(diff, text_at), lambda s: s == "weakened-check", head)

    async def _sync(
        self, found: Sequence[NewFinding], own: Callable[[str], bool], head: str
    ) -> list[NewFinding]:
        """The findings of one check of code: an open one that the check no longer gives is
        fixed; a known one is not added again. Returns the new ones."""
        rows = [f for f in await self._store.findings(self._run.id) if own(f.source)]
        self._waiting -= {f.id for f in rows}
        now = {k for k, _ in _keyed(found)}
        live = _keyed([f for f in rows if f.state in _KNOWN])
        for k, f in live:
            if f.state == "open" and k not in now:
                await self._store.set_finding(f.id, "fixed", closed_sha=head)
        known = {k for k, _ in live}
        new = [f for k, f in _keyed(found) if k not in known]
        if new:
            await self._store.add_findings(
                self._run.id, new, round=self._rounds, sha=head, actor="meridian"
            )
        return new

    async def _add_reviewers(
        self, kept: Sequence[NewFinding], dropped: Sequence[tuple[NewFinding, str]], head: str
    ) -> None:
        """The reviewer's findings, cleaned; a dropped one is stored `dropped` with its reason."""
        # a dropped finding's place is the agent's text, not a line of the clone
        rows = [
            *kept,
            *(
                replace(
                    f, path=f.path and self._clean(f.path), quote=f.quote and self._clean(f.quote),
                    detail={**f.detail, "dropped": self._clean(why)},
                )
                for f, why in dropped
            ),
        ]  # fmt: skip
        rows = [replace(f, scenario=self._clean(f.scenario), why=self._clean(f.why)) for f in rows]
        added = await self._store.add_findings(
            self._run.id, rows, round=self._rounds, sha=head, actor=self._reviewer_actor
        )
        for row in added[len(kept) :]:
            await self._store.set_finding(row.id, "dropped")

    async def _reviewer(self) -> Reviewer:
        """A reviewer one tier above the coder, reading the clone at its head. `head` checks
        the clone first: the coder's session is closed now."""
        run = self._run
        head = await self._ws.head(run)
        profile = self._job.settings.coder[reviewer_tier(run.tier_now)]
        self._reviewer_actor = f"agent:{profile}"
        reads = SourceReads(
            {self._repo.name: (self._folder.repo, head)},
            remotes={self._repo.name: normalize_remote(self._repo.url)},
            read_chars=size_for(self._job.limits, "code-review", "read_chars", DEFAULT_READ_CHARS),
        )
        return Reviewer(
            self._job.engine, profile, reads, brief=self._brief.text,
            instructions=self._instructions, limits=limits_for(self._job.limits, "code-review"),
        )  # fmt: skip

    async def _lines(
        self, findings: Sequence[NewFinding], head: str
    ) -> Callable[[str, int], str | None]:
        """`line_at` for the quote check: the files of `findings` read at `head` first."""
        texts: dict[str, list[str]] = {}
        for path in {f.path for f in findings if f.path}:
            if (text := await self._ws.text_at(self._run, head, path)) is not None:
                lines = text.split("\n")
                texts[path] = lines[:-1] if lines[-1] == "" else lines

        def line_at(path: str, n: int) -> str | None:
            lines = texts.get(path, [])
            return lines[n - 1] if 0 < n <= len(lines) else None

        return line_at

    async def _due(self) -> list[FindingRow]:
        """The open Important findings that a round can take, when one can still start."""
        if self._rounds >= CAP:
            return []
        rows = await self._store.findings(self._run.id)
        return [
            f for f in rows
            if f.state == "open" and f.severity == "important" and f.id not in self._waiting
        ]  # fmt: skip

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

    async def _move(self, state: RunState, event: NewEvent | None = None, **fields: object) -> None:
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
