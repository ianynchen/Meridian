"""Response and request models of the REST surface.

Pydantic models rather than dicts so every shape appears in the OpenAPI document, from
which the portal's TypeScript types are generated (ARCHITECTURE §6).
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
)

from meridian.application.decisions.applies import Applies
from meridian.application.ports import RelationKind
from meridian.application.subjects import Work
from meridian.application.systems.service import RepoState


class RunOut(BaseModel):
    id: UUID
    verb: str
    # The status words of the verb's action: "The agent is <doing>…", "The <noun> failed: …".
    doing: str
    noun: str
    next_follows: bool  # the runner starts the next run by itself: the page keeps polling
    state: str
    reason: str | None
    attempts: int
    started_at: datetime
    ended_at: datetime | None
    result: str | None = None  # a narrow re-check's result line (design-review-loop §4)
    # The review's explain session still runs after the run ended (readable-items §3.5).
    explain_pending: bool = False
    # Its owner brief session too (owner-brief §3.1): the page says a new brief is being written.
    owner_brief_pending: bool = False
    # The review-fix loop starts another run after this one (plan §5.5): the page keeps polling.
    fix_loop_pending: bool = False


class DocumentSummary(BaseModel):
    id: UUID
    doc_type: str
    title: str
    parent_id: UUID | None
    state: str
    running_run: RunOut | None


class DocumentOut(BaseModel):
    id: UUID
    doc_type: str
    type_title: str  # the document type's title in the declaration
    prefix: str
    title: str
    brief_problem: str | None
    brief_proposal: str | None
    parent_id: UUID | None
    created_at: datetime
    updated_at: datetime


class RevisionOut(BaseModel):
    seq: int
    markdown: str


class SuggestionOut(BaseModel):
    id: UUID
    markdown: str


class SaysOut(BaseModel):
    id: str | None  # the item that has the quote; None for a narrative block or an unchecked id
    quote: str


class ExplanationOut(BaseModel):
    """The explain session's four parts of an item (readable-items §3.4)."""

    background: str
    plain: str
    says: list[SaysOut]
    absent: str | None
    effect: str
    # The answers that the item offers; [] for none, and for an explanation made before them.
    choices: list[str] = []


class CiteOut(BaseModel):
    """A block an owner brief statement comes from: this document's or an ancestor's."""

    document_id: UUID
    section_id: str
    block_id: str | None  # None: the section's heading, cited as the whole section


class BriefStatementOut(BaseModel):
    text: str
    cites: list[CiteOut]


class BriefDecisionOut(BaseModel):
    id: str  # a Design Decision of the document or of its follows
    block: CiteOut  # the decision's own block
    background: str
    choice: str
    effect: str
    cites: list[CiteOut]


class OwnerBriefOut(BaseModel):
    """The owner brief of a reviewed revision (owner-brief §3.3, §3.5): a reading aid, not
    part of the document."""

    revision_seq: int  # the revision it was written from
    what: list[BriefStatementOut]
    how: list[BriefStatementOut]
    decisions: list[BriefDecisionOut]
    risks: list[BriefStatementOut]
    not_built: list[BriefStatementOut]


class ExampleOut(BaseModel):
    """The parts of a surprising example of an FRD (MERIDIAN-295)."""

    requirement: str  # REQ-LIB-007
    quote: str
    given: str
    when: str
    then: str
    why: str
    proposal: str
    # an open example that still says what the text gives: False leaves only "Not useful"
    current: bool


class ItemOut(BaseModel):
    id: UUID
    kind: str
    item_class: str | None
    severity: str | None
    block_id: str
    section: str | None  # the title of the section the block is in; None when it is gone
    text: str
    state: str
    reason: str | None
    reopened: bool
    # False for a blocking item of a low-level TDD, a routed blocking item, or an example
    can_defer: bool
    replies: list[str]
    owner_replied: bool  # a human wrote a reply: a question can be accepted (owner ruling B)
    origin: str | None  # the title of the child that raised it here (design-evidence §2)
    explanation: ExplanationOut | None  # None: not explained (readable-items §3.5)
    gates: bool  # its rating refuses ratification while it is open (what-needs-you §3.1)
    reply_authors: list[str]  # the author of each entry of `replies`, in the same order
    created_at: datetime  # the newest accepted "The agent's calls" names the keeper (§3.2)
    raised_by: str | None = None  # "system-review" for a finding of the review of all plans
    example: ExampleOut | None  # None: the item is no surprising example


class BlockOut(BaseModel):
    """`label` is the item id of a structured block, "" for a narrative one."""

    block_id: str
    markdown: str | None
    fields: dict[str, Any] | None
    label: str


class ChoiceOut(BaseModel):
    field: str
    chosen: str
    rejected: str
    reason: str


class RecordFieldOut(BaseModel):
    name: str
    many: bool  # a list sub-field: its cell holds entries joined by ", "


class SectionOut(BaseModel):
    id: str
    title: str
    part: str
    blocks: list[BlockOut]
    list_fields: list[str]  # the names of the item's list (`many`) fields; [] for narrative
    shape_fields: list[str]  # the names of the item's `shape` fields (acceptance criteria)
    item_fields: list[str]  # the declared field names of the item, in order; [] for narrative
    block_fields: list[str]  # the names of the item's `block` fields (parent passage ids)
    # each `records` field of the item -> its sub-fields in order (R2: a table under the item)
    record_fields: dict[str, list[RecordFieldOut]]
    system_filled: bool  # Meridian fills this section; the page offers no Add
    has_details: bool  # the page offers Draft details on the items
    choice: ChoiceOut | None  # the section's choice rule; the page shows its options side by side


class SuggestionViewOut(BaseModel):
    id: UUID
    reason: str
    out_of_date: bool
    changes_markdown: str


class GateOut(BaseModel):
    can_ratify: bool
    reasons: list[str]
    not_checked: list[str]  # what the gate cannot check yet; never stops Ratify


class CoverageOut(BaseModel):
    section: str  # the title of the ancestor section the item is in
    target_id: str
    target_text: str
    claimed_by: list[str]


class ItemPlaceOut(BaseModel):
    """Where an item of a document above lives: its document and its block."""

    document_id: UUID
    block_id: UUID


class PassageOut(BaseModel):
    """One block of the parent's latest ratified revision, which a `block` field can cite."""

    block_id: str
    section: str
    text: str


