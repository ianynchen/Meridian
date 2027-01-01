"""One coding session of a run (development stage spec, "The coding session"): the clone, the
files beside it, the turns up to the limits of the verb `code`, each new commit and refusal as
an event, and the code check of the agent's report. The service holds the state of the run;
this part only drives the session and gives its outcome."""

import asyncio
import contextlib
import logging
import os
import shutil
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, NamedTuple
from uuid import UUID, uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import Limits, over_token_cap
from meridian.application.assistants.engine import AgentEngine, AgentSession, Workspace
from meridian.application.assistants.prompts import (
    code_fix_prompt,
    code_fresh_prompt,
    code_prompt,
    code_system,
    integration_test_prompt,
    integration_test_system,
    session_prompts,
)
from meridian.application.assistants.run_scope import run_step
from meridian.application.assistants.sessions import add_usage, attempt_numbers
from meridian.application.decisions.deferrals import Deferrals, deferral_line
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.decisions.links import DecisionLinks
from meridian.application.development.agentround import (
    AgentRound,
    ProtectedChanged,
    next_turn,
    session_fields,
    with_tests,
)
from meridian.application.development.appserve import app_tests_open
from meridian.application.development.apptests import AppTests
from meridian.application.development.basecheck import RedBase, base_check
from meridian.application.development.brief import (
    answer_text,
    brief_parts,
    built_sections,
    plan_checks,
    record,
    render_brief,
    review_questions,
    services_line,
)
from meridian.application.development.earlierlinks import (
    Link,
    changed_problems,
    links_of,
    touched,
)
from meridian.application.development.findings import (
    add_reviewer_findings,
    end_hand_over,
    is_outside,
    lines_at,
)
from meridian.application.development.integration import (
    Break,
    Taker,
    is_integration,
    tester_problems,
)
from meridian.application.development.oldtests import earlier_links
from meridian.application.development.outsideproblems import DECIDED, problem_key
from meridian.application.development.outsidereport import (
    MOST_PROBLEMS,
    added_lines,
    sort_problems,
    take_problems,
)
from meridian.application.development.ownerquestions import OwnerQuestion, questions
from meridian.application.development.plantedbugs import Adapter
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.ports import (
    CAP,
    EARLIER_TEST,
    PROOF_COMMAND,
    RED_PROOF,
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevelopmentDocuments,
    DevelopmentStore,
    DevEventRow,
    DevRunRow,
    FindingRow,
    IntegrationRecord,
    NewEvent,
    NewFinding,
    RunState,
)
from meridian.application.development.report import (
    FIX_SCHEMA,
    INTEGRATION_FIX_SCHEMA,
    SCHEMA,
    TESTER_SCHEMA,
    FixOutcome,
    break_paths,
    clean,
    fix_problems,
    gap_of,
    in_clone,
    merge_round,
    needs_of,
    report_problems,
    test_paths,
)
from meridian.application.development.review import findings_text
from meridian.application.development.sandbox import GateUnavailable, duration
from meridian.application.development.services import LocalServices, services_reason
from meridian.application.development.settings import DevelopmentSettings, next_tier
from meridian.application.development.workspace import (
    NO_ACCESS,
    Access,
    CloneState,
    RunFolder,
    Workspaces,
    hide_of,
)
from meridian.application.docmodel.integration import any_work_order_section, system_scenarios_id
from meridian.application.docmodel.integration_repos import order_components
from meridian.application.docmodel.queue import TIERS, Tier
from meridian.application.docmodel.work_orders import refs, with_ids
from meridian.application.ports import RepoRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

VERB = "code"
RESUMED = 2
#: The findings of a test entry of the report: a new entry can be the fix.
_OF_A_TEST = (RED_PROOF, PROOF_COMMAND, SCENARIO_TEST, SCENARIO_BREAK)


class RunGone(Exception):
    """The run is not `coding` now: another `meridian serve` interrupted it."""


#: The start of the reason when the code refused the last answer of a session.
_PROBLEM = "The agent's report has a problem: "


@dataclass(frozen=True)
class Job:
    """What a run reads once, at its start: a settings save never changes a run that goes."""

    engine: AgentEngine
    settings: DevelopmentSettings
    workspaces: Workspaces
    limits: Mapping[str, Limits]
    #: The decisions, their links and the open deferrals. All None: no Binnacle, so no decisions
    #: part in a brief and no decision check.
    decisions: RunDecisions | None = None
    links: DecisionLinks | None = None
    deferrals: Deferrals | None = None
    #: The tools that plant bugs in the gate.
    adapters: Sequence[Adapter] = ADAPTERS
    #: One for all runs, not a copy: a save of its switch acts at once. None: no app test runs.
    app_tests: AppTests | None = None
    #: Also one for all runs. None: no command gets Docker or a local service.
    services: LocalServices | None = None

    async def access(self, run_id: UUID) -> Access:
        """What the switch for local services gives the next session or command of the run."""
        return NO_ACCESS if self.services is None else await self.services.access(run_id)

    async def clean(self, run_id: UUID) -> None:
        """Remove the containers that the run left. Never raises."""
        if self.services is not None:
            await self.services.clean(run_id)


