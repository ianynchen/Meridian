"""The coding runs of a TDD's work queue (docs/superpowers/specs/2026-12-09-development-stage-
design.md, "The flow of one work order", "A design gap", "The Plans page", "Restart"):
"Start wave", the slots, pause, Start again, the poll and the restart.

Each run is a background task, as a ticket run and a scan are. The store holds the state; each
step that can fail ends in one state change with its event. A run never stays active (`ACTIVE`)
with no task behind it: the final write is tried again until it lands, and a stop (`aclose`) or
a start (`start`) makes each active run `interrupted`. A `coding` run ends `coded`; a `coded`
run takes a slot again as `review`, and the review loop takes it to an open PR. The poll watches
each open PR (`PrWatch`): its verdict, and its end (`PrEnd`) when it is merged or closed; then it
starts the next wave, after the start check of each repo that needs one (`StartSlot`). A press of
the owner on a PR (merge, close) changes GitHub, then runs the same end step. One lock (`_prs`)
keeps the taker off a run whose PR is polled or pressed.
"""

import asyncio
import contextlib
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping, Sequence
from contextvars import Context
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from binnacle_core import Actor
from opentelemetry import trace

from meridian.application.assistants.agent_span import mark_current_span
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.run_scope import RUN_ID, run_scope
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.ports import NewDeferral
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.development import services
from meridian.application.development.actions import (
    AGENT_FIRST,
    MOVED,
    NO_RETRY,
    NOTE_CHARS,
    REASON_CHARS,
    Actions,
    Button,
    actions,
    check_act,
    merge_refusal,
    owner_text,
    refusal,
    retried,
    waits,
)
from meridian.application.development.apptests import AppTests
from meridian.application.development.coding import (
    CodingRun,
    Job,
    Outcome,
    RunGone,
    first_line,
    owner_answer,
    skips_check,
    work_orders,
)
from meridian.application.development.decisionchanges import DecisionChanges
from meridian.application.development.decisionfindings import unsettled
from meridian.application.development.decisionview import (
    DecisionSection,
    DecisionsView,
    failed_check,
)
from meridian.application.development.earlierquestion import (
    raise_earlier,
    ratify_first,
    stop_detail,
)
from meridian.application.development.earlierrules import EarlierQuestion
from meridian.application.development.findings import end_hand_over, is_outside
from meridian.application.development.integration import break_results, corrects, is_integration
from meridian.application.development.land import land
from meridian.application.development.loop import LoopOutcome, ReviewLoop
from meridian.application.development.outsideproblems import OutsideProblems, Problem
from meridian.application.development.ports import (
    ACTIVE,
    CAP,
    DECISION,
    BreakResult,
    CodeHost,
    DevelopmentDocuments,
    DevelopmentRefused,
    DevelopmentStore,
    DevQueueRow,
    DevRunRow,
    FindingRow,
    FindingState,
    MergeRefused,
    NewEvent,
    NewFinding,
    NewRun,
    RunState,
    Severity,
    StartCheckRow,
)
from meridian.application.development.prbrief import PrBrief, history, history_text
from meridian.application.development.prdecisions import PrDecisions
from meridian.application.development.prend import PrEnd
from meridian.application.development.prfix import PrFixLoop
from meridian.application.development.prreview import PrReview
from meridian.application.development.prstep import PrStep
from meridian.application.development.publish import FOR_OWNER
from meridian.application.development.raiseitem import raise_question
from meridian.application.development.readiness import (
    NOT_SET_UP,
    Order,
    by_hand,
    complete,
    holds,
    lowest_wave,
    no_code_host,
    repo_path,
    ssh_host,
    start_reason,
    tag,
    to_start,
)
from meridian.application.development.report import clean
from meridian.application.development.scenariodisputes import close_disputes
from meridian.application.development.services import LocalServices
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.standing import (
    Standing,
    StartButton,
    StartView,
    made_ticket,
    order_standing,
    queue_orders,
    start_view,
)
from meridian.application.development.startcheck import (
    RepoStart,
    barrier_open,
    repo_starts,
    unrecorded,
    wait_reason,
)
from meridian.application.development.startslot import StartSlot
from meridian.application.development.verdict import counted
from meridian.application.development.watch import PrWatch
from meridian.application.development.whole import whole
from meridian.application.development.workspace import Workspaces, hide_of
from meridian.application.docmodel.integration import any_work_order_section, system_scenarios_id
from meridian.application.docmodel.queue import Tier
from meridian.application.docmodel.work_orders import refs, with_ids
from meridian.application.ports import RepoRow, ThreadRow, TicketLinkRow
from meridian.application.systems.git import GitError
from meridian.application.systems.service import Tag
from meridian.application.tickets.ports import TrackerError
from meridian.application.tickets.service import NO_QUEUE, OUT_OF_DATE, QueueRead, TicketService
from meridian.application.trackers import IssuesTarget
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

STOPPED = "Meridian stopped"
LEFT = "The work order left the plan"
PAUSED = "Development is paused"
NOT_STARTED = "Development has not started"
WORKING = "An agent works on a work order now"
GAP_CLOSED = "The item on {} is closed"
LOCKED = "Another meridian serve uses this database: development does not start here."
NOT_ON_CHECK = "The run did not stop on the check command"
SETTLED = "This finding does not wait now. Read the page again."
NO_FAILED_CHECK = "No check failed on this head."
NO_REPO = "The repo of the run is not in Systems now."
NO_PROBLEM = "No such problem. Read the page again."
CLOSE_PR = "Meridian stopped this run: the work order left the plan. Close this PR."
APP_TESTS_WAIT = (
    "App tests can go on only when no run works."
    " Pause development of each TDD, wait for the runs, then save again."
)
LOCAL_SERVICES_WAIT = (
    "Docker and local services can go on only when no run works."
    " Pause development of each TDD, wait for the runs, then save again."
)
ONLY_MACOS = "Docker and local services in runs work only on macOS."
#: The states that "Start again" continues.
_AGAIN: frozenset[RunState] = frozenset({"stopped", "failed", "interrupted"})
_ENDED: frozenset[RunState] = frozenset({"merged", "closed"})
#: The states that a poll stops when the work order left the plan; a run with a task keeps it.
_IDLE: frozenset[RunState] = frozenset({"waiting", "coded", "failed", "interrupted", "pr_open"})


#: The event and the fields of a run that stops with a question.
type _Stopped = tuple[NewEvent, dict[str, object]]


class DevelopmentLocked(Exception):
    """Another process holds the development lock of the store."""