class ChildOut(BaseModel):
    id: UUID
    title: str
    state: str
    item: str | None  # the parent item a per-item child is started from (its component)


class EvidenceSummaryOut(BaseModel):
    """The latest review run's evidence check (design-evidence §1.4): the source commit it
    checked at (None when it checked more than one source commit, or none), how many
    source commits it checked, and the count of each result."""

    commit: str | None
    sources: int
    checked_at: datetime
    verified: int  # read and found true by this review
    current: int  # verified by an earlier review, unchanged
    changed_true: int
    findings: int


class ResearchVerdictOut(BaseModel):
    subject: str
    verdict: str  # "research" | "skip"
    reason: str


class ResearchCheckOut(BaseModel):
    """The newest research-skip check while the research step waits (research-skip spec)."""

    run_id: UUID
    state: str
    verdicts: list[ResearchVerdictOut]  # none unless the check succeeded
    always: list[str]  # the subjects code always runs
    sources: list[str]  # the sources the check used
    reason: str | None  # why a failed check failed


class ComponentRefOut(BaseModel):
    """A component with its plan: where a link to it goes."""

    id: str
    name: str
    plan_id: UUID | None
    plan_state: str | None


class NeedOut(BaseModel):
    """What work orders need from one other component (`Need`): its work orders that build the
    flows needed, through which operations; or `gap`, why no work order can be named."""

    component: str  # "" when the provider of the operations is not known
    component_name: str  # "" with it
    work_orders: list[str]
    operations: list[str]
    gap: str | None
    plan_id: UUID | None
    plan_state: str | None


class PlanNeedsOut(BaseModel):
    work_orders: dict[str, list[NeedOut]]  # each work order of the plan
    components: list[NeedOut]  # the plan as a whole: per needed component (and gap)
    needed_by: list[ComponentRefOut]  # the components whose work orders need this plan


class ComponentOut(BaseModel):
    id: str
    name: str
    step: int | None  # None: in a cycle, or needs a component that is
    low_level_id: UUID | None
    low_level_state: str | None
    plan_id: UUID | None
    plan_state: str | None
    work_order_count: int
    waiting: int  # open items that wait on the owner, in its low-level TDD and plan
    needs: list[str]  # component ids, in the TDD's order
    needed_by: list[str]


class ProblemOut(BaseModel):
    kind: Literal[
        "cycle",
        "no-low-level",
        "no-plan",
        "plan-not-ratified",
        "not-built",
        "provider-unknown",
        "no-integration-plan",
        "integration-plan-not-ratified",
    ]
    text: str
    document_id: UUID | None  # where to fix it


class IntegrationPlanOut(BaseModel):
    """The TDD's integration plan: counts of its latest revision."""

    id: UUID
    state: str
    scenario_count: int
    work_order_count: int
    waiting_items: int  # open items that wait on the owner
    waiting_suggestions: int  # a run's plan waits for Accept or Reject
    running: bool  # a run of the plan is running


class NotReadyOut(BaseModel):
    component: str
    name: str
    reason: Literal["no low-level TDD", "no plan", "the plan is not ratified"]


class IntegrationReadyOut(BaseModel):
    """The integration plan's start rule (`DraftRunner.integration_refusal`): `ready` when it
    gives no reason."""

    ready: bool
    not_ready: list[NotReadyOut]  # the TDD's order
    reason: str | None  # the rule's text when not ready


class ReadyOut(BaseModel):
    """The review of all plans' start rule (`DraftRunner.system_review_refusal`); the counts are
    what a run would read now."""

    ready: bool
    reason: str | None
    dependencies: int
    scenarios: int


class DocRefOut(BaseModel):
    id: UUID
    name: str
    document_type: str


class PlanFindingOut(BaseModel):
    """An item that the review of all plans raised, with its home document and block."""

    document_id: UUID
    document_name: str
    document_type: str
    document_state: str
    block_id: str
    item: str | None  # the item's id; None when the block is gone
    rating: str | None
    gates: bool  # its rating refuses ratification while it is open
    note: str
    state: str  # the thread's state: open, accepted, rejected, ...
    reason: str | None


class SystemReviewOut(BaseModel):
    """The integration plan's review of all plans. `state` is none, running, done, out-of-date
    or failed; a failed state still fills the last succeeded review's fields."""

    state: Literal["none", "running", "done", "out-of-date", "failed"]
    reviewed_at: datetime | None
    dependencies: int
    scenarios: int
    open: list[PlanFindingOut]
    closed: list[PlanFindingOut]
    changed: list[DocRefOut]  # the documents that changed after the last review
    failed_reason: str | None


class ComponentsOut(BaseModel):
    components: list[ComponentOut]  # the TDD's order
    edges: list[list[str]]  # [needer, needed]
    cycles: list[list[str]]
    problems: list[ProblemOut]  # cycles first; the integration plan's line last
    integration_plan: IntegrationPlanOut | None  # None: not written
    integration_ready: IntegrationReadyOut
    system_review: SystemReviewOut | None  # None: no integration plan
    system_review_ready: ReadyOut


class QueueEntryOut(BaseModel):
    plan_id: UUID
    work_order: str
    title: str
    component: str
    component_name: str
    needs: list[str]  # work order ids; `COMP/WO` when the work order is of another component
    moved: bool
    earlier: str | None  # why it cannot move one wave earlier; None: it can
    later: str | None
    tier: Literal["small", "standard", "complex"] | None  # None: an integration work order
    tier_reason: str | None  # the plan's reason; None when the owner set the tier
    tier_set: bool  # set by the owner


class WaveOut(BaseModel):
    wave: int
    entries: list[QueueEntryOut]


class WaitingGroupOut(BaseModel):
    """The work orders of `component` that wait for one cause (`subject`)."""

    component: str
    component_name: str
    kind: str  # the `Waiting` kinds
    subject: str
    subject_name: str  # `wait-not-queued`: the wait in words, "<WO> of the <name>, which ..."
    provider_name: str  # a gap: the component that must build the flow ("" when not known);
    # `wait-not-queued`: the wait's component
    document_id: UUID | None  # where to fix it
    work_orders: list[str]


class NotInQueueOut(BaseModel):
    component: str
    name: str
    reason: Literal[
        "no-low-level",
        "low-level-not-ratified",
        "no-plan",
        "plan-not-ratified",
        "no integration plan",
        "the integration plan is not ratified",
    ]
    document_id: UUID | None  # where to fix it


