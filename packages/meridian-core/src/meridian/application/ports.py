"""Ports the application layer depends on; adapters implement them."""

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from meridian.domain.registry import Source


class RecordSource(Protocol):
    """Where decision-record text comes from. The filesystem adapter is the first."""

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        """Yield `(origin, text)` for every record file of `source`."""
        ...

    def read_bytes(self, origin: str) -> bytes:
        """Return the bytes on disk of the record file `origin`, as yielded by `discover`.

        `discover` decodes and normalises text; this does not. Raises `ValueError` when
        `origin` lies outside the source's root, and `OSError` when it cannot be read.
        """
        ...

    def siblings_with_decisions(self) -> Iterable[str]:
        """Yield names of sibling repos with a top-level `docs/decisions` or `docs/adr`."""
        ...


class EmbedderError(RuntimeError):
    """The embedder could not produce valid vectors.

    Raised when the embedding library is absent, the model cannot be loaded, or
    the model returns the wrong number of vectors or a vector of the wrong
    length. Callers catch this one type; nothing wider.
    """


type Json = Any  # a JSON value as the driver hands it back: dict, list, str, number or None


class StaleBase(ValueError):
    """A save named a base revision that is no longer the document's latest."""


class QueueRebuilt(ValueError):
    """A move named a work queue that was built again since it was read."""


class StaleRevision(ValueError):
    """A ratification named a revision that is no longer the document's latest."""


class ProposalNotLive(ValueError):
    """The proposal acted on is not the document's live proposal."""


class ProposalPending(Exception):
    """A save named no proposal while one is live (the DEC-0012 lock): save the live
    proposal by naming it -- edits may ride on top -- or reject it first."""


class StaleThreads(ValueError):
    """A ratification's items snapshot no longer matches the document's threads."""


class LiveProposal(ValueError):
    """A ratification was attempted while the document has a live proposal."""


class SuggestionWaiting(LiveProposal):
    """A ratification was attempted while a suggestion of the document waits (DEC-0020)."""


class DocumentNotFound(LookupError):
    """No document with that id."""


class ReviewRequestNotFound(LookupError):
    """No review request with that id on that document."""


class ReviewAlreadyComplete(ValueError):
    """The review request was already recorded complete; completion is recorded once."""


class ThreadNotFound(LookupError):
    """No thread with that id."""


class SuggestionOutOfDate(ValueError):
    """A block the suggestion reads changed or was deleted after the run made it (DEC-0020
    rule 7): it cannot be accepted; ask again with Revise."""


class RunInProgress(ValueError):
    """A run is already working on this document: the store refuses a second run and every
    other write on the document until that run succeeds or fails (journey §2, the lock)."""


class ChildExists(ValueError):
    """The parent already has its child of that type (DEC-0021: one FRD for each PRD, one TDD
    for each FRD), or its child for that item (one low-level TDD for each component)."""


@dataclass(frozen=True)
class NewDocument:
    id: UUID
    doc_type: str
    stream: str
    prefix: str
    title: str
    created_by: str
    parent_id: UUID | None = None
    brief_problem: str | None = None
    brief_proposal: str | None = None
    component: str | None = None  # the parent item a per-item child was started from


@dataclass(frozen=True)
class DocumentRow:
    """A document; `state` is the derived `document_state` view's reading (spec §3)."""

    id: UUID
    doc_type: str
    stream: str
    parent_id: UUID | None
    prefix: str
    title: str
    brief_problem: str | None
    brief_proposal: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    state: str
    component: str | None


@dataclass(frozen=True)
class NewRevision:
    """A save. `base_seq` is the latest seq the saver saw (None: the first revision).
    `review_request_id` is the id of the review request every save opens for the revision
    it makes (spec §6), written in the save's transaction; None for Meridian's attach
    revision, which opens none (design-review-loop §6). `note` is its line in the revision
    history. `item_hashes` maps each item id
    to its hash and `cites` lists the parent items the content names (`document_state` reads
    both for a low-level TDD)."""

    id: UUID
    document_id: UUID
    base_seq: int | None
    content: Json
    content_hash: str
    declaration_version: int
    saved_by: str
    review_request_id: UUID | None
    item_hashes: Mapping[str, str]
    cites: Sequence[str]
    note: str | None = None


@dataclass(frozen=True)
class RevisionRow:
    id: UUID
    document_id: UUID
    seq: int
    content: Json
    content_hash: str
    declaration_version: int
    saved_by: str
    created_at: datetime
    note: str | None = None


@dataclass(frozen=True)
class NewProposal:
    id: UUID
    document_id: UUID
    base_revision_id: UUID | None
    content: Json
    authored_by: str
    change_list: Json = None


@dataclass(frozen=True)
class ProposalRow:
    id: UUID
    document_id: UUID
    base_revision_id: UUID | None
    content: Json
    change_list: Json
    authored_by: str
    state: str
    state_reason: str | None
    saved_revision_id: UUID | None
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class ThreadClose:
    """Move a thread to `state` with `reason`; `decided_on` is the deciding revision."""

    thread_id: UUID
    state: str
    reason: str | None
    decided_on: UUID | None


@dataclass(frozen=True)
class ThreadReanchor:
    """Move an open thread to `block_id`: the successor carrying its deleted block's
    normalized content (document-storage §5). `note` is the engine's message naming the
    old and new block ids, written with the move so the original anchor is never lost.
    `text_prefix` goes before the item's own text (its first message): "<id> (now removed): "
    for a routed item whose parent item was deleted (design-evidence §2)."""

    thread_id: UUID
    block_id: str
    note: "NewThreadMessage"
    text_prefix: str = ""


@dataclass(frozen=True)
class NewThread:
    id: UUID
    document_id: UUID
    block_id: str
    kind: str
    severity: str | None = None
    class_: str | None = None
    raised_against: str | None = None
    raised_on_proposal: UUID | None = None
    raised_on_revision: UUID | None = None
    anchor_meta: Json = None
    origin_document_id: UUID | None = None  # the descendant that raised it on this ancestor
    session_id: str | None = None  # the agent session that wrote it; None: code or a person
    example: Json = None  # the parts of a surprising example (MERIDIAN-295)