@dataclass(frozen=True)
class Outcome:
    """`coded`, `stopped` (a design gap: `gap` holds its three texts) or `failed` (`reason`,
    one clean line). `report` is the agent's last report. `red_base`: the check command failed on
    the base commit, so no session opened. `integration`: what an integration run keeps from now
    on; None changes nothing."""

    state: Literal["coded", "stopped", "failed"]
    reason: str | None
    report: dict[str, object] | None
    gap: dict[str, str] | None = None
    red_base: RedBase | None = None
    integration: IntegrationRecord | None = None


@dataclass(frozen=True)
class Brief:
    """The brief of a run; `for_review` is its text for the code reviewer, `proof` its proof part
    and `checks` the plan's checks."""

    order: Mapping[str, object]
    text: str
    for_review: str
    proof: str
    checks: list[str]
    files: dict[str, str]
    builds: dict[str, str] = field(default_factory=dict)  # built id -> its TDD section
    prompts: Mapping[str, str] = field(default_factory=dict)  # the files read for `text`


def first_line(error: BaseException) -> str:
    lines = [x for x in str(error).splitlines() if x.strip()]
    return lines[0] if lines else type(error).__name__


def repair_prompt(problems: Sequence[str]) -> str:
    lines = "\n".join(f"- {p}" for p in problems)
    return (
        "Meridian checked your answer and the clone. Fix these problems, then give your"
        f" answer again:\n{lines}"
    )


class FirstPrompt(NamedTuple):
    """The first prompt of a session, with the prompt files that it gives to the agent."""

    text: str
    files: dict[str, str]


#: Opens the session; a str is the new first prompt, for a session that has no history.
type Opening = Callable[[], Awaitable[str | None]]
type Check = Callable[[Mapping[str, object], CloneState], Awaitable[list[str]]]