class QueueOut(BaseModel):
    built_at: datetime
    built_by: str
    plans: list[ComponentRefOut]  # the queued components, in the TDD's order
    not_in_queue: list[NotInQueueOut]
    waves: list[WaveOut]
    waiting: list[WaitingGroupOut]
    notices: list[str]  # what changed after the build
    notes: list[str]  # what the rebuild changed (empty on a read)


class QueuePreviewOut(BaseModel):
    """What a build would read now, from the TDD's latest ratified revision."""

    components: int  # the TDD's components
    not_in_queue: list[NotInQueueOut]


class MoveIn(BaseModel):
    plan_id: UUID
    work_order: str
    direction: Literal["earlier", "later"]


class TierIn(BaseModel):
    plan_id: UUID
    work_order: str
    tier: Literal["small", "standard", "complex"]


class WaitOut(BaseModel):
    id: str  # a work order of a component plan
    plan_id: UUID | None  # its component's plan; None: the component has none


class WaitsOut(BaseModel):
    """The waits of an integration work order on one component."""

    component: str  # "" when no low-level TDD has the wait's prefix
    name: str
    work_orders: list[WaitOut]


class IntegrationOut(BaseModel):
    waits: dict[str, list[WaitsOut]]  # each integration work order: by component, TDD order
    proven_elsewhere: dict[str, str]  # a criterion -> the component that proves it elsewhere
    names: dict[str, str]  # a key flow or a component of the TDD -> its name (the page shows it)


class DocumentDetail(BaseModel):
    document: DocumentOut
    state: str
    revision: RevisionOut | None
    suggestion: SuggestionOut | None
    sections: list[SectionOut]
    suggestions: list[SuggestionViewOut]
    items: list[ItemOut]
    gate: GateOut
    run: RunOut | None
    parent_id: UUID | None
    children: list[ChildOut]  # oldest first
    can_extract: bool
    parent_type: str | None
    child_type: str | None  # the declared child type, whether or not the child exists
    can_start_child: bool  # False for a per-item child type: see can_start_items
    child_item_section: str | None  # the section a per-item child is started from
    can_start_items: bool  # ratified, idle, a per-item child type
    unclaimed: list[str]  # the parent items no child takes
    sources: list[str]  # names only, never paths
    describable: bool  # the type has the Current Architecture section
    can_describe: bool
    can_research: bool  # a draft PRD or TDD, and no run working
    can_skip_research: bool  # as can_research, and a subject has no claim or skip yet
    research_wait: str | None  # why the options or the first draft wait for the research
    can_draft: bool  # a first draft can start: no run, no suggestion, no content but research
    can_options: bool  # a choice section with no chosen item, a revision, no run working
    can_design: bool  # one chosen option, no Design Summary item, a revision, no run working
    can_design_details: bool  # a Design Summary item, no pending decision, a revision, idle
    can_low_level_design: bool  # a child item, no Integration Scenarios item, a revision, idle
    can_plan: bool  # a type with work orders, no work order, idle; a component plan: no open
    # question
    can_record_decisions: bool  # ratified, something not yet in Binnacle, idle
    decisions_notice: str | None  # "Ratify is not finished" while decisions are not recorded
    coverage: list[CoverageOut]
    parent_passages: list[PassageOut]  # in document order; [] for a document without a parent
    item_places: dict[str, ItemPlaceOut]  # each item id of every document above, nearest wins
    parent_notice: str | None  # the gate reason while a document above is draft
    evidence_summary: EvidenceSummaryOut | None  # None: no review checked evidence yet
    owner_brief: OwnerBriefOut | None  # the newest revision's that has one; None: none has
    research_check: ResearchCheckOut | None  # `assisted` mode only, while the research waits
    examples_failed: str | None  # why the last good review could not make its examples
    needs: PlanNeedsOut | None  # a plan only: what it needs from other components
    integration: IntegrationOut | None  # an integration plan only


class StartChildIn(BaseModel):
    item: str


class NewItemIn(BaseModel):
    fields: dict[str, Any]
    base_seq: int


class NewDocumentIn(BaseModel):
    title: str
    prefix: str
    brief_problem: str
    brief_proposal: str
    sources: list[str] = []  # the sources that the research reads (research.md §4.7)
    # the owner's reason to skip the research; with it the draft starts at once
    skip_research: str | None = None
    # the system of the new project: an existing one, a new one, or neither
    system_id: UUID | None = None
    new_system: str | None = None


class SystemChoiceIn(BaseModel):
    system_id: UUID | None  # None: not known yet


class NeedIn(BaseModel):
    project_id: UUID


class MarkIn(BaseModel):
    mark: Literal["done", "stopped"]


class PlaceOut(BaseModel):
    """A text of a project, and what it links to."""

    text: str
    document_id: UUID | None
    tdd_id: UUID | None  # the Plans page of this TDD
    work_order: str | None
    count: int  # in `waits`: the open items of the document, or 1 for a work order; else 0
    # of `ready`: a step that the owner takes, or why nothing can start; of `where`: the line of
    # the work orders done
    kind: Literal["step", "reason", "count"] | None
    tag: str | None  # the state of a work order
    repo: str | None  # the repo of a work order


class StageOut(BaseModel):
    label: str
    state: Literal["ok", "work", "none"]
    text: str


class ProjectSystemOut(BaseModel):
    id: UUID | None
    name: str | None
    source: Literal["tdd", "chosen", "none"]
    missing: str | None  # the system that the ratified TDD names, when Systems does not have it


ProjectState = Literal["done", "stopped", "in_progress", "not_started"]


class NeededOut(BaseModel):
    id: UUID
    title: str
    state: ProjectState
    not_complete: str | None  # why it is not complete: "4 of 7 work orders are done"


class ProjectRefOut(BaseModel):
    id: UUID
    title: str


class MarkOut(BaseModel):
    kind: Literal["done", "stopped"]
    by: str
    at: datetime


class ComponentOrdersOut(BaseModel):
    id: str  # of the TDD's component, or "integration"
    state: Literal["ok", "work", "none"]
    done: int
    orders: int