@dataclass(frozen=True)
class ThreadRow:
    id: UUID
    document_id: UUID
    block_id: str
    kind: str
    severity: str | None
    class_: str | None
    raised_against: str | None
    state: str
    state_reason: str | None
    raised_on_proposal: UUID | None
    raised_on_revision: UUID | None
    decided_on_revision: UUID | None
    anchor_meta: Json
    created_at: datetime
    reopened_at: datetime | None  # set when a review reopened the item (once, DEC-0019)
    reopened_reason: str | None  # the operator's reason that reopen challenged
    origin_document_id: UUID | None = None  # the descendant that raised it (design-evidence §2)
    explanation: Json | None = None  # the explain session's four parts (readable-items §3.5)
    session_id: str | None = None  # the agent session that wrote it; None: code or a person
    example: Json | None = None  # the parts of a surprising example (MERIDIAN-295)


@dataclass(frozen=True)
class NewThreadMessage:
    id: UUID
    thread_id: UUID
    body: str
    author: str


@dataclass(frozen=True)
class ThreadMessageRow:
    id: UUID
    thread_id: UUID
    body: str
    author: str
    created_at: datetime


@dataclass(frozen=True)
class NewReviewRequest:
    """A review the agent owes on `revision_id` (spec §6): `reason` is 'save' (every save
    requests one), 'rejection' or 'deferral' (the rejection or deferral of a blocking
    item, `thread_id`, whose reason this review judges; DEC-0019) or 'requested'
    (the operator's Review) or 'parent_changed' (the parent was ratified again; journey §7)
    or 'full' (the owner's Full review; design-review-loop §4)."""

    id: UUID
    document_id: UUID
    revision_id: UUID
    reason: str
    thread_id: UUID | None = None


@dataclass(frozen=True)
class ReviewRequestRow:
    """A review request; `completed_at`/`completed_by` (an `engine:` actor) are both None
    while it is open."""

    id: UUID
    document_id: UUID
    revision_id: UUID
    reason: str
    thread_id: UUID | None
    requested_at: datetime
    completed_at: datetime | None
    completed_by: str | None


@dataclass(frozen=True)
class NewRatification:
    id: UUID
    document_id: UUID
    revision_id: UUID
    content_hash: str
    ratified_by: str
    ratified_at: datetime
    items_snapshot: Json
    parent_ratification_id: UUID | None = None


@dataclass(frozen=True)
class RatificationRow:
    id: UUID
    document_id: UUID
    revision_id: UUID
    content_hash: str
    ratified_by: str
    ratified_at: datetime
    items_snapshot: Json
    parent_ratification_id: UUID | None


@dataclass(frozen=True)
class RunRow:
    """One agent run on a document (journey §2). `base_revision_id` is the revision the
    agent read (None for a first draft); `reason` is set exactly when the run failed;
    `ended_at` is None exactly while it is running. `usage` is Tradewind's usage.
    `item_id` is the item an answer run answers (None for any other run)."""

    id: UUID
    document_id: UUID
    verb: str
    base_revision_id: UUID | None
    state: Literal["running", "succeeded", "failed"]
    reason: str | None
    attempts: int
    usage: dict[str, object] | None
    started_at: datetime
    ended_at: datetime | None
    item_id: UUID | None = None
    sources: dict[str, object] | None = None  # what a system-review run read (None otherwise)

    def is_a(self, verb: str) -> bool:
        """Whether this is a run of the action `verb`: for a question about a run that exists,
        such as "was there a review after this fix?". What a run does is in the entry of its
        action (`assistants/actions/`), never in a comparison of its name (DEC-0028)."""
        return self.verb == verb


@dataclass(frozen=True)
class EvidenceCheck:
    """One evidence marker as a review run checked it (design-evidence §1.4 rule 4):
    `result` is `current` (verified before, unchanged), `verified`, `changed-true` or
    `finding` (`thread_id`, the finding's item). `block_hash` is the hash of the text of the
    block that holds the marker: a verified cite is skipped only while it is the same.
    `checked_at` is the store's time of the insert; None before it."""

    id: UUID
    document_id: UUID
    revision_id: UUID
    run_id: UUID
    evidence: str
    kind: str
    remote: str | None
    commit_cited: str | None
    path: str | None
    lines: tuple[int, int] | None
    record_id: str | None
    commit_checked: str | None
    result: str
    thread_id: UUID | None = None
    block_hash: str | None = None
    checked_at: datetime | None = None


@dataclass(frozen=True)
class QueueEntryRow:
    """One work order in a TDD's work queue. `wave` is None while it waits (`waiting` says why);
    `order` is its place in the queue (stored as `position`). `tier` is None for an integration
    work order; `tier_reason` is the plan's, None when the owner set the tier (`tier_set`)."""

    plan_id: UUID
    plan_revision_id: UUID
    component: str
    work_order: str
    title: str
    wave: int | None
    rank: int
    order: int
    moved: bool
    waiting: Json | None
    needs: Json
    modules: Json
    tier: Literal["small", "standard", "complex"] | None
    tier_reason: str | None
    tier_set: bool


@dataclass(frozen=True)
class QueueRow:
    """A TDD's work queue. `sources` is `{"tdd": <revision id>, "low_level": {<component>:
    <revision id>}, "status": {<component>: <status>}}` at the build; `entries` are in queue
    order: by wave, the waiting ones last."""

    tdd_id: UUID
    built_at: datetime
    built_by: str
    sources: Json
    entries: tuple[QueueEntryRow, ...]


@dataclass(frozen=True)
class NewSuggestion:
    """One suggestion of a run, as `insert_suggestions` stores it (DEC-0020)."""

    id: UUID
    ordinal: int
    reason: str
    changes: list[dict[str, object]]
    read_hashes: dict[str, str]


@dataclass(frozen=True)
class SuggestionRow:
    """One suggestion of an agent run, beside the document (DEC-0020). `changes` are the
    agent's changes as written (labels, not ids), applied together; `read_hashes` is
    {block id: hash} of every block they read. `state` is 'waiting', 'accepted' (then
    `accepted_revision_id` is the revision it made) or 'rejected' (with `state_reason`).
    "Out of date" is derived from `read_hashes`, not stored."""

    id: UUID
    document_id: UUID
    run_id: UUID
    base_revision_id: UUID
    ordinal: int
    reason: str
    changes: list[dict[str, object]]
    read_hashes: dict[str, str]
    state: Literal["waiting", "accepted", "rejected"]
    state_reason: str | None
    accepted_revision_id: UUID | None
    created_at: datetime
    decided_at: datetime | None


