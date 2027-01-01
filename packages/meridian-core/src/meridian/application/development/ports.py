"""What the development stage needs: the documents (`DevelopmentDocuments`), and the store of its
runs: one `dev_run` for each work order that a coding agent works on, and its append-only
`dev_event` trail."""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from binnacle_core import Actor

from meridian.application.authoring import DocumentView
from meridian.application.decisions.ports import NewDeferral
from meridian.application.docmodel.queue import Tier
from meridian.application.ports import (
    DocumentRow,
    Json,
    RatificationRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem

RunState = Literal[
    "waiting", "coding", "coded", "review", "fixing", "gate", "pr_open", "pr_review",
    "pr_brief", "pr_decisions",
    "stopped", "failed", "interrupted", "merged", "closed",
]  # fmt: skip
#: The fix rounds of a run, before the PR and again after it; rounds 1 and 2 resume the coding
#: session, the later ones are fresh.
CAP = 5
#: The sources of the red proof step of the gate: a test that is green on the old code, and a
#: command that is red on the new code.
RED_PROOF = "gate:red-proof"
PROOF_COMMAND = "gate:proof-command"
#: The source of a planted bug that no test caught.
PLANTED_BUG = "gate:planted-bug"
#: The sources of the scenario step of an integration run: a system test that is red, and a
#: break that its test does not find or that is not valid any more.
SCENARIO_TEST = "gate:scenario-test"
SCENARIO_BREAK = "gate:scenario-break"
#: The findings of code whose dispute the reviewer answers from the run's own change.
JUDGED_BY_CHANGE = frozenset({RED_PROOF, PLANTED_BUG})
#: The source of a finding of the decision check.
DECISION = "decision"
#: The source of a finding about the changed test of an earlier scenario.
EARLIER_TEST = "earlier-test"
#: The states in which a run holds a slot of the parallel limit.
ACTIVE: frozenset[RunState] = frozenset(
    {"coding", "review", "fixing", "gate", "pr_review", "pr_brief", "pr_decisions"}
)
EventKind = Literal[
    "started", "commit", "refused", "coded", "stopped", "failed", "interrupted", "again",
    "review", "finding", "fix", "dispute", "dispute_answer", "gate", "push", "pr_opened",
    "tier_bump", "ci", "verdict", "merged", "closed", "brief", "merge", "close", "decision_check", "defer",
    "app_tests", "earlier_tests", "problem_ticket", "problem_drop",
]  # fmt: skip
Verdict = Literal["checking", "passes", "has_issues"]
#: The states of a start check (MERIDIAN-293).
StartState = Literal["waiting", "running", "passed", "red", "skipped", "interrupted"]
#: The last press on an outside problem; `ticket` and `dropped` are decisions.
ProblemState = Literal["pending", "failed", "ticket", "dropped"]
Severity = Literal["important", "nit", "pre_existing"]
FindingState = Literal[
    "open",
    "fixed",
    "disputed",
    "dispute_accepted",
    "dispute_rejected",
    "overruled",
    "dropped",
    "deferred",
]


class DevelopmentRefused(Exception):
    """A press is off; the message is its reason."""


@dataclass(frozen=True)
class NewRun:
    """What the caller knows when the run starts; `tier` is both `tier_start` and `tier_now`."""

    plan_id: UUID
    plan_revision_id: UUID
    component: str
    work_order: str
    title: str
    repo_id: UUID
    branch: str
    base_ref: str
    tier: Tier


@dataclass(frozen=True)
class NewEvent:
    actor: str
    kind: EventKind
    sha: str | None = None
    detail: Mapping[str, object] = field(default_factory=dict)


#: What a scenario step gave for a break. "not_tried": a system test is red, or the break is not
#: valid any more.
BreakResult = Literal["found", "not_found", "not_tried"]


@dataclass(frozen=True)
class StepResult:
    """The last scenario step that ended: its head, and the result of the break of each scenario."""

    head: str
    breaks: Mapping[str, BreakResult]


@dataclass(frozen=True)
class IntegrationRecord:
    """What an integration run keeps from its first accepted report: the files that only the test
    agent may change, the plan revision of the last accepted report, the head that Meridian
    checked last, the session of the correction agent, and the last scenario step of this report
    (None: no step ended)."""

    protected: tuple[str, ...]
    plan_revision_id: UUID
    head: str
    corrector_session: str | None = None
    step: StepResult | None = None


@dataclass(frozen=True)
class DevRunRow:
    id: UUID
    tdd_id: UUID
    plan_id: UUID
    plan_revision_id: UUID
    component: str
    work_order: str
    title: str
    repo_id: UUID
    branch: str
    base_ref: str
    base_sha: str | None
    head_sha: str | None
    state: RunState
    tier_start: Tier
    tier_now: Tier
    session_id: str | None
    report: Json
    gap_document_id: UUID | None
    gap_thread_id: UUID | None
    stop_reason: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    rounds_pre: int
    reviewed_sha: str | None
    pr_number: int | None
    pr_url: str | None
    verdict: Verdict | None = None
    verdict_sha: str | None = None
    verdict_reasons: list[dict[str, str]] = field(default_factory=list)
    verdict_comment_id: int | None = None
    merged_by: str | None = None
    merged_at: datetime | None = None
    rounds_post: int = 0
    tier_pr: Tier | None = None
    pr_review_sha: str | None = None
    brief: Json | None = None
    brief_sha: str | None = None
    asked: bool = False  # the owner asked for a round, also past `CAP`; the taker clears it
    decisions_sha: str | None = None  # the head of the last full check against the decisions
    check_asked: bool = False  # a check is due; the taker clears it
    integration: IntegrationRecord | None = None  # None: also for each component run


@dataclass(frozen=True)
class NewFinding:
    """A finding as its source gives it. `detail` holds a ci log tail, conflict files, a gate
    output tail or a spec ref."""

    source: str
    severity: Severity
    scenario: str
    why: str = ""
    path: str | None = None
    line: int | None = None
    quote: str | None = None
    detail: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class FindingRow:
    id: UUID
    run_id: UUID
    stage: Literal["pre_pr", "pr"]
    round: int
    source: str
    severity: Severity
    path: str | None
    line: int | None
    quote: str | None
    scenario: str
    why: str
    detail: Mapping[str, object]
    state: FindingState
    raised_sha: str | None
    closed_sha: str | None
    dispute: str | None
    answer: str | None


@dataclass(frozen=True)
class ProblemRow:
    """The last press on an outside problem, in the finding `finding_id` of the run `run_id`.
    `quote`: the text that names the problem in `path`."""

    key: str
    repo_id: UUID
    path: str | None
    quote: str
    run_id: UUID
    finding_id: UUID
    state: ProblemState
    actor: str
    target: str | None = None
    external_id: str | None = None
    number: str | None = None
    url: str | None = None
    error: str | None = None  # one line, of `failed`
    decided_at: datetime | None = None  # the store sets it


@dataclass(frozen=True)
class DevEventRow:
    id: int
    run_id: UUID
    at: datetime
    actor: str
    kind: EventKind
    sha: str | None
    detail: Mapping[str, object]


@dataclass(frozen=True)
class StartCheckRow:
    """One start of the app of a repo on `main`, for one TDD (MERIDIAN-293)."""

    id: UUID
    tdd_id: UUID
    repo_id: UUID
    state: StartState
    sha: str | None
    reason: str | None  # one clean line
    output: str  # the cleaned last lines
    actor: str  # who started it
    skipped_by: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class DevQueueRow:
    tdd_id: UUID
    started_from_wave: int
    paused: bool


@dataclass(frozen=True)
class MergedTests:
    """The tests of a merged run. `tests`: `report.tests`; `places`: `results` of the run's last
    `earlier_tests` event, or []."""

    run_id: UUID
    plan_id: UUID
    component: str
    merged_at: datetime
    tests: Sequence[Mapping[str, object]]
    places: Sequence[Mapping[str, object]]


class DevelopmentDocuments(Protocol):
    """What the development stage needs of the documents. Only `raise_items` writes."""

    async def document(self, document_id: UUID) -> DocumentRow:
        """The document's row, for the parents and the titles."""
        ...

    async def children_of(self, document_id: UUID) -> list[DocumentRow]:
        """The document's children, in the order they were made."""
        ...

    async def document_view(self, document_id: UUID) -> DocumentView:
        """The document with its latest revision, live proposal and open threads."""
        ...

    async def stored_revision(self, revision_id: UUID) -> StoredContent:
        """The content of one revision."""
        ...

    async def latest_ratification(self, document_id: UUID) -> RatificationRow | None:
        """The document's latest ratification, or None."""
        ...

    async def ancestors(self, document_id: UUID) -> dict[str, StoredContent]:
        """The ratified ancestors of the document, by type id, parent first."""
        ...

    async def thread(self, thread_id: UUID) -> ThreadRow:
        """One item."""
        ...

    async def thread_messages(self, document_id: UUID) -> list[ThreadMessageRow]:
        """Every message of every thread of the document, oldest first."""
        ...

    async def raise_items(
        self,
        document_id: UUID,
        review_items: Sequence[ReviewItem],
        author: Actor,
        *,
        run_id: UUID | None = None,
    ) -> list[ThreadRow]:
        """Raise review items on the document with no content change."""
        ...


class ProblemStore(Protocol):
    async def problems(self, keys: Collection[str]) -> dict[str, ProblemRow]:
        """The row of each key that has one."""
        ...

    async def write_problem(self, row: ProblemRow, event: NewEvent | None) -> None:
        """One transaction: the row of the key is `row`, with the time of now, and `event` is on
        `row.run_id`."""
        ...


class DevelopmentStore(ProblemStore, Protocol):
    async def start_checks(self, tdd_id: UUID) -> list[StartCheckRow]:
        """Oldest first."""
        ...

    async def add_start_check(
        self, tdd_id: UUID, repo_id: UUID, actor: str
    ) -> StartCheckRow | None:
        """A `waiting` check; None when the TDD and repo has a `waiting` or `running` one."""
        ...

    async def take_start_check(self) -> StartCheckRow | None:
        """The oldest `waiting` check of a TDD that is not paused becomes `running`; None while
        a check is `running`."""
        ...

    async def end_start_check(
        self, check_id: UUID, state: StartState, *, sha: str | None, reason: str | None, output: str
    ) -> None:
        """The result of the `running` check."""
        ...

    async def skip_start_check(self, check_id: UUID, actor: str) -> bool:
        """A `red` check becomes `skipped` by `actor`; False, and no change, in any other
        state."""
        ...

    async def start_development(
        self, tdd_id: UUID, wave: int, runs: Sequence[NewRun], event: NewEvent | None = None
    ) -> list[DevRunRow]:
        """One transaction: the queue row (made, or unpaused with its first wave kept) and a
        `waiting` run for each work order with no active run, with `event` on each run that it
        makes. Returns the active run of each work order, so a second call makes no second
        run and no second event."""
        ...

    async def dev_queue(self, tdd_id: UUID) -> DevQueueRow | None: ...

    async def started_queues(self) -> list[DevQueueRow]: ...

    async def set_paused(self, tdd_id: UUID, paused: bool) -> None: ...

    async def halt_development(self, tdd_id: UUID) -> bool:
        """False, and no change, while a run of the TDD is in `ACTIVE`; else its queue, when it is
        started, is paused. Under the lock of `take_waiting`: no run is taken in between."""
        ...

    async def dev_runs(self, tdd_id: UUID) -> list[DevRunRow]: ...

    async def dev_run(self, run_id: UUID) -> DevRunRow | None: ...

    async def merged_tests(self, repo_id: UUID) -> list[MergedTests]:
        """The `merged` runs of the repo, of all TDDs, by `merged_at`."""
        ...

    async def brief_due(self, run_id: UUID) -> bool:
        """The store's rule for a due brief, for one run (the page asks it, so the rule has one
        source)."""
        ...

    async def fix_due(self, run_id: UUID) -> bool:
        """The store's rule for a due fix round or gate-only pass, for one run (as `brief_due`)."""
        ...

    async def ask_round(self, run_id: UUID, event: NewEvent | None) -> None:
        """Ask for one fix round, also past `CAP` (`asked`), in any state, with `event` in the same
        transaction: a run that works now gets the round after its present step."""
        ...

    async def ask_decision_check(self, run_id: UUID, seen: Mapping[UUID, Sequence[str]]) -> None:
        """One transaction: `detail.tried` of each finding id of the run gets its list (the state
        of its decisions that was tried), and the run gets `check_asked`: its next take is for the
        check."""
        ...

    async def defer_finding(self, finding_id: UUID, deferral: NewDeferral, event: NewEvent) -> None:
        """One transaction: the finding is `deferred`, the deferral is stored, `event` is written
        for `deferral.run_id`. A refusal of the deferral (a module that is not there) leaves the
        finding as it was."""
        ...

    async def take_waiting(self, parallel: int, *, skip: Collection[UUID] = ()) -> DevRunRow | None:
        """When fewer than `parallel` runs (of all queues) are in `ACTIVE`, the oldest run of a
        queue that is not paused moves, in this order: a `pr_open` run due for its PR review (a
        `pr_number`, `pr_review_sha` NULL, no `failed` event with `detail.pr_review` for its
        `head_sha`) becomes `pr_review` (`rounds_post` stays), else a `pr_open` run with a
        `pr_number` and `check_asked` becomes `pr_decisions` (`rounds_post` stays; `check_asked` is
        cleared: one ask, one take), else a due `pr_open` run becomes `fixing`, else a `coded` run
        becomes `review`, else a `waiting` run becomes `coding`. A `pr_open` run is due when it has
        a `pr_number` and a `has_issues` verdict for its `head_sha`, and one of these holds: a
        round is due (`rounds_post` under `CAP` and an open Important finding of stage `pr` with no
        `detail.not_tried`); it
        has no such finding, its repo has `has_ci = false` and no `gate` event is for `head_sha`
        and no `failed` event without a `round`, `pr_review`, `brief` or `decisions` (a gate-only
        pass); it is `asked`. The same UPDATE adds 1 to `rounds_post` when it has such a finding,
        also past `CAP` for an asked run, and clears `asked`: one ask gives one take for `fixing`
        (a review, a check or a brief keeps it). After a fix round and before a `coded` run, a
        `pr_open` run that waits on you (a `passes` or `has_issues` verdict for its `head_sha`,
        nothing else due, not `check_asked`, `brief_sha` not its `head_sha`, no `failed` event with
        `detail.brief` for its `head_sha`) becomes `pr_brief` (`rounds_post` stays).
        Two callers never take one run or pass the limit. A run in `skip` is not taken."""
        ...

    async def change_run(
        self, run_id: UUID, expect: RunState, state: RunState, event: NewEvent | None,
        **fields: object,
    ) -> bool:  # fmt: skip
        """The state, `fields` (a fixed set of columns; another name is a `ValueError`) and the
        event in one transaction. False when the state is not `expect`. No event (None) only
        for a move between two steps inside the review loop (`ReviewLoop._move`) and for the
        end of a round after the PR that pushed nothing (`PrFixLoop`) or of a decision check
        (`PrDecisions`): each step writes its own events."""
        ...

    async def add_event(self, run_id: UUID, event: NewEvent) -> None: ...

    async def dev_events(self, run_id: UUID) -> list[DevEventRow]: ...

    async def interrupt_runs(self, reason: str) -> int:
        """Each `ACTIVE` run becomes `interrupted`, except a `fixing` run with a `pr_number` and a
        `pr_review`, `pr_brief` or `pr_decisions` run, which go back to `pr_open` (the PR stays open and
        polled; a round past `CAP`, or at it for an owner's note or a sent-back finding, is `asked`
        again, and a check is `check_asked` again, as the take cleared the ask); each gets an
        `interrupted` event with `detail.reason`. In the same transaction each `running` start
        check becomes `interrupted`. Returns how many runs."""
        ...

    async def add_findings(
        self, run_id: UUID, findings: Sequence[NewFinding], *, round: int, sha: str | None,
        actor: str, stage: Literal["pre_pr", "pr"] = "pre_pr",
    ) -> list[FindingRow]:  # fmt: skip
        """One transaction: each finding as an `open` row of `stage`, with one `finding` event."""
        ...

    async def findings(self, run_id: UUID) -> list[FindingRow]:
        """Oldest first."""
        ...

    async def set_finding(
        self, finding_id: UUID, state: FindingState, *, closed_sha: str | None = None,
        dispute: str | None = None, answer: str | None = None, stage: Literal["pr"] | None = None,
    ) -> None:  # fmt: skip
        """A value left out (None) keeps what the row has. `stage`: a finding of the loop before
        the PR moves to the loop after it, whose rounds take only the stage `pr`."""
        ...

    async def set_finding_detail(
        self, finding_id: UUID, scenario: str, detail: Mapping[str, object], *,
        place: tuple[str, int, str] | None = None,
    ) -> None:  # fmt: skip
        """Replace the text and the detail of a finding, and with `place` its path, line and quote."""
        ...

    async def lock_development(self) -> Callable[[], Awaitable[None]] | None:
        """Take the development lock of this store, held until the release that it returns;
        None when another process holds it."""
        ...


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str


@dataclass(frozen=True)
class PullState:
    state: Literal["open", "closed"]
    merged: bool
    merged_by: str | None  # with the system's name: "github:octo"; stored as it is
    merged_at: datetime | None
    head_sha: str
    mergeable: bool | None  # None: GitHub has not computed it yet
    mergeable_state: str


@dataclass(frozen=True)
class PullText:
    """The text people wrote on a pull request: untrusted data for the reviewers."""

    title: str
    body: str
    comments: list[str]


@dataclass(frozen=True)
class CiRun:
    id: int
    name: str
    status: str
    conclusion: str | None
    url: str


@dataclass(frozen=True)
class CiJob:
    id: int
    name: str
    url: str


class MergeRefused(RuntimeError):
    """GitHub refused the merge (405, 409 or 422); the text is GitHub's `message`. `moved`: the
    head is not the `sha` sent (409)."""

    def __init__(self, message: str, *, moved: bool) -> None:
        super().__init__(message)
        self.moved = moved


class CodeHost(Protocol):
    """The pull requests of one repo host; the entry of its ticket system makes it."""

    async def find_pull(self, owner: str, repo: str, branch: str) -> PullRequest | None:
        """The first open pull request whose head is `branch`, or None."""
        ...

    async def open_pull(
        self, owner: str, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest: ...

    async def pull(self, owner: str, repo: str, number: int) -> PullState: ...

    async def pull_text(self, owner: str, repo: str, number: int) -> PullText:
        """The title, body and first page of comments of a pull request."""
        ...

    async def ci_runs(self, owner: str, repo: str, sha: str) -> list[CiRun]:
        """The Actions runs of the commit `sha`."""
        ...

    async def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[CiJob]:
        """The latest jobs of a run that failed, timed out or were cancelled."""
        ...

    async def job_log(self, owner: str, repo: str, job_id: int) -> str | None:
        """The log of a job; None when it is gone (404 or 410)."""
        ...

    async def statuses(self, owner: str, repo: str, sha: str) -> dict[str, str]:
        """Each commit status context of `sha` with its newest state."""
        ...

    async def set_status(
        self, owner: str, repo: str, sha: str, *, state: str, description: str, target_url: str
    ) -> None:
        """Set the status of the context `meridian/review` on `sha`."""
        ...

    async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int:
        """Comment on the pull request; the id of the comment."""
        ...

    async def edit_comment(self, owner: str, repo: str, comment_id: int, body: str) -> bool:
        """False when the comment is gone (404)."""
        ...

    async def merge_pull(self, owner: str, repo: str, number: int, *, sha: str) -> None:
        """Squash-merge the pull request if its head is `sha`. Raises `MergeRefused` (405, 409,
        422) or `TrackerError`."""
        ...

    async def close_pull(self, owner: str, repo: str, number: int) -> None: ...