class ProjectOut(BaseModel):
    id: UUID
    title: str
    state: ProjectState
    system: ProjectSystemOut
    stages: list[StageOut]
    where: list[PlaceOut]
    more: int  # the work orders that `where` leaves out
    waits: list[PlaceOut]  # each document and work order that waits on the owner
    waiting: int  # the open items of these documents, and these work orders
    ready: PlaceOut | None  # the next step, which only the owner can start
    agent_working: bool
    paused: bool  # the development began and is paused
    orders_done: int
    orders: int
    by_component: list[ComponentOrdersOut]
    needs: list[NeededOut]
    needed_by: list[ProjectRefOut]
    mark: MarkOut | None
    error: str | None  # the progress could not be read: only the state of a mark is true


class ProjectCountsOut(BaseModel):
    done: int
    in_progress: int
    not_started: int
    stopped: int
    waits: int
    ready: int


class ProjectsOut(BaseModel):
    counts: ProjectCountsOut
    projects: list[ProjectOut]  # in the order of the page


class Created(BaseModel):
    document_id: UUID
    run: RunOut


class DescribeIn(BaseModel):
    sources: list[str]


class ResearchIn(BaseModel):
    sources: list[str]  # the names of the sources that the sessions read; none: no source
    subjects: list[str] | None = None  # None: each subject of the document type


class ResearchChoiceIn(BaseModel):
    """The owner's choice after the check in the `assisted` mode (research-skip spec)."""

    subjects: list[str]  # the ticked subjects; code adds the subjects it always runs
    sources: list[str]
    reason: str | None = None  # needed to skip a subject the agent said to research


class Started(BaseModel):
    run: RunOut


class AcceptItemIn(BaseModel):
    """The accept of the list "The agent's calls" of a plan: the numbers of the calls that
    the owner keeps (the page's check boxes). None keeps each call."""

    calls: list[int] | None = None


class AcceptIn(BaseModel):
    suggestion_id: UUID


class Accepted(BaseModel):
    revision_seq: int


class RejectIn(BaseModel):
    reason: str


class RejectItemIn(BaseModel):
    reason: str
    # The parent is right, so the child changes: the finding is raised on the child.
    fix_in_child: bool = False


class FindingOut(BaseModel):
    code: str
    section: str | None
    item: str | None
    field: str | None
    message: str


class ErrorOut(BaseModel):
    """Every error body: a message, and the check findings of a refused submission."""

    detail: str
    findings: list[FindingOut] | None = None


class BlockEditIn(BaseModel):
    markdown: str | None = None
    fields: dict[str, Any] | None = None
    base_seq: int


class ReviseIn(BaseModel):
    note: str


class ReviewIn(BaseModel):
    full: bool = False  # the owner's Full review (design-review-loop §4)


class ReasonIn(BaseModel):
    reason: str


class DeclineIn(BaseModel):
    reason: str = Field(min_length=1)


class ReplyIn(BaseModel):
    body: str


class CommentIn(BaseModel):
    body: str


class RatifyIn(BaseModel):
    revision_seq: int


class Ratified(BaseModel):
    ratification_id: UUID
    decisions_run_id: UUID | None  # the run that records the decisions; null when none started


class DecisionOut(BaseModel):
    decision_id: UUID
    item: str
    outcome: str
    scenario: str
    status: str  # waiting | promoted | declined
    domain: str
    proposed_domain: str | None  # the name an open or settled proposal gives the decision
    domain_open: (
        bool  # a proposal waits: decline answers 409, and so does the promotion (WaitingOut)
    )


# -- the decisions that wait and their promotion (MERIDIAN-231): the fields of the core's views


class ScopeEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: Literal["system", "module", "everything"]
    name: str
    confirmed: bool


class RelationTargetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str
    applies: list[ScopeEntryOut]
    readers: list[Work]


class ProposalViewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    applies: list[ScopeEntryOut]
    relation: RelationKind
    target: RelationTargetOut | None
    part: str | None


class WaitingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    decision_id: UUID
    item: str
    outcome: str
    scenario: str
    document_id: UUID
    document: str  # its title
    domain: str
    proposed_domain: str | None
    domain_open: bool  # a proposal waits: the promotion answers 409
    proposal: ProposalViewOut | None
    # a PRD or FRD decision whose project has no ratified TDD: promotion answers 422
    waits_for_design: bool


class AppliesIn(BaseModel):
    """What a decision applies to, and who reads it."""

    systems: list[UUID] = []
    modules: list[UUID] = []
    everything: bool = False
    readers: list[Work]  # no default: a missing field must not widen a "design only" decision

    def applies(self) -> Applies:
        return Applies(
            frozenset(self.systems),
            frozenset(self.modules),
            self.everything,
            frozenset(self.readers),
        )


class PromotionIn(AppliesIn):
    domain: str
    relation: RelationKind = "new"
    target: UUID | None = None
    part: str | None = None


class PromotedOut(BaseModel):
    decision_id: UUID  # the long-term decision


# -- the promoted decisions, the page of one decision, the change of scope (MERIDIAN-232)


class PromotedRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    decision_id: UUID
    outcome: str
    domain: str
    applies: list[ScopeEntryOut]
    readers: list[Work]
    recorded_at: datetime


class PinProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    applies: list[ScopeEntryOut]  # empty: the agent found nothing that the decision is about
    domain: str
    proposed_domain: str | None
    domain_open: bool
    reason: str


class UnpinnedRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str
    source: str
    hints: list[str]  # "kind:identifier" of its subject references that are not a system or module
    proposal: PinProposalOut | None  # None: the pass did not reach it yet


class PassStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    state: Literal["idle", "running"]
    left: int  # decisions with no proposal yet
    error: str | None  # the last failed batch, in plain words


class UnpinnedOut(BaseModel):
    rows: list[UnpinnedRowOut]
    pass_: PassStateOut = Field(alias="pass")


class RelationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: Literal[
        "replaces",
        "replaced_by",
        "replaces_in_part",
        "replaced_in_part_by",
        "supplements",
        "supplemented_by",
    ]
    decision_id: UUID
    outcome: str
    applies: list[ScopeEntryOut]
    readers: list[Work]
    state: str
    part: str | None


class OptionOut(BaseModel):
    option: str
    why_not: str


class DiscardedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    at: datetime
    reason: str


class DecisionPageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    decision_id: UUID
    outcome: str
    scenario: str
    reasoning: str
    options: list[OptionOut]
    consequences: str | None
    domain: str
    state: str
    in_force: bool  # long-term and current: "Change what it applies to" shows
    recorded_at: datetime
    applies: list[ScopeEntryOut]
    readers: list[Work]
    document_id: UUID | None
    document: str  # its title, "" when none
    item: str  # "" when none
    relations: list[RelationOut]
    discarded: DiscardedOut | None