def items_snapshot(
    threads: Sequence[ThreadRow], messages: Sequence[ThreadMessageRow]
) -> list[dict[str, object]]:
    """A ratification's record of `threads` (every thread, open or closed, oldest first):
    id, kind, severity, state, block id, state reason, the reason a reopen challenged and
    the bodies of its `messages` in order, so an overrule keeps both sides (DEC-0019). One home for the shape, because the
    service builds it and the store verifies it inside the recording transaction."""
    return [
        {
            "id": str(t.id),
            "kind": t.kind,
            "severity": t.severity,
            "state": t.state,
            "block_id": t.block_id,
            "state_reason": t.state_reason,
            "reopened_reason": t.reopened_reason,
            "replies": [m.body for m in messages if m.thread_id == t.id],
        }
        for t in threads
    ]


class NameTaken(ValueError):
    """A system name, or a repo URL or name, is already used."""


class ScanActive(ValueError):
    """A scan is queued or running: the store refuses a second one, and the removal of the
    repo it belongs to."""


@dataclass(frozen=True)
class SystemRow:
    id: UUID
    name: str
    issues_url: str | None
    created_at: datetime
    state: Literal["confirmed", "planned"] = "confirmed"
    planned_by: UUID | None = None  # the id of the TDD document that planned it


@dataclass(frozen=True)
class RepoRow:
    id: UUID
    name: str
    url: str
    branch: str
    issues_url: str | None
    # the check command (MERIDIAN-151): the owner's confirmed one, and the agent's proposal
    check_command: str | None = None
    check_proposed: dict[str, object] | None = None
    has_ci: bool | None = None
    check_confirmed_at: datetime | None = None
    # the start command (MERIDIAN-293), and when it last changed
    start_command: str | None = None
    start_confirmed_at: datetime | None = None


ModuleKind = Literal["service", "library"]
ModuleState = Literal["proposed", "confirmed", "not_found", "retired", "ignored", "planned"]


@dataclass(frozen=True)
class ScannedModule:
    """One module that a scan found, with its document."""

    key: str  # the module's `dir` in Sextant's modules.json; "." for the repo root
    name: str  # the repo name for ".", else the key
    path: str  # "" for ".", else the key
    inbound: dict[str, int]  # metadata.json: endpoints.inbound, protocol → count
    markdown: str


@dataclass(frozen=True)
class PlannedModule:
    """One module that a ratified TDD plans (MERIDIAN-229)."""

    name: str
    repo_id: UUID | None
    planned_repo: str


@dataclass(frozen=True)
class ModuleRow:
    """A named part of one repo (MERIDIAN-219). `key` is the name the scan gives it (None for a
    module added by hand); `path` is '' when the repo is the module. A module that a TDD planned
    has `planned_by` set, may have no repo, and names the repo it plans in `planned_repo`."""

    id: UUID
    repo_id: UUID | None
    name: str
    key: str | None
    path: str
    kind: ModuleKind | None
    kind_source: Literal["scan", "person"] | None
    scan_kind: ModuleKind | None
    inbound: dict[str, int] | None
    state: ModuleState
    proposed_system_id: UUID | None
    seen_at: datetime | None
    planned_by: UUID | None = None
    planned_repo: str | None = None


@dataclass(frozen=True)
class ScanRow:
    id: UUID
    repo_id: UUID
    state: Literal["queued", "running", "succeeded", "failed"]
    commit: str | None
    sextant_version: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    modules: int | None
    enrich: dict[str, object] | None
    install_error: str | None
    facts: bool = False  # the scan kept module facts (MERIDIAN-219)


@dataclass(frozen=True)
class DocumentInfo:
    """A scanned document without its text; `size` is the byte length of the Markdown."""

    id: UUID
    repo_id: UUID
    scan_id: UUID
    name: str
    size: int
    position: int
    module_id: UUID | None = None


@dataclass(frozen=True)
class DocumentText:
    info: DocumentInfo
    markdown: str
    commit: str
    sextant_version: str
    finished_at: datetime


@dataclass(frozen=True)
class Registered:
    """The names that a design can refer to."""

    systems: frozenset[str]
    modules: frozenset[str]  # confirmed, planned and not found
    repos: frozenset[str]


#: The names in Systems that a design can refer to.
Registry = Callable[[], Awaitable[Registered]]


DomainProposalState = Literal["open", "approved", "replaced"]


@dataclass(frozen=True)
class DomainProposalRow:
    id: UUID
    name: str
    definition: str
    reason: str  # why no existing domain fits
    state: DomainProposalState
    domain: str | None  # the result: the approved name, or the existing domain chosen
    decisions: tuple[UUID, ...]  # Binnacle short-term decision ids, oldest first
    created_at: datetime
    settled_at: datetime | None


type SessionOutcome = Literal["answered", "failed", "stopped"]


@dataclass(frozen=True)
class AgentSessionRow:
    """One opening of an agent session (migrations 0054 and 0055)."""

    id: UUID
    session_id: str
    #: The table has the first two only: an improvement keeps its own sessions in memory.
    run_kind: Literal["document", "development", "improvement", "replay"] | None
    run_id: UUID | None
    verb: str | None
    step: str | None
    backend: str
    model: str
    effort: str | None
    prompts: list[dict[str, object]]
    turns: int
    outcome: SessionOutcome
    reason: str | None
    usage: dict[str, object]
    cost_usd: float | None
    started_at: datetime
    ended_at: datetime
    trace_id: str | None
    declaration: int | None  # the version that it used; None: a row older than migration 0055


class AgentSessionStore(Protocol):
    """The history of agent sessions. A write is one transaction."""

    async def add_agent_session(self, row: AgentSessionRow) -> None: ...

    async def agent_sessions(self, run_id: UUID) -> list[AgentSessionRow]:
        """The sessions of a run, by `started_at`, then `id`."""
        ...


type AppraisalView = Literal["raised", "missed", "round", "not-asked", "later-text"]

#: The values of `need`, `form` and `missed` of an `AppraisalRow`.
APPRAISAL_NEEDS = ("decision", "correction", "nothing", "not-decided")
APPRAISAL_FORMS = (
    "good",
    "wrong-document",
    "question-for-a-correction",
    "wrong-person",
    "no-options",
)
APPRAISAL_MISSED = ("missed", "came-later", "nothing")