class CodingRun:
    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        declaration: Declaration,
        run: DevRunRow,
        repo: RepoRow,
        job: Job,
        state: RunState = "coding",
    ) -> None:
        self._store = store
        self._documents = documents
        self._declaration = declaration
        self._run = run
        self._repo = repo
        self._job = job
        self._folder = job.workspaces.folder(run.id)
        self._hide = hide_of(self._folder)
        self._profile = job.settings.coder[run.tier_now]
        self._actor = f"agent:{self._profile}"
        self._state: RunState = state  # the state that `change_run` expects
        self._session: AgentSession | None = None
        self._access = NO_ACCESS  # of the session
        self._shas: set[str] = set()  # the commits that have an event
        self._refused = 0  # the refusals of the session that have an event
        #: None when a session opened before this start, or the repo has no check command.
        self.base_check: Literal["passed", "skipped"] | None = None
        self.report: dict[str, object] | None = None
        self._outside: list[NewFinding] = []  # the problems outside the task of `report`
        self.usage: dict[str, object] = {}

    async def drive(self) -> Outcome:
        """The session from the clone to its outcome. Raises on an error that is not the
        agent's (git, the engine, the store); the session is closed in each case."""
        base = await self._job.workspaces.prepare(self._run, self._repo)
        first_start = self._run.base_sha is None  # no session of the run opened yet
        self._run = replace(self._run, base_sha=base)
        if self._run.integration is not None:  # nobody checked what came after it
            await self.put_back(self._run.integration.head)
        if await self._goes_on():
            assert isinstance(self._run.report, Mapping)  # written with the record
            return Outcome("coded", None, dict(self._run.report))
        async with self._app_tests():  # for the check on the base commit and the session
            return await self._code(first_start)

    async def put_back(self, head: str) -> None:
        """The clone and the run at `head`, without the commits and the edits that came after it. A
        session of the correction agent that remembers them does not go on."""
        run, ws = self._run, self._job.workspaces
        record = run.integration
        if record is not None and record.corrector_session:
            now = await ws.state(run)
            if now.head != head or now.dirty:
                record = replace(record, corrector_session=None)
                if not await self._store.change_run(
                    run.id, self._state, self._state, None, integration=record
                ):
                    raise RunGone
                self._run = run = replace(run, integration=record)
        await ws.put_back(run, head)
        if run.pr_number is None:  # after the PR `head_sha` is the pushed head
            if not await self._store.change_run(
                run.id, self._state, self._state, None, head_sha=head
            ):
                raise RunGone
            self._run = replace(run, head_sha=head)

    async def _goes_on(self) -> bool:
        """If an integration run has its tests and the test agent has no work: the plan is the one
        of its last accepted report, it has no open finding (`_left`), and the owner gave no
        answer after that report."""
        run = self._run
        if run.integration is None or run.integration.plan_revision_id != run.plan_revision_id:
            return False
        if await self._left():
            return False
        events = await self._store.dev_events(self._run.id)
        last = max((n for n, e in enumerate(events) if e.kind == "coded"), default=-1)
        return not await self._answers(questions(events[last + 1 :]))

    def _app_tests(self) -> AbstractAsyncContextManager[None]:
        return app_tests_open(self._job.app_tests, self._job.workspaces, self._store, self._run)

    async def _code(self, first_start: bool) -> Outcome:
        events = await self._store.dev_events(self._run.id)
        command = self._repo.check_command or ""
        if first_start and command.strip() and skips_check(events):
            self.base_check = "skipped"
        elif first_start and command.strip():
            try:
                red = await base_check(
                    self._run, command, self._job.workspaces, self._job.settings,
                    hide=self._hide, cap=limits_for(self._job.limits, VERB).time_cap_seconds,
                    access=await self._job.access(self._run.id),
                )  # fmt: skip
            except GateUnavailable as error:
                return self._failed(first_line(error))
            if red is not None:
                return Outcome("failed", red.reason, None, red_base=red)
            self.base_check = "passed"
        proof, in_brief, first = await self._files()
        run = self._run
        since = run.integration.head if run.integration else run.base_sha
        assert since is not None  # `drive` set it

        async def opening() -> None:  # the first prompt stands
            await self._open_code(first.files, in_brief)

        self._shas = {e.sha for e in events if e.kind == "commit" and e.sha}
        links = await self._links(proof)
        reason = await self._guarded(
            first.text, opening, lambda r, st: self._problems(r, st, proof, since, links)
        )
        if reason is not None:
            return self._failed(reason)
        await self._keep_outside()
        assert self.report is not None
        status = self.report.get("status")
        record = await self._protect(since, done=status == "done")
        if status == "done" and is_integration(run):  # a repair in this session ends a hand-over
            for f in await self._store.findings(run.id):
                if f.state == "open" and f.detail.get("taker") == "tester":
                    await end_hand_over(self._store, f)
        if status == "needs_services":
            needs = needs_of(self.report)
            assert needs is not None  # `_problems` accepted it
            failed = self._failed(services_reason(needs, self._access))
            return replace(failed, integration=record)
        gap = gap_of(self.report) if status == "design_gap" else None
        return Outcome("stopped" if gap else "coded", None, self.report, gap, integration=record)

    async def _keep_outside(self) -> None:
        """Store the problems outside the task of the accepted report. An error loses them, not
        the run."""
        if not self._outside:
            return
        try:
            await self._store_outside(self._outside)
        except Exception:
            logger.exception(
                "coding run %s: the problems outside the task are not stored", self._run.id
            )

    async def _store_outside(self, reported: Sequence[NewFinding]) -> None:
        run, ws, repo = self._run, self._job.workspaces, self._folder.repo
        assert run.base_sha is not None  # `drive` set it
        clone = (str(repo), os.path.realpath(repo))
        found = [replace(f, path=in_clone(f.path or "", clone) or f.path) for f in reported]

        def key(f: NewFinding | FindingRow) -> str:
            return problem_key(run.repo_id, f)

        head = await ws.head(run)
        rows = [
            f for f in await self._store.findings(run.id) if is_outside(f) and f.state != "dropped"
        ]
        decided = await self._store.problems({key(f) for f in found})
        kept, removed = sort_problems(
            found, lines=await lines_at(ws, run, found, head),
            added=added_lines(await ws.diff0(run, run.base_sha, head)),
            known={key(f) for f in rows} | {k for k, p in decided.items() if p.state in DECIDED},
            left=MOST_PROBLEMS - sum(f.source == "coder" for f in rows), key=key,
        )  # fmt: skip
        await add_reviewer_findings(
            self._store, run.id, kept, removed, head=head, round=run.rounds_pre,
            actor=self._actor, clean=lambda t: clean(t, self._hide, limit=None, prose=True),
            stage="pre_pr",
        )  # fmt: skip

    async def _protect(self, since: str, *, done: bool) -> IntegrationRecord | None:
        """The record of an integration run with the files that the test agent committed after
        `since`. The first record comes with a `done` report."""
        ws, run = self._job.workspaces, self._run
        if not is_integration(run) or not (done or run.integration):
            return None
        head = await ws.head(run)
        record = run.integration or IntegrationRecord((), run.plan_revision_id, head)
        if done:
            record = replace(record, plan_revision_id=run.plan_revision_id, step=None)
        return await with_tests(ws, run, record, since, head)

    async def _guarded(self, first: str, opening: Opening, check: Check) -> str | None:
        """The turns of the session under the limits of the verb `code`: None when the agent
        gave a report that `check` accepts (it is `self.report`), else the reason. Raises on an
        error that is not the agent's; the session is closed in each case."""
        limits = limits_for(self._job.limits, VERB)
        # one cap for the whole session, all turns, as the other runs of Meridian have it
        cap = asyncio.timeout(limits.time_cap_seconds)
        try:
            async with cap:
                return await self._turns(first, opening, limits, check)
        except RunGone:
            raise  # the run is not this session's now: no write
        except Exception as error:
            await self._record_left()
            if isinstance(error, TimeoutError) and cap.expired():
                return f"The session reached its time limit of {duration(limits.time_cap_seconds)}."
            raise
        finally:
            if self._session is not None:
                await self._session.close()
                self._session = None  # a next round opens its own
            logger.info("coding run %s: usage %s", self._run.id, self.usage)

    async def _turns(
        self, first: str, opening: Opening, limits: Limits, check: Check
    ) -> str | None:
        prompt, reason = first, "The session gave no report."
        for _ in attempt_numbers(limits.max_attempts):
            if self._session is None and (fresh := await opening()) is not None:
                first = prompt = fresh
            session = self._session
            assert session is not None
            turn = await session.turn(prompt)
            add_usage(self.usage, turn.usage)
            state = await self._record()
            if turn.structured_output is not None:
                self.report, found = take_problems(turn.structured_output)
                # a repair answer with an empty list does not take back an earlier problem
                self._outside = found or self._outside
            if session.tool_limit_reached:
                return f"The session reached its limit of {limits.tool_calls} tool calls."
            if not turn.ok or turn.structured_output is None:
                why = turn.reason or "no structured output"
                reason = f"The session gave no report: {why}"
                if turn.session_lost:  # an API refusal: the next turn needs a new session
                    self._session = None
                    await session.close()
                prompt = (
                    f"Your last turn gave no answer ({why}). Continue the work, then give your"
                    f" answer.\n\n{first}"
                )
            else:
                assert self.report is not None
                problems = await check(self.report, state)
                if not problems:
                    return None
                reason = f"{_PROBLEM}{problems[0]}"
                prompt = repair_prompt(problems)
            if (over := over_token_cap(self.usage, limits)) is not None:
                reason = f"The session reached its token limit: {over}."
                break
        return reason

    def _failed(self, reason: str) -> Outcome:
        return Outcome("failed", clean(reason, self._hide), self.report)

    async def _open_code(self, files: Mapping[str, str], in_brief: Mapping[str, str]) -> None:
        """`in_brief`: the prompt files in `brief.md`, kept in the event for a later session."""
        run = self._run
        session_id = str(uuid4())
        detail: dict[str, object] = {
            "session": session_id, "tier": run.tier_now, "profile": self._profile,
            "brief_prompts": dict(in_brief),
        }  # fmt: skip
        if self.base_check is not None:
            detail["base_check"] = self.base_check
        started = NewEvent("meridian", "started", sha=run.base_sha, detail=detail)
        tester = is_integration(run)
        await self._open(
            session_id, integration_test_system if tester else code_system,
            TESTER_SCHEMA if tester else SCHEMA, files, started,
            base_sha=run.base_sha, session_id=session_id,
        )  # fmt: skip

    async def _open(
        self, sid: str, system: Callable[[], str], schema: dict[str, object],
        files: Mapping[str, str], event: NewEvent, **fields: object,
    ) -> None:  # fmt: skip
        """`files`: the prompt files of the session's first prompt."""
        run, folder, ws = self._run, self._folder, self._job.workspaces
        if not await self._store.change_run(run.id, self._state, self._state, event, **fields):
            raise RunGone
        self._access = await self._job.access(run.id)
        permissions = await ws.permissions(
            run, swift_temp=self._job.settings.swift_temp_folder, access=self._access
        )
        workspace = Workspace(
            cwd=folder.repo,
            profile=self._profile,
            writable=(folder.root,),
            sandbox_writable=permissions.swift_temp,
            deny_read=ws.deny_read(run.id),
            allowed_domains=self._job.settings.allowed_domains,
            env={**folder.env, **permissions.env},
            base_branch=run.base_ref,
            local_binding=permissions.local_ports,
            certificate_service=permissions.certificates,
            sockets=(permissions.docker,) if permissions.docker else (),
        )
        with session_prompts(files):  # `repair_prompt` is no file: nothing comes later
            self._session = await self._job.engine.open_session(
                session_id=sid,
                system_prompt=system(),
                output_schema=schema,
                verb=VERB,
                workspace=workspace,
            )
        self._refused = 0

    async def fix(
        self, round: int, findings: Sequence[FindingRow], *, base_tier: Tier | None = None,
        base: str | None = None, proof: Sequence[str] = (), taker: Taker | None = None,
    ) -> FixOutcome:  # fmt: skip
        """One fix round: rounds 1 and 2 resume the coding session; later rounds start a fresh
        session one tier above `base_tier` (default `tier_start`; `complex` stays; never below
        `tier_now`). The tier changes once, with its `tier_bump`. `base`: the base commit in the
        fresh prompt (default the run's). `proof`: the scenarios of the work order. `taker`: the
        agent of the round in an integration run; each agent has its own session, and its first
        round is a new one. Raises `ProtectedChanged` when the correction agent leaves a protected
        file changed; the clone is then at the start of the round. The run is `fixing`."""
        run, folder = self._run, self._folder
        before = await self._job.workspaces.state(run)
        start = before.head
        # the clone's commits before the session (the owner's, the poll's base merge) are not
        # the session's: they get no `commit` event
        self._shas = {
            e.sha for e in await self._store.dev_events(run.id) if e.kind == "commit" and e.sha
        } | {c for c, _ in before.commits}
        self.report = None
        agent = await AgentRound.of(self._job.workspaces, run, taker, start) if taker else None
        settled = [f for f in findings if f.detail.get("refused")]
        of_tests = {str(f.id) for f in settled if f.source == SCENARIO_TEST}
        refused = {str(f.id) for f in settled} - of_tests
        # the correction agent cannot put back the rule of a test, which is a protected file
        passable = {
            str(f.id) for f in settled
            if agent and f.source == EARLIER_TEST and f.detail.get("result") != "fails"
        }  # fmt: skip
        # after the PR no "Start again" gives the test to the test agent: each answer is permitted
        answered = of_tests if run.pr_number is None else set[str]()
        conflicts = {str(f.id) for f in findings if f.source == "conflict"}
        handed = {str(f.id) for f in findings if "handed_over" in f.detail}
        in_force = await self._in_force()
        exceptions = "\n".join(in_force[1]) if in_force else ""
        scenarios = {  # the scenario of a finding of a test
            str(f.id): s if f.source in _OF_A_TEST and isinstance(
                s := f.detail.get("scenario"), str
            ) else None
            for f in findings
        }  # fmt: skip
        sid = agent.session(run) if agent else run.session_id
        new_session = round > RESUMED or sid is None
        cap = max(CAP, round)  # an asked round past the cap is its own limit
        first_base = base or run.base_sha or ""
        links = await self._links(proof)
        # before the session: its commit ends the merge
        brought = await self._brought() if links else {}
        bases = [first_base, "MERGE_HEAD"] if brought else [first_base]
        links = await earlier_links(run, self._job.workspaces, links, *bases)
        text = findings_text(findings) + await self._answers_after_pr(links)
        stored = run.report if isinstance(run.report, Mapping) else {}

        async def fresh() -> FirstPrompt:
            """The first prompt of a session with no history: it tells the agent to read the brief."""
            in_brief = _brief_prompts(await self._store.dev_events(run.id))
            services = services_line(await self._job.access(run.id))
            with session_prompts(in_brief) as files:
                fresh_text = (
                    agent.prompt(run, folder, round, cap, text, exceptions, services) if agent
                    else code_fresh_prompt(
                        round, round, cap, str(folder.brief), str(folder.report), first_base, text,
                        exceptions, services,
                    )
                )  # fmt: skip
            return FirstPrompt(fresh_text, files)

        if not new_session:
            services = services_line(await self._job.access(run.id))
            with session_prompts() as files:
                fix_text = (
                    agent.prompt(run, folder, round, cap, text, exceptions, services) if agent
                    else code_fix_prompt(round, cap, text, exceptions, services)
                )  # fmt: skip
                prompt = FirstPrompt(fix_text, files)
        else:
            prompt = await fresh()
            sid = str(uuid4())  # written with the session's `started` event
            old = new = run.tier_now
            if round > RESUMED:
                new = max(next_tier(base_tier or run.tier_start), old, key=TIERS.index)
            if new != old:
                event = NewEvent(
                    "meridian", "tier_bump", detail={"from": old, "to": new, "round": round}
                )
                if not await self._store.change_run(
                    run.id, "fixing", "fixing", event, tier_now=new
                ):
                    raise RunGone
                self._profile = self._job.settings.coder[new]
                self._actor = f"agent:{self._profile}"
            self._run = run = replace(run, tier_now=new, **session_fields(run, taker, sid))
        assert sid is not None
        current: str = sid
        opened = False

        async def reopen() -> str | None:
            """The first open resumes (rounds 1 and 2) or starts the fresh session of the round;
            each later one follows a lost session, so it is a new session with no history."""
            nonlocal current, opened
            again, opened = opened, True
            new_sid = again or new_session
            first = await fresh() if again else prompt
            if again:
                current = str(uuid4())
                self._run = replace(self._run, **session_fields(self._run, taker, current))
            detail = {
                "session": current,
                "tier": run.tier_now,
                "profile": self._profile,
                "round": round,
            }
            event = NewEvent("meridian", "started", detail=detail)
            await self._open(
                current, agent.system if agent else code_system,
                INTEGRATION_FIX_SCHEMA if agent else FIX_SCHEMA, first.files, event,
                **(session_fields(self._run, taker, current) if new_sid else {}),
            )  # fmt: skip
            return first.text if again else None

        async def check(answer: Mapping[str, object], state: CloneState) -> list[str]:
            if agent and await self._job.workspaces.merging(run):
                state = replace(state, dirty=())  # no commit ended the merge: Meridian ends it
            shas = [c for c, _ in state.commits]
            new_shas = shas[shas.index(start) + 1 :] if start in shas else shas
            known = {x for c in new_shas for x in (c, *(c[:n] for n in range(7, len(c))))}
            entries = {"tests": answer.get("proof")}
            found, clone = await self._found(entries)
            listed = answer.get("answers")
            passed_on = passable & {
                str(e.get("id")) for e in (listed if isinstance(listed, list) else ()) if isinstance(e, Mapping)
                and e.get("action") == "other_agent"
            }  # fmt: skip
            problems = fix_problems(
                answer, scenarios, known, state, proof, found, clone, refused=refused - passed_on,
                answered=answered, handed=handed, conflicts=conflicts,
            )  # fmt: skip
            if agent:
                problems += await agent.problems(self._run, answer, state.head, proof)
            # this round's edits need their reason now; for an earlier session's the report has it
            given = merge_round(stored, FixOutcome({}, None, changed_tests=_changed_tests(answer)))
            head = state.head
            new = await self._unexplained(answer, links, start, head, brought)
            old = await self._unexplained(given or stored, links, first_base, head, brought)
            return problems + list(dict.fromkeys(new + old))

        with run_step(f"fix {round}"):
            async with self._app_tests():
                reason = await self._guarded(prompt.text, reopen, check)
        if reason is not None or self.report is None:
            if agent:
                try:
                    await agent.check_protected(self._run, await self._job.workspaces.head(run))
                except ProtectedChanged:
                    await self.put_back(start)
                    raise
                refused_last = reason is not None and reason.startswith(_PROBLEM)
                if refused_last and (says := self._leaves(answered)) is not None:
                    reason = (  # the end can be cut
                        "The correction agent says that the test is wrong. Press Start again: the"
                        f" test agent then corrects the test. It says: {says}"
                    )
                    return FixOutcome({}, clean(reason, self._hide, prose=True))
            return FixOutcome({}, clean(reason or "The session gave no report.", self._hide))
        answers = {
            UUID(e["id"]): (e["action"], e["commit" if e["action"] == "fixed" else "evidence"])
            for e in self.report["answers"]
        }
        outcome = FixOutcome(
            answers, None, tuple(self.report["proof"]),
            changed_tests=_changed_tests(self.report),
        )  # fmt: skip
        if agent is None:
            return outcome
        record = await agent.record(self._run, await self._job.workspaces.head(run))
        breaks = tuple(Break(**b) for b in self.report["breaks"])
        if outcome.proof or breaks:  # no scenario step ran with them
            record = replace(record, step=None)
        return replace(outcome, breaks=breaks, integration=record)

    def _leaves(self, answered: Collection[str]) -> str | None:
        """What the last answer of the correction agent says against a system test about which the
        owner answered; None when it says nothing."""
        answers = (self.report or {}).get("answers")
        for e in answers if isinstance(answers, list) else ():
            if e["id"] in answered and e["action"] != "fixed":
                return str(e["evidence"])
        return None

    async def _links(self, proof: Sequence[str]) -> list[Link]:
        """The links to the earlier tests, one read for each session. `proof`: of this run."""
        run = self._run
        return await links_of(
            self._store, self._documents, self._declaration, run, proof,
            before=run.started_at if run.pr_number is None else None,
        )  # fmt: skip

    async def _brought(self) -> dict[str, str | None]:
        """The content that the merge in progress brings from the base branch, by path (None: the
        base deleted the file); empty when there is no merge."""
        ws, run = self._job.workspaces, self._run
        paths = await ws.brought(run)
        blobs = await ws.blobs(run, "MERGE_HEAD", paths)
        return {p: blobs.get(p) for p in paths}

    async def _unexplained(
        self, report: Mapping[str, object], links: Sequence[Link], base: str, head: str,
        brought: Mapping[str, str | None] | None = None,
    ) -> list[str]:  # fmt: skip
        """The problems of each earlier test that changed from `base` to `head` with no reason. A
        file with the content that the base `brought` is not the agent's change."""
        if not links:
            return []
        ws, repo = self._job.workspaces, self._folder.repo
        changed = set(await ws.changed_files(self._run, base, head, deleted=True))
        if brought:
            now = await ws.blobs(self._run, head, list(brought))
            changed -= {p for p, blob in brought.items() if now.get(p) == blob}
        clone = (str(repo), os.path.realpath(repo))
        return changed_problems(report, touched(links, changed), clone)

    async def _problems(
        self, report: Mapping[str, object], state: CloneState, proof: Sequence[str], since: str,
        links: Sequence[Link],
    ) -> list[str]:  # fmt: skip
        """`since`: the commit before the work that an integration run's test agent answers for."""
        found, clone = await self._found(report)
        if self._access.docker and report.get("status") == "needs_services":
            # Docker can stop, and the owner can switch it off, while the session works
            self._access = await self._job.access(self._run.id)
        problems = report_problems(
            report, state, self._run.branch, proof, found, clone, access=self._access
        )
        if is_integration(self._run):
            problems += await self._tester_problems(report, state.head, proof, since)
        if report.get("status") == "done":
            assert self._run.base_sha is not None  # `drive` set it
            problems += await self._unexplained(report, links, self._run.base_sha, state.head)
        return problems

    async def _tester_problems(
        self, report: Mapping[str, object], head: str, proof: Sequence[str], since: str
    ) -> list[str]:
        ws, run = self._job.workspaces, self._run
        changed = await ws.changed_files(run, since, head, deleted=True)
        if report.get("status") != "done":  # a stop needs no break
            return tester_problems({}, changed, {}, ())
        text_of = {p: await ws.text_at(run, head, p) for p in break_paths(report)}
        return tester_problems(report, changed, text_of, proof)

    async def _found(self, report: Mapping[str, object]) -> tuple[set[str], tuple[str, str]]:
        """The test paths of `report` that are files at the head, and the forms of the clone."""
        ws, repo = self._job.workspaces, self._folder.repo
        clone = (str(repo), os.path.realpath(repo))
        found = set()
        for path in test_paths(report):
            rel = in_clone(path, clone)
            if rel is not None and "\0" not in rel and await ws.has_file(self._run, rel):
                found.add(path)
        return found, clone

    async def _record(self) -> CloneState:
        """An event for each new commit (`head_sha` follows it before the PR; after the PR it
        stays the pushed head) and each new refusal."""
        run = self._run
        state = await self._job.workspaces.state(run)
        for sha, subject in state.commits:
            if sha in self._shas:
                continue
            event = NewEvent(
                self._actor, "commit", sha=sha,
                detail={"subject": clean(subject, self._hide, prose=True)},
            )  # fmt: skip
            fields = {} if run.pr_number is not None else {"head_sha": sha}
            await self._store.change_run(run.id, self._state, self._state, event, **fields)
            self._shas.add(sha)
        if self._session is not None:
            lines = await self._session.refusals()
            for line in lines[self._refused :]:
                detail = {"command": clean(line, self._hide)}
                await self._store.add_event(run.id, NewEvent(self._actor, "refused", detail=detail))
            self._refused = len(lines)
        return state

    async def _record_left(self) -> None:
        """The commits and refusals of a session that ended on an error or the time cap,
        when the clone can be read."""
        try:
            await self._record()
        except Exception as error:  # noqa: BLE001 - the outcome stands; the commits stay
            logger.warning("coding run %s: cannot read the clone: %s", self._run.id, error)

    async def read_brief(
        self, open_findings: Sequence[FindingRow] = (), *, decisions: bool = True
    ) -> Brief:
        """The brief of the run from the record (never from the run folder, which the agent
        can write), with the work order, its proof part and the plan's checks. `decisions`
        False leaves the part "Decisions in force" out: only the coder reads it, a review
        prompt that holds the brief text does not. The decision check judges the change against
        the decisions, so a review must not raise the same difference again (MERIDIAN-223)."""
        run, repo = self._run, self._repo
        plan = await self._documents.stored_revision(run.plan_revision_id)
        plan_type = self._declaration.document_type(plan.document_type)
        section = any_work_order_section(plan_type)
        assert section is not None  # a queued plan has work orders
        order = with_ids(plan.structured.get(section.id, ())).get(run.work_order)
        if order is None:
            raise LookupError(f"The plan revision has no work order {run.work_order}")
        ancestors = await self._documents.ancestors(run.plan_id)
        titles: dict[str, str] = {}
        doc = await self._documents.document(run.plan_id)
        for doc_type in ancestors:  # parent first
            assert doc.parent_id is not None
            doc = await self._documents.document(doc.parent_id)
            titles[doc_type] = doc.title
        scenarios = system_scenarios_id(plan_type)
        # an integration work order only: a component plan has none
        if components := order_components(self._declaration, plan.structured).get(run.work_order):
            for name, title, low in await self._low_level(components):
                ancestors[name], titles[name] = low, title
        in_force = await self._in_force() if decisions else None
        with session_prompts() as files:
            parts = brief_parts(
                self._declaration, order, plan, ancestors,
                base_branch=run.base_ref, check_command=repo.check_command,
                answers=await self._answers(questions(await self._store.dev_events(run.id))),
                open_findings=open_findings,
                base_check=self.base_check
                or _checked_before(await self._store.dev_events(run.id)),
                decisions=in_force and in_force[0], exceptions=in_force[1] if in_force else (),
                access=await self._job.access(run.id),
            )  # fmt: skip
        proof = parts["Proof" if scenarios is None else "Scenarios"]
        return Brief(
            order, render_brief(order, parts),
            render_brief(order, parts | review_questions(self._declaration, plan)),
            "\n\n".join(proof), plan_checks(plan),
            record(self._declaration, titles, ancestors),
            built_sections(self._declaration, order, ancestors), files,
        )  # fmt: skip

    async def _low_level(self, components: Collection[str]) -> list[tuple[str, str, StoredContent]]:
        """The name in the record, the title and the latest ratified content of the low-level TDD of
        each of `components`."""
        found = []
        for doc in await self._documents.children_of(self._run.tdd_id):
            if doc.doc_type != "low-level-tdd" or doc.component not in components:
                continue
            if (ratified := await self._documents.latest_ratification(doc.id)) is not None:
                content = await self._documents.stored_revision(ratified.revision_id)
                found.append((f"{doc.doc_type}-{doc.component}", doc.title, content))
        return found

    async def _in_force(self) -> tuple[list[str], list[str]] | None:
        """The lines of the decisions in force for this work order, and those of their open
        deferrals in the repo; None with no Binnacle."""
        job, run = self._job, self._run
        if job.decisions is None or job.deferrals is None:
            return None
        found = await job.decisions.for_work_order(run.tdd_id, run.component)
        open_ = await job.deferrals.of_repo(run.repo_id, {d.decision_id for d in found})
        return [decision_line(d) for d in found], [deferral_line(d) for d in open_]

    async def _left(self) -> list[FindingRow]:
        """The findings still open that the agent of this session takes. The test agent also gets
        a red system test about which the owner answered: the answer can say that the test is
        wrong, and the correction agent cannot change it."""
        left = [
            f for f in await self._store.findings(self._run.id)
            if f.state in ("open", "dispute_rejected") and not is_outside(f)
        ]  # fmt: skip
        taker, own = await next_turn(self._job.workspaces, self._run, left)
        own = [] if taker == "corrector" else own
        answered = [f for f in left if f.source == SCENARIO_TEST and f.detail.get("refused")]
        return own + [f for f in answered if f not in own]

    async def _files(self) -> tuple[list[str], dict[str, str], FirstPrompt]:
        """`brief.md` (with the findings still open, on Start again after a review) and
        `record/` (again at each start) and an empty `report.md` (only when there is none); the
        proof ids, the prompt files in `brief.md` and the first prompt."""
        run, repo, folder = self._run, self._repo, self._folder
        made = await self.read_brief(await self._left())
        await asyncio.to_thread(_write, folder, made.text, made.files)
        with session_prompts(made.prompts) as files:
            prompt = (integration_test_prompt if is_integration(run) else code_prompt)(
                repo.name, run.branch, run.base_ref, str(folder.brief), str(folder.report)
            )
        return refs(made.order, "proof"), dict(made.prompts), FirstPrompt(prompt, files)

    async def _answers(self, asked: Iterable[OwnerQuestion]) -> list[tuple[str, str]]:
        """Each question of `asked` whose item is closed, and the owner's answer."""
        found = []
        for q in asked:
            answer = await owner_answer(self._documents, self._run, q.thread_id)
            if answer is not None:
                found.append((q.question, answer))
        return found

    async def _answers_after_pr(self, links: Sequence[Link]) -> str:
        """For the prompt of a round: no round writes `brief.md` again, so it has only the answers
        from before the pull request. An answer about a text that is not in force now is old."""
        events = await self._store.dev_events(self._run.id)
        now = {(str(k.document_id), k.scenario, k.text_sha) for k in links}
        asked = questions([e for e in events if e.kind == "earlier_tests"])
        answers = await self._answers(q for q in asked if not now.isdisjoint(q.about))
        if not answers:
            return ""
        said = "\n\n".join(answer_text(q, a) for q, a in answers)
        return f"\n\nThe answers of the owner to the questions after the pull request:\n\n{said}"