class DiscardIn(BaseModel):
    reason: str


class DeferralOut(BaseModel):
    """A difference from a decision that a person permits, until it is closed."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    module: ScopeEntryOut | None  # of the work order; null when none resolves
    path: str
    line: int
    difference: str
    reason: str
    tdd_id: UUID  # with `work_order`: the page of the work order whose review found it
    work_order: str
    title: str
    deferred_at: datetime


class ScopeIn(AppliesIn):
    domain: str | None = None  # None keeps the decision's domain


class DecisionIn(AppliesIn):
    """A new decision that a person writes, with no relation to another."""

    outcome: str
    scenario: str
    reasoning: str
    domain: str


class RevisionIn(AppliesIn):
    """A new decision about one in force; the default takes the old one out of force."""

    outcome: str
    scenario: str
    reasoning: str
    relation: Literal["replaces", "partially_replaces", "supplements"] = "replaces"
    part: str | None = None  # of a partial replacement
    domain: str


# -- systems (MERIDIAN-139): the service's views, mapped; the texts come from the service


class SystemIn(BaseModel):
    name: str
    issues_url: str | None = None


class DocRef(BaseModel):
    id: UUID
    title: str


def _doc_ref(value: object, info: ValidationInfo) -> object:
    """A document id becomes its `DocRef` from the validation context (`{"docs": {id: DocRef}}`);
    an id that is not there (the document does not exist) becomes None."""
    if isinstance(value, UUID):
        return ((info.context or {}).get("docs") or {}).get(value)
    return value


PlannedBy = Annotated[DocRef | None, BeforeValidator(_doc_ref)]


class SystemOut(BaseModel):
    id: UUID
    name: str
    issues_url: str | None
    created_at: datetime
    state: Literal["confirmed", "planned"] = "confirmed"
    planned_by: PlannedBy = None  # the document that planned it


class RepoIn(BaseModel):
    name: str | None = None  # null: the URL's last part on add, the current name on change
    url: str
    branch: str = "main"
    issues_url: str | None = None  # null: no issues link


class RepoRowOut(BaseModel):
    id: UUID
    name: str
    url: str
    branch: str
    issues_url: str | None
    check_command: str | None  # the one the owner confirmed
    check_proposed: dict[str, object] | None  # the agent's: command, has_ci, why, unsure | error
    has_ci: bool | None
    check_confirmed_at: datetime | None
    start_command: str | None  # confirmed with the check command; None: no start check


class CheckIn(BaseModel):
    command: str  # one line
    has_ci: bool
    start_command: str | None = None  # one line; None clears the stored one


class TagOut(BaseModel):
    kind: Literal["ok", "work", "you", "none"]
    text: str
    why: str | None


class ScanOut(BaseModel):
    state: Literal["queued", "running", "succeeded", "failed"]
    commit: str | None
    sextant_version: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class SystemDocumentInfoOut(BaseModel):
    id: UUID
    name: str
    size: int  # bytes of the Markdown


class CheckOut(BaseModel):
    state: Literal["confirmed", "to confirm", "not set", "proposing"]
    tag: TagOut
    other: bool  # the confirmed command differs from the proposed one
    proposing: bool  # the agent turn of the last scan runs: the page reads on
    start_other: bool  # the last scan proposes a start command that is not the present one


class RepoOut(RepoRowOut):
    main_now: str | None
    read_error: str | None
    need: str | None  # why the repo needs a scan
    state: RepoState
    tag: TagOut
    last_ok: ScanOut | None
    last: ScanOut | None
    documents: list[SystemDocumentInfoOut]
    install_error: str | None
    enrich: str | None
    nothing_read: str | None
    documents_from: str | None  # the short commit of the documents when main is newer
    check: CheckOut


class ScanButtonOut(BaseModel):
    on: bool
    why: str | None


class ReposOut(BaseModel):
    repos: list[RepoOut]
    sextant_version: str | None
    scan_button: ScanButtonOut


class ModuleOut(BaseModel):
    id: UUID
    repo_id: UUID | None  # None: a planned module with no repo
    name: str
    key: str | None
    path: str
    kind: Literal["service", "library"] | None
    kind_source: Literal["scan", "person"] | None
    scan_kind: Literal["service", "library"] | None
    inbound: dict[str, int] | None
    state: Literal["proposed", "confirmed", "not_found", "retired", "ignored", "planned"]
    planned_repo: str | None = None  # the repo that a TDD names for a plan row
    planned_by: PlannedBy = None


class NamedOut(BaseModel):
    id: UUID
    name: str


class SystemRefOut(NamedOut):
    state: Literal["confirmed", "planned"]


class RepoLinkOut(NamedOut):
    url: str


class ModuleViewOut(BaseModel):
    module: ModuleOut
    kind_why: str
    tag: TagOut
    systems: list[SystemRefOut]
    acts: list[Literal["give_repo", "edit", "confirm", "ignore", "link", "retire"]]
    proposed_system: SystemRefOut | None  # the system a confirm puts it into


class RepoModulesOut(BaseModel):
    repo: RepoLinkOut | None
    scanned_at: datetime | None  # the last good scan
    commit: str | None
    modules: list[ModuleViewOut]


class MemberOut(BaseModel):
    module: ModuleOut
    repo: NamedOut | None
    also_in: list[SystemRefOut]


class AddableOut(BaseModel):
    module: ModuleOut
    repo: NamedOut


class SystemOverviewOut(BaseModel):
    system: SystemOut
    members: list[MemberOut]
    tags: list[TagOut]
    planned_modules: list[str] = []


class SystemProjectOut(BaseModel):
    id: UUID
    title: str
    state: ProjectState


class SystemDetailOut(BaseModel):
    system: SystemOut
    members: list[MemberOut]
    addable: list[AddableOut]
    add_why: str | None  # why no module can be added; None when one can
    projects: list[SystemProjectOut]


class ModulesIn(BaseModel):
    module_ids: list[UUID]


class ModuleAddIn(BaseModel):
    repo_id: UUID
    name: str
    path: str
    kind: Literal["service", "library"]


class ModuleEditIn(BaseModel):
    name: str
    kind: Literal["service", "library"] | None  # null: the kind of the scan


class ModuleConfirmIn(BaseModel):
    name: str | None = None


class ModuleLinkIn(BaseModel):
    to: UUID


class ModuleRepoIn(BaseModel):
    repo_id: UUID


class PlacementOut(BaseModel):
    state: Literal["none", "waiting", "done"]  # none: not ratified, or no placement in the type
    error: str | None  # the last failed try, in state waiting
    entries: int  # planned entries made, in state done


class ScanQueuedOut(BaseModel):
    queued: list[str]  # the repo URLs, in scan order


class WaveTicketOut(BaseModel):
    """A wave work order with a target, and its ticket there (`state` None: none yet)."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    target: str  # "GitHub acme/orders", "Plane BILL"
    state: Literal["pending", "made", "failed", "moved"] | None
    number: str | None
    url: str | None
    error: str | None
    left_open: bool  # an old ticket stayed open when the work order moved; it is at `old_url`
    old_url: str | None
    ticket_name: str | None  # "acme/orders#41", "Plane BILL-7"; None with no number