@dataclass(frozen=True)
class AppraisalRow:
    """One result of the appraiser (migration 0055)."""

    id: UUID
    document_id: UUID  # the document whose review or draft is judged
    view: AppraisalView
    run_id: UUID | None  # the review run of the round; None: not in a review
    thread_id: UUID | None  # "raised" and "missed" only
    session_id: str  # the appraiser's session: agent_session has its prompts and model
    topic: str
    reason: str
    quote: str  # "" when no document says anything
    need: str | None  # one of `APPRAISAL_NEEDS`
    document: str | None  # the document type where it belongs
    form: str | None  # one of `APPRAISAL_FORMS`
    missed: str | None  # "missed" view: one of `APPRAISAL_MISSED`
    threads: tuple[UUID, ...]  # "not-asked": the items that touch a part of it
    sure: bool
    created_at: datetime
    corrected: dict[str, str] | None = None  # the owner's need, document and form, or missed
    corrected_by: str | None = None
    corrected_at: datetime | None = None


class AppraisalStore(AgentSessionStore, Protocol):
    """The results of the appraiser. A write is one transaction."""

    async def add_appraisals(self, rows: Sequence[AppraisalRow]) -> None:
        """Write one group of rows. A `round` row says that a review run was judged as a
        whole. When the run has one already, the group's round, not-asked and later-text rows
        are left out. A thread that already has a row of the same view is left out."""
        ...

    async def appraisals(self, document_ids: Sequence[UUID]) -> list[AppraisalRow]:
        """The rows of the documents, by `created_at`, then `id`."""
        ...

    async def appraisal(self, appraisal_id: UUID) -> AppraisalRow | None: ...

    async def correct_appraisal(
        self, appraisal_id: UUID, corrected: dict[str, str], actor: str
    ) -> AppraisalRow:
        """Put the owner's correction beside the agent's answers. `LookupError`: unknown id."""
        ...

    async def ratified_documents(self) -> list[UUID]:
        """The documents in the state `ratified`."""
        ...

    async def sessions_by_id(self, session_ids: Sequence[str]) -> dict[str, AgentSessionRow]:
        """The latest row of each session id; an unknown id has no entry."""
        ...


class DomainProposalStore(Protocol):
    """Proposals for new decision domains. Each write is one transaction."""

    async def add_domain_proposal(
        self, *, name: str, definition: str, reason: str, decision_id: UUID
    ) -> DomainProposalRow:
        """Join the open proposal with the same name (any case; its definition and reason stay),
        or open one. A decision that has a proposal in any state gets that proposal back; nothing is added."""
        ...

    async def domain_proposals(
        self, state: DomainProposalState | None = None
    ) -> list[DomainProposalRow]: ...

    async def domain_proposal(self, proposal_id: UUID) -> DomainProposalRow | None: ...

    async def domain_proposals_of(
        self, decision_ids: Sequence[UUID]
    ) -> dict[UUID, DomainProposalRow]:
        """Each decision that is in a proposal, with that proposal; others are absent."""
        ...

    async def settle_domain_proposal(
        self,
        proposal_id: UUID,
        *,
        state: Literal["approved", "replaced"],
        domain: str,
        name: str,
        definition: str,
    ) -> DomainProposalRow | None:
        """Close an open proposal. None when it is not open (or not there)."""
        ...


RelationKind = Literal["new", "replaces", "partially_replaces", "supplements"]


@dataclass(frozen=True)
class ScopeProposal:
    """What the agent proposes for one swept decision."""

    systems: tuple[UUID, ...]
    modules: tuple[UUID, ...]
    relation: RelationKind = "new"
    target: UUID | None = None  # a long-term decision id; None only for "new"
    part: str | None = None  # only for "partially_replaces"
    domain: str | None = None  # the pin pass only (MERIDIAN-234)
    reason: str | None = None  # one sentence; the pin pass only


@dataclass(frozen=True)
class DecisionProposalRow:
    decision_id: UUID  # the short-term id
    proposal: ScopeProposal
    created_at: datetime


class DecisionProposalStore(Protocol):
    """The scope and relation proposal of a swept decision. Each write is one transaction."""

    async def put_decision_proposal(
        self, decision_id: UUID, proposal: ScopeProposal
    ) -> DecisionProposalRow:
        """Keep `proposal` for the decision; a proposal it had before is replaced."""
        ...

    async def decision_proposals_of(
        self, decision_ids: Sequence[UUID]
    ) -> dict[UUID, DecisionProposalRow]:
        """Each decision that has a proposal, with it; others are absent."""
        ...


@dataclass(frozen=True)
class DomainTarget:
    open: bool  # the decision has an open proposal
    proposed: str | None  # the proposed name, open or settled
    domain: str | None  # the settled result; None while open or with no proposal


@dataclass(frozen=True)
class NewDomain:
    name: str
    definition: str
    reason: str


class DecisionDomains(Protocol):
    """What the sweep needs to know about domains."""

    async def known(self) -> list[tuple[str, str]]:
        """(name, definition) of each active domain, by name."""
        ...

    async def propose(self, new: NewDomain, decision_id: UUID) -> None: ...

    async def targets(self, decision_ids: Sequence[UUID]) -> dict[UUID, DomainTarget]: ...