@dataclass(frozen=True)
class OrderView:
    """A work order of a wave (or one whose run is outside the queue now), with its run."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    wave: int | None
    run_id: UUID | None
    state: RunState | None
    tag: Tag
    again: Button | None  # for a stopped, failed or interrupted run
    gap_document_id: UUID | None
    gap_thread_id: UUID | None
    started_at: datetime | None = None  # of a coding run: the start of its session
    commits: int = 0  # of a coding run
    pr_url: str | None = None
    skip_check: bool = False  # the run failed on the check of its base; `again` says on or off


@dataclass(frozen=True)
class DevelopmentView:
    """`started_from`: the wave of the first start (None: not started); `running`: the active
    runs of all TDDs (the slots are shared); `waiting`: this TDD's runs that wait for a slot;
    `starts`: the last start check of each repo that has one or needs one."""

    start: StartButton
    started_from: int | None
    paused: bool
    running: int
    waiting: int
    parallel: int
    runs: tuple[OrderView, ...]
    starts: tuple[StartView, ...] = ()


@dataclass(frozen=True)
class HistoryView:
    """`text`: the commit of a `fix`, the evidence of a `dispute`, "kept|accepted — <reason>" of
    an answer; empty for the `finding` event."""

    at: datetime
    actor: str
    kind: str
    sha: str | None
    text: str


@dataclass(frozen=True)
class FindingView:
    id: UUID
    stage: str
    severity: Severity
    source: str
    state: FindingState
    path: str | None
    line: int | None
    quote: str | None
    scenario: str
    open: bool
    history: tuple[HistoryView, ...]
    proof: object  # of `Runs.check`; None: not proven by a run
    proof_refused: object  # the reason that a given proof did not pass the check
    handed_over: object  # why an agent of an integration run gave it to the other one


@dataclass(frozen=True)
class ProblemView:
    """A problem outside the task. `id`: its first finding, which also gives the text. `proof`:
    of the first finding that has one. `error`: of the last press, when that failed."""

    id: UUID
    path: str | None
    line: int | None
    scenario: str
    why: str
    sources: tuple[str, ...]
    proof: object
    proof_refused: object
    state: Literal["open", "ticket", "dropped"]
    ticket_number: str | None
    ticket_url: str | None
    error: str | None


@dataclass(frozen=True)
class BreakView:
    """A break of the report of an integration run; `result`: None when no
    scenario step ended at the head of the run."""

    scenario: str
    path: str
    old: str
    new: str
    why: str
    result: BreakResult | None


@dataclass(frozen=True)
class EventView:
    at: datetime
    actor: str
    kind: str
    sha: str | None
    detail: Mapping[str, object]


@dataclass(frozen=True)
class WalkLink:
    path: str
    group: str
    sentence: str
    added: int
    removed: int
    href: str | None  # the PR's file view; None with no PR


@dataclass(frozen=True)
class BriefView:
    sha: str
    overview: str
    tests: str
    security: str
    effort: int
    effort_why: str
    walk: tuple[WalkLink, ...]


@dataclass(frozen=True)
class WorkOrderView:
    """One run of a work order: the work order page's read (docs/superpowers/specs/
    2026-12-14-work-order-page-design.md, "The page")."""

    run_id: UUID
    plan_id: UUID
    work_order: str
    title: str
    state: RunState
    tag: Tag
    repo: str
    branch: str
    pr_url: str | None
    pr_number: int | None
    head_sha: str | None
    base_sha: str | None
    ci: str | None
    tier_start: Tier
    tier_now: Tier
    model_start: str | None
    model_now: str | None
    rounds_pre: int
    rounds_post: int
    cap: int
    verdict: str | None
    verdict_sha: str | None
    verdict_reasons: Sequence[Mapping[str, str]]
    brief: BriefView | None
    brief_due: bool
    brief_failed: str | None
    findings: tuple[FindingView, ...]  # without the problems outside the task
    problems: tuple[ProblemView, ...]
    ticket_off: str | None  # why no problem can get a ticket; None: the button is on
    unchecked: Mapping[str, Sequence[str]]
    calls: tuple[str, ...]
    breaks: tuple[BreakView, ...] | None  # None: a component run
    gate: Mapping[str, object] | None
    gate_sha: str | None
    events: tuple[EventView, ...]
    actions: Actions
    ticket_number: str | None
    ticket_url: str | None
    ticket_error: str | None  # of the `merged` or `closed` event
    decisions: DecisionsView | None  # its findings are not in `findings`; None: no check ran
    changed: int | None  # the plan's latest ratified revision, when the work order differs there


#: The tickets that one reader reads at the same time: a large queue keeps the tracker's rate limit.
TICKET_READS = 5
_RANK = {"important": 0, "nit": 1, "pre_existing": 2}


@dataclass(frozen=True)
class _Read:
    queue: QueueRead
    orders: list[Order]  # of the waves
    waiting: list[Order]  # in no wave
    runs: list[DevRunRow]
    lowest: int | None
    starts: tuple[RepoStart, ...]
    open: bool  # the barrier: no wave is in its middle
    unrecorded: str | None  # see `unrecorded`


class DevelopmentService:
    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        tickets: TicketService,
        declaration: Declaration,
        engine: AgentEngine,
        settings: DevelopmentSettings | None,
        limits: Mapping[str, Limits],
        *,
        poll_seconds: float = 60.0,
        hosts: Mapping[str, CodeHost] | None = None,
        portal_origin: str = "",
        decisions: RunDecisions | None = None,
        links: DecisionLinks | None = None,
        deferrals: Deferrals | None = None,
        promoted: PromotedDecisions | None = None,
        secret_files: Sequence[Path],
    ) -> None:
        """`poll_seconds`: the time between two polls, and the age at which a ticket status
        that the page reads is read again. `hosts`: the pull requests of each repo host;
        `portal_origin`: the portal of the PR body's link; `decisions`, `links` and `deferrals`:
        what a run needs of the promoted decisions (all None: no part in a brief, no check);
        `promoted`: their texts on the work order page; `secret_files`: see `Workspaces`."""
        self._store = store
        self._hosts = hosts or {}
        self._origin = portal_origin.rstrip("/")
        self._documents = documents
        self._tickets = tickets
        self._outside = OutsideProblems(store, tickets)
        self._declaration = declaration
        self._every = poll_seconds
        self._job: Job | None = None
        self._secret_files: tuple[Path, ...] = ()
        #: By work folder: a run that goes stays in its folder after a save of another one.
        self._app_tests: dict[Path, AppTests] = {}
        self._services: dict[Path, LocalServices] = {}  # the same
        self._mac_tests = asyncio.Lock()  # one Mac app test at a time, in all folders
        self._decisions, self._links, self._deferrals = decisions, links, deferrals
        self._section = DecisionSection(links, promoted)
        self._set(engine, settings, limits, secret_files)
        self._statuses: dict[str, tuple[bool, float]] = {}  # ticket url -> (done, read at)
        self._proofs: dict[UUID, list[str]] = {}  # the proof ids of each open PR's work order
        self._tasks: set[asyncio.Task[None]] = set()
        self._refreshing: asyncio.Task[None] | None = None
        self._working = 0  # the runs that hold a slot now
        self._passes: dict[UUID, asyncio.Lock] = {}  # one pass of a run at a time
        self._fixes: dict[UUID, PrFixLoop] = {}  # the running rounds after the PR, by run
        #: The runs whose round waits for Docker or the local ports: not taken before the next poll.
        self._no_services: set[UUID] = set()
        self._poll: asyncio.Task[None] | None = None
        self._closed = asyncio.Event()
        self._cleaning = False  # `_clean_left` goes: a port can still be in use
        self._start_slot = StartSlot(store, tickets, self._closed, poll_seconds)
        self._look = asyncio.Event()  # the next poll comes now
        self._pausing = asyncio.Lock()  # a pause never lands between a poll's check and start
        # held by each call of the taker, each poll of one PR, each press on a PR and each stop of
        # `_left`; never over an agent session
        self._prs = asyncio.Lock()
        self._release: Callable[[], Awaitable[None]] | None = None  # of the development lock
        self._hold: Callable[[UUID], Awaitable[str | None]] | None = None

    def _set(
        self,
        engine: AgentEngine,
        settings: DevelopmentSettings | None,
        limits: Mapping[str, Limits],
        secret_files: Sequence[Path],
    ) -> None:
        # added, never replaced: the trackers keep the tokens of the start after a settings save
        self._secret_files = tuple(dict.fromkeys([*self._secret_files, *secret_files]))
        if settings is not None and settings.work_dir not in self._app_tests:
            results = Workspaces(settings.work_dir).app_results
            self._app_tests[settings.work_dir] = AppTests(results, self._mac_tests)
            self._services[settings.work_dir] = LocalServices(Workspaces(settings.work_dir))
        for apps in self._app_tests.values():  # at once, also for the runs that go
            apps.on = settings is not None and settings.app_tests_outside_sandbox
        for local in self._services.values():
            local.on = settings is not None and settings.local_services and services.MACOS
        if settings is None:
            self._job = None
            return
        same = self._job is not None and self._job.settings.work_dir == settings.work_dir
        workspaces = self._job.workspaces if same and self._job else Workspaces(settings.work_dir)
        workspaces.secret_files = self._secret_files
        self._job = Job(
            engine, settings, workspaces, limits, self._decisions, self._links, self._deferrals,
            app_tests=self._app_tests[settings.work_dir], services=self._services[settings.work_dir],
        )  # fmt: skip

    def use_engine(
        self,
        engine: AgentEngine,
        settings: DevelopmentSettings | None,
        limits: Mapping[str, Limits],
        *,
        secret_files: Sequence[Path],
    ) -> None:
        """A settings save: the next run takes them; a run that goes keeps its own,
        but the switches of the app tests and of the local services act at once."""
        self._set(engine, settings, limits, secret_files)
        self._fill_soon()

    def use_hold(self, hold: Callable[[UUID], Awaitable[str | None]]) -> None:
        """`hold`: why no run of a TDD must start now, or None."""
        self._hold = hold

    async def _check_hold(self, tdd_id: UUID) -> None:
        if self._hold is not None and (why := await self._hold(tdd_id)) is not None:
            raise DevelopmentRefused(why)

    def refusal(self, settings: DevelopmentSettings | None) -> str | None:
        """Why a save of these settings is refused now; None when it is not. An agent with local
        ports (Gradle, C#, or the switch for local services) reaches the settings API while its run
        works, so the app tests and the local services go on only when no run works: else it could
        open the way out of its own sandbox."""
        if settings is None:
            return None
        if settings.local_services and not services.MACOS:
            return ONLY_MACOS
        if not self._working:
            return None
        if settings.app_tests_outside_sandbox and not any(a.on for a in self._app_tests.values()):
            return APP_TESTS_WAIT
        if settings.local_services and not any(s.on for s in self._services.values()):
            return LOCAL_SERVICES_WAIT
        return None

    # -- the page

    async def view(self, tdd_id: UUID) -> DevelopmentView | None:
        """None before the queue is built. Raises `ValueError` ("not a TDD")."""
        read = await self._read(tdd_id, self._every)
        if read is None:
            return None
        queue = await self._store.dev_queue(tdd_id)
        paused = queue is not None and queue.paused
        why = self._why(read, read.lowest)
        running = 0
        for started in await self._store.started_queues():
            runs = (
                read.runs
                if started.tdd_id == tdd_id
                else await self._store.dev_runs(started.tdd_id)
            )
            running += sum(r.state in ACTIVE for r in runs)
        shown = {(o.plan_id, o.work_order) for o in read.orders}
        newest = {(r.plan_id, r.work_order): r for r in read.runs}
        rows = [await self._row(read, o, paused) for o in read.orders]
        rows += [await self._row(read, r, paused) for k, r in newest.items() if k not in shown]
        return DevelopmentView(
            start=StartButton(read.lowest, why is None, why),
            started_from=None if queue is None else queue.started_from_wave,
            paused=paused,
            running=running,
            waiting=sum(r.state == "waiting" for r in read.runs),
            parallel=0 if self._job is None else self._job.settings.parallel,
            runs=tuple(rows),
            starts=tuple(map(start_view, read.starts)),
        )

    async def standing(self, tdd_id: UUID) -> Standing | None:
        """Each work order of the queue with the tag that the Plans page shows; None before the
        queue is built. It never calls a tracker. Raises `ValueError` ("not a TDD")."""
        read = await self._read(tdd_id, None)
        if read is None:
            return None
        queue = await self._store.dev_queue(tdd_id)
        paused = queue is not None and queue.paused
        why = self._why(read, read.lowest)
        orders = []
        for order in [*read.orders, *read.waiting]:
            shown, _, _ = await self._tag(read, order, paused)
            orders.append(order_standing(order, shown))
        return Standing(
            orders=tuple(orders),
            out_of_date=bool(read.queue.queue.notices),
            paused=paused,
            start=StartButton(read.lowest, why is None, why),
            starts=tuple(map(start_view, read.starts)) if read.open else (),
        )

    async def work_order(self, tdd_id: UUID, work_order: str) -> WorkOrderView | None:
        """The newest run of `work_order` among the runs of the TDD; None when it has none."""
        if (run := await self._newest(tdd_id, work_order)) is None:
            return None
        events = await self._store.dev_events(run.id)
        found = await self._store.findings(run.id)
        read = await self._tickets.read(run.tdd_id)
        repo = _find_repo(read, run)
        ticket = None if read is None else _ticket(read, run)
        ended = next((e for e in reversed(events) if e.kind in _ENDED), None)
        ticket_error = None if ended is None else ended.detail.get("ticket_error")
        head = run.head_sha
        last = {k: next((e for e in reversed(events) if e.kind == k), None) for k in ("gate",)}
        ci = next((e for e in reversed(events) if e.kind == "ci" and e.sha == head), None)
        failed = next(
            (
                e
                for e in reversed(events)
                if e.kind == "failed" and e.detail.get("brief") and e.sha == head
            ),
            None,
        )
        shown = [
            f for f in found
            if f.state != "dropped" and f.source != DECISION and not is_outside(f)
        ]  # fmt: skip
        target = self._problem_target(read, run)
        shown.sort(
            key=lambda f: (
                (0, _RANK[f.severity], f.round)
                if f.state in FOR_OWNER
                else (1, f.round, _RANK[f.severity])
            )
        )
        pr = run.pr_url
        brief = None
        if run.brief:
            walk = tuple(
                WalkLink(
                    w["path"], w["group"], w["sentence"], w["added"], w["removed"],
                    None if pr is None
                    else f"{pr}/files#diff-{hashlib.sha256(w['path'].encode()).hexdigest()}",
                )
                for w in run.brief["walk"]
            )  # fmt: skip
            b = run.brief
            brief = BriefView(
                b["sha"], b["overview"], b["tests"], b["security"], b["effort"], b["effort_why"],
                walk,
            )  # fmt: skip
        coder = {} if self._job is None else self._job.settings.coder
        queued = read is not None and any(
            (o.plan_id, o.entry.ref[1]) == (run.plan_id, run.work_order) for o in read.orders
        )
        # only a PR review writes `unchecked`; a re-review of a fix round does not
        unchecked = next(
            (
                e.detail["unchecked"]
                for e in reversed(events)
                if e.kind == "review" and "unchecked" in e.detail
            ),
            None,
        )
        calls = run.report.get("calls") if isinstance(run.report, dict) else None
        return WorkOrderView(
            run_id=run.id, plan_id=run.plan_id, work_order=run.work_order, title=run.title,
            state=run.state,
            tag=tag(
                run, queued=queued, gate_only=self._gate_only(run), skips_check=skips_check(events),
                corrects=corrects(run, events),
            ),
            repo="" if repo is None else repo.name,
            branch=run.branch, pr_url=pr,
            pr_number=run.pr_number, head_sha=head, base_sha=run.base_sha,
            ci=None if ci is None else str(ci.detail.get("result")),
            tier_start=run.tier_start, tier_now=run.tier_now,
            model_start=coder.get(run.tier_start), model_now=coder.get(run.tier_now),
            rounds_pre=run.rounds_pre, rounds_post=run.rounds_post, cap=CAP,
            verdict=run.verdict, verdict_sha=run.verdict_sha,
            verdict_reasons=run.verdict_reasons, brief=brief,
            brief_due=await self._store.brief_due(run.id),
            brief_failed=None if failed is None else str(failed.detail.get("reason", "")),
            findings=tuple(
                FindingView(
                    f.id, f.stage, f.severity, f.source, f.state, f.path, f.line, f.quote,
                    f.scenario, f.state in FOR_OWNER,
                    tuple(HistoryView(e.at, e.actor, e.kind, e.sha, history_text(e)) for e in history(f, events)),
                    f.detail.get("proof"), f.detail.get("proof_refused"),
                    f.detail.get("handed_over"),
                )
                for f in shown
            ),
            problems=tuple(map(_problem_view, await self._outside.of(run, found))),
            ticket_off=target if isinstance(target, str) else None,
            unchecked=unchecked if isinstance(unchecked, dict) else {},
            calls=tuple(str(c) for c in calls) if isinstance(calls, list) else (),
            breaks=_breaks(run),
            gate=None if last["gate"] is None else last["gate"].detail,
            gate_sha=None if last["gate"] is None else last["gate"].sha,
            events=tuple(
                EventView(e.at, e.actor, e.kind, e.sha, e.detail)
                for e in sorted(events, key=lambda e: e.id, reverse=True)
            ),
            actions=await self._can(run, read),
            ticket_number=None if ticket is None else ticket.number,
            ticket_url=None if ticket is None else ticket.url,
            ticket_error=None if ticket_error is None else str(ticket_error),
            decisions=await self._section.of(
                run, events, found, await self._store.fix_due(run.id)
            ),
            changed=None if run.state in _ENDED else await self._tickets.changed_since(
                run.plan_id, run.work_order, run.plan_revision_id
            ),
        )  # fmt: skip

    async def _newest(self, tdd_id: UUID, work_order: str) -> DevRunRow | None:
        runs = [r for r in await self._store.dev_runs(tdd_id) if r.work_order == work_order]
        return max(runs, key=lambda r: r.created_at, default=None)

    async def has_run(self, tdd_id: UUID, plan_id: UUID, work_order: str) -> bool:
        """A run of the work order that is not `merged` or `closed` (the tier is then fixed)."""
        return any(
            (r.plan_id, r.work_order) == (plan_id, work_order) and r.state not in _ENDED
            for r in await self._store.dev_runs(tdd_id)
        )

    async def _tag(
        self, read: _Read, of: Order | DevRunRow, paused: bool
    ) -> tuple[Tag, datetime | None, int]:
        """The tag of a row, the start of its run's session, and the commits of its run."""
        order, run = (of, of.run) if isinstance(of, Order) else (None, of)
        commits, profile, started_at, skips, works_on = 0, None, None, False, None
        gate_only = run is not None and self._gate_only(run)
        # a fix round has a session too; the gate-only pass has none
        if run is not None and run.state in ("coding", "fixing") and not gate_only:
            events = await self._store.dev_events(run.id)
            commits = sum(e.kind == "commit" for e in events)
            skips = skips_check(events)
            works_on = corrects(run, events)
            # the session's own "started" event names the profile it started with; before the
            # session opens (the clone), the current settings and the run's start
            session = next(
                (e for e in reversed(events) if e.kind == "started" and "profile" in e.detail), None
            )
            if session is not None:
                profile, started_at = str(session.detail["profile"]), session.at
            else:
                coder = {} if self._job is None else self._job.settings.coder
                profile, started_at = coder.get(run.tier_now), run.started_at
        wave = None if order is None else order.wave
        later = wave is not None and read.lowest is not None and wave > read.lowest
        shown = tag(
            run,
            by_hand=str(order.repo) if order is not None and by_hand(order) else None,
            done=order is not None and order.done,
            waits=read.lowest if later else None,
            profile=profile,
            paused=paused,
            queued=wave is not None,
            gate_only=gate_only,
            skips_check=skips,
            corrects=works_on,
        )
        gap = None if run is None else run.gap_thread_id
        if run is not None and gap is not None and not await self._open(gap):
            assert run.gap_document_id is not None  # as `gap_thread_id`
            document = await self._document_name(run, run.gap_document_id)
            shown = replace(shown, why=GAP_CLOSED.format(document))
        return shown, started_at, commits

    async def _row(self, read: _Read, of: Order | DevRunRow, paused: bool) -> OrderView:
        """The row of a wave work order with its newest run, or of a run outside the queue."""
        order, run = (of, of.run) if isinstance(of, Order) else (None, of)
        shown, started_at, commits = await self._tag(read, of, paused)
        again = None
        if run is not None and run.state in _AGAIN:
            why = await self._again_reason(read, run, paused)
            again = Button(why is None, why)
        return OrderView(
            plan_id=of.plan_id,
            component=of.component,
            work_order=of.work_order,
            title=of.title,
            wave=None if order is None else order.wave,
            run_id=None if run is None else run.id,
            state=None if run is None else run.state,
            tag=shown,
            again=again,
            gap_document_id=None if run is None else run.gap_document_id,
            gap_thread_id=None if run is None else run.gap_thread_id,
            started_at=started_at,
            commits=commits,
            pr_url=None if run is None else run.pr_url,
            skip_check=run is not None and await self._red_base(run),
        )

    async def _red_base(self, run: DevRunRow) -> bool:
        """Whether the run is `failed` because the check command is red on its base commit."""
        if run.state != "failed":
            return False
        events = await self._store.dev_events(run.id)
        last = next((e for e in reversed(events) if e.kind == "failed"), None)
        return last is not None and last.detail.get("base_check") == "failed"

    # -- the presses

    async def start_wave(self, tdd_id: UUID, wave: int, actor: Actor) -> None:
        """A `waiting` run for each work order of `wave` that can start, then the free slots
        are filled. `DevelopmentRefused` with the reason when the press is off."""
        await self._check_hold(tdd_id)
        read = await self._read(tdd_id, 0.0)  # the tickets fresh
        if read is None:
            raise DevelopmentRefused(NO_QUEUE)
        if (why := self._why(read, wave)) is not None:
            raise DevelopmentRefused(why)
        async with self._pausing:
            await self._check_hold(tdd_id)  # again: the trackers can take long
            started = await self._start(read, wave, actor.as_str())
        mark_current_span(
            {"meridian.run.ids": [str(r.id) for r in started if r.state == "waiting"]}
        )
        self._fill_soon()

    async def pause(self, tdd_id: UUID, actor: Actor) -> None:
        """No new run of the TDD takes a slot; a run that goes goes on."""
        await self._started(tdd_id)
        async with self._pausing:
            await self._store.set_paused(tdd_id, True)
        logger.info("development of %s paused by %s", tdd_id, actor.as_str())

    async def halt(self, tdd_id: UUID) -> None:
        """`DevelopmentRefused` while a run of the TDD is active; else its queue is paused, when it
        is started."""
        async with self._pausing:
            if not await self._store.halt_development(tdd_id):
                raise DevelopmentRefused(WORKING)

    async def resume(self, tdd_id: UUID, actor: Actor) -> None:
        await self._started(tdd_id)
        async with self._pausing:
            await self._check_hold(tdd_id)
            await self._store.set_paused(tdd_id, False)
        logger.info("development of %s resumed by %s", tdd_id, actor.as_str())
        self._fill_soon()

    async def start_again(self, run_id: UUID, actor: Actor, *, skip_check: bool = False) -> None:
        """A stopped, failed or interrupted run waits for a slot again: the same clone and
        branch, the plan revision and the tier of the current queue entry. `skip_check`: this
        start does not run the check command on the base commit; only for a run that failed on
        it. Raises `LookupError` for an unknown run, `DevelopmentRefused` with the reason."""
        run = await self._store.dev_run(run_id)
        if run is None:
            raise LookupError(f"no run {run_id}")
        await self._check_hold(run.tdd_id)
        if run.state not in _AGAIN:
            raise DevelopmentRefused(f"The run is {run.state}")
        if skip_check and not await self._red_base(run):
            raise DevelopmentRefused(NOT_ON_CHECK)
        read = await self._read(run.tdd_id, self._every)
        if read is None:
            raise DevelopmentRefused(NO_QUEUE)
        queue = await self._store.dev_queue(run.tdd_id)
        if why := await self._again_reason(read, run, queue is not None and queue.paused):
            raise DevelopmentRefused(why)
        order = next(
            o for o in read.orders if (o.plan_id, o.work_order) == (run.plan_id, run.work_order)
        )
        latest = await self._documents.latest_ratification(run.plan_id)
        assert latest is not None  # a queued plan is ratified
        if run.gap_thread_id is not None:
            answer = await owner_answer(self._documents, run, run.gap_thread_id)
            await close_disputes(self._store, await self._store.findings(run.id), answer or "")
        detail: dict[str, object] = {"base_check": "skipped"} if skip_check else {}
        changed = await self._store.change_run(
            run.id, run.state, "waiting", NewEvent(actor.as_str(), "again", detail=detail),
            plan_revision_id=latest.revision_id, tier_now=order.tier or "standard", error=None,
            stop_reason=None, ended_at=None, gap_document_id=None, gap_thread_id=None,
            # with no session the page counts its minutes from here: the next slot sets it
            started_at=None if run.base_sha is None else run.started_at,
        )  # fmt: skip
        if not changed:
            raise DevelopmentRefused("The run changed: read the page again")
        mark_current_span({RUN_ID: str(run.id)})
        self._fill_soon()

    # -- the presses on a red start check (MERIDIAN-293)

    async def check_start_again(self, tdd_id: UUID, check_id: UUID, actor: Actor) -> None:
        """A new start check of the repo of `check_id`, on its present branch. Raises `LookupError`
        for an unknown check and `DevelopmentRefused` with the reason."""
        await self._check_hold(tdd_id)
        if self._job is None:
            raise DevelopmentRefused(NOT_SET_UP)
        check = await self._red_start(tdd_id, check_id)
        if (await self._started(tdd_id)).paused:
            raise DevelopmentRefused(PAUSED)
        await self._store.add_start_check(tdd_id, check.repo_id, actor.as_str())
        self._fill_soon()

    async def skip_start(self, tdd_id: UUID, check_id: UUID, actor: Actor) -> None:
        """The next wave can start with the red check. Raises as `check_start_again` does."""
        await self._red_start(tdd_id, check_id)
        await self._store.skip_start_check(check_id, actor.as_str())
        self._advance_soon(tdd_id)

    async def _red_start(self, tdd_id: UUID, check_id: UUID) -> StartCheckRow:
        """The check, when it is the last one of its repo and red."""
        checks = await self._store.start_checks(tdd_id)
        pressed = next((c for c in checks if c.id == check_id), None)
        if pressed is None:
            raise LookupError(f"no start check {check_id}")
        last = next(c for c in reversed(checks) if c.repo_id == pressed.repo_id)
        if last.id != check_id or last.state != "red":
            raise DevelopmentRefused(f"The start check is {last.state}")
        return last

    # -- the presses on an open PR

    async def merge(
        self, tdd_id: UUID, work_order: str, *, sha: str, overrule: bool, actor: Actor
    ) -> None:
        """Squash-merge the PR at `sha`, the head that the page showed, after one fresh poll; then
        its end step. With `overrule`, each finding that the verdict counts becomes `overruled`.
        Returns also when the PR was merged or closed on GitHub before. Raises `LookupError` for
        an unknown work order and `DevelopmentRefused` with the reason."""
        async with self._prs:
            run, read, job = await self._pressed(tdd_id, work_order)
            if run.state != "pr_open" and (why := refusal(run, (await self._can(run, read)).merge)):
                raise DevelopmentRefused(why)
            with _refused(run, job):
                await self._watch(run, read, job, settle=True)
            now = await self._store.dev_run(run.id)
            assert now is not None  # a run is never deleted
            if now.state not in _ENDED:
                can = await self._can(now, read)
                if why := merge_refusal(now, can.merge, sha=sha, overrule=overrule):
                    raise DevelopmentRefused(why)
                await self._merge_pull(now, read, job, actor)
        self._advance_soon(tdd_id)

    async def _merge_pull(
        self, run: DevRunRow, read: QueueRead | None, job: Job, actor: Actor
    ) -> None:
        with _refused(run, job):
            host, place = self._place(run, read)
        overruled = [f.id for f in await self._store.findings(run.id) if counted(f)]
        detail = {
            "overruled": [str(i) for i in overruled],
            "reasons": [r["text"] for r in run.verdict_reasons],
        }
        event: NewEvent | None = NewEvent(actor.as_str(), "merge", run.head_sha, detail)
        assert run.head_sha is not None  # a run with a PR has its head
        try:
            await host.merge_pull(*place, sha=run.head_sha)
        except (MergeRefused, TrackerError) as error:
            merged = False
            with contextlib.suppress(TrackerError):
                merged = (await host.pull(*place)).merged
            if not merged:
                if isinstance(error, MergeRefused) and error.moved:
                    raise DevelopmentRefused(MOVED) from error
                raise DevelopmentRefused(_said(error, run, job)) from error
            if isinstance(error, MergeRefused):  # another person merged it, not this press
                event, overruled = None, []
        await self._end_pr(run, read, job, event, overruled)

    async def add_note(self, tdd_id: UUID, work_order: str, text: str, actor: Actor) -> None:
        """The owner's words as a finding on the PR, and one fix round for it, also past the cap.
        Raises `ValueError` for a blank or too long text, else as `merge` does."""
        text = owner_text(text, NOTE_CHARS)
        async with self._prs:
            run, read, job = await self._pressed(tdd_id, work_order)
            if why := refusal(run, (await self._can(run, read)).note):
                raise DevelopmentRefused(why)
            await self._store.add_findings(
                run.id, [NewFinding("owner", "important", text)], round=run.rounds_post,
                sha=run.head_sha, actor=actor.as_str(), stage="pr",
            )  # fmt: skip
            await self._store.ask_round(run.id, None)
        if run.state == "pr_open":
            self._judge_soon(run, read, job)

    def _judge_soon(self, run: DevRunRow, read: QueueRead | None, job: Job) -> None:
        if not self._closed.is_set():
            self._spawn(self._judge(run, read, job))

    async def _judge(self, run: DevRunRow, read: QueueRead | None, job: Job) -> None:
        """One poll of the PR, so that the verdict counts the press and the taker can start."""
        await self._poll_pr(run, read, job)
        await self._fill()

    async def retry(self, tdd_id: UUID, work_order: str, actor: Actor) -> None:
        """One more fix round for a conflict or red checks that the agent left; each finding of such
        a check that the verdict counts is open in the loop after the PR, also one that the agent
        disputed or that the loop before the PR left. Raises as `merge` does."""
        async with self._prs:
            run, read, _ = await self._pressed(tdd_id, work_order)
            can = await self._can(run, read)
            if can.retry is None:
                raise DevelopmentRefused(refusal(run, can.merge) or NO_RETRY)
            repo = _find_repo(read, run)
            has_ci = None if repo is None else repo.has_ci
            for f in await self._store.findings(run.id):
                if counted(f) and retried(f.source, has_ci=has_ci):
                    # as in `send_back`: possibly the agent that has it cannot correct it
                    if f.state != "open":
                        await end_hand_over(self._store, f)
                    await self._store.set_finding(f.id, "open", stage="pr")
            await self._store.ask_round(run.id, NewEvent(actor.as_str(), "again", run.head_sha))
        self._fill_soon()

    async def close_pr(self, tdd_id: UUID, work_order: str, reason: str, actor: Actor) -> None:
        """Close the PR with `reason` on it and on the ticket, then its end step; a PR that was
        merged or closed on GitHub before only gets its end step. Raises as `add_note` does."""
        reason = owner_text(reason, REASON_CHARS)
        async with self._prs:
            run, read, job = await self._pressed(tdd_id, work_order)
            if why := refusal(run, (await self._can(run, read)).close):
                raise DevelopmentRefused(why)
            event = None
            with _refused(run, job):
                host, place = self._place(run, read)
                if (await host.pull(*place)).state == "open":
                    await host.add_comment(*place, f"Closed in Meridian: {reason}")
                    try:
                        await host.close_pull(*place)
                    except TrackerError:
                        pull = None
                        with contextlib.suppress(TrackerError):
                            pull = await host.pull(*place)
                        if pull is None or pull.state == "open" or pull.merged:
                            raise  # else the answer was lost: GitHub closed it
                    event = NewEvent(actor.as_str(), "close", run.head_sha, {"reason": reason})
            await self._end_pr(run, read, job, event)
        self._advance_soon(tdd_id)

    async def _pressed(
        self, tdd_id: UUID, work_order: str
    ) -> tuple[DevRunRow, QueueRead | None, Job]:
        """What a press starts from; the caller holds `_prs`."""
        if (run := await self._newest(tdd_id, work_order)) is None:
            raise LookupError(f"no run of {work_order}")
        if (job := self._job) is None:
            raise DevelopmentRefused(NOT_SET_UP)
        return run, await self._tickets.read(tdd_id), job

    # -- the problems outside the task: no `_prs`, as a call to the tracker can be slow

    async def make_problem_ticket(
        self, tdd_id: UUID, work_order: str, finding_id: UUID, actor: Actor
    ) -> None:
        """A ticket for the problem of `finding_id`. Raises `LookupError` when the page does not
        show it, and `DevelopmentRefused` when it can get no ticket; an error of the tracker is
        on the problem."""
        run, finding = await self._problem(tdd_id, work_order, finding_id)
        target = self._problem_target(await self._tickets.read(run.tdd_id), run)
        if isinstance(target, str):
            raise DevelopmentRefused(target)
        page = f"{await self._link(run)}/work/{quote(run.work_order, safe='')}?tdd={run.tdd_id}"
        await self._outside.make_ticket(run, finding, target, link=page, actor=actor.as_str())

    async def drop_problem(
        self, tdd_id: UUID, work_order: str, finding_id: UUID, actor: Actor
    ) -> None:
        """The problem of `finding_id` needs no ticket. Raises as `make_problem_ticket` does."""
        run, finding = await self._problem(tdd_id, work_order, finding_id)
        await self._outside.drop(run, finding, actor=actor.as_str())

    async def _problem(
        self, tdd_id: UUID, work_order: str, finding_id: UUID
    ) -> tuple[DevRunRow, FindingRow]:
        """The newest run of `work_order` and the first finding of the problem, on its page, that
        holds `finding_id`."""
        if (run := await self._newest(tdd_id, work_order)) is not None:
            for problem in await self._outside.of(run, await self._store.findings(run.id)):
                if any(f.id == finding_id for f in problem.findings):
                    return run, problem.findings[0]
        raise LookupError(NO_PROBLEM)

    def _problem_target(self, read: QueueRead | None, run: DevRunRow) -> IssuesTarget | str:
        repo = _find_repo(read, run)
        return NO_REPO if repo is None else self._tickets.problem_target(read, repo)

    async def _can(self, run: DevRunRow, read: QueueRead | None) -> Actions:
        repo = _find_repo(read, run)
        return actions(
            run,
            fix_due=await self._store.fix_due(run.id),
            has_ci=None if repo is None else repo.has_ci,
        )

    def _place(
        self, run: DevRunRow, read: QueueRead | None
    ) -> tuple[CodeHost, tuple[str, str, int]]:
        """The host of the PR of `run`, and its owner, repo and number there."""
        assert run.pr_number is not None  # a button is on only with a PR
        repo = _repo_of(read, run)
        return self._host_of(repo), (*repo_path(repo.url), run.pr_number)

    async def _end_pr(
        self, run: DevRunRow, read: QueueRead | None, job: Job, event: NewEvent | None,
        overruled: Sequence[UUID] = (),
    ) -> None:  # fmt: skip
        """GitHub merged or closed the PR: the owner's `event`, the overruled findings, the end
        step. It never raises, as the press is done on GitHub: the next poll runs the end step."""
        try:
            if event is not None:
                await self._store.add_event(run.id, event)
            for finding_id in overruled:
                await self._store.set_finding(finding_id, "overruled")
            host, place = self._place(run, read)
            pull = await host.pull(*place)
            if pull.state == "closed":  # a late read gives it still open
                await self._end_of(run, read, job).end(pull)
        except Exception:
            logger.exception("run %s: its PR ended, the end step waits for the next poll", run.id)

    def _advance_soon(self, tdd_id: UUID, context: Context | None = None) -> None:
        if not self._closed.is_set():
            self._spawn(self._advance(tdd_id), context)

    # -- the presses on a decision finding (MERIDIAN-223)

    async def send_back(
        self, tdd_id: UUID, work_order: str, finding_id: UUID, actor: Actor
    ) -> None:
        """The owner refuses the exception: the finding is open again, the agent may not dispute it,
        and it gets one fix round, also past the cap. Raises `LookupError` for an unknown work
        order and `DevelopmentRefused` with the reason."""
        async with self._prs:
            run, read, job = await self._decision_pressed(tdd_id, work_order)
            f = await self._left_finding(run, finding_id)
            # the refusal first: a round never takes the open finding without it
            # with no `taker`: the agent that got the finding possibly cannot correct it
            detail = {k: v for k, v in f.detail.items() if k != "taker"} | {"refused": True}
            await self._store.set_finding_detail(f.id, f.scenario, detail)
            await self._store.set_finding(f.id, "open", stage="pr")
            event = NewEvent(actor.as_str(), "again", run.head_sha, {"finding": str(f.id)})
            await self._store.ask_round(run.id, event)
        self._judge_soon(run, read, job)

    async def defer(
        self, tdd_id: UUID, work_order: str, finding_id: UUID, reason: str, actor: Actor
    ) -> None:
        """The owner permits this one difference, with `reason`: the finding is settled and the
        deferral is stored. Raises `ValueError` for a blank or too long reason, else as
        `send_back` does."""
        reason = owner_text(reason, REASON_CHARS)
        async with self._prs:
            run, read, job = await self._decision_pressed(tdd_id, work_order)
            f = await self._left_finding(run, finding_id)
            assert f.path is not None and f.line is not None and f.quote is not None  # its check
            module = None
            if self._decisions is not None:
                module = await self._decisions.module_of(run.tdd_id, run.component)
            deferral = NewDeferral(
                decision_id=UUID(str(f.detail["decision_id"])), repo_id=run.repo_id,
                module_id=module, path=f.path, line=f.line, quote=f.quote, difference=f.scenario,
                reason=reason, run_id=run.id, tdd_id=run.tdd_id, work_order=run.work_order,
                deferred_by=actor.as_str(),
            )  # fmt: skip
            detail = {"finding": str(f.id), "reason": reason}
            event = NewEvent(actor.as_str(), "defer", run.head_sha, detail)
            await self._store.defer_finding(f.id, deferral, event)
        self._judge_soon(run, read, job)

    async def check_again(self, tdd_id: UUID, work_order: str, actor: Actor) -> None:
        """One more check against the decisions, after one that gave no answer on this head. Raises
        as `send_back` does."""
        async with self._prs:
            run, _, _ = await self._decision_pressed(tdd_id, work_order)
            events, found = await self._store.dev_events(run.id), await self._store.findings(run.id)
            if failed_check(run, events, found) is None:
                raise DevelopmentRefused(NO_FAILED_CHECK)
            await self._store.add_event(run.id, NewEvent(actor.as_str(), "again", run.head_sha))
            await self._store.ask_decision_check(run.id, {})
        self._fill_soon()

    async def _decision_pressed(
        self, tdd_id: UUID, work_order: str
    ) -> tuple[DevRunRow, QueueRead | None, Job]:
        """As `_pressed`, when no round and no check is due (`check_act`)."""
        run, read, job = await self._pressed(tdd_id, work_order)
        if why := check_act(run, fix_due=await self._store.fix_due(run.id)).why:
            raise DevelopmentRefused(why)
        return run, read, job

    async def _left_finding(self, run: DevRunRow, finding_id: UUID) -> FindingRow:
        """The finding, when it waits for the owner. The store does not guard its state: the
        caller holds `_prs`."""
        for f in await self._store.findings(run.id):
            if f.id == finding_id and unsettled(f):
                if not waits(f, run):
                    raise DevelopmentRefused(AGENT_FIRST)
                return f
        raise DevelopmentRefused(SETTLED)

    # -- serve

    async def start(self) -> None:
        """At serve: the development lock is taken, each active run of the last process
        becomes `interrupted`, the free slots are filled and the poll starts. When another
        serve holds the lock, raises `DevelopmentLocked` and changes nothing."""
        self._release = await self._store.lock_development()
        if self._release is None:
            self._closed.set()  # this instance starts no run, and its stop changes nothing
            raise DevelopmentLocked(LOCKED)
        if count := await self._store.interrupt_runs(STOPPED):
            logger.info("%d active runs interrupted at the start", count)
        if self._job is not None:
            try:
                await self._job.workspaces.restore_left()
            except Exception:  # a failed repair must not stop the start
                logger.exception("the clones that a hard stop left were not repaired")
            # with the lock: no other Meridian has a run here. A task: simctl can be slow
            self._spawn(self._app_tests[self._job.settings.work_dir].remove_left_simulators())
            self._cleaning = True
            self._spawn(
                self._clean_left(self._services[self._job.settings.work_dir], self._job.workspaces)
            )
        self._fill_soon()
        self._poll = asyncio.create_task(self._polling())

    async def _clean_left(self, local: LocalServices, workspaces: Workspaces) -> None:
        """No start check goes before the end of this, also after an error."""
        try:
            queues = await self._store.started_queues()
            runs = [r.id for q in queues for r in await self._store.dev_runs(q.tdd_id)]
            checks = [
                c.id for q in queues for c in await self._store.start_checks(q.tdd_id)
                if c.state != "waiting"
            ]  # fmt: skip
            await local.clean_left([*runs, *checks])
            for check_id in checks:
                await workspaces.remove(check_id)
        finally:
            self._cleaning = False
            self._fill_soon()

    async def wait_idle(self) -> None:
        """Wait until no run task of this instance goes (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await asyncio.sleep(0)  # let the discard callbacks run

    async def aclose(self) -> None:
        """Cancel each run; each active run is `interrupted` before this returns."""
        if self._closed.is_set():
            return
        self._closed.set()
        tasks = [*self._tasks, *([self._poll] if self._poll else [])]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            if count := await self._store.interrupt_runs(STOPPED):
                logger.info("%d active runs interrupted at the stop", count)
        finally:
            if self._release is not None:
                await self._release()

    # -- the poll

    async def _polling(self) -> None:
        while not self._closed.is_set():
            with contextlib.suppress(TimeoutError):  # `aclose` cancels this task
                await asyncio.wait_for(self._look.wait(), self._every)
            self._look.clear()
            await self.poll_once()

    def look_soon(self) -> None:
        """The next poll of the open PRs comes now, for example after a decision was changed. While
        a poll goes, one more follows it: it may have read the state before the change."""
        self._look.set()

    async def poll_once(self) -> None:
        """One poll: for each started queue, a run whose work order left the plan stops; then
        each PR is watched; then, for each queue that is not paused, the lowest wave that holds
        starts when it can (so a merge starts the next wave in the same poll); then the
        free slots are filled. A failure of one TDD or one PR stops no other. The queries and calls
        of one poll are one trace."""
        with trace.get_tracer(__name__).start_as_current_span("development poll"):
            await self._poll_queues()

    async def _poll_queues(self) -> None:
        try:
            queues = await self._store.started_queues()
        except Exception:
            logger.exception("the development poll cannot read the queues")
            return
        for queue in queues:
            try:
                await self._left(queue.tdd_id)
            except Exception:
                logger.exception("the development poll of %s failed", queue.tdd_id)
        await self._watch_all(queues)
        for queue in queues:
            try:
                await self._step(queue.tdd_id)
            except Exception:
                logger.exception("the development poll cannot start a wave of %s", queue.tdd_id)
        try:
            await self._fill()
        except Exception:
            logger.exception("the development poll cannot fill the slots")

    async def _advance(self, tdd_id: UUID) -> None:
        """After the end of one PR or start check: the next wave of its TDD when it can start, then
        the slots, also after an error: a check of another TDD can wait."""
        try:
            await self._step(tdd_id)
        finally:
            await self._fill()

    async def _step(self, tdd_id: UUID) -> None:
        """Make a start check for each repo that needs one, or start the lowest wave of the TDD that
        holds, when it can start."""
        queue = await self._store.dev_queue(tdd_id)
        if queue is None or queue.paused or self._job is None:
            return
        read = await self._read(tdd_id, 0.0)
        if read is None:
            return
        for start in read.starts:
            if start.due:
                await self._store.add_start_check(tdd_id, start.repo.id, "meridian")
        if read.lowest is None or self._why(read, read.lowest) is not None:
            return
        async with self._pausing:
            now = await self._store.dev_queue(tdd_id)
            if now is None or now.paused:
                return
            if self._hold is None or await self._hold(tdd_id) is None:
                await self._start(read, read.lowest, "meridian")

    async def _left(self, tdd_id: UUID) -> None:
        plans: dict[UUID, set[str] | None] = {}
        for run in await self._store.dev_runs(tdd_id):
            if run.state not in _IDLE:
                continue
            if run.plan_id not in plans:
                latest = await self._documents.latest_ratification(run.plan_id)
                plans[run.plan_id] = (
                    None
                    if latest is None
                    else work_orders(
                        self._declaration, await self._documents.stored_revision(latest.revision_id)
                    )
                )
            held = plans[run.plan_id]
            if held is not None and run.work_order not in held:
                event = NewEvent("meridian", "stopped", detail={"reason": LEFT})
                async with self._prs:
                    stopped = await self._store.change_run(
                        run.id, run.state, "stopped", event, stop_reason=LEFT, ended_at=_now()
                    )
                if stopped and run.state == "pr_open":
                    await self._close_pr(run)

    async def _close_pr(self, run: DevRunRow) -> None:
        """The PR comment of an open PR whose run `_left` stopped; an error is logged."""
        try:
            if run.pr_number is None:
                raise LookupError("The run has no PR number")
            repo = _repo_of(await self._tickets.read(run.tdd_id), run)
            owner, name = repo_path(repo.url)
            await self._host_of(repo).add_comment(owner, name, run.pr_number, CLOSE_PR)
        except Exception as error:  # noqa: BLE001 - the stop stays; the owner sees it on the page
            logger.warning("run %s: the PR comment cannot be posted: %s", run.id, first_line(error))

    async def _watch_all(self, queues: Sequence[DevQueueRow]) -> None:
        """One `PrWatch` poll of each PR of each started queue, each in its own `try`."""
        if (job := self._job) is None:
            return
        for queue in queues:
            try:
                runs = await self._store.dev_runs(queue.tdd_id)
                for run in runs:
                    if run.state != "pr_open":
                        self._proofs.pop(run.id, None)
                polled = [r for r in runs if _polled(r)]
                read = await self._tickets.read(queue.tdd_id) if polled else None
            except Exception:
                logger.exception("the development poll cannot read the PRs of %s", queue.tdd_id)
                continue
            for run in polled:
                try:
                    await self._poll_pr(run, read, job)
                except Exception as error:  # noqa: BLE001 - the next poll tries again
                    logger.warning(
                        "the PR of run %s cannot be polled: %s", run.id, first_line(error)
                    )

    async def _poll_pr(self, run: DevRunRow, read: QueueRead | None, job: Job) -> None:
        """One poll of the PR of `run` under the lock. The run is read again there: a press or the
        taker may have changed it."""
        async with self._prs:
            self._no_services.discard(run.id)
            now = await self._store.dev_run(run.id)
            if now is not None and _polled(now):
                await self._watch(now, read, job)

    async def _watch(
        self, run: DevRunRow, read: QueueRead | None, job: Job, *, settle: bool = False
    ) -> None:
        """One poll of the PR of `run`, as it is now; the caller holds `_prs`."""
        if run.pr_number is None:
            logger.warning("run %s is pr_open with no PR number: its PR is not polled", run.id)
            return
        repo = _repo_of(read, run)
        host = self._host_of(repo)
        proof = self._proofs.get(run.id)
        if run.state == "stopped":  # read only for its end: no verdict
            proof = []
        elif proof is None:
            # only the ids of the scenarios are read: no look at Docker for a run that does not work
            coding = CodingRun(
                self._store, self._documents, self._declaration, run, repo,
                replace(job, services=None),
            )  # fmt: skip
            proof = self._proofs[run.id] = refs(
                (await coding.read_brief(decisions=False)).order, "proof"
            )
        link = await self._link(run)
        end = self._end_of(run, read, job)
        await PrWatch(
            self._store, host, job.workspaces, run, repo, proof=proof, link=link, end=end,
            changes=DecisionChanges(job),
        ).poll(settle=settle)  # fmt: skip

    def _end_of(self, run: DevRunRow, read: QueueRead | None, job: Job) -> PrEnd:
        ticket = None if read is None else _ticket(read, run)
        return PrEnd(self._store, job.workspaces, self._tickets, run, ticket)

    def _host_of(self, repo: RepoRow) -> CodeHost:
        name = ssh_host(repo.url) or repo.url
        if (host := self._hosts.get(name)) is None:
            raise LookupError(no_code_host(name))
        return host

    # -- reads

    async def _read(self, tdd_id: UUID, max_age: float | None) -> _Read | None:
        """The work orders with their runs and repos, and the ticket status of the lowest
        wave that holds (and of each lower one, which does not). A status
        read less than `max_age` seconds ago is not read again; a `done` one never. `max_age`
        None: no ticket is read, each has its last known state."""
        queue = await self._tickets.read(tdd_id)
        if queue is None:
            return None
        runs = await self._store.dev_runs(tdd_id)
        found = queue_orders(queue, runs, self._done)
        orders = [o for o in found if o.wave is not None]
        if max_age is not None:
            orders = await self._fresh(queue, orders, max_age)
        waiting = [o for o in found if o.wave is None]
        lowest = lowest_wave(orders)
        is_open = barrier_open(orders, lowest)
        repos = queue.found[1] if queue.found else ()
        checks = await self._store.start_checks(tdd_id)
        pending = unrecorded(orders, lowest)
        # a check that starts before a merge is recorded has to run again after it
        starts = repo_starts(repos, runs, checks, open=is_open and pending is None)
        return _Read(queue, orders, waiting, runs, lowest, starts, is_open, pending)

    async def _fresh(self, read: QueueRead, orders: list[Order], max_age: float) -> list[Order]:
        """`orders` with the tickets read, wave by wave up to the first that holds."""
        for wave in sorted({o.wave for o in orders if o.wave is not None}):
            await self._read_tickets(read, [o for o in orders if o.wave == wave], max_age)
            orders = [
                replace(o, done=self._done(made_ticket(read, o.plan_id, o.work_order)))
                for o in orders
            ]
            if any(holds(o) for o in orders if o.wave == wave):
                break
        return orders

    def _done(self, link: TicketLinkRow | None) -> bool:
        if link is None:
            return False
        return link.done_at is not None or self._statuses.get(link.url or "", (False, 0.0))[0]

    async def _read_tickets(self, read: QueueRead, orders: Sequence[Order], max_age: float) -> None:
        """The status of the made ticket of each of `orders` that is not complete."""
        links = [made_ticket(read, o.plan_id, o.work_order) for o in orders if not complete(o)]
        slots = asyncio.Semaphore(TICKET_READS)  # not shared: a press waits for no other reader

        async def read_one(link: TicketLinkRow) -> None:
            async with slots:
                await self._read_ticket(link, max_age)

        await asyncio.gather(*(read_one(k) for k in links if k is not None))

    async def _read_ticket(self, link: TicketLinkRow, max_age: float) -> None:
        url = link.url or ""
        known = self._statuses.get(url)
        now = time.monotonic()
        if known is not None and (known[0] or now - known[1] < max_age):
            return
        claim = self._statuses[url] = (False, now)  # a second reader does not read it too
        try:
            if await self._tickets.read_status(link) == "done":
                self._statuses[url] = (True, now)
        except asyncio.CancelledError:  # it was not read: the next reader reads it
            if self._statuses.get(url) is claim:
                if known is None:
                    del self._statuses[url]
                else:
                    self._statuses[url] = known
            raise
        except Exception as error:  # noqa: BLE001 - not done; the page and the poll go on
            logger.warning("the ticket %s cannot be read: %s", link.number, first_line(error))

    def refresh_tickets_soon(self, tdd_ids: Sequence[UUID]) -> None:
        """Read the tickets of these TDDs in the background, in each wave and in none; one that is
        done, or was read less than `poll_seconds` ago, is not read again. While an earlier refresh
        goes, this does nothing: with a slow tracker the reads must not add up."""
        going = self._refreshing is not None and not self._refreshing.done()
        if not going and not self._closed.is_set():
            # with no request: its cache and its trace end before the reads do
            self._refreshing = self._spawn(self._refresh(tuple(tdd_ids)), Context())

    async def _refresh(self, tdd_ids: Sequence[UUID]) -> None:
        for tdd_id in tdd_ids:
            try:
                read = await self._read(tdd_id, None)
                if read is not None:
                    await self._read_tickets(read.queue, [*read.orders, *read.waiting], self._every)
            except Exception:
                logger.exception("the tickets of %s cannot be read again", tdd_id)

    def _why(self, read: _Read, wave: int | None) -> str | None:
        return start_reason(
            read.orders,
            wave,
            set_up=self._job is not None,
            out_of_date=bool(read.queue.queue.notices),
            hosts=self._hosts,
            starts=(wait_reason(read.starts) or read.unrecorded) if read.open else None,
        )

    async def _again_reason(self, read: _Read, run: DevRunRow, paused: bool) -> str | None:
        if self._job is None:
            return NOT_SET_UP
        if run.pr_number is not None:  # the poll and the rounds after the PR go on with it
            return "The run has an open PR"
        if paused:
            return PAUSED
        if run.gap_thread_id is not None and await self._open(run.gap_thread_id):
            return run.stop_reason
        if why := await ratify_first(self._documents, await self._store.dev_events(run.id)):
            return why
        if read.queue.queue.notices:
            return OUT_OF_DATE
        key = (run.plan_id, run.work_order)
        order = next((o for o in read.orders if (o.plan_id, o.work_order) == key), None)
        if order is None:
            return f"{run.work_order} is not in a wave of the queue"
        if complete(order):
            return f"{run.work_order} is done"
        if read.lowest is not None and order.wave is not None and order.wave > read.lowest:
            return f"Wave {read.lowest} is not complete"  # a wave is a barrier
        return None

    async def _open(self, thread_id: UUID) -> bool:
        try:
            return (await self._documents.thread(thread_id)).state == "open"
        except LookupError:
            return False

    async def _started(self, tdd_id: UUID) -> DevQueueRow:
        queue = await self._store.dev_queue(tdd_id)
        if queue is None:
            raise DevelopmentRefused(NOT_STARTED)
        return queue

    # -- the runs

    async def _start(self, read: _Read, wave: int, actor: str) -> list[DevRunRow]:
        revisions: dict[UUID, UUID] = {}
        new = []
        for order in to_start(read.orders, wave):
            assert not isinstance(order.repo, str)  # `_why` holds
            if order.plan_id not in revisions:
                latest = await self._documents.latest_ratification(order.plan_id)
                assert latest is not None  # a queue that is not out of date has it
                revisions[order.plan_id] = latest.revision_id
            new.append(
                NewRun(
                    plan_id=order.plan_id, plan_revision_id=revisions[order.plan_id],
                    component=order.component, work_order=order.work_order, title=order.title,
                    repo_id=order.repo.id, branch=f"meridian/{order.work_order.lower()}",
                    base_ref=order.repo.branch, tier=order.tier or "standard",
                )
            )  # fmt: skip
        tdd_id = read.queue.queue.tdd_id
        event = NewEvent(actor, "started", detail={"wave": wave})
        started = await self._store.start_development(tdd_id, wave, new, event)
        logger.info("development of %s: wave %d started by %s", tdd_id, wave, actor)
        return started

    def _spawn(
        self, step: Coroutine[Any, Any, None], context: Context | None = None
    ) -> asyncio.Task[None]:
        """`context`: None gives the task that of the caller."""
        task = asyncio.create_task(step, context=context)
        self._tasks.add(task)
        task.add_done_callback(self._ended)
        return task

    def _ended(self, task: "asyncio.Task[None]") -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error("a development task failed", exc_info=error)

    def _fill_soon(self, context: Context | None = None) -> None:
        if not self._closed.is_set():
            self._spawn(self._fill(), context)

    async def _fill(self) -> None:
        """Start a coded or waiting run in each free slot, and the oldest waiting start check when
        none goes. The store's `take_waiting` and `take_start_check` keep the limit, so two fills at
        once are safe."""
        while (job := self._job) is not None and not self._closed.is_set():
            async with self._prs:
                run = await self._store.take_waiting(job.settings.parallel, skip=self._no_services)
            if run is None:
                break
            self._spawn(self._run(run, job))
        if job is None or self._closed.is_set() or self._cleaning:
            return
        if (check := await self._store.take_start_check()) is not None:
            self._spawn(self._check_start(check, job))

    async def _check_start(self, check: StartCheckRow, job: Job) -> None:
        self._working += 1  # the start command can reach the settings API: see `refusal`
        try:
            await self._start_slot.run(check, job)
        finally:
            self._working -= 1
            self._advance_soon(check.tdd_id, Context())  # as in `_run`: with no request

    async def _run(self, run: DevRunRow, job: Job) -> None:
        """By the state that `take_waiting` gave: `review` goes through the review loop,
        `fixing` with a PR through one fix round, `pr_review`, `pr_decisions` and
        `pr_brief` through their step on the open PR, `coding` through the coding session. Each
        end removes the containers of the run and frees the slot."""
        self._working += 1
        try:
            # the store gives the run to its next pass before the clean-up of this one ends: that
            # one would lose its new containers, which are in the same Compose project
            async with self._passes.setdefault(run.id, asyncio.Lock()):
                try:
                    async with run_scope(
                        self._documents, "development", run.id, run.tdd_id,
                        f"run: {run.state} {run.work_order}",
                        {"meridian.work_order": run.work_order}, step=run.state,
                    ) as span:  # fmt: skip
                        if (state := await self._pass(run, job)) is not None:
                            span.ended(state)
                finally:
                    await whole(job.clean(run.id))
        finally:
            self._working -= 1
            # outside the scope, and with no request: no press started the next run
            self._fill_soon(Context())

    async def _pass(self, run: DevRunRow, job: Job) -> RunState | None:
        """The state that the pass gave the run; None when the pass has no outcome of its own.
        A fix round or a step that failed is `failed`, also when the run is `pr_open` again."""
        if run.state == "fixing" and run.pr_number is not None:
            return None if await self._fix(run, job) else "failed"
        elif run.state == "review":
            if (end := await self._review(run, job)) is not None:
                return await whole(self._close(run, job, end))
        elif run.state in ("pr_review", "pr_decisions", "pr_brief"):
            return None if await self._pr_step(run, job) else "failed"
        elif (outcome := await self._code(run, job)) is not None:
            return await whole(self._settle(run, job, outcome))
        return None

    async def _review(self, run: DevRunRow, job: Job) -> LoopOutcome | None:
        """The outcome to write; None when another serve changed the run."""
        try:
            read = await self._tickets.read(run.tdd_id)
            repos = read.found[1] if read and read.found else ()
            repo = next((r for r in repos if r.id == run.repo_id), None)
            if read is None or repo is None:
                return LoopOutcome("failed", "The repo of the run is not in Systems now.", "review")
            loop = ReviewLoop(
                self._store, self._documents, self._declaration, self._tickets, self._hosts,
                run, repo, job, link=await self._link(run), ticket=_ticket(read, run),
            )  # fmt: skip
            return await loop.drive()
        except RunGone:
            logger.warning("review run %s changed state: it ends here", run.id)
            return None
        except Exception as error:
            logger.exception("review run %s of %s stopped on an error", run.id, run.work_order)
            line = clean(first_line(error), hide_of(job.workspaces.folder(run.id)))
            return LoopOutcome("failed", f"The run stopped on an error: {line}", "review")

    async def _fix(self, run: DevRunRow, job: Job) -> bool:
        """One fix round after the PR; each of its ends, also a failure, puts the run back in
        `pr_open`. False when it failed."""

        async def repo() -> RepoRow:
            return _repo_of(await self._tickets.read(run.tdd_id), run)

        assert run.head_sha is not None  # a run with a PR has its head
        loop = PrFixLoop(
            self._store, self._documents, self._declaration, run, repo, job, pr_head=run.head_sha
        )
        self._fixes[run.id] = loop
        try:
            return await loop.drive()
        except RunGone:
            logger.warning("fix run %s changed state: it ends here", run.id)
            return True
        finally:
            if loop.waits:
                self._no_services.add(run.id)
            del self._fixes[run.id]

    def _gate_only(self, run: DevRunRow) -> bool:
        """Not read from the findings: a note that the owner adds meanwhile is for the next round."""
        return (loop := self._fixes.get(run.id)) is not None and loop.gate_only

    async def _pr_step(self, run: DevRunRow, job: Job) -> bool:
        """The step of the run's state on its open PR; each of its ends, also a failure, puts the
        run back in `pr_open`. False when it failed."""

        async def repo() -> RepoRow:
            return _repo_of(await self._tickets.read(run.tdd_id), run)

        given = (self._store, self._documents, self._declaration, run, repo, job)
        step: PrStep
        if run.state == "pr_review":
            step = PrReview(*given, self._host_of)
        else:
            step = PrDecisions(*given) if run.state == "pr_decisions" else PrBrief(*given)
        try:
            return await step.drive()
        except RunGone:
            logger.warning(
                "the %s of run %s: the run changed state: it ends here", step.LOG, run.id
            )
            return True

    async def _link(self, run: DevRunRow) -> str:
        """The Plans page of the run's project: the root document above its TDD."""
        project = run.tdd_id
        while (parent := (await self._documents.document(project)).parent_id) is not None:
            project = parent
        return f"{self._origin}/projects/{project}/plans"

    async def _close(self, run: DevRunRow, job: Job, end: LoopOutcome) -> RunState:
        """The loop's last state change: `pr_open` with its `pr_opened` event, its head and its
        tier then (`tier_pr`, the base of the rounds after the PR), `stopped` with its question, or
        `failed`. A run with an open PR has not ended: its `ended_at` (of the coding session) is
        cleared. Returns the state."""
        hide = hide_of(job.workspaces.folder(run.id))
        asked: _Stopped | str | None = None
        if end.gap is not None:
            asked = await self._ask(run, self._raise_gap(run, end.gap, hide), hide)
        elif end.question is not None:
            raising = self._raise_earlier(run, end.question)
            asked = await self._ask(run, raising, hide, "question about an earlier scenario")
        if asked is not None:
            if not isinstance(asked, str):
                stopped, question = asked
                question["ended_at"] = _now()
                await self._write(run, end.expect, "stopped", stopped, question)
                return "stopped"
            end = replace(end, state="failed", reason=asked)
        if end.pull is not None and end.opened is not None:
            event = end.opened
            fields: dict[str, object] = {
                "ended_at": None, "pr_number": end.pull.number, "pr_url": end.pull.url,
                "head_sha": event.sha, "tier_pr": end.tier,
            }  # fmt: skip
        else:
            event = NewEvent("meridian", "failed", detail={"reason": end.reason})
            fields = {"ended_at": _now(), "error": end.reason}
        await self._write(run, end.expect, end.state, event, fields)
        return end.state

    async def _code(self, run: DevRunRow, job: Job) -> Outcome | None:
        """The outcome to write; None when the run is not `coding` now."""
        coding: CodingRun | None = None
        try:
            read = await self._tickets.read(run.tdd_id)
            repos = read.found[1] if read and read.found else ()
            repo = next((r for r in repos if r.id == run.repo_id), None)
            if repo is None:
                return Outcome("failed", "The repo of the run is not in Systems now.", None)
            coding = CodingRun(self._store, self._documents, self._declaration, run, repo, job)
            return await coding.drive()
        except RunGone:
            logger.warning("coding run %s is not coding now: it ends here", run.id)
            return None
        except Exception as error:
            logger.exception("coding run %s of %s stopped on an error", run.id, run.work_order)
            line = clean(first_line(error), hide_of(job.workspaces.folder(run.id)))
            report = None if coding is None else coding.report
            return Outcome("failed", f"The run stopped on an error: {line}", report)

    async def _settle(self, run: DevRunRow, job: Job, outcome: Outcome) -> RunState:
        """The outcome's one state change and its event; a design gap is raised first. The
        write is tried again at each poll time until it lands or Meridian stops. Returns the
        state."""
        hide = hide_of(job.workspaces.folder(run.id))
        fields: dict[str, object] = {"report": outcome.report, "ended_at": _now()}
        state: RunState = outcome.state
        event = NewEvent("meridian", "coded")
        if outcome.state == "stopped":
            assert outcome.gap is not None
            asked = await self._ask(run, self._raise_gap(run, outcome.gap, hide), hide)
            if isinstance(asked, str):
                outcome = replace(outcome, state="failed", reason=asked)
                state = "failed"
            else:
                event, gap_fields = asked
                fields |= gap_fields
        if outcome.state == "failed":
            detail: dict[str, object] = {"reason": outcome.reason}
            if outcome.red_base is not None:
                detail |= {"base_check": "failed", "output": outcome.red_base.output}
            event = NewEvent("meridian", "failed", detail=detail)
            fields["error"] = outcome.reason
        if outcome.integration is not None:
            fields["integration"] = outcome.integration
        if state != "coded" and run.integration is not None:
            del fields["report"]  # the accepted one stays: "Start again" can go on with it
        await self._write(run, "coding", state, event, fields)
        return state

    async def _write(
        self, run: DevRunRow, expect: RunState, state: RunState, event: NewEvent,
        fields: Mapping[str, object],
    ) -> None:  # fmt: skip
        """The last state change of a run task, tried again at each poll time until it lands
        or Meridian stops."""

        async def write() -> None:
            if not await self._store.change_run(run.id, expect, state, event, **fields):
                logger.warning("run %s was not %s at its end", run.id, expect)

        await land(write, f"run {run.id}", self._closed, self._every)

    async def _ask(
        self, run: DevRunRow, raising: Awaitable[_Stopped], hide: tuple[str, ...],
        what: str = "design gap",
    ) -> _Stopped | str:  # fmt: skip
        """The event and the fields of a run that stops with a question, or why the question
        cannot be raised."""
        try:
            return await raising
        except Exception as error:
            logger.exception("run %s: the %s cannot be raised", run.id, what)
            return f"Meridian cannot raise the {what}: {clean(first_line(error), hide)}"

    async def _raise_gap(
        self, run: DevRunRow, gap: Mapping[str, str], hide: tuple[str, ...]
    ) -> _Stopped:
        """One blocking question on the parent of the plan, by `agent:coder`: the low-level TDD, or
        the TDD for an integration run. A dispute about a system test names its `scenarios`,
        and the question is then on a flow of them."""
        plan = await self._documents.document(run.plan_id)
        assert plan.parent_id is not None  # a plan has a parent
        stored = await self._documents.stored_revision(run.plan_revision_id)
        plan_type = self._declaration.document_type(stored.document_type)
        section = any_work_order_section(plan_type)
        order = (
            with_ids(stored.structured.get(section.id, ())).get(run.work_order, {})
            if section
            else {}
        )
        held = with_ids(stored.structured.get(system_scenarios_id(plan_type) or "", ()))
        disputed = [i for i in gap.get("scenarios", "").split(", ") if i in held]
        flows = [f for i in disputed for f in refs(held[i], "flows")]
        text = {k: clean(v, hide, limit=None, prose=True) for k, v in gap.items()}
        if disputed:
            lines = [
                f"The scenario: {i}\nWhat it expects: {held[i].get('expected', '')}"
                for i in disputed
            ]
            about = "\n".join([*lines, f"What the test gives now:\n{gap['output']}"])
        else:
            about = f"What is missing: {text['missing']}\nWhat it touches: {text['touches']}"
        note = f"{text['question']}\n\n{about}\nThe work order: {run.work_order} ({run.title})"
        thread = await raise_question(
            self._documents, self._declaration, plan.parent_id,
            flows if disputed else refs(order, "builds"), note,
        )  # fmt: skip
        return await self._stopped(run, thread, text["question"])

    async def _raise_earlier(self, run: DevRunRow, asked: EarlierQuestion) -> _Stopped:
        thread = await raise_earlier(self._documents, self._declaration, run, asked)
        return await self._stopped(run, thread, asked.question, earlier=stop_detail(asked))

    async def _stopped(
        self, run: DevRunRow, thread: ThreadRow, question: str, **more: object
    ) -> _Stopped:
        document = await self._document_name(run, thread.document_id)
        reason = clean(f"Waiting on {document}: {question}", (), prose=True)
        detail = {
            "reason": reason, "question": question, "document_id": str(thread.document_id),
            "thread_id": str(thread.id), **more,
        }  # fmt: skip
        fields: dict[str, object] = {
            "stop_reason": reason, "gap_document_id": thread.document_id,
            "gap_thread_id": thread.id,
        }  # fmt: skip
        return NewEvent("meridian", "stopped", detail=detail), fields

    async def _document_name(self, run: DevRunRow, document_id: UUID) -> str:
        """For the line about the question of a run: its own document by type, another by title."""
        if document_id == (await self._documents.document(run.plan_id)).parent_id:
            return "the TDD" if is_integration(run) else "the low-level TDD"
        return (await self._documents.document(document_id)).title


def _problem_view(problem: Problem) -> ProblemView:
    first, row = problem.findings[0], problem.row
    state: Literal["open", "ticket", "dropped"] = "open"
    number = url = error = None
    if row is not None and row.state == "ticket":
        state, number, url = "ticket", row.number, row.url
    elif row is not None and row.state == "dropped":
        state = "dropped"
    elif row is not None and row.state == "failed":
        error = row.error
    proof = _detail(problem, "proof")
    return ProblemView(
        first.id, first.path, first.line, first.scenario, first.why,
        tuple(dict.fromkeys(f.source for f in problem.findings)),
        proof, None if proof else _detail(problem, "proof_refused"), state, number, url, error,
    )  # fmt: skip


def _detail(problem: Problem, key: str) -> object:
    """`key` of the first finding of the problem that has it."""
    return next((f.detail[key] for f in problem.findings if f.detail.get(key)), None)


def _breaks(run: DevRunRow) -> tuple[BreakView, ...] | None:
    """None for a component run; () before Meridian accepted a report."""
    if not is_integration(run):
        return None
    if run.integration is None or not isinstance(run.report, Mapping):
        return ()
    results = break_results(run) or {}
    return tuple(BreakView(**b, result=results.get(b["scenario"])) for b in run.report["breaks"])


def _now() -> datetime:
    return datetime.now(UTC)


def _polled(run: DevRunRow) -> bool:
    """The poll reads the PR of the run: an open one, or the PR of a run that left the plan."""
    return run.state == "pr_open" or (run.state == "stopped" and run.pr_number is not None)


def _said(error: BaseException, run: DevRunRow, job: Job) -> str:
    return clean(str(error), hide_of(job.workspaces.folder(run.id)))


@contextlib.contextmanager
def _refused(run: DevRunRow, job: Job) -> Iterator[None]:
    """A press that GitHub, git or the repo's place stops is refused with the error's line."""
    try:
        yield
    except (TrackerError, GitError, LookupError) as error:
        raise DevelopmentRefused(_said(error, run, job)) from error


def _find_repo(read: QueueRead | None, run: DevRunRow) -> RepoRow | None:
    repos = read.found[1] if read and read.found else ()
    return next((r for r in repos if r.id == run.repo_id), None)


def _repo_of(read: QueueRead | None, run: DevRunRow) -> RepoRow:
    if (repo := _find_repo(read, run)) is None:
        raise LookupError(NO_REPO)
    return repo


def _ticket(read: QueueRead, run: DevRunRow) -> TicketLinkRow | None:
    return made_ticket(read, run.plan_id, run.work_order)