class SkippedOrderOut(BaseModel):
    plan_id: UUID
    component: str
    work_order: str
    title: str
    reason: str


class TargetCountOut(BaseModel):
    name: str
    count: int  # the tickets a press would make there


class TicketsOut(BaseModel):
    tickets: list[WaveTicketOut]
    skipped: list[SkippedOrderOut]
    counts: list[TargetCountOut]
    running: bool
    off_reason: str | None  # why "Make tickets" is off


class ButtonOut(BaseModel):
    on: bool
    why: str | None  # why the press is off


class StartButtonOut(BaseModel):
    wave: int | None  # the lowest wave that holds; None when none does
    on: bool
    why: str | None


class DevelopmentRunOut(BaseModel):
    """A work order of a wave, or a run that is outside the queue now, with its newest run."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    wave: int | None
    run_id: UUID | None
    state: (
        Literal[
            "waiting",
            "coding",
            "coded",
            "review",
            "fixing",
            "gate",
            "pr_open",
            "pr_review",
            "pr_brief",
            "pr_decisions",
            "stopped",
            "failed",
            "interrupted",
            "merged",
            "closed",
        ]
        | None
    )
    tag: TagOut
    again: ButtonOut | None  # for a stopped, failed or interrupted run
    gap_document_id: UUID | None
    gap_thread_id: UUID | None
    started_at: datetime | None  # of a coding run: the start of its session (the page's minutes)
    commits: int  # of a coding run
    pr_url: str | None = None  # of a pr_open run
    skip_check: bool  # "Start without the check" shows; `again` says on or off


class WarnedOut(BaseModel):
    """The line is the title, then the text: "Payment API" + "is not complete: ..."."""

    id: UUID
    title: str
    text: str


class StartCheckOut(BaseModel):
    """The last start check of a repo: the app of the repo is started on its branch."""

    repo_id: UUID
    repo: str
    state: Literal["due", "waiting", "running", "passed", "red", "skipped", "interrupted"]
    text: str  # the line of the Plans page
    check_id: UUID | None  # None: `due`, Meridian makes a new one
    output: str
    ended_at: datetime | None
    branch: str


class DevelopmentOut(BaseModel):
    start: StartButtonOut
    started_from: int | None  # the wave of the first start; None: not started
    paused: bool
    running: int  # the coding runs of all TDDs: the slots are shared
    waiting: int
    parallel: int
    runs: list[DevelopmentRunOut]
    # while `start` is on: each project that this one needs and that is not complete
    needs: list[WarnedOut] = []
    starts: list[StartCheckOut]


class StartIn(BaseModel):
    wave: int


class AgainIn(BaseModel):
    skip_check: bool = False  # only for a run that failed on the check command of its base


class HistoryOut(BaseModel):
    at: datetime
    actor: str
    kind: str
    sha: str | None
    text: str  # the commit, the evidence, "kept|accepted — <reason>"; empty for the finding


class ProofFileOut(BaseModel):
    path: str
    text: str


class ProofOut(BaseModel):
    """The run that proves a finding. The command and the files are exact."""

    command: str
    files: list[ProofFileOut]  # written before the command
    line: str  # the line of `output` that shows the wrong result
    expected: str
    exit: int | None  # None: stopped at its time limit
    output: str  # at most 40 lines around `line`


class WorkFindingOut(BaseModel):
    id: UUID
    stage: Literal["pre_pr", "pr"]
    severity: Literal["important", "nit", "pre_existing"]
    source: str
    state: Literal[
        "open",
        "fixed",
        "disputed",
        "dispute_accepted",
        "dispute_rejected",
        "overruled",
        "dropped",
        "deferred",
    ]
    path: str | None
    line: int | None
    quote: str | None
    scenario: str
    open: bool
    history: list[HistoryOut]
    proof: ProofOut | None  # None: not proven by a run
    proof_refused: str | None  # why the proof did not pass the check
    handed_over: str | None  # why an agent of an integration run gave it to the other one


class BreakOut(BaseModel):
    """A change of the code that the system test of `scenario` must find."""

    scenario: str
    path: str
    old: str
    new: str
    why: str
    result: Literal["found", "not_found", "not_tried"] | None  # None: no result yet


class EventOut(BaseModel):
    at: datetime
    actor: str
    kind: str
    sha: str | None
    detail: dict[str, Any]


class WalkLinkOut(BaseModel):
    path: str
    group: str
    sentence: str
    added: int
    removed: int
    href: str | None  # the PR's file view; None with no PR


class BriefOut(BaseModel):
    sha: str
    overview: str
    tests: str
    security: str
    effort: int
    effort_why: str
    walk: list[WalkLinkOut]


class ActionsOut(BaseModel):
    """The buttons of the PR; null: not shown."""

    merge: ButtonOut | None
    note: ButtonOut | None
    close: ButtonOut | None
    retry: str | None  # the label of the button that asks for one more round


class DecisionResultOut(BaseModel):
    decision_id: UUID
    outcome: str
    applies: list[ScopeEntryOut]
    result: Literal["obeyed", "not_obeyed", "deferred", "not_checked"]


class DecisionFindingOut(BaseModel):
    """A finding against a decision that is not closed."""

    id: UUID
    decision_id: UUID
    outcome: str
    applies: list[ScopeEntryOut]
    path: str | None
    line: int | None
    scenario: str
    dispute: str | None
    answer: str | None  # the reviewer's, to the dispute
    waits: bool  # for the person; else the agent acts first
    handed_over: str | None  # as in `WorkFindingOut`


class DecisionsOut(BaseModel):
    """The section "Decisions": the change against the promoted decisions."""

    checked: int
    results: list[DecisionResultOut]  # of the decisions that the change touches
    findings: list[DecisionFindingOut]
    others: int  # checked, and not touched by the change
    failed: str | None  # why the last check on the head gave no answer: "Check again" is offered
    acts: ButtonOut  # send back and defer
    check_again: ButtonOut


class OutsideProblemOut(BaseModel):
    """A problem outside the task, with the owner's decision on it."""

    id: UUID  # of its first finding
    path: str | None
    line: int | None
    scenario: str
    why: str
    sources: list[str]
    proof: ProofOut | None
    proof_refused: str | None
    state: Literal["open", "ticket", "dropped"]
    ticket_number: str | None
    ticket_url: str | None
    error: str | None  # of the last press, when it failed