class SystemStore(Protocol):
    """Systems, their repos, scans and scanned documents. Each write is one transaction."""

    async def create_system(self, name: str, issues_url: str | None) -> SystemRow: ...

    async def update_system(
        self, system_id: UUID, name: str, issues_url: str | None
    ) -> SystemRow: ...

    async def delete_system(self, system_id: UUID) -> None: ...

    async def systems(self) -> list[SystemRow]: ...

    async def system(self, system_id: UUID) -> SystemRow | None: ...

    async def add_repo(self, url: str, branch: str, issues_url: str | None, name: str) -> RepoRow:
        """`NameTaken` for a URL or a name that another repo has."""
        ...

    async def update_repo(
        self, repo_id: UUID, url: str, branch: str, issues_url: str | None, name: str
    ) -> RepoRow:
        """`NameTaken` as `add_repo`. A new URL clears the check command, its proposal and the
        start command: they belong to the old repo."""
        ...

    async def propose_check(self, repo_id: UUID, url: str, proposed: dict[str, object]) -> None:
        """Replace the agent's proposal for the repo at `url` (the URL that was scanned). The
        confirmed command stays as it is. A repo that has another URL now is left alone."""
        ...

    async def confirm_check(
        self, repo_id: UUID, command: str, has_ci: bool, start_command: str | None = None
    ) -> RepoRow:
        """The owner's commands, with the time. `start_confirmed_at` moves only when
        `start_command` changes, and is None with no command. `LookupError` for an unknown
        repo."""
        ...

    async def remove_repo(self, repo_id: UUID) -> list[str]:
        """In one transaction: the names of the systems that hold a module of the repo, by name;
        when there is none, the repo is removed. `ScanActive` while the repo has a queued or
        running scan."""
        ...

    async def repos(self) -> list[RepoRow]:
        """Every repo, by name."""
        ...

    async def repo(self, repo_id: UUID) -> RepoRow | None: ...

    async def modules(self, repo_ids: list[UUID]) -> list[ModuleRow]:
        """The modules of the repos, by repo, then name."""
        ...

    async def systems_of_modules(self, module_ids: list[UUID]) -> dict[UUID, list[SystemRow]]:
        """For each module given: its systems by name, `[]` for none."""
        ...

    async def members(self, system_id: UUID) -> list[UUID]:
        """The module ids of the system, by module name."""
        ...

    async def module(self, module_id: UUID) -> ModuleRow | None: ...

    async def insert_module(
        self, repo_id: UUID, name: str, path: str, kind: ModuleKind
    ) -> ModuleRow:
        """A module added by a person: no key, `kind_source` 'person', state `confirmed`.
        `NameTaken` for a name that a confirmed or not-found module has."""
        ...

    async def update_module(
        self,
        module_id: UUID,
        *,
        name: str,
        kind: ModuleKind | None,
        kind_source: Literal["scan", "person"] | None,
        state: ModuleState,
        was: ModuleState,
    ) -> ModuleRow:
        """Set the fields of a module that is in the state `was` (the state its caller read):
        `ValueError` when it is in another state now, `LookupError` when there is none,
        `NameTaken` as `insert_module`."""
        ...

    async def confirm_module(self, module_id: UUID, name: str | None) -> ModuleRow:
        """In one transaction: a `proposed` module becomes `confirmed` (`planned` for a plan
        row; with `name`, None keeps its name) and goes into the system it notes, if that
        system exists; the note is cleared. `ValueError` for another state, `LookupError`,
        `NameTaken` with the name."""
        ...

    async def link_module(self, module_id: UUID, to_module_id: UUID) -> ModuleRow:
        """In one transaction: a `not_found` or `planned` module takes the key, path, inbound,
        scan kind, seen time and documents of a `proposed` module of its repo, and becomes
        `confirmed`; the proposed row is deleted. A kind a person set stays. `ValueError` for a
        wrong state or repo (a module with no repo cannot be linked), `LookupError`."""
        ...

    async def record_plan(
        self,
        ratification_id: UUID,
        planned_by: UUID,
        new_system: str | None,
        system_name: str | None,
        modules: Sequence[PlannedModule],
    ) -> int:
        """In one transaction: when `plan_record` has the ratification, nothing and the stored
        count. Else the system `new_system` (state `planned`; not made when a system has the
        name), each module (state `proposed`, no key, path '', noting the system named
        `system_name`; skipped when a row has its name and is `confirmed`, `not_found` or
        `planned`, or has `planned_by` set), then the `plan_record` row with the number of
        rows made."""
        ...

    async def plan_record(self, ratification_id: UUID) -> int | None:
        """The number of rows that the ratification made; None when Systems has no record."""
        ...

    async def confirm_system(self, system_id: UUID) -> SystemRow:
        """A `planned` system becomes `confirmed`. `LookupError`."""
        ...

    async def set_module_repo(self, module_id: UUID, repo_id: UUID) -> ModuleRow:
        """A plan row with no repo gets the repo. `ValueError("Only a planned module with no
        repo can get a repo")` for another row; `LookupError`."""
        ...

    async def plan_rows(self) -> list[ModuleRow]:
        """The modules with no repo, by name."""
        ...

    async def retire_module(self, module_id: UUID) -> None:
        """In one transaction: a `confirmed` or `not_found` module becomes `retired` and leaves
        every system. `ValueError` for another state, `LookupError`."""
        ...

    async def add_members(self, system_id: UUID, module_ids: list[UUID]) -> None:
        """In one transaction: each module becomes a member of the system (one that is a member
        already stays one). `ValueError("Confirm <name> first")` for a module that is not
        `confirmed` or `not_found`; `LookupError` for an unknown system or module."""
        ...

    async def remove_member(self, system_id: UUID, module_id: UUID) -> None: ...

    async def queue_scans(
        self, repo_ids: list[UUID], sextant_version: str | None = None
    ) -> list[ScanRow]:
        """One `queued` scan for each repo, with the Sextant version it will run with, in one
        transaction. `ScanActive` when any scan is queued or running anywhere (one scan at a
        time)."""
        ...

    async def start_scan(self, scan_id: UUID) -> None: ...

    async def fail_scan(self, scan_id: UUID, error: str, commit: str | None = None) -> None:
        """`commit` is the cloned commit, when the clone worked."""
        ...

    async def finish_scan(
        self,
        scan_id: UUID,
        commit: str,
        sextant_version: str,
        enrich: dict[str, object] | None,
        install_error: str | None,
        modules: list[ScannedModule],
    ) -> None:
        """In one transaction: the scan becomes `succeeded` with `facts`, the repo's modules
        meet `modules` (`merge_modules`; a kind a person set stays) and the repo's documents
        become one for each scanned module, in order."""
        ...

    async def fail_active_scans(self, error: str) -> int: ...

    async def last_scans(
        self, repo_ids: list[UUID]
    ) -> dict[UUID, tuple[ScanRow | None, ScanRow | None]]:
        """For each repo: (the last successful scan, the last scan of any state)."""
        ...

    async def active_scans(self) -> list[ScanRow]: ...

    async def documents(self, repo_ids: list[UUID]) -> list[DocumentInfo]: ...

    async def document(self, doc_id: UUID) -> DocumentText | None: ...


@dataclass(frozen=True)
class TicketLinkRow:
    """The ticket of one work order at one tracker target (`dedupe_key` is unique)."""

    tdd_id: UUID
    plan_id: UUID
    work_order: str
    target: str
    dedupe_key: str
    tracker_host: str
    external_id: str | None
    number: str | None
    url: str | None
    state: Literal["pending", "made", "failed", "moved"]
    error: str | None
    plan_revision_id: UUID | None
    made_at: datetime | None
    removed_noted_at: datetime | None
    blocked_by_done: list[str]
    left_open: bool
    done_at: datetime | None = None  # when it was first read as done; it stays done