async def owner_answer(
    documents: DevelopmentDocuments, run: DevRunRow, thread_id: UUID
) -> str | None:
    """What the owner answered to a question of `run`; None while it is open, or when it is gone."""
    try:
        thread = await documents.thread(thread_id)
    except LookupError:
        return None
    if thread.state == "open":
        return None
    messages = [
        m for m in await documents.thread_messages(thread.document_id) if m.thread_id == thread.id
    ]
    owner = [m.body for m in messages[1:] if m.author.startswith("human:")]
    if thread.state_reason and thread.state in ("rejected", "deferred", "overruled"):
        owner.append(thread.state_reason)
    if owner:
        return "\n".join(owner)
    if thread.document_id == (await documents.document(run.plan_id)).parent_id:
        return f"The {'TDD' if is_integration(run) else 'low-level TDD'} has the answer."
    return f"{(await documents.document(thread.document_id)).title} has the answer."


def skips_check(events: Sequence[DevEventRow]) -> bool:
    """Whether the newest press was "Start without the check"."""
    last = next((e for e in reversed(events) if e.kind == "again"), None)
    return last is not None and last.detail.get("base_check") == "skipped"


def _checked_before(events: Sequence[DevEventRow]) -> Literal["passed", "skipped"] | None:
    """The `base_check` of the run's newest session that has one."""
    for e in reversed(events):
        if e.kind == "started" and "base_check" in e.detail:
            return "skipped" if e.detail["base_check"] == "skipped" else "passed"
    return None