class WorkOrderOut(BaseModel):
    """One run of a work order: the work order page's read."""

    run_id: UUID
    plan_id: UUID
    work_order: str
    title: str
    state: Literal[
        "waiting", "coding", "coded", "review", "fixing", "gate", "pr_open", "pr_review",
        "pr_brief", "pr_decisions", "stopped", "failed", "interrupted", "merged", "closed",
    ]  # fmt: skip
    tag: TagOut
    repo: str
    branch: str
    pr_url: str | None
    pr_number: int | None
    head_sha: str | None
    base_sha: str | None
    ci: str | None  # the result on the head
    tier_start: Literal["small", "standard", "complex"]
    tier_now: Literal["small", "standard", "complex"]
    model_start: str | None
    model_now: str | None
    rounds_pre: int
    rounds_post: int
    cap: int
    verdict: Literal["checking", "passes", "has_issues"] | None
    verdict_sha: str | None
    verdict_reasons: list[dict[str, str]]
    brief: BriefOut | None
    brief_due: bool
    brief_failed: str | None
    findings: list[WorkFindingOut]
    problems: list[OutsideProblemOut]
    ticket_off: str | None  # why no problem can get a ticket; null: the button is on
    unchecked: dict[str, list[str]]  # by lens, of the last review
    calls: list[str]
    breaks: list[BreakOut] | None  # of an integration run; null: a component run
    gate: dict[str, Any] | None
    gate_sha: str | None
    events: list[EventOut]  # newest first
    actions: ActionsOut
    ticket_number: str | None  # as the tracker shows it: "#42", "BILL-7"
    ticket_url: str | None
    ticket_error: str | None  # of the end of the run: the ticket was not updated
    decisions: DecisionsOut | None  # null: no check ran; its findings are not in `findings`
    changed: int | None  # the plan's latest ratified revision, when the work order differs there


class MergeIn(BaseModel):
    sha: str  # the head that the page showed
    overrule: bool = False  # the owner saw the open issues and merges with them


class NoteIn(BaseModel):
    text: str


class CloseIn(BaseModel):
    reason: str


class DeferIn(BaseModel):
    reason: str


class SystemDocumentOut(BaseModel):
    name: str
    markdown: str
    commit: str
    sextant_version: str
    scanned_at: datetime
    repo_url: str
    repo_name: str
    branch: str


# -- decision domains (MERIDIAN-220)


class DomainOut(BaseModel):
    name: str
    definition: str
    active: bool
    decisions: int


class ProposedForOut(BaseModel):
    decision_id: UUID
    outcome: str
    document: str


class ProposalOut(BaseModel):
    id: UUID
    name: str
    definition: str
    reason: str
    decisions: list[ProposedForOut]


class DomainsOut(BaseModel):
    domains: list[DomainOut]
    proposals: list[ProposalOut]  # the open ones


class ApproveIn(BaseModel):
    name: str
    definition: str


class UseExistingIn(BaseModel):
    domain: str


class RedefineIn(BaseModel):
    definition: str


# -- the review quality (MERIDIAN-256)


class QualityCountsOut(BaseModel):
    """Each item is in one count, by the owner's correction when there is one, else by the
    agent's answer: `not_decided` (two careful people would disagree), else `nothing` (nothing was
    needed), else by its form: `useful` (raised in a good way), `wrong_document` (it belongs in
    another document) or `bad_question` (a question where a correction is enough, for the wrong
    person, or with no options). `items` is their sum without `not_decided`."""

    items: int
    useful: int
    wrong_document: int
    bad_question: int
    nothing: int
    not_decided: int


class QualityRowOut(QualityCountsOut):
    """`Drafting` has the items that no review raised. `Review N` adds up the N-th succeeded review
    of each document. A number with no result has no row. `missed` counts the problems that somebody
    else found and that this review could have seen; it is null for `Drafting`."""

    name: str
    missed: int | None


class QualityPromptOut(QualityCountsOut):
    """The items of the sessions with this verb, system prompt, declaration and model. An item whose
    session is not in the history is in no prompt. `useful_percent` is `useful` of `items`; it is
    null when there are fewer than 20 items. `prompt`, `version` and `hash` are null when the
    session recorded no prompt."""

    verb: str | None
    prompt: str | None
    version: int | None
    hash: str | None
    declaration: int | None
    model: str
    useful_percent: int | None


class QualityFormOut(BaseModel):
    """`count` is the number of items with this fault, of the items where something is needed."""

    model_config = ConfigDict(from_attributes=True)
    form: str
    count: int


class QualityResultOut(BaseModel):
    """One result. `need`, `document`, `form` and `missed` are the agent's answers; `corrected` has
    the owner's, which count in their place. `document` is the type where the item belongs.

    `document_id` and `title` are of the document whose review or draft is judged; the item itself
    is on `thread_document_id`, which can be a parent. `thread_id`, `thread_document_id` and `note`
    (the text of the item) are null for `not-asked` and `later-text`. For `not-asked`, `topic` is
    the question and `threads` are the items that touch a part of it."""

    id: UUID
    view: Literal["raised", "missed", "not-asked", "later-text"]
    document_id: UUID
    title: str
    thread_id: UUID | None
    thread_document_id: UUID | None
    note: str | None
    topic: str
    reason: str
    quote: str
    need: str | None
    document: str | None
    form: str | None
    missed: str | None
    threads: list[UUID]
    sure: bool
    corrected: dict[str, str] | None