class TicketStore(Protocol):
    """The work order -> ticket map and the one-run-per-TDD guard. Each write is one
    transaction."""

    async def ticket_links(self, tdd_id: UUID) -> list[TicketLinkRow]: ...

    async def begin_ticket(
        self, tdd_id: UUID, plan_id: UUID, work_order: str, target: str, tracker_host: str
    ) -> TicketLinkRow:
        """Insert the row `pending` under its dedupe key, or return the row already there (a
        `failed` row is set `pending` again, without its error, for the retry)."""
        ...

    async def ticket_made(
        self, dedupe_key: str, external_id: str, number: str, url: str, plan_revision_id: UUID
    ) -> None: ...

    async def ticket_failed(self, dedupe_key: str, error: str) -> None: ...

    async def ticket_done(self, dedupe_key: str) -> None:
        """Record that the ticket was read as done; the first time stays. A new ticket under the
        key (`ticket_made`) is not done."""
        ...

    async def ticket_blocked(self, dedupe_key: str, need: str) -> None:
        """Record that the link to the ticket of `need` is done."""
        ...

    async def ticket_moved(self, dedupe_key: str, left_open: bool) -> None: ...

    async def ticket_removed_noted(self, dedupe_key: str) -> None: ...

    async def ticket_revision(self, dedupe_key: str, plan_revision_id: UUID) -> None: ...

    async def start_ticket_run(self, tdd_id: UUID) -> bool:
        """False when a run of this TDD is already active."""
        ...

    async def end_ticket_run(self, tdd_id: UUID) -> None: ...

    async def clear_ticket_runs(self) -> int:
        """At `serve` start: no run survives a restart."""
        ...