def _brief_prompts(events: Sequence[DevEventRow]) -> dict[str, str]:
    """The prompt files in the `brief.md` of the run's newest start; none for a run that started
    before the event had them."""
    for e in reversed(events):
        if e.kind == "started" and isinstance(files := e.detail.get("brief_prompts"), Mapping):
            return dict(files)
    return {}


def _changed_tests(answer: Mapping[str, object]) -> tuple[dict[str, object], ...]:
    entries = answer.get("changed_tests")
    return tuple(entries) if isinstance(entries, list) else ()


def _clear(path: Path) -> None:
    # the agent can write the run folder: a link is removed, never followed
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _write(folder: RunFolder, text: str, files: Mapping[str, str]) -> None:
    _clear(folder.brief)
    with folder.brief.open("x") as out:
        out.write(text)
    _clear(folder.record)
    folder.record.mkdir()
    for name, body in files.items():
        with (folder.record / name).open("x") as out:
            out.write(body)
    with contextlib.suppress(FileExistsError):
        folder.report.open("x").close()


def work_orders(declaration: Declaration, content: StoredContent) -> set[str]:
    """The ids of the work orders of a plan's content."""
    section = any_work_order_section(declaration.document_type(content.document_type))
    return set() if section is None else set(with_ids(content.structured.get(section.id, ())))