class QualityAgreementOut(BaseModel):
    """`corrections` counts the `raised` and `missed` results that the owner answered, "right"
    included; `same` counts those where the owner's answer is the agent's. The form is left out when
    both say that nothing is needed."""

    model_config = ConfigDict(from_attributes=True)
    corrections: int
    same: int


class ReviewQualityOut(BaseModel):
    """What the appraiser said about the reviews of one document type. Each list of results is
    newest first, and `prompts` begins with the prompt of the newest item. `results` has the views
    `raised` and `missed`, also those that no row counts. A `not_asked` or `later_text` result that
    the owner corrected to `nothing` is not listed. `most_frequent` is the most frequent form that
    is not `good`, of the items where something is needed. `verified` is false until the
    check of the appraiser passes."""

    rows: list[QualityRowOut]
    prompts: list[QualityPromptOut]
    most_frequent: QualityFormOut | None
    not_asked: list[QualityResultOut]
    later_text: list[QualityResultOut]
    results: list[QualityResultOut]
    agreement: QualityAgreementOut
    verified: bool


class CorrectionIn(BaseModel):
    """`{"right": true}` says that the agent's answers are correct. Else a `raised` result takes
    `need` (decision, correction, nothing, not-decided), `document` (a document type) and `form`
    (good, wrong-document, question-for-a-correction, wrong-person, no-options), all three; a
    `missed` one takes `missed` (missed, came-later, nothing); a `not-asked` or `later-text` one
    takes only `need`: nothing."""

    model_config = ConfigDict(extra="forbid")
    right: bool = False
    need: str | None = None
    document: str | None = None
    form: str | None = None
    missed: str | None = None


# -- the improvements of a prompt (MERIDIAN-259) ------------------------------

ImprovementStep = Literal["learn", "repeat", "check"]


class RunningStepOut(BaseModel):
    """Where the running improvement is. `round` of `rounds` is for the step `learn`; it is 0 while
    the current text gets its first reviews."""

    model_config = ConfigDict(from_attributes=True)
    step: ImprovementStep
    round: int
    rounds: int


class ReadinessOut(BaseModel):
    """`ready`: an improvement can start. `reviews`: those judged since the last improvement that
    ended, without those from before the last approval, of the `needed` ones; `bad`: their bad
    results. `rounds`: the most new texts that the next one tries. `running` is null while none
    runs. `offer`: the improvement whose better text waits for the owner. `automatic`: Meridian
    starts one by itself when it is ready."""

    model_config = ConfigDict(from_attributes=True)
    ready: bool
    reviews: int
    needed: int
    bad: int
    rounds: int
    running: RunningStepOut | None
    offer: UUID | None
    automatic: bool


class TriedTextOut(BaseModel):
    """One text that was tried. `why`: the reason of the agent, empty for the text at the start.
    `scores`: one review of each document to learn, by its name. `repeated`: the average score of
    the repeats; null: it was not repeated."""

    model_config = ConfigDict(from_attributes=True)
    why: str
    scores: dict[str, float]
    repeated: float | None


class ReviewCountsOut(BaseModel):
    """The reviews of one document with one text: how many `runs`, how many of them the checks
    `refused`, and the average of one run for all else."""

    model_config = ConfigDict(from_attributes=True)
    runs: int
    findings: float
    useful: float
    bad: float
    not_asked: float
    defects_found: float
    refused: int
    score: float


class CheckedCaseOut(BaseModel):
    """The final check of one document. `defects`: how many known defects it has. `old` is the
    text at the start, `new` the best one."""

    model_config = ConfigDict(from_attributes=True)
    case: str
    use: Literal["learn", "check"]
    defects: int
    old: ReviewCountsOut
    new: ReviewCountsOut


class VerdictOut(BaseModel):
    """`reasons`: why it is not clearly better. `fewer_bad`: the share of the bad findings that the
    new text does not have."""

    model_config = ConfigDict(from_attributes=True)
    outcome: Literal["clearly-better", "smaller-gain", "no-gain-shown"]
    reasons: list[str]
    fewer_bad: float
    p_value: float


class ImprovementReportOut(BaseModel):
    """What an improvement did so far. `reviews`: how many got a score. `tried`: the text at the
    start first. `best`: the index in `tried` of the best one, 0 when no new text is better; null:
    not known yet."""

    model_config = ConfigDict(from_attributes=True)
    step: ImprovementStep
    round: int
    rounds: int
    reviews: int
    cost_usd: float | None
    tried: list[TriedTextOut]
    best: int | None
    checked: list[CheckedCaseOut]
    verdict: VerdictOut | None


class ImprovementOut(BaseModel):
    """One improvement. `start_texts` and `best_texts` are `{file: text}`; `best_texts` is null
    before the best text is known. `error`: why it failed, or why it stopped by itself.
    `decision`: that of the owner on the best text; `decision_reason`: why it is refused;
    `version`: its number, only when it is approved."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    state: Literal["running", "ended", "failed", "stopped"]
    rounds: int
    started_by: str
    started_at: datetime
    ended_at: datetime | None
    start_texts: dict[str, str]
    best_texts: dict[str, str] | None
    report: ImprovementReportOut
    outcome: str | None
    error: str | None
    decision: Literal["approved", "refused"] | None
    decided_at: datetime | None
    decision_reason: str | None
    version: int | None


class ImprovementStartedOut(BaseModel):
    id: UUID


class PromptVersionOut(BaseModel):
    """A version of the review prompt; `improvement_id` is null for the file of Meridian. `usable`:
    false when a file of the prompt has changed since the version was made."""

    model_config = ConfigDict(from_attributes=True)
    version: int
    improvement_id: UUID | None
    in_use: bool
    usable: bool
    decided_by: str | None
    decided_at: datetime | None


class RefuseIn(BaseModel):
    # the next improvements get the reason in their prompt, so it has a limit
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class VersionIn(BaseModel):
    improvement_id: UUID | None  # no default: null is the file, and it must be said


class ApprovedOut(BaseModel):
    version: int


class PromptOut(BaseModel):
    """`version` is that of the prompt in use; `readiness` has the counts of its new reviews, the
    settings and the offer. The newest improvement is first, and so is the highest version.
    `left`: the text that the owner chose no longer fits the files of Meridian."""

    version: int
    readiness: ReadinessOut
    improvements: list[ImprovementOut]
    versions: list[PromptVersionOut]
    left: bool