class DocumentStore(Protocol):
    """Documents, revisions, proposals, threads, ratifications. Each write is one
    transaction; the composites carry spec §4-§6's same-transaction rules.

    Constraint violations surface as the driver's integrity errors (human-only saves and
    ratifications, one live proposal, the PRD brief rule): the services check first, the
    schema is the backstop.
    """

    async def create_document(self, row: NewDocument) -> DocumentRow: ...

    async def get_document(self, document_id: UUID) -> DocumentRow | None: ...

    async def list_documents(self) -> list[DocumentRow]:
        """Every document, newest first."""
        ...

    async def children_of(self, parent_id: UUID) -> list[DocumentRow]:
        """The document's children (a PRD's FRD, an FRD's TDD, a TDD's low-level TDDs), in
        the order they were made."""
        ...

    async def insert_extraction(
        self,
        document: NewDocument,
        revision: NewRevision,
        suggestions: Sequence[NewSuggestion],
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> DocumentRow:
        """An extract run's result, in one transaction under the parent's document lock and
        run lock (`run_id` passes it): insert the child `document`, its first `revision`
        (with the save's review request), `suggestions` on that revision, `threads` (each
        with its first message), and mark the run `succeeded` with `attempts` and `usage`.
        Raises `DocumentNotFound` for an unknown parent, `RunInProgress` while another run
        works on the parent, `ChildExists` when the parent has an FRD, and `ValueError`
        when `run_id` is not running on the parent. Nothing is written on an error."""
        ...

    async def insert_child(self, document: NewDocument, revision: NewRevision) -> DocumentRow:
        """A child created from its parent (no run): insert `document` and its first
        `revision` in one transaction under the parent's document lock. Raises
        `DocumentNotFound` for an unknown parent and `ChildExists` when the parent has its
        child of that type, or its child for item `document.component`. Nothing is written
        on an error."""
        ...

    async def insert_proposal(
        self,
        proposal: NewProposal,
        withdraw_orphans: Sequence[ThreadClose],
        threads: Sequence[tuple[NewThread, NewThreadMessage]] = (),
        reanchors: Sequence[ThreadReanchor] = (),
        *,
        run_id: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
    ) -> ProposalRow:
        """Supersede any live proposal, withdraw `withdraw_orphans`, move `reanchors`, insert
        `proposal`, and insert `threads` (each with its first message) -- all in one
        transaction, so a crash
        never leaves a proposal without the review items that came with it. The pairs are
        passed alongside rather than as a `NewThread` field because a message needs its own
        id and author; `insert_threads`/`add_message` stay for standalone comments.
        An orphan already settled since the closes were computed keeps its settlement.
        With `run_id`, the proposal is that run's result: the run is marked `succeeded`
        with `attempts` and `usage` in the same transaction. Raises `DocumentNotFound`,
        `ThreadNotFound` for an unknown orphan thread, `RunInProgress` while another run
        works on the document, and `ValueError` when `run_id` is not running on it."""
        ...

    async def reject_proposal(
        self, proposal_id: UUID, reason: str, orphan_closes: Sequence[ThreadClose]
    ) -> None:
        """Raises `ProposalNotLive` when the proposal is not live, and `RunInProgress` while
        a run works on the document. An orphan already settled since the closes were
        computed keeps its settlement."""
        ...

    async def live_proposal(self, document_id: UUID) -> ProposalRow | None: ...

    async def get_proposal(self, proposal_id: UUID) -> ProposalRow | None: ...

    async def save_revision(
        self,
        revision: NewRevision,
        saved_proposal_id: UUID | None,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor] = (),
        *,
        required_open: UUID | None = None,
    ) -> RevisionRow:
        """Moves `thread_reanchors` (each with its note), then applies `thread_closes`,
        with the revision and the 'save' review request `revision.review_request_id`
        names. A thread settled meanwhile is not moved and gets no note. Raises `StaleBase` unless `revision.base_seq`
        is the latest seq, `ProposalNotLive` when `saved_proposal_id` is not the live
        proposal, `ProposalPending` when it is None and a proposal is live (the DEC-0012
        lock, checked under the document lock so it is never raced),
        `DocumentNotFound`, `RunInProgress` while a run works on the document, and
        `ThreadNotFound` for an unknown thread close. A thread
        settled since the closes were computed keeps its settlement (it is skipped).
        `required_open`: the example that this save is the answer to. When it is not open under
        the document lock, or a suggestion of an answer run on it waits, `ValueError` before all
        other checks of the save, and nothing is written."""
        ...

    async def attach_revision(
        self, revision: NewRevision, run_id: UUID | None = None
    ) -> RevisionRow:
        """Writes `revision` (Meridian's attach revision: no review request, no thread
        change; design-review-loop §6) under the document lock. Raises `StaleBase` unless
        `revision.base_seq` is the latest seq, `RunInProgress` while a run other than
        `run_id` (the run that makes the write) works on the document."""
        ...

    async def latest_revision(self, document_id: UUID) -> RevisionRow | None: ...

    async def revision(self, document_id: UUID, seq: int) -> RevisionRow | None: ...

    async def revisions(self, document_id: UUID) -> list[RevisionRow]:
        """Every revision of the document, oldest first."""
        ...

    async def used_item_ids(self, document_id: UUID) -> frozenset[str]:
        """Each item id that a revision of the document ever had (the keys of every
        `item_hashes`): a new item never gets one of them again. Empty for a document with
        no revision, and for an unknown document."""
        ...

    async def get_revision(self, revision_id: UUID) -> RevisionRow | None: ...

    async def insert_threads(
        self,
        threads: Sequence[NewThread],
        messages: Sequence[NewThreadMessage] = (),
        run_id: UUID | None = None,
        *,
        succeed_on: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
    ) -> list[ThreadRow]:
        """Insert `threads`, then `messages` (their first messages, if any), in one
        transaction; with `succeed_on`, also mark run `run_id` `succeeded` on that document
        with `attempts` and `usage` (the threads are its result). Raises `RunInProgress`
        while a run other than `run_id` works on a thread's document, and `ValueError` when
        `run_id` is not running on `succeed_on`; nothing is written then."""
        ...

    async def add_message(
        self, message: NewThreadMessage, run_id: UUID | None = None
    ) -> ThreadMessageRow:
        """A reply on a thread. Raises `ThreadNotFound`, and `RunInProgress` while a run
        other than `run_id` works on the thread's document."""
        ...

    async def set_thread_state(
        self,
        thread_id: UUID,
        state: str,
        reason: str | None,
        decided_on: UUID | None,
        review: NewReviewRequest | None = None,
        also: Sequence[tuple[NewThread, NewThreadMessage]] = (),
    ) -> None:
        """Move one thread, and open `review` (a rejection's or deferral's) and insert the
        threads `also` (a `fix_in_child` rejection's finding on the child) in the same
        transaction.
        Raises `ThreadNotFound`, `RunInProgress` while a run works on the thread's
        document or on a document of `also`, and `ValueError` when a closed thread is closed
        again (nothing is written then, `review` and `also` included)."""
        ...

    async def reopen_thread(
        self, evidence: NewThreadMessage, run_id: UUID | None = None
    ) -> ThreadRow:
        """Reopen `evidence.thread_id` once (DEC-0019): only a `rejected` or `deferred`
        thread never reopened before; set `reopened_at`, keep its reason as
        `reopened_reason`, and add `evidence` in the same
        transaction. Raises `ThreadNotFound`, `ValueError` (nothing is written), and
        `RunInProgress` while a run other than `run_id` works on the document."""
        ...

    async def open_threads(self, document_id: UUID) -> list[ThreadRow]: ...

    async def threads(self, document_id: UUID) -> list[ThreadRow]:
        """Every thread of the document, open or closed, oldest first."""
        ...

    async def get_thread(self, thread_id: UUID) -> ThreadRow | None: ...

    async def threads_by_id(self, thread_ids: Sequence[UUID]) -> dict[UUID, ThreadRow]:
        """The threads of these ids; an unknown id has no entry."""
        ...

    async def first_messages(self, thread_ids: Sequence[UUID]) -> dict[UUID, ThreadMessageRow]:
        """The first message of each thread, by thread id: the note of an item."""
        ...

    async def thread_messages(self, document_id: UUID) -> list[ThreadMessageRow]:
        """Every message of every thread of the document, oldest first."""
        ...

    async def record_ratification(
        self, ratification: NewRatification, outbox_payload: Json, *, amendment: bool = False
    ) -> RatificationRow:
        """`amendment` (the document was ratified before this revision, which only adds
        clarifications): a waiting suggestion does not refuse it.

        Inserts the ratification and its `document_ratified` outbox row (occurred_at =
        ratified_at). Raises `StaleRevision` unless the revision is still the latest,
        `LiveProposal` while the document has a live proposal, `SuggestionWaiting` while a
        suggestion waits, `StaleThreads` unless
        `items_snapshot` is `items_snapshot(threads, messages)` as read inside the
        transaction --
        the rows are share-locked until commit, so the snapshot is exactly the threads
        the ratification stands on -- or while a review request of the document is
        incomplete (re-checked under the document lock), `RunInProgress` while a run
        works on the document, and `DocumentNotFound`."""
        ...

    async def ratifications(self, document_id: UUID) -> list[RatificationRow]: ...

    async def review_requests(self, document_id: UUID) -> list[ReviewRequestRow]:
        """Every review request of the document, complete or not, oldest first."""
        ...

    async def request_review(self, review: NewReviewRequest) -> ReviewRequestRow:
        """Open `review` unless a request of its document is open already; then return
        the oldest open one and write nothing. Raises `RunInProgress` while a run works
        on the document."""
        ...

    async def add_review_request(self, review: NewReviewRequest) -> ReviewRequestRow:
        """Open `review` even when other requests of its document are open (a
        `parent_changed` request; journey §7). Raises `RunInProgress` while a run works on
        the document."""
        ...

    async def complete_review(
        self, document_id: UUID, request_id: UUID, completed_by: str
    ) -> ReviewRequestRow:
        """Record the request complete, once, and in the same transaction every other open
        request of the document on the same or an earlier revision requested no later
        than it: a review reads the whole revision, so it answers them too, but not a
        request made while it ran (spec §6). Returns the named request.
        Raises `ReviewRequestNotFound` (no such request on that document),
        `ReviewAlreadyComplete`, and `RunInProgress` while a run works on the document."""
        ...

    async def apply_review(
        self,
        document_id: UUID,
        base_revision_id: UUID,
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        replies: Sequence[NewThreadMessage],
        closes: Sequence[ThreadClose],
        reopens: Sequence[NewThreadMessage],
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
        started_at: datetime,
        completed_by: str,
    ) -> None:
        """A review run's result, in one transaction under the document lock and the run
        lock (`run_id` passes it): insert `threads` (each with its first message) and
        `replies`, apply `closes` and the `reopens` (each its evidence, as `reopen_thread`
        does), complete every open request on `base_revision_id` or an earlier revision
        requested no later than `started_at` (as `completed_by`), and mark the run
        `succeeded` (journey §3, §4). Raises `DocumentNotFound`, `RunInProgress` while
        another run works on the document, `StaleBase` unless `base_revision_id` is the
        latest revision, `ThreadNotFound`, and `ValueError` (a close of a closed thread, an
        illegal reopen, a run not running on it); nothing is written then."""
        ...

    async def start_run(
        self,
        document_id: UUID,
        verb: str,
        base_revision_id: UUID | None,
        item_id: UUID | None = None,
        sources: Mapping[str, object] | None = None,
    ) -> RunRow:
        """Record a `running` run of `verb` on the document (an answer run names its item
        `item_id`; a system-review run stores `sources`), which takes the run lock.
        Raises `RunInProgress` when a run already works on it, and `DocumentNotFound`."""
        ...

    async def succeed_run(
        self, run_id: UUID, document_id: UUID, attempts: int, usage: dict[str, object] | None
    ) -> None:
        """Mark a run `succeeded` when it stores nothing in this store (a decisions run
        records in Binnacle), which releases the lock. Raises `ValueError` when the run is
        not running on the document."""
        ...

    async def fail_run(
        self, run_id: UUID, reason: str, attempts: int, usage: dict[str, object] | None
    ) -> RunRow:
        """Mark a running run `failed` with `reason`, which releases the lock. Raises
        `LookupError` for an unknown run and `ValueError` when it is not running."""
        ...

    async def add_run_usage(self, run_id: UUID, usage: dict[str, object]) -> None:
        """Merge `usage` into an ended run's usage, key by key (a builder run gets its sort
        counts from the review after it). Raises `LookupError` for an unknown run."""
        ...

    async def fail_running_runs(self, reason: str) -> int:
        """Mark every running run `failed` with `reason` (at start: no run survives a
        restart) and return how many there were."""
        ...

    async def get_run(self, run_id: UUID) -> RunRow:
        """Raises `LookupError` for an unknown run."""
        ...

    async def runs_for(self, document_id: UUID) -> list[RunRow]:
        """Every run of the document, newest first."""
        ...

    async def runs_of(self, document_ids: Sequence[UUID]) -> list[RunRow]:
        """Every run of the documents, oldest first."""
        ...

    async def running_runs(self) -> list[RunRow]:
        """The newest run of each document, when it is running."""
        ...

    async def insert_evidence_checks(self, rows: Sequence[EvidenceCheck]) -> None:
        """Store a review run's evidence rows, `checked_at` now."""
        ...

    async def set_explanations(self, rows: Sequence[tuple[UUID, Json]]) -> None:
        """Write each thread's `explanation`, in one transaction (readable-items §3.5)."""
        ...

    async def set_owner_brief(self, revision_id: UUID, brief: Json) -> None:
        """Write the revision's `owner_brief` (owner-brief §3.5)."""
        ...

    async def owner_brief(self, document_id: UUID) -> tuple[int, Json] | None:
        """The seq and the owner brief of the document's newest revision that has one; None
        when none has (owner-brief §3.5)."""
        ...

    async def verified_evidence(
        self, document_id: UUID
    ) -> dict[tuple[str, str | None], str | None]:
        """Each (cite, block hash) of the document that a review run read and found true
        (`verified` or `changed-true`), with the source commit of its latest such row (None:
        Binnacle)."""
        ...

    async def open_evidence_findings(self, document_id: UUID) -> dict[tuple[str, str | None], UUID]:
        """Each (cite, block hash) of the document whose finding row names an item that is
        still open, with that item (the latest such row)."""
        ...

    async def latest_evidence_checks(self, document_id: UUID) -> list[EvidenceCheck]:
        """The rows of the document's latest succeeded review run, by `evidence`; [] when
        that run wrote none (or there is no such run)."""
        ...

    async def replace_queue(
        self, tdd_id: UUID, built_by: str, sources: Json, entries: Sequence[QueueEntryRow]
    ) -> QueueRow:
        """Write the TDD's queue whole, in one transaction: a new `built_at`, every old entry
        gone. Two builds at once leave one of them, never a mix."""
        ...

    async def queue(self, tdd_id: UUID) -> QueueRow | None: ...

    async def save_queue_entries(
        self, tdd_id: UUID, entries: Sequence[QueueEntryRow], built_at: datetime
    ) -> QueueRow:
        """Replace the entries only (a move, a tier); `built_at`, `built_by` and `sources` stay.
        Raises `QueueRebuilt` when the queue's `built_at` is no longer `built_at`."""
        ...

    async def suggestions(self, document_id: UUID) -> list[SuggestionRow]:
        """Every suggestion of the document: waiting ones first, then oldest first and by
        ordinal."""
        ...

    async def get_suggestion(self, suggestion_id: UUID) -> SuggestionRow | None: ...

    async def insert_suggestions(
        self,
        document_id: UUID,
        base_revision_id: UUID,
        suggestions: Sequence[NewSuggestion],
        threads: Sequence[tuple[NewThread, NewThreadMessage]],
        closes: Sequence[ThreadClose] = (),
        replies: Sequence[NewThreadMessage] = (),
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> list[SuggestionRow]:
        """A revise run's result, in one transaction under the document lock and the run
        lock (`run_id` passes it): insert `suggestions` on `base_revision_id`, insert
        `threads` (each with its first message) and `replies`, apply `closes` (a thread
        settled meanwhile keeps its settlement), and mark the run `succeeded` with
        `attempts` and `usage` (journey §2). Returns the suggestions by ordinal. Raises
        `DocumentNotFound`, `RunInProgress` while another run works on the document,
        `StaleBase` unless `base_revision_id` is the latest revision, and `ValueError`
        when `run_id` is not running on it."""
        ...

    async def accept_suggestion(
        self,
        suggestion_id: UUID,
        revision: NewRevision,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor] = (),
    ) -> RevisionRow:
        """Save `revision` as `save_revision` does (the 'save' review request, the moves and
        the closes) and mark the suggestion accepted with it, in one transaction under the
        document lock and the run lock: nothing can happen between the accept and the save
        (DEC-0020). Raises `LookupError` for an unknown suggestion, `ValueError` when it is
        not waiting, `StaleBase` unless `revision.base_seq` is the latest seq, and
        `RunInProgress` while a run works on the document."""
        ...

    async def reject_suggestion(self, suggestion_id: UUID, reason: str) -> None:
        """Mark a waiting suggestion rejected with `reason`. Raises `LookupError` for an
        unknown suggestion, `ValueError` when it is not waiting, and `RunInProgress` while a
        run works on the document."""
        ...
