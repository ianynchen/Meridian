"""The authoring services (document-storage §4, §5, §7).

Driver-free: everything here talks to the `DocumentStore` port. Each act checks before
it stores, so a refused submission leaves nothing behind (FR-1.15).
"""

import itertools
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from typing import Final, Literal
from uuid import UUID, uuid4

from binnacle_core import Actor
from pydantic import BaseModel, ConfigDict

from meridian.application.authoring.render import (
    Place,
    quotable_places,
    quotable_texts,
    render_markdown,
)
from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    cite_ids,
    load_declaration,
    work_order_section,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES, ITEM_CODES
from meridian.application.docmodel.dependencies import (
    DEPENDENCY_CODES,
    ComponentDocs,
    check_across_components,
)
from meridian.application.docmodel.integration import INTEGRATION_CODES, check_integration
from meridian.application.docmodel.placement import Placement, check_systems, placement
from meridian.application.docmodel.queue import (
    INTEGRATION,
    TIERS,
    Direction,
    Entry,
    MoveRefused,
    Status,
    Waiting,
    build_queue,
    move,
    tier_of,
)
from meridian.application.docmodel.work_orders import with_ids
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import (
    ChildExists,
    DocumentNotFound,
    DocumentRow,
    DocumentStore,
    EvidenceCheck,
    Json,
    LiveProposal,
    NewDocument,
    NewProposal,
    NewRatification,
    NewReviewRequest,
    NewRevision,
    NewSuggestion,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ProposalPending,
    ProposalRow,
    QueueEntryRow,
    QueueRebuilt,
    QueueRow,
    RatificationRow,
    ReviewRequestRow,
    RevisionRow,
    RunRow,
    StaleBase,
    StaleRevision,
    StaleThreads,
    SuggestionOutOfDate,
    SuggestionRow,
    SuggestionWaiting,
    SystemRepos,
    ThreadClose,
    ThreadMessageRow,
    ThreadNotFound,
    ThreadReanchor,
    ThreadRow,
    items_snapshot,
)
from meridian.application.sweep import is_deciding
from meridian.domain.authoring import (
    MAX_BLOCK_LENGTH,
    MAX_STRIP_PASSES,
    BlockChange,
    ChangeOp,
    IllegalOp,
    LabelsInvalid,
    MarkersTooDeep,
    ReplaceBlock,
    StoredContent,
    UnknownBlock,
    apply_changes,
    block_hashes,
    build_first_draft,
    canonical_form,
    content_hash,
    diff,
    is_out_of_date,
    item_hashes,
    mint_block_id,
    normalize_markdown,
    read_hashes,
    renormalized,
    successors,
    to_change_ops,
    with_item_ids,
)
from meridian.domain.docmodel import (
    RECORD_KEY,
    Declaration,
    DocumentContent,
    DocumentType,
    Field,
    Normalization,
    ReviewItem,
    Section,
    is_prefix,
    type_name,
)
from meridian.domain.docmodel.content import DocFinding

logger = logging.getLogger(__name__)

# The PRD is the only brief-created type until piece 6; it opens the requirements stream,
# and its FRD joins it.
_STREAMS = {
    "prd": "requirements",
    "frd": "requirements",
    "tdd": "design",
    "low-level-tdd": "design",
    "plan": "design",
    "integration-plan": "design",
}

#: The verb of the run that fixes the blocking findings of a plan review (plan §5.5). The
#: engine applies its suggestion (`AuthoringService.apply_fix`).
FIX_VERB = "plan-fix"
#: The verb of the review of all plans of a TDD, run on its integration plan (MERIDIAN-132).
SYSTEM_REVIEW_VERB = "system-review"
#: The verb of the run that fills the Research section, and that section
#: (docs/components/research.md §4.1): only that run's checked claims are stored in it.
RESEARCH_VERB = "research"
RESEARCH_SECTION = "research"
#: The verb of the check run that gives each research subject `research` or `skip`
#: (research-skip spec).
RESEARCH_SKIP_VERB = "research-skip"
#: The types that research takes (research.md §4.7: DEC-0025 lets a PRD research run use
#: tools).
_RESEARCH_TYPES = frozenset({"prd", "tdd"})


def research_refusal(doc_type: DocumentType, state: str) -> str | None:
    """Why a `doc_type` document in `state` takes no research (a run or a skip), or None.
    A ratified document takes none: a new revision would take its ratification off."""
    if all(s.id != RESEARCH_SECTION for s in doc_type.sections):
        return "Only a document with a Research section can be researched"
    if doc_type.id not in _RESEARCH_TYPES:
        return f"A {type_name(doc_type.id)} is not researched"
    if state != "draft":
        return "A ratified document is not researched: its research is part of the ratification"
    return None


def only_research(content: StoredContent) -> bool:
    """Whether `content` has no item and no block outside the Research section: a PRD whose
    revision 1 holds only its research (research.md §4.5) still takes its first draft."""
    return not any(blocks for blocks in content.narrative.values()) and not any(
        items for section, items in content.structured.items() if section != RESEARCH_SECTION
    )


# The gap report every extraction raises on the features section (FR-1.14d).
_GAP_REPORT = (
    "Extraction decomposed the PRD without knowledge of the current system: no architecture"
    " model and no recorded decisions were available (FR-1.14d)."
)

# The author of the messages Meridian itself writes on a thread (a re-anchor's note).
_ENGINE = "engine:meridian"

# Door validation (spec §4). Stored text never carries a C0 control character other than
# tab and newline (the driver refuses NUL; the rest is invisible), and text that renders
# into the markdown -- the frozen outbox payload included -- never forges the rendering's
# structure: a block marker anywhere; a line that opens a heading, an item line or raw
# HTML that runs to the document's end; or a code fence, HTML comment or declaration that
# does not close within the text (spec §4 lists exactly these).
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f]")
_MARKER = re.compile(r"<!--\s*mdid:", re.IGNORECASE)
# (what the line opens, its pattern after the line's indentation, whether it opens one on
# the text's first line too). A narrative block starts its own line, after its marker's
# line, so its first line can open a heading, an item line or raw HTML; a setext
# underline needs a paragraph line above it in the same text, so a first-line `---` is a
# thematic break. A field value and the title follow other text on their line, so only
# their later lines count at all. Raw HTML is CommonMark's kinds 1, 3 and 5, which end
# only at a closing tag, `?>` or `]]>` -- nothing in the rendering supplies one.
_LINE_FORGERIES = (
    ("a heading", r"#{1,6}(?:[ \t]|$)", True),
    ("a setext heading", r"(?:=+|-+)[ \t]*$", False),
    ("an item line", r"[-*+][ \t]+id:", True),
    ("raw HTML", r"<(?:(?:pre|script|style|textarea)(?:[\s>]|$)|\?|!\[CDATA\[)", True),
)
# CommonMark's HTML kinds 2 and 4 end at the first line holding `-->` or `>`: the next
# block marker's line, unless the text closes them itself.
_HTML_UNTIL = ((r"<!--", "-->"), (r"<![A-Za-z]", ">"))
# A narrative block's lines sit at the top level, where CommonMark allows three columns of
# indentation and a tab reaches column four; a field's later lines sit inside its item's
# list item (and maybe a list nested in the value), where the allowance is wider, so any
# indentation counts there.
_BLOCK_INDENT, _FIELD_INDENT = " {0,3}", "[ \t]*"
_BLOCK_FORGERIES, _FIELD_FORGERIES = (
    tuple(
        (opens, re.compile(indent + body, re.IGNORECASE), first)
        for opens, body, first in _LINE_FORGERIES
    )
    for indent in (_BLOCK_INDENT, _FIELD_INDENT)
)
_BLOCK_HTML_UNTIL, _FIELD_HTML_UNTIL = (
    tuple((re.compile(indent + opener), end) for opener, end in _HTML_UNTIL)
    for indent in (_BLOCK_INDENT, _FIELD_INDENT)
)
_FIELD_FENCE = re.compile(_FIELD_INDENT + r"(?:`{3,}|~{3,})")
_FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_FENCE_CLOSE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*$")
# A line that opens a container (block quote, list item) or an HTML block: past one, where
# a fence ends depends on that container, not on this text's lines alone.
_CONTAINER = re.compile(r" {0,3}(?:>|[-*+](?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|<)")
# One container prefix: a block quote's `>`, or a list marker and the blank after it. What
# follows a run of them starts a line inside those containers, so `- # h`, `> - id:` and a
# quoted fence open structure as if line-initial (spec §4). The first prefix of a line takes
# the line's indentation allowance; a later one may sit at any indentation in its container.
# group 1 is set for a quote.
_PREFIX = r"(?:(>)|(?:[-*+]|\d{1,9}[.)])(?=[ \t]))"
_BLOCK_PREFIX, _FIELD_PREFIX = (
    re.compile(indent + _PREFIX) for indent in (_BLOCK_INDENT, _FIELD_INDENT)
)


#: The class the code sets on the question item "The agent's calls" of a low-level-design
#: round (design-evidence §3). Only the owner closes that item, with Accept.
CALLS_CLASS: Final = "agent-calls"
#: Between the question and the call in one line of a plan's calls list, which code writes
#: (`assistants.review`) and code reads again when the owner keeps the list (`_keep_calls`).
CALL_MARK: Final = " → Call: "
_CALL_LINE: Final = re.compile(rf"^(\d+)\. (\S+): (.+?){re.escape(CALL_MARK)}(.+)$", re.MULTILINE)
#: The section that records the owner's answers, and the field that only a plan's has
#: (plan-clarifications §3): the gate counts its entries against the accepted questions.
_CLARIFICATIONS: Final = "clarifications"
_HOME_FIELD: Final = "home"


def _field_names(decl: Declaration, stored: StoredContent) -> set[str]:
    """The field names of the Clarifications item of the document's type; empty with none."""
    section = decl.document_type(stored.document_type).section(_CLARIFICATIONS)
    return {f.name for f in section.item.fields} if section.item is not None else set()


#: The reason on the page, on Start of a child and on a child's Ratify (owner ruling R1).
DECISIONS_PENDING: Final = "Ratify is not finished: the decisions are not recorded"

#: What the gate of a deciding document type cannot check (FR-2.1, FR-3.5).
NOT_CHECKED: Final = (
    "The architecture delta against the code: Sextant is absent (FR-2.1, FR-3.5).",
    "The design against the system model: the node store is absent (FR-2.1).",
)


class ChecksFailed(Exception):
    """A submission or save failed `check_document` or the door rules (`door-control`,
    `door-forgery`, `door-nesting` findings); nothing was stored. The agent repairs these."""

    def __init__(self, findings: list[DocFinding]) -> None:
        super().__init__(f"{len(findings)} finding(s): " + "; ".join(f.code for f in findings))
        self.findings = findings


class SourcesChanged(Exception):
    """A document that the review of all plans read has a newer revision now; nothing was
    stored (MERIDIAN-132, "The run")."""


class RatificationRefused(Exception):
    """The ratification gate refused; nothing was recorded. `reason` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class GateStatus:
    """Whether the latest revision can be ratified, and if not, why (journey §2)."""

    can_ratify: bool
    reasons: tuple[str, ...]
    revision_seq: int | None
    # What the gate cannot check yet; named for the owner, never a reason to refuse.
    not_checked: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentView:
    """A document and what is pending on it (spec §7): the row (with derived state), the
    latest revision, the live proposal, and the open threads."""

    document: DocumentRow
    latest_revision: RevisionRow | None
    live_proposal: ProposalRow | None
    open_threads: tuple[ThreadRow, ...]


@dataclass(frozen=True)
class ResearchCheck:
    """The newest research-skip check of a document whose research step waits (research-skip
    spec): its run, the run's state, the verdicts (`subject`, `verdict`, `reason`; none unless
    it succeeded), the subjects code always runs, the sources it used, and the reason of a
    failed check."""

    run_id: UUID
    state: str
    verdicts: list[dict[str, str]]
    always: list[str]
    sources: list[str]
    reason: str | None


@dataclass(frozen=True)
class SuggestionView:
    """A suggestion and whether it is out of date: a waiting suggestion one of whose read
    blocks changed or is gone in the latest revision (DEC-0020 rule 7)."""

    row: SuggestionRow
    out_of_date: bool


@dataclass(frozen=True)
class Coverage:
    """One target item of an ancestor (a PRD goal, an FRD requirement), the items that
    claim it (by id; an item with no id by its section's title) and the target section's title."""

    target_id: str
    target_fields: Mapping[str, object]
    claimed_by: tuple[str, ...]
    section: str


@dataclass(frozen=True)
class QueueView:
    """The work queue of a TDD (work-queue spec): its entries in queue order, the plan of each
    queued component (and of the integration plan, under `integration`, when it is queued),
    each component's status and name at the build, why the integration plan was not in the
    queue at the build (`integration`: "no integration plan", "the integration plan is not
    ratified", or None), the out-of-date notices of this read and the notes of the rebuild that
    made it (`()` on a read)."""

    tdd_id: UUID
    built_at: datetime
    built_by: str
    entries: tuple[Entry, ...]
    plan_ids: Mapping[str, UUID]
    status: Mapping[str, str]
    names: Mapping[str, str]
    integration: str | None
    notices: tuple[str, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _QueueSources:
    """What a queue is built from now: the TDD's latest ratification, each component's
    low-level TDD at its latest ratification, the plan id and revision of each ratified plan,
    and each component's status and name, in the TDD's order; the integration plan's id (None:
    there is none) and its revision while it is ratified."""

    tdd: RatificationRow | None
    low_level: Mapping[str, RatificationRow]
    plans: Mapping[str, tuple[UUID, UUID]]
    status: Mapping[str, Status]
    names: Mapping[str, str]
    integration_id: UUID | None
    integration: tuple[UUID, UUID] | None

    def json(self) -> Json:
        """The `sources` stored with the queue: what a read compares, and the status."""
        return {
            "tdd": None if self.tdd is None else str(self.tdd.revision_id),
            "low_level": {c: str(r.revision_id) for c, r in self.low_level.items()},
            "status": dict(self.status),
            "integration_plan": None
            if self.integration_id is None
            else {
                "id": str(self.integration_id),
                "revision": None if self.integration is None else str(self.integration[1]),
            },
        }


@dataclass(frozen=True)
class ParentStatus:
    """The parent's latest revision seq, and whether its latest ratification covers it."""

    parent_id: UUID
    latest_seq: int
    ratified: bool


@dataclass(frozen=True)
class SystemReviewStatus:
    """The review of all plans of an integration plan (MERIDIAN-132): `last` is the latest
    succeeded run, `failed` a failed run newer than it, `current` whether `last` read the
    revisions that are the latest now, `changed` the documents whose revision differs."""

    last: RunRow | None
    failed: RunRow | None
    current: bool
    changed: tuple[UUID, ...]


class BlockEdit(BaseModel):
    """The operator's new text for one block: `markdown` for a narrative block, `fields`
    (the whole new field set) for a structured item. Never identity: `id`/`block_id` in
    `fields` is refused at save (operator edits change text, not identity)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str
    markdown: str | None = None
    fields: Mapping[str, object] | None = None


class _Reply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item: str
    body: str


class _Answered(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item: str
    quote: str


class _Judgement(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item: str
    verdict: Literal["reason_answers", "reopen"]
    evidence: str


class _ReviewOutput(BaseModel):
    """A review run's output, in the shape `review_schema` fixes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    new_items: tuple[ReviewItem, ...]
    replies: tuple[_Reply, ...]
    answered: tuple[_Answered, ...]
    judgements: tuple[_Judgement, ...]


class AuthoringService:
    """Create documents, take the agent's proposals, comments and review items, and take
    the operator's saves, comments and item settlements. Agents propose, comment and raise
    items, and nothing else (a reply is commenting): every other act, creating a document
    included, is human-only (spec §7)."""

    def __init__(self, store: DocumentStore, declaration: Declaration) -> None:
        self._store = store
        self._declaration = declaration
        self._decisions_left: Callable[[UUID], Awaitable[bool]] | None = None
        self._system_repos: SystemRepos | None = None
        self._is_run: Callable[[str], bool] | None = None

    def use_systems(self, lookup: SystemRepos) -> None:
        """Set at wiring: `lookup(name)` is the repo names of the system with that name, or
        None; the Ratify gate checks a TDD's system and repos against it."""
        self._system_repos = lookup

    def use_actions(self, is_run: Callable[[str], bool]) -> None:
        """Set at wiring: `is_run(name)` is whether the action `name` can have a run row. It is
        asked at each start, so it sees the table as it is then."""
        self._is_run = is_run

    def on_decisions_pending(self, check: Callable[[UUID], Awaitable[bool]]) -> None:
        """Set at wiring: `check(document_id)` is whether the decision sweep has items left."""
        self._decisions_left = check

    async def decisions_pending(self, document_id: UUID) -> bool:
        """Whether Ratify is not finished: a deciding type, ratified, with decisions not yet
        recorded in Binnacle (owner ruling R1). False when no sweep is wired."""
        return self._decisions_left is not None and await self._decisions_left(document_id)

    async def decisions_notice(self, document_id: UUID) -> str | None:
        """`DECISIONS_PENDING` while `decisions_pending`, else None."""
        return DECISIONS_PENDING if await self.decisions_pending(document_id) else None

    async def create_document(
        self,
        *,
        doc_type: str,
        title: str,
        prefix: str,
        brief_problem: str,
        brief_proposal: str,
        actor: Actor,
    ) -> DocumentRow:
        """A document with no revisions. Raises `ValueError` for a type not created from a
        brief (PRD-only until piece 6), a prefix the checks would refuse (every draft would
        fail forever), a title that is blank, not one line or carries a block marker, a
        blank brief box, a control character, or an agent actor (spec §7)."""
        _require_human(actor, "create a document")
        if self._declaration.document_type(doc_type).created_from != "brief":
            raise ValueError(f"{doc_type!r} is not created from a brief")
        # TODO(piece 6): other document types arrive with their own stream.
        stream = _STREAMS.get(doc_type)
        if stream is None:
            raise ValueError(f"{doc_type!r} has no stream yet; only the PRD is created here")
        if not is_prefix(prefix):
            raise ValueError(f"prefix {prefix!r} is not [A-Z][A-Z0-9]{{1,7}}")
        if not title.strip():
            raise ValueError("a document needs a title")
        if "\n" in title:
            raise ValueError("a title is one line")
        _require_plain(title, "the title")
        if (forged := _forgery(title, owns_first_line=False)) is not None:
            raise ValueError(f"the title contains {forged}")
        if not brief_problem.strip() or not brief_proposal.strip():
            raise ValueError("both brief boxes (problem and proposal) need text")
        _require_plain(brief_problem, "the problem brief")
        _require_plain(brief_proposal, "the proposal brief")
        return await self._store.create_document(
            NewDocument(
                id=uuid4(),
                doc_type=doc_type,
                stream=stream,
                prefix=prefix,
                title=title,
                created_by=actor.as_str(),
                brief_problem=brief_problem,
                brief_proposal=brief_proposal,
            )
        )

    async def submit_draft(
        self,
        document_id: UUID,
        agent_payload: Mapping[str, object],
        author: Actor,
        *,
        run_id: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
        research_skip: tuple[str | Mapping[str, str], Actor] | None = None,
    ) -> ProposalRow:
        """The first draft as full content. With `run_id`, the draft is that run's result:
        the store marks the run `succeeded` (with `attempts` and `usage`) in the proposal's
        transaction, and only that run passes the run lock (journey §2). Raises
        `ChecksFailed` (nothing stored, the run stays running), `DocumentNotFound`,
        `RunInProgress` while another run works on the document, or `ValueError` once the
        document has a revision with content outside its Research section: every later round
        is a change list (spec §4). A revision that holds only the research (a PRD's revision
        1, research.md §4.5) takes the draft, and the draft keeps that research and its
        headers. A label that does not resolve or repeats (`LabelsInvalid`) is
        `ChecksFailed` too. With `research_skip` (`creation_skip`: the owner's reason and the
        owner, or the rule's reason of each subject and the engine), the draft carries one
        `skipped` claim for each skipped subject: the skip needs no revision of its own
        (research.md §4.7)."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        researched = None if latest is None else StoredContent.model_validate(latest.content)
        if researched is not None and not only_research(researched):
            raise ValueError("the document has a revision; submit a change list, not a draft")
        known = _item_ids(await self._ancestors(doc))
        with _nesting_as_finding():
            try:
                content, items = build_first_draft(
                    self._declaration,
                    doc.doc_type,
                    doc.prefix,
                    agent_payload,
                    author.as_str(),
                    known=known,
                    kept={
                        RESEARCH_SECTION: frozenset(
                            str(c["id"])
                            for c in (researched.structured if researched else {}).get(
                                RESEARCH_SECTION, ()
                            )
                            if c.get("id")
                        )
                    },
                )
            except LabelsInvalid as exc:
                raise ChecksFailed(list(exc.findings)) from exc
        if researched is not None:  # the draft keeps the research and the blocks' headers
            content = content.model_copy(
                update={
                    "document_header": researched.document_header,
                    "section_headers": {
                        **content.section_headers,
                        **researched.section_headers,
                    },
                    "structured": {
                        **content.structured,
                        RESEARCH_SECTION: researched.structured.get(RESEARCH_SECTION, ()),
                    },
                }
            )
        if research_skip is not None and not content.structured.get(RESEARCH_SECTION):
            content, _ = await self._skipped(doc, content, *research_skip)
        return await self._propose(
            doc, content, items, None, author, run_id=run_id, attempts=attempts, usage=usage
        )

    async def submit_changes(
        self,
        document_id: UUID,
        changes: Sequence[ChangeOp],
        review_items: Sequence[ReviewItem],
        author: Actor,
    ) -> ProposalRow:
        """A change list applied to the live proposal, else to the current revision.
        Raises `ChecksFailed` (nothing stored), `DocumentNotFound`, `UnknownBlock`,
        `IllegalOp`, or `ValueError` for an empty list or when there is nothing to change
        (submit a draft)."""
        if not changes:
            raise ValueError("an empty change list changes nothing")
        doc = await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        base_row = live if live is not None else latest
        if base_row is None:
            raise ValueError("the document has no content yet; submit a draft first")
        with _nesting_as_finding():
            content = apply_changes(
                StoredContent.model_validate(base_row.content),
                changes,
                author.as_str(),
                declaration=self._declaration,
            )
        return await self._propose(
            doc, content, review_items, [op.model_dump(mode="json") for op in changes], author, live
        )

    async def reject_proposal(self, document_id: UUID, reason: str, actor: Actor) -> None:
        """Close the live proposal as rejected with the typed reason and withdraw the
        threads only it carried (human-only). Raises `ValueError` for an agent actor or a
        blank reason and `ProposalNotLive` when nothing is live."""
        _require_human(actor, "reject a proposal")
        if not reason.strip():
            raise ValueError("a rejection needs a reason")
        _require_plain(reason, "the reason")
        await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        if live is None:
            raise ProposalNotLive(f"document {document_id} has no live proposal")
        latest = await self._store.latest_revision(document_id)
        orphans, _ = await self._orphans(document_id, live, latest, None, "rejected")
        await self._store.reject_proposal(live.id, reason, orphans)

    async def save(
        self,
        document_id: UUID,
        *,
        base_seq: int | None,
        proposal_id: UUID | None,
        edits: Sequence[BlockEdit] = (),
        actor: Actor,
    ) -> RevisionRow:
        """Save the document as the next revision (spec §4; human-only).

        A save names what it saves. `proposal_id` names the live proposal, which is then
        the thing saved, `edits` applied on top (DEC-0012); None is a pure save of `edits`
        over the latest revision, legal only while nothing is live -- the independent-edit
        lock, so a save never attests a proposal its caller did not name. `base_seq` must
        be the latest seq (None before the first revision). The final content is
        re-checked, refusing only failures the content before the edits does not already
        have (journey §7: known failures do not block other work), and the same
        transaction closes the threads the save settles: items on operator-edited blocks
        (`edited`; a question `answered`), comments the proposal's ops cite (`addressed`),
        threads on deleted blocks (`withdrawn`) -- and requests the agent's review of the
        new revision (reason 'save'; ratification waits for it, spec §6).

        Raises `ProposalPending` (no proposal named while one is live), `ProposalNotLive`
        (the named proposal is not the live one), `ValueError` (agent actor, empty pure
        save, an edit naming a block absent from the base -- `UnknownBlock` -- or
        targeting a header), `IllegalOp` (an edit touching `id`/`block_id`, or blank),
        `StaleBase`, `ChecksFailed` (nothing stored), `DocumentNotFound`.
        """
        _require_human(actor, "save")
        doc = await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        if live is not None and proposal_id is None:
            raise ProposalPending(
                f"proposal {live.id} is live; save it by naming it, or reject it first"
            )
        if proposal_id is not None and (live is None or live.id != proposal_id):
            raise ProposalNotLive(f"proposal {proposal_id} is not live on document {doc.id}")
        if live is not None:
            if live.base_revision_id != (latest.id if latest is not None else None):
                raise StaleBase(f"proposal {live.id} is not based on the latest revision")
            base_row: ProposalRow | RevisionRow = live
        elif latest is None:
            raise ValueError("the document has no content yet; nothing to save")
        elif not edits:
            raise ValueError("nothing to save: no live proposal and no edits")
        else:
            base_row = latest
        if base_seq != (latest.seq if latest is not None else None):
            raise StaleBase(f"base_seq {base_seq} is not the latest revision")
        rules = self._declaration.normalization
        with _nesting_as_finding():
            before = self._current(StoredContent.model_validate(base_row.content), latest)
            final = apply_changes(
                before, [_edit_op(e) for e in edits], actor.as_str(), declaration=self._declaration
            )
            carried = (
                self._current(StoredContent.model_validate(latest.content), latest)
                if latest is not None
                else None
            )
        findings = _new_door_findings(final, before, rules) + self._new_failures(
            final, before, await self._ancestors(doc), await self._parts_for(doc), owner=True
        )
        if findings:
            raise ChecksFailed(findings)
        seq = (latest.seq if latest is not None else 0) + 1
        revision_id = uuid4()
        moved = successors(carried, final, rules=rules) if carried is not None else {}
        closes, reanchors = await self._save_closes(
            doc.id, revision_id, seq, final, diff(before, final, rules=rules), live, moved, carried
        )
        return await self._store.save_revision(
            self._new_revision(revision_id, doc.id, doc.doc_type, base_seq, final, actor),
            live.id if live is not None else None,
            closes,
            reanchors,
        )

    async def suggestions(self, document_id: UUID) -> list[SuggestionView]:
        """Every suggestion of the document, waiting ones first by ordinal, each with whether
        it is out of date against the latest revision. Raises `DocumentNotFound`."""
        await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            return []  # a suggestion's base is a revision, so there is none yet
        stored = StoredContent.model_validate(latest.content)
        return [
            SuggestionView(row, row.state == "waiting" and is_out_of_date(row.read_hashes, stored))
            for row in await self._store.suggestions(document_id)
        ]

    async def get_suggestion(self, suggestion_id: UUID) -> SuggestionRow:
        """Raises `LookupError` for an unknown suggestion."""
        if (suggestion := await self._store.get_suggestion(suggestion_id)) is None:
            raise LookupError(f"no suggestion {suggestion_id}")
        return suggestion

    async def accept_suggestion(self, suggestion_id: UUID, actor: Actor) -> RevisionRow:
        """Accept a waiting suggestion: apply it to the latest revision and save, in one
        transaction (DEC-0020; human only).

        The stored changes become ops against the latest revision now, so new item ids come
        after every id that the document ever had (MERIDIAN-116), and two suggestions never
        take the same one. The
        save-level checks refuse only failures the latest revision does not already have.
        The new revision is saved by `actor`, its changed blocks authored by the agent, and
        opens a 'save' review request. No item closes as `edited` or `answered` (only the
        operator's own edit does that); an item on a deleted block follows its successor or
        is withdrawn, as in `save`.

        Raises `SuggestionOutOfDate` (nothing saved), `LookupError` (no such suggestion),
        `ValueError` (agent actor, not waiting), `UnknownBlock`, `IllegalOp`, `ChecksFailed`,
        `StaleBase` (a save landed meanwhile), `RunInProgress`."""
        _require_human(actor, "accept a suggestion")
        return await self._accept(suggestion_id, actor)

    async def apply_fix(self, suggestion_id: UUID) -> RevisionRow:
        """Apply the waiting suggestion of a `plan-fix` run with no Accept by the owner: the
        review-fix loop of a plan (plan §5.5; owner ruling 2026-12-01, an exception to
        DEC-0020). As `accept_suggestion`, saved by the engine. Raises `ValueError` for a
        suggestion of any other run, else as `accept_suggestion`."""
        suggestion = await self.get_suggestion(suggestion_id)
        if not (await self.get_run(suggestion.run_id)).is_a(FIX_VERB):
            raise ValueError(f"only the suggestion of a {FIX_VERB} run is applied with no Accept")
        return await self._accept(suggestion_id, engine())

    async def _accept(self, suggestion_id: UUID, actor: Actor) -> RevisionRow:
        """`accept_suggestion`, saved by `actor`."""
        suggestion = await self._store.get_suggestion(suggestion_id)
        if suggestion is None:
            raise LookupError(f"no suggestion {suggestion_id}")
        if suggestion.state != "waiting":
            raise ValueError(f"suggestion {suggestion_id} is {suggestion.state}, not waiting")
        doc = await self._document(suggestion.document_id)
        latest = await self._store.latest_revision(doc.id)
        assert latest is not None  # a suggestion's base is a revision of the document
        stored = StoredContent.model_validate(latest.content)
        if is_out_of_date(suggestion.read_hashes, stored):
            raise SuggestionOutOfDate(
                f"suggestion {suggestion_id} is out of date: a block it reads changed after"
                " the run made it; ask again with Revise"
            )
        rules = self._declaration.normalization
        ancestors = await self._ancestors(doc)
        used = await self._store.used_item_ids(doc.id)
        with _nesting_as_finding():
            before = self._current(stored, latest)
            try:
                ops = to_change_ops(
                    self._declaration,
                    doc.doc_type,
                    suggestion.changes,
                    before,
                    _item_ids(ancestors),
                    used,
                )
            except LabelsInvalid as exc:
                raise ChecksFailed(list(exc.findings)) from exc
            final = apply_changes(before, ops, agent().as_str(), declaration=self._declaration)
        findings = _new_door_findings(final, before, rules) + self._new_failures(
            final, before, ancestors, await self._parts_for(doc)
        )
        if findings:
            raise ChecksFailed(findings)
        seq = latest.seq + 1
        revision_id = uuid4()
        moved = successors(before, final, rules=rules)
        closes, reanchors = await self._save_closes(
            doc.id, revision_id, seq, final, (), None, moved, before
        )
        # Only an owner amends, and not while a review of the document is asked for or a
        # run works on a child (the child's check could not be written, as at `ratify`).
        clean = (
            actor.kind == "human"
            and all(r.completed_at is not None for r in await self._store.review_requests(doc.id))
            and await self._child_running(await self._store.children_of(doc.id)) is None
        )
        added = self._amendment(doc, before, final) if clean else 0
        note = (
            f"Amendment: {added} clarification{'s' if added > 1 else ''} added" if added else None
        )
        row = await self._store.accept_suggestion(
            suggestion_id,
            self._new_revision(
                revision_id, doc.id, doc.doc_type, latest.seq, final, actor, attach_note=note
            ),
            closes,
            reanchors,
        )
        if added:
            await self._ratify_amendment(doc, row, final, actor)
        return row

    def _amendment(self, doc: DocumentRow, before: StoredContent, final: StoredContent) -> int:
        """The number of items that `final` adds to `before`, when the save is an amendment
        of a ratified document (plan-clarifications §4): `doc` is ratified, and the only
        change is new items at the end of a section that the declaration marks
        `amendment`. Else 0: the save is a normal one, and the document is draft after it."""
        doc_type = self._declaration.document_type(doc.doc_type)
        marked = {s.id for s in doc_type.sections if s.amendment}
        if doc.state != "ratified" or not marked or before.narrative != final.narrative:
            return 0
        added = 0
        for section in {*before.structured, *final.structured}:
            old, new = before.structured.get(section, ()), final.structured.get(section, ())
            if section not in marked:
                if old != new:
                    return 0
            elif tuple(new[: len(old)]) != tuple(old):
                return 0
            else:
                added += len(new) - len(old)
        return added

    async def _ratify_amendment(
        self,
        doc: DocumentRow,
        revision: RevisionRow,
        content: StoredContent,
        actor: Actor,
        skip: UUID | None = None,
    ) -> bool:
        """Keep `doc` ratified after amendment revision `revision`: a ratification of that
        revision by `actor` (the owner who accepted it), with the parent pin of the
        ratification before. The revision opened no review request. A child of `doc` is
        checked as at each ratification of its parent (`_check_child`): one that was ratified
        is draft after it, and must take up the new entry. Not child `skip`: the plan that
        gave the entry (`_amend_parent`). False when the ratification failed.

        shortcut: the revision and its ratification are two transactions, so a failure here
        (a proposal is live, a run works) makes the save a normal one: the document is draft
        with a review request; one transaction when the store gains it."""
        rules = self._declaration.normalization
        # as stored: `_new_revision` gives a header to a section that `content` did not have
        content = StoredContent.model_validate(revision.content)
        previous = (await self._store.ratifications(doc.id))[-1]  # `doc` is ratified
        outbox = {
            "payload_version": 1,
            "markdown": render_markdown(self._declaration, doc.title, content, layer="normalized"),
            "content": canonical_form(content, rules),
            "content_hash": revision.content_hash,
            "declaration_version": revision.declaration_version,
        }
        try:
            await self._store.record_ratification(
                NewRatification(
                    id=uuid4(),
                    document_id=doc.id,
                    revision_id=revision.id,
                    content_hash=revision.content_hash,
                    ratified_by=actor.as_str(),
                    ratified_at=datetime.now(UTC),
                    items_snapshot=items_snapshot(
                        await self._store.threads(doc.id),
                        await self._store.thread_messages(doc.id),
                    ),
                    parent_ratification_id=previous.parent_ratification_id,
                ),
                outbox,
                amendment=True,
            )
        except Exception:
            logger.exception("document %s: the amendment %s was not ratified", doc.id, revision.id)
            await self._store.add_review_request(
                NewReviewRequest(uuid4(), doc.id, revision.id, "save")
            )
            return False
        for child in await self._store.children_of(doc.id):
            if child.id != skip:
                await self._check_child(child)
        return True

    async def _amend_parent(self, doc: DocumentRow, content: StoredContent, actor: Actor) -> bool:
        """At the ratification of `doc` (a plan) by `actor`: copy each of its clarifications
        with the home `design` into the amendment section of its parent, and keep the parent
        ratified (plan-clarifications §3, §4). The review of the plan checked the home and
        that no entry contradicts the design; the owner who ratifies accepts the entries. An
        entry that the parent has (the same question and answer) is not copied again. True
        when the parent got a new ratification. Raises `RatificationRefused` when the parent
        cannot take the entries."""
        assert doc.parent_id is not None
        parent = await self._document(doc.parent_id)
        target = next(
            (s for s in self._declaration.document_type(parent.doc_type).sections if s.amendment),
            None,
        )
        latest = await self._store.latest_revision(parent.id)
        if target is None or target.item is None or latest is None:
            return False
        stored = StoredContent.model_validate(latest.content)
        with _nesting_as_finding():
            before = self._current(stored, latest)
        names = [f.name for f in target.item.fields]
        has = {(i.get("question"), i.get("answer")) for i in before.structured.get(target.id, ())}
        new = [
            {name: entry[name] for name in names if name in entry}
            for entry in content.structured.get(target.id, ())
            if entry.get("home") == "design"
            and (entry.get("question"), entry.get("answer")) not in has
        ]
        if not new:
            return False
        refused = RatificationRefused(
            f"The {type_name(parent.doc_type)} cannot take the clarifications of this document:"
            " a review of it is open, or it has a proposal. Settle that, then ratify again"
        )
        if (
            any(r.completed_at is None for r in await self._store.review_requests(parent.id))
            or await self._store.live_proposal(parent.id) is not None
        ):
            raise refused
        changes = [
            {"section": target.id, "action": "insert", "block_id": None, "after": None, "item": e}
            for e in new
        ]
        ops = to_change_ops(
            self._declaration,
            parent.doc_type,
            changes,
            before,
            _item_ids(await self._ancestors(parent)),
            await self._store.used_item_ids(parent.id),
        )
        final = apply_changes(before, ops, actor.as_str(), declaration=self._declaration)
        n = len(new)
        note = f"Amendment: {n} clarification{'s' if n > 1 else ''} added (plan {doc.id})"
        row = await self._store.attach_revision(
            self._new_revision(
                uuid4(), parent.id, parent.doc_type, latest.seq, final, actor, attach_note=note
            )
        )
        if not await self._ratify_amendment(parent, row, final, actor, skip=doc.id):
            raise refused
        return True

    async def reject_suggestion(self, suggestion_id: UUID, reason: str, actor: Actor) -> None:
        """Reject a waiting suggestion with a typed reason; the others stay (DEC-0020; human
        only). Raises `ValueError` (agent actor, blank reason, not waiting), `LookupError`
        (no such suggestion), `RunInProgress`."""
        _require_human(actor, "reject a suggestion")
        if not reason.strip():
            raise ValueError("a rejection needs a reason")
        _require_plain(reason, "the reason")
        await self._store.reject_suggestion(suggestion_id, reason)

    async def submit_suggestions(
        self,
        document_id: UUID,
        suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]],
        review_items: Sequence[ReviewItem],
        author: Actor,
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> list[SuggestionRow]:
        """A revise run's result (DEC-0020; journey §2): each suggestion, a reason and the
        agent's changes as written, is checked alone against the latest revision (its
        changes as ops, then the save-level failures the base does not already have) and
        stored as written with the hashes of the blocks it reads; the review items are
        checked at the item level and anchored to that revision. The store keeps them all,
        raises the items and marks run `run_id` succeeded in one transaction.

        A problem names its suggestion ("suggestion 2: ..."). Raises `ChecksFailed`,
        `UnknownBlock`, `IllegalOp` (a suggestion with no changes, too) -- nothing stored,
        the run stays running -- and `ValueError` (no revision yet), `DocumentNotFound`,
        `StaleBase`, `RunInProgress`."""
        return await self.submit_round(
            document_id,
            suggestions,
            review_items,
            (),
            (),
            author,
            run_id=run_id,
            attempts=attempts,
            usage=usage,
        )

    async def submit_round(
        self,
        document_id: UUID,
        suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]],
        review_items: Sequence[ReviewItem],
        answered: Sequence[Mapping[str, object]],
        replies: Sequence[Mapping[str, object]],
        author: Actor,
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
        calls: ReviewItem | None = None,
    ) -> list[SuggestionRow]:
        """A design round's result (TDD decide-first §2), stored as `submit_suggestions`
        stores a revise run's, in the same transaction with its `answered` closes and its
        `replies` (`review_schema`'s shapes, checked as `apply_review` checks them). A round
        may have no suggestion. A close `apply_review` refuses is skipped, not failed (a
        wrong close only leaves an item open): its finding's message goes in the run's
        `usage["skipped_closes"]`. `calls`, one of `review_items`, is the list "The agent's
        calls": its thread gets `CALLS_CLASS`. A bad reply raises `ChecksFailed`; otherwise
        raises as `submit_suggestions`."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            raise ValueError("the document has no revision; nothing to revise")
        stored = StoredContent.model_validate(latest.content)
        with _nesting_as_finding():
            before = self._current(stored, latest)
        checked = self._checked_suggestions(
            doc.doc_type,
            stored,
            before,
            suggestions,
            author,
            await self._ancestors(doc),
            await self._store.used_item_ids(doc.id),
            await self._parts_for(doc),
        )
        rows = [row for row, _ in checked]
        local, threads = await self._routed(doc, review_items, author)
        mine = self._item_threads(document_id, stored, local, author, revision=latest)
        mine = [
            (replace(t, class_=CALLS_CLASS) if item is calls else t, m)
            for item, (t, m) in zip(local, mine, strict=True)
        ]
        threads = mine + threads
        known = {str(t.id): t for t in await self._store.threads(document_id)}
        messages, bad_replies = _reply_messages(
            known, [_Reply.model_validate(r) for r in replies], author
        )
        if bad_replies:
            raise ChecksFailed(bad_replies)
        closes, skipped = _answered_closes(
            load_declaration(latest.declaration_version),
            stored,
            latest,
            known,
            [_Answered.model_validate(a) for a in answered],
        )
        if skipped:
            usage = {**(usage or {}), "skipped_closes": [f.message for f in skipped]}
        return await self._store.insert_suggestions(
            document_id,
            latest.id,
            rows,
            threads,
            closes,
            messages,
            run_id=run_id,
            attempts=attempts,
            usage=usage,
        )

    async def suggestion_findings(
        self,
        document_id: UUID,
        suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]],
        author: Actor,
    ) -> list[DocFinding]:
        """The `ChecksFailed` findings that `submit_suggestions` raises on `suggestions`,
        read-only, so a writing run can give them in the same repair turn as its own (final
        review I1). None when a change cannot apply (`UnknownBlock`, `IllegalOp`): the save
        then raises that alone."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            return []
        stored = StoredContent.model_validate(latest.content)
        try:
            with _nesting_as_finding():
                before = self._current(stored, latest)
            self._checked_suggestions(
                doc.doc_type,
                stored,
                before,
                suggestions,
                author,
                await self._ancestors(doc),
                await self._store.used_item_ids(doc.id),
                await self._parts_for(doc),
            )
        except ChecksFailed as exc:
            return exc.findings
        except (UnknownBlock, IllegalOp):
            return []
        return []

    def _checked_suggestions(
        self,
        doc_type: str,
        stored: StoredContent,
        before: StoredContent,
        suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]],
        author: Actor,
        ancestors: Mapping[str, StoredContent],
        used: frozenset[str] = frozenset(),
        parts: Sequence[ComponentDocs] = (),
    ) -> list[tuple[NewSuggestion, StoredContent]]:
        """Each suggestion checked alone against `before` (`stored` as the current rules
        read it): its changes as ops, then the save-level failures, the ancestors' included,
        that `before` does not already have. `used` is the item ids that the document ever
        had (`to_change_ops`); a new document has none; `parts`, the other components
        (`_parts_for`). Returns each as a row (with the
        hashes of the `stored` blocks it reads) and the content it makes. A problem names its suggestion
        ("suggestion 2: ..."). Raises `ChecksFailed`, `UnknownBlock` and `IllegalOp`."""
        rules = self._declaration.normalization
        checked = []
        for ordinal, (reason, changes) in enumerate(suggestions):
            which = f"suggestion {ordinal + 1}"
            try:
                if not changes:
                    raise IllegalOp("it has no changes")
                with _nesting_as_finding():
                    try:
                        ops = to_change_ops(
                            self._declaration, doc_type, changes, before, _item_ids(ancestors), used
                        )
                    except LabelsInvalid as exc:
                        raise ChecksFailed(list(exc.findings)) from exc
                    final = apply_changes(
                        before, ops, author.as_str(), declaration=self._declaration
                    )
                findings = _new_door_findings(final, before, rules) + self._new_failures(
                    final, before, ancestors, parts
                )
                if findings:
                    raise ChecksFailed(findings)
            except ChecksFailed as exc:
                raise ChecksFailed(
                    [
                        f.model_copy(update={"message": f"{which}: {f.message}"})
                        for f in exc.findings
                    ]
                ) from exc
            except (UnknownBlock, IllegalOp) as exc:
                raise type(exc)(f"{which}: {exc}") from exc
            row = NewSuggestion(
                id=uuid4(),
                ordinal=ordinal,
                reason=reason,
                changes=[dict(change) for change in changes],
                read_hashes=read_hashes(stored, changes),
            )
            checked.append((row, final))
        return checked

    async def submit_extraction(
        self,
        prd_id: UUID,
        suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]],
        review_items: Sequence[ReviewItem],
        author: Actor,
        *,
        operator: Actor,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> DocumentRow:
        """An extract run's result (journey §6; DEC-0021): the PRD's FRD, created.

        The FRD's revision 1, saved by `operator` (who pressed Extract), is the skeleton
        with only its system sections filled: the parent link names the PRD, authored by
        Meridian. Each suggestion is checked against it as `submit_suggestions` checks one,
        reading the PRD's latest ratified revision; together the suggestions must claim
        every target of the parent's covered sections (every goal), else `ChecksFailed`
        with the `ref-uncovered` findings goes back to the agent. The gap report (FR-1.14d)
        and the agent's review items are raised on revision 1. The store writes it all
        and ends run `run_id` in one transaction; the FRD's title and prefix are the PRD's.

        Raises `ValueError` ("Extract needs the PRD's latest revision ratified"; an agent
        `operator`), `ChildExists`, `ChecksFailed`, `UnknownBlock`, `IllegalOp` (nothing
        stored, the run stays running), `DocumentNotFound`, `RunInProgress`."""
        _require_human(operator, "extract")
        prd = await self._document(prd_id)
        latest = await self.extract_base(prd_id)
        if await self._store.children_of(prd_id):
            raise ChildExists(f"document {prd_id} already has an FRD")
        child = next(t for t in self._declaration.document_types if t.parent == prd.doc_type)
        parent = StoredContent.model_validate(latest.content)
        content = self._first_content(child, prd, None, prd.prefix)
        ancestors = {prd.doc_type: parent}
        checked = self._checked_suggestions(
            child.id, content, content, suggestions, author, ancestors
        )
        # The extraction-wide check: every suggestion's items together.
        together = content.as_document_content().model_copy(
            update={
                "structured": {
                    section: tuple(i for _, f in checked for i in f.structured.get(section, ()))
                    for section in content.section_headers
                }
            }
        )
        uncovered = [
            f
            for f in check_against_parent(self._declaration, together, ancestors)
            if f.code == "ref-uncovered"
        ]
        if uncovered:
            raise ChecksFailed(uncovered)
        meridian = engine().as_str()
        frd_id, revision_id = uuid4(), uuid4()
        [(covering, _)] = parent_covers(child)
        gap = NewThread(
            id=uuid4(),
            document_id=frd_id,
            block_id=content.section_headers[covering.id],
            kind="finding",
            severity="advisory",
            class_="missing",
            raised_on_revision=revision_id,
        )
        threads = [(gap, NewThreadMessage(uuid4(), gap.id, _GAP_REPORT, meridian))] + [
            (replace(thread, raised_on_revision=revision_id), message)
            for thread, message in self._item_threads(frd_id, content, review_items, author)
        ]
        return await self._store.insert_extraction(
            NewDocument(
                id=frd_id,
                doc_type=child.id,
                stream=_STREAMS[child.id],
                prefix=prd.prefix,
                title=prd.title,
                created_by=operator.as_str(),
                parent_id=prd_id,
            ),
            self._new_revision(revision_id, frd_id, child.id, None, content, operator),
            [row for row, _ in checked],
            threads,
            run_id=run_id,
            attempts=attempts,
            usage=usage,
        )

    def _first_content(
        self,
        child: DocumentType,
        parent: DocumentRow,
        found: Mapping[str, object] | None,
        prefix: str,
    ) -> StoredContent:
        """A child's skeleton with only its system sections filled: the parent link, authored
        by Meridian (the only system section so far). Its ref into the parent names the parent
        item `found`; a field named like a field of that item takes the item's value (a
        component's repo), omitted when the item has none; every other field names the
        parent."""
        meridian = engine().as_str()
        skeleton, _ = build_first_draft(self._declaration, child.id, prefix, {}, meridian)
        ref = _item_ref(child)
        section = self.item_section(child)
        shared = {f.name for f in section.item.fields} if section and section.item else set()

        def value(f: Field) -> object:
            if f is ref and found:
                return found["id"]
            if f.name in shared:
                return (found or {}).get(f.name)
            return str(parent.id)

        system = {
            s.id: (
                {"block_id": mint_block_id(), "authored_by": meridian}
                | {f.name: v for f in s.item.fields if (v := value(f)) is not None},
            )
            for s in child.sections
            if s.populated_by == "system" and s.item is not None
        }
        return skeleton.model_copy(update={"structured": {**skeleton.structured, **system}})

    def child_types(self, doc_type: str) -> list[DocumentType]:
        """Each declared type whose parent is `doc_type`, in declaration order."""
        return [t for t in self._declaration.document_types if t.parent == doc_type]

    def child_type(self, doc_type: str) -> DocumentType | None:
        """The per-item child type of `doc_type` when there is one (a TDD's low-level TDD),
        else its only child type, or None."""
        types = self.child_types(doc_type)
        return next((t for t in types if _item_ref(t) is not None), next(iter(types), None))

    def item_section(self, child: DocumentType) -> Section | None:
        """The parent section a per-item child type is started from (the target of its
        system section's ref into the parent: a TDD's components), else None."""
        ref = _item_ref(child)
        if ref is None or child.parent is None:
            return None
        parent_type, section = ref.targets[0].split(".", 1)
        return self._declaration.document_type(parent_type).section(section)

    async def latest_ratified(self, document_id: UUID) -> bool:
        """Whether the document's latest revision is ratified (its own, not its parent's)."""
        latest = await self._store.latest_revision(document_id)
        ratified = await self._store.ratifications(document_id)
        return latest is not None and bool(ratified) and ratified[-1].revision_id == latest.id

    async def start_child(
        self,
        parent_id: UUID,
        operator: Actor,
        item: str | None = None,
        *,
        child_type: str | None = None,
    ) -> DocumentRow:
        """Start the parent's child that is created from it (the FRD's TDD; a TDD's
        low-level TDD for component `item`, or its integration plan): revision 1, saved by
        `operator`, holds only the parent link. `child_type` picks the type when the parent
        has more than one (default: `child_type(parent type)`). The parent's latest revision
        must be ratified. A per-item child type needs `item`, an item of `item_section` in
        that revision, and takes its title from the item's first field; every other child
        type takes no item, and the parent may have one child of it. Raises `ValueError` (an
        agent `operator`; no such child type; the parent not ratified; a wrong or missing
        item), `ChildExists` and `DocumentNotFound`."""
        _require_human(operator, "start a child")
        parent = await self._document(parent_id)
        child = (
            self.child_type(parent.doc_type)
            if child_type is None
            else next((t for t in self.child_types(parent.doc_type) if t.id == child_type), None)
        )
        if child is None or child.created_from != "parent":
            raise ValueError("Only a document with a child type created from it can start one")
        latest = await self._store.latest_revision(parent_id)
        if latest is None or not await self.latest_ratified(parent_id):
            raise ValueError(
                f"Start the {type_name(child.id)} needs the {type_name(parent.doc_type)}'s"
                " latest revision ratified"
            )
        if (unfinished := await self.decisions_notice(parent_id)) is not None:
            raise ValueError(unfinished)
        title = "Integration plan" if child.id == "integration-plan" else parent.title
        section = self.item_section(child)
        found = None
        if section is None:
            if item is not None:
                raise ValueError("Only a child started from an item takes an item")
            if any(c.doc_type == child.id for c in await self._store.children_of(parent_id)):
                raise ChildExists(f"document {parent_id} already has its {type_name(child.id)}")
        else:
            where = f"the {type_name(parent.doc_type)}'s {section.title}"
            if item is None:
                raise ValueError(f"Start the {type_name(child.id)} needs an item of {where}")
            items = StoredContent.model_validate(latest.content).structured.get(section.id, ())
            found = next((i for i in items if i.get("id") == item), None)
            if found is None or section.item is None:
                raise ValueError(f"{item} is not an item of {where}")
            title = str(found[section.item.fields[0].name])
            # A second Start of the same item: the store's document_one_per_component refuses.
        prefix = parent.prefix
        if item is not None:
            # The child's own ids (DD-ACME1-01) never collide with the parent's or a sibling's.
            number = re.search(r"-(\d+)$", item)
            prefix = f"{parent.prefix}{int(number.group(1))}" if number else ""
            if not is_prefix(prefix):
                raise ValueError(
                    f"{item} gives no valid prefix ({prefix!r}) for its {type_name(child.id)}"
                )
        content = self._first_content(child, parent, found, prefix)
        child_id = uuid4()
        return await self._store.insert_child(
            NewDocument(
                id=child_id,
                doc_type=child.id,
                stream=_STREAMS[child.id],
                prefix=prefix,
                title=title,
                created_by=operator.as_str(),
                parent_id=parent_id,
                component=item,
            ),
            self._new_revision(uuid4(), child_id, child.id, None, content, operator),
        )

    async def extract_base(self, prd_id: UUID) -> RevisionRow:
        """The PRD revision an extraction reads: its latest, which must be ratified.
        Raises `ValueError` (no declared type extracted from this document type, or
        "Extract needs the PRD's latest revision ratified") and `DocumentNotFound`."""
        doc = await self._document(prd_id)
        if all(
            t.parent != doc.doc_type or t.created_from != "extraction"
            for t in self._declaration.document_types
        ):
            raise ValueError("Only a document with a child type can be extracted")
        latest = await self._store.latest_revision(prd_id)
        ratified = await self._store.ratifications(prd_id)
        if latest is None or not ratified or ratified[-1].revision_id != latest.id:
            raise ValueError("Extract needs the PRD's latest revision ratified")
        return latest

    async def children_of(self, document_id: UUID) -> list[DocumentRow]:
        """The document's children (the PRD's FRD; a TDD's low-level TDDs and integration
        plan), oldest first."""
        return await self._store.children_of(document_id)

    async def component_children(self, tdd_id: UUID) -> list[DocumentRow]:
        """The TDD's low-level TDDs (its children without the integration plan), oldest
        first."""
        return [c for c in await self._store.children_of(tdd_id) if c.doc_type == "low-level-tdd"]

    async def integration_plan_of(self, tdd_id: UUID) -> DocumentRow | None:
        """The TDD's integration plan, or None."""
        children = await self._store.children_of(tdd_id)
        return next((c for c in children if c.doc_type == "integration-plan"), None)

    async def unclaimed(self, document_id: UUID) -> list[str]:
        """The ids of the latest revision's items in each section that a `claims` field of
        the child type targets, minus every id that a `claims` field names in the latest
        revision of any child; in section order, then item order. `[]` for a type whose
        child type has no `claims` field. Raises `DocumentNotFound`."""
        doc = await self._document(document_id)
        child = self.child_type(doc.doc_type)
        latest = await self._store.latest_revision(document_id)
        if child is None or latest is None:
            return []
        claims = [
            (section.id, field)
            for section in child.sections
            if section.item is not None
            for field in section.item.fields
            if field.claims
        ]
        if not claims:
            return []
        targets = {t.split(".", 1)[1] for _, field in claims for t in field.targets}
        claimed: set[object] = set()
        for row in await self._store.children_of(document_id):
            if row.doc_type != child.id:  # a TDD's integration plan claims no component
                continue
            revision = await self._store.latest_revision(row.id)
            if revision is None:
                continue
            content = StoredContent.model_validate(revision.content).structured
            for section_id, field in claims:
                for item in content.get(section_id, ()):
                    claimed.update(listed(item.get(field.name)))
        structured = StoredContent.model_validate(latest.content).structured
        return [
            str(item["id"])
            for section in self._declaration.document_type(doc.doc_type).sections
            if section.id in targets
            for item in structured.get(section.id, ())
            if "id" in item and item["id"] not in claimed
        ]

    async def coverage(self, document_id: UUID) -> list[Coverage]:
        """For each target item of each covered ancestor section (each PRD goal, each REQ),
        in the field's order: the section's title, its declared fields and the items of the
        latest revision that name it (by id, else by their section's title). `[]` for a
        document without a ratified parent. Raises `DocumentNotFound`."""
        doc = await self._document(document_id)
        ancestors = await self._ancestors(doc)
        latest = await self._store.latest_revision(document_id)
        if not ancestors or latest is None:
            return []
        content = StoredContent.model_validate(latest.content)
        found = []
        for section, field in parent_covers(self._declaration.document_type(doc.doc_type)):
            items = content.structured.get(section.id, ())
            for to in field.targets:
                ancestor, _, target = to.partition(".")
                if ancestor not in ancestors:
                    continue
                target_section = self._declaration.document_type(ancestor).section(target)
                declared = target_section.item
                assert declared is not None  # a ref targets a structured section
                for entry in ancestors[ancestor].structured.get(target, ()):
                    if not isinstance(entry.get("id"), str):
                        continue  # ratified before its section had ids: nothing can name it
                    target_id = str(entry["id"])
                    found.append(
                        Coverage(
                            target_id,
                            {f.name: entry[f.name] for f in declared.fields if f.name in entry},
                            tuple(
                                dict.fromkeys(
                                    str(i.get("id", section.title))
                                    for i in items
                                    if target_id in listed(i.get(field.name))
                                )
                            ),
                            target_section.title,
                        )
                    )
        return found

    async def add_item(
        self,
        document_id: UUID,
        section_id: str,
        fields: Mapping[str, object],
        *,
        base_seq: int,
        actor: Actor,
    ) -> RevisionRow:
        """The operator adds one item by hand to a structured section the agent fills (a
        feature the agent missed): an operator save of one `insert` at the section's end,
        whose id Meridian assigns. The save-level checks apply, the ancestors' included, and
        refuse only failures the latest revision does not already have (journey §7).
        Raises `ValueError` (agent actor, no revision yet, a section Meridian fills),
        `IllegalOp`, `ChecksFailed` (nothing stored), `StaleBase`, `ProposalPending`,
        `RunInProgress`, `DocumentNotFound`."""
        _require_human(actor, "add an item")
        doc = await self._document(document_id)
        sections = self._declaration.document_type(doc.doc_type).sections
        if any(s.id == section_id and s.populated_by != "agent" for s in sections):
            raise ValueError(f"section {section_id!r} is filled by Meridian, not by hand")
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            raise ValueError("the document has no revision yet; nothing to add to")
        if base_seq != latest.seq:
            raise StaleBase(f"base_seq {base_seq} is not the latest revision")
        insert = {"section": section_id, "action": "insert", "after": None, "item": dict(fields)}
        ancestors = await self._ancestors(doc)
        used = await self._store.used_item_ids(doc.id)
        with _nesting_as_finding():
            before = self._current(StoredContent.model_validate(latest.content), latest)
            try:
                ops = to_change_ops(
                    self._declaration, doc.doc_type, [insert], before, _item_ids(ancestors), used
                )
            except LabelsInvalid as exc:
                raise ChecksFailed(list(exc.findings)) from exc
            final = apply_changes(before, ops, actor.as_str(), declaration=self._declaration)
        findings = _new_door_findings(
            final, before, self._declaration.normalization
        ) + self._new_failures(final, before, ancestors, await self._parts_for(doc), owner=True)
        if findings:
            raise ChecksFailed(findings)
        return await self._store.save_revision(
            self._new_revision(uuid4(), doc.id, doc.doc_type, base_seq, final, actor),
            None,
            (),
        )

    async def apply_review(
        self,
        document_id: UUID,
        output: Mapping[str, object],
        author: Actor,
        *,
        run_id: UUID,
        attempts: int,
        usage: dict[str, object] | None,
        started_at: datetime,
        questions: Collection[int] = (),
        calls: int | None = None,
    ) -> list[UUID]:
        """`questions`: the offsets in `new_items` of the question items that code made (a gap
        that the executor pass found; plan-clarifications §5). They keep their kind. `calls`:
        the offset of the one that is the list "The agent's calls" (`CALLS_CLASS`).

        A review run's result (journey §3, §4; DEC-0019), `output` in `review_schema`'s
        shape, stored in one transaction: the new items (checked at the item level, of the
        declaration's classed kind, anchored to the latest revision), the replies, each
        `answered` item closed `answered` with its quote as the reason, each `reopen`
        judgement's item reopened with its evidence as a reply (a `reason_answers` one
        writes nothing), every open request on the latest revision or earlier requested
        no later than `started_at` completed by the engine, and run `run_id` succeeded.

        Every target is checked before anything is stored. A problem is a finding naming
        its part ("answered 2: ..."): an unknown item; a quote that does not occur in the
        normalized text of a narrative block or an item's field of the latest revision (never a
        heading, marker or id); an answered item that is not open or is a
        comment; a judgement on an item no open rejection or deferral request names; a
        second judgement of one item; a reopen of an item that is not a rejected or
        deferred blocking item, or a second reopen; a blank or control character in a reply or evidence. Raises
        `ChecksFailed` (nothing stored, the run stays running), `ValueError` (no revision
        yet), `DocumentNotFound`, `StaleBase`, `RunInProgress`. Returns the new items'
        thread ids, in the order of `new_items`."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            raise ValueError("the document has no revision; nothing to review")
        review = _ReviewOutput.model_validate(output)
        stored = StoredContent.model_validate(latest.content)
        decl = load_declaration(latest.declaration_version)
        threads = {str(t.id): t for t in await self._store.threads(document_id)}
        judged = {
            str(r.thread_id)
            for r in await self._store.review_requests(document_id)
            if r.completed_at is None and r.reason in ("rejection", "deferral")
        }
        findings: list[DocFinding] = []

        def problem(code: str, where: str, message: str) -> None:
            findings.append(_finding(code, where, message))

        def message(thread: ThreadRow, body: str) -> NewThreadMessage:
            return NewThreadMessage(uuid4(), thread.id, body, author.as_str())

        replies, bad_replies = _reply_messages(threads, review.replies, author)
        closes, bad_closes = _answered_closes(decl, stored, latest, threads, review.answered)
        findings += bad_replies + bad_closes
        reopens: list[NewThreadMessage] = []
        seen: set[str] = set()
        for n, j in enumerate(review.judgements, 1):
            where = f"judgement {n}"
            thread = threads.get(j.item)
            first = j.item not in seen
            seen.add(j.item)
            if thread is None:
                problem("review-target-unknown", where, f"no item {j.item!r}")
            elif not first:
                problem(
                    "review-target-illegal",
                    where,
                    f"item {j.item} is judged twice; an item is judged, and reopened, at most once",
                )
            elif j.item not in judged:
                problem(
                    "review-target-illegal",
                    where,
                    f"no open rejection or deferral request names item {j.item}",
                )
            elif j.verdict == "reason_answers":
                continue
            elif (bad := _text_problem(j.evidence)) is not None:
                problem(bad[0], where, f"the evidence {bad[1]}")
            elif thread.severity != "blocking":
                problem("review-target-illegal", where, "only a blocking item is reopened")
            elif thread.reopened_at is not None:
                problem("review-target-illegal", where, f"item {j.item} is reopened at most once")
            elif thread.state not in ("rejected", "deferred"):
                problem(
                    "review-target-illegal",
                    where,
                    f"item {j.item} is {thread.state}; only a rejected or deferred item is reopened",
                )
            else:
                reopens.append(message(thread, j.evidence))
        assert self._declaration.classed_kind is not None  # `review_schema` needs one too
        items = [
            i if n in questions else i.model_copy(update={"kind": self._declaration.classed_kind})
            for n, i in enumerate(review.new_items)
        ]
        pairs: list[tuple[NewThread, NewThreadMessage]] = []
        try:
            local, routed = await self._routed(doc, items, author)
            here = iter(self._item_threads(document_id, stored, local, author, revision=latest))
            there = iter(routed)
            # in the order of `new_items`: the runner links its evidence rows by it
            pairs = [next(there if i.parent_item is not None else here) for i in items]
            if calls is not None:
                pairs[calls] = (replace(pairs[calls][0], class_=CALLS_CLASS), pairs[calls][1])
        except ChecksFailed as exc:
            findings = exc.findings + findings
        if findings:
            raise ChecksFailed(findings)
        await self._store.apply_review(
            document_id,
            latest.id,
            pairs,
            replies,
            closes,
            reopens,
            run_id=run_id,
            attempts=attempts,
            usage=usage,
            started_at=started_at,
            completed_by=engine().as_str(),
        )
        return [thread.id for thread, _ in pairs]

    def _new_failures(
        self,
        final: StoredContent,
        base: StoredContent,
        ancestors: Mapping[str, StoredContent],
        parts: Sequence[ComponentDocs] = (),
        *,
        owner: bool = False,
    ) -> list[DocFinding]:
        """The save-level findings of `final` that `base` does not already have. The owner's
        own edit is not refused for an `OWNER_GATE_CODES` finding: the gate reads it."""
        had = set(_save_findings(self._checks(base.as_document_content(), ancestors, parts)))
        return [
            f
            for f in _save_findings(self._checks(final.as_document_content(), ancestors, parts))
            if f not in had and not (owner and f.code in OWNER_GATE_CODES)
        ]

    def _checks(
        self,
        content: DocumentContent,
        ancestors: Mapping[str, StoredContent],
        parts: Sequence[ComponentDocs] = (),
    ) -> list[DocFinding]:
        """Every finding of `content`: its own checks, then those against `ancestors`, then
        those across the other components `parts` (an integration plan's checks read them)."""
        return (
            check_document(self._declaration, content)
            + check_against_parent(self._declaration, content, ancestors)
            + check_across_components(self._declaration, content, ancestors, parts)
            + check_integration(self._declaration, content, ancestors, parts, _names(ancestors))
        )

    def _new_revision(
        self,
        revision_id: UUID,
        document_id: UUID,
        doc_type: str,
        base_seq: int | None,
        content: StoredContent,
        saved_by: Actor,
        *,
        attach_note: str | None = None,
    ) -> NewRevision:
        """Every revision the service stores: `content` under this service's declaration,
        with its content hash, its item hashes and its cites. An attach revision (with its
        `attach_note`) opens no review request."""
        rules = self._declaration.normalization
        # a document drafted under an older declaration has no header for a section that this
        # one adds; without it, the payload of a ratification cannot name the section
        missing = [
            s.id
            for s in self._declaration.document_type(doc_type).sections
            if s.id not in content.section_headers
        ]
        if missing:
            headers = {**content.section_headers, **{s: mint_block_id() for s in missing}}
            content = content.model_copy(update={"section_headers": headers})
        return NewRevision(
            id=revision_id,
            document_id=document_id,
            base_seq=base_seq,
            content=content.model_dump(mode="json"),
            content_hash=content_hash(content, rules),
            declaration_version=self._declaration.version,
            saved_by=saved_by.as_str(),
            review_request_id=uuid4() if attach_note is None else None,
            item_hashes=item_hashes(content, rules),
            cites=cite_ids(self._declaration, self._declaration.document_type(doc_type), content),
            note=attach_note,
        )

    async def _parent_ratification(self, doc: DocumentRow) -> RatificationRow | None:
        """The parent's latest ratification, or None (no parent, or none ratified)."""
        if doc.parent_id is None:
            return None
        ratified = await self._store.ratifications(doc.parent_id)
        return ratified[-1] if ratified else None

    async def _ratified(self, ratification: RatificationRow | None) -> StoredContent | None:
        """The content of the revision `ratification` covers."""
        if ratification is None:
            return None
        row = await self._store.get_revision(ratification.revision_id)
        assert row is not None  # a ratification names a revision
        return StoredContent.model_validate(row.content)

    async def _parent(self, doc: DocumentRow) -> StoredContent | None:
        """What the document reads of its parent: its latest ratified revision."""
        return await self._ratified(await self._parent_ratification(doc))

    async def _ancestors(self, doc: DocumentRow) -> dict[str, StoredContent]:
        """What the document reads of its ancestors, by type id, parent first: the parent's
        latest ratified revision, then each higher one as the ratification below pins it.
        Stops at a document without a parent, or a pinned ratification that is missing."""
        found: dict[str, StoredContent] = {}
        ratification = await self._parent_ratification(doc)
        while ratification is not None and doc.parent_id is not None:
            doc = await self._document(doc.parent_id)
            if (content := await self._ratified(ratification)) is None:
                break
            found[doc.doc_type] = content
            pinned = ratification.parent_ratification_id
            ratification = None
            if doc.parent_id is not None and pinned is not None:
                ratification = next(
                    (r for r in await self._store.ratifications(doc.parent_id) if r.id == pinned),
                    None,
                )
        return found

    async def ancestors(self, document_id: UUID) -> dict[str, StoredContent]:
        """The ratified ancestors the document is checked against, by type id, parent
        first. Raises `DocumentNotFound`."""
        return await self._ancestors(await self._document(document_id))

    async def parent_content(self, document_id: UUID) -> StoredContent | None:
        """The content of the parent's latest ratified revision, or None for a document
        without a parent. Raises `DocumentNotFound`."""
        return await self._parent(await self._document(document_id))

    async def component_documents(self, tdd_id: UUID) -> list[ComponentDocs]:
        """For each low-level TDD of the TDD, oldest first: its component, its latest
        revision's structured content and its plan's (None when there is none). A child with
        no component link is skipped."""
        found = []
        for child in await self.component_children(tdd_id):
            if child.component is None:
                continue
            plans = await self._store.children_of(child.id)
            found.append(
                ComponentDocs(
                    child.component,
                    await self._structured(child.id),
                    await self._structured(plans[0].id) if plans else None,
                )
            )
        return found

    async def _structured(self, document_id: UUID) -> Mapping[str, Sequence[object]] | None:
        latest = await self._store.latest_revision(document_id)
        return StoredContent.model_validate(latest.content).structured if latest else None

    async def _parts_for(self, doc: DocumentRow) -> list[ComponentDocs]:
        """The other components under the TDD of a low-level TDD or a plan
        (`component_documents` without the document's own); for an integration plan, every
        component of its TDD (`ratified_parts`); `[]` for another type."""
        if doc.doc_type == "integration-plan" and doc.parent_id is not None:
            return (await self.ratified_parts(doc.parent_id))[0]
        low = doc
        if doc.doc_type == "plan" and doc.parent_id is not None:
            low = await self._document(doc.parent_id)
        if low.doc_type != "low-level-tdd" or low.parent_id is None:
            return []
        return [
            part
            for part in await self.component_documents(low.parent_id)
            if part.component != low.component
        ]

    async def parts_for(self, document_id: UUID) -> list[ComponentDocs]:
        """`_parts_for` the document. Raises `DocumentNotFound`."""
        return await self._parts_for(await self._document(document_id))

    async def build_queue(self, tdd_id: UUID, actor: Actor) -> QueueView:
        """Build the TDD's work queue from each component's plan at its latest ratified
        revision, and store it whole; a work order moved by hand in the stored queue keeps
        its wave when the move rules still allow it (the result's `notes` say which did not).
        Human-only. Raises `ValueError` ("not a TDD"), `QueueCycle` (nothing is stored)."""
        _require_human(actor, "build the work queue")
        await self._tdd(tdd_id)
        sources = await self._queue_sources(tdd_id)
        tdd = await self._ratified(sources.tdd)
        structured = {} if tdd is None else tdd.structured
        parts = await self._sourced_parts(sources)
        stored = await self._store.queue(tdd_id)
        plans = dict(sources.plans)
        integration = None
        if sources.integration is not None:
            plans[INTEGRATION] = sources.integration
            integration = (await self.stored_revision(sources.integration[1])).structured
        entries, notes = build_queue(
            self._declaration,
            structured,
            parts,
            sources.status,
            _component_names(structured),
            [_queue_entry(r) for r in stored.entries] if stored else [],
            integration,
            {d.prefix: d.component for d in await self.component_children(tdd_id) if d.component},
        )
        row = await self._store.replace_queue(
            tdd_id,
            actor.as_str(),
            sources.json(),
            [_queue_entry_row(e, *plans[e.ref[0]]) for e in entries],
        )
        return await self._queue_view(row, tuple(notes))

    async def ratified_parts(self, tdd_id: UUID) -> tuple[list[ComponentDocs], dict[str, str]]:
        """What the work queue reads now (`_queue_sources`): each component's low-level TDD at
        its latest ratification and its plan only while it is ratified, and the component
        names, in the TDD's order. Raises `DocumentNotFound`."""
        sources = await self._queue_sources(tdd_id)
        return await self._sourced_parts(sources), dict(sources.names)

    async def _sourced_parts(self, sources: _QueueSources) -> list[ComponentDocs]:
        """The structured content of the revisions `sources` names, per component."""
        parts = []
        for component, ratification in sources.low_level.items():
            low = await self.stored_revision(ratification.revision_id)
            plan = sources.plans.get(component)
            parts.append(
                ComponentDocs(
                    component,
                    low.structured,
                    None if plan is None else (await self.stored_revision(plan[1])).structured,
                )
            )
        return parts

    async def queue_view(self, tdd_id: UUID) -> QueueView | None:
        """The TDD's stored work queue with the out-of-date notices, or None before a build.
        Raises `ValueError` ("not a TDD")."""
        await self._tdd(tdd_id)
        row = await self._store.queue(tdd_id)
        return None if row is None else await self._queue_view(row)

    async def queue_preview(self, tdd_id: UUID) -> tuple[Mapping[str, Status], Mapping[str, str]]:
        """What a build would read now: each component's status and name, in the TDD's order,
        from the TDD's latest ratified revision. Raises `ValueError` ("not a TDD")."""
        await self._tdd(tdd_id)
        sources = await self._queue_sources(tdd_id)
        return sources.status, sources.names

    async def move_queue_entry(
        self, tdd_id: UUID, plan_id: UUID, work_order: str, direction: str
    ) -> QueueView:
        """Move a work order of the TDD's queue one wave "earlier" or "later" and store it.
        Raises `MoveRefused` (the rule it breaks, or "<WO> is not in the queue")."""
        if direction not in ("earlier", "later"):
            raise ValueError(f"direction must be earlier or later, not {direction!r}")
        way: Direction = "later" if direction == "later" else "earlier"
        row, entry = await self._stored_entry(tdd_id, plan_id, work_order)
        ref = (entry.component, entry.work_order)
        moved = move([_queue_entry(r) for r in row.entries], ref, way)
        rows = {(r.component, r.work_order): r for r in row.entries}
        return await self._save_entries(
            row,
            [_queue_entry_row(e, rows[e.ref].plan_id, rows[e.ref].plan_revision_id) for e in moved],
        )

    async def set_queue_tier(
        self, tdd_id: UUID, plan_id: UUID, work_order: str, tier: str
    ) -> QueueView:
        """Give a work order of the TDD's queue the owner's `tier` and store it; the tier that the
        entry's plan revision gives puts the plan's reason back. Raises `MoveRefused` ("<WO> is
        not in the queue", "An integration work order has no tier")."""
        owner = next((t for t in TIERS if t == tier), None)
        if owner is None:
            raise ValueError(f"tier must be small, standard or complex, not {tier!r}")
        row, entry = await self._stored_entry(tdd_id, plan_id, work_order)
        if entry.component == INTEGRATION:
            raise MoveRefused("An integration work order has no tier")
        section = work_order_section(self._declaration.document_type("plan"))
        assert section is not None
        plan = await self.stored_revision(entry.plan_revision_id)
        item = with_ids(plan.structured.get(section.id, ()))[work_order]
        now, reason, by_owner = tier_of(item, owner)
        changed = replace(entry, tier=now, tier_reason=reason, tier_set=by_owner)
        return await self._save_entries(row, [changed if r is entry else r for r in row.entries])

    async def _stored_entry(
        self, tdd_id: UUID, plan_id: UUID, work_order: str
    ) -> tuple[QueueRow, QueueEntryRow]:
        """The TDD's stored queue and its entry of the work order. Raises `MoveRefused`."""
        await self._tdd(tdd_id)
        row = await self._store.queue(tdd_id)
        key = (plan_id, work_order)
        found = (r for r in (row.entries if row else ()) if (r.plan_id, r.work_order) == key)
        entry = next(found, None)
        if row is None or entry is None:
            raise MoveRefused(f"{work_order} is not in the queue")
        return row, entry

    async def _save_entries(self, row: QueueRow, entries: Sequence[QueueEntryRow]) -> QueueView:
        """Store `entries` in the queue `row` was read from. Raises `MoveRefused` when the queue
        was rebuilt since."""
        try:
            saved = await self._store.save_queue_entries(row.tdd_id, entries, row.built_at)
        except QueueRebuilt:
            raise MoveRefused("The queue was rebuilt. Reload the page.") from None
        return await self._queue_view(saved)

    async def _tdd(self, tdd_id: UUID) -> DocumentRow:
        doc = await self._document(tdd_id)
        if doc.doc_type != "tdd":
            raise ValueError("not a TDD")
        return doc

    async def _queue_sources(self, tdd_id: UUID) -> _QueueSources:
        """What the TDD's queue is built from now: the components of the TDD's latest ratified
        revision (a low-level TDD of a component no longer in it is left out). A low-level TDD
        counts at its latest ratification, as a child reads its parent; a plan only while it is
        ratified (one back to draft is not ratified)."""
        tdd, names = await self._tdd_components(tdd_id)
        lows = {d.component: d for d in await self.component_children(tdd_id) if d.component}
        status: dict[str, Status] = {}
        low_level: dict[str, RatificationRow] = {}
        plans: dict[str, tuple[UUID, UUID]] = {}
        for c in names:
            low = lows.get(c)
            ratification = None if low is None else await self.latest_ratification(low.id)
            if low is None or ratification is None:
                status[c] = "no-low-level" if low is None else "low-level-not-ratified"
                continue
            low_level[c] = ratification
            plan = next(iter(await self._store.children_of(low.id)), None)
            ratified = await self.latest_ratification(plan.id) if plan else None
            if plan is None:
                status[c] = "no-plan"
            elif plan.state != "ratified" or ratified is None:
                status[c] = "plan-not-ratified"
            else:
                status[c] = "queued"
                plans[c] = (plan.id, ratified.revision_id)
        doc = await self.integration_plan_of(tdd_id)
        ratified = await self.latest_ratification(doc.id) if doc else None
        integration = None
        if doc is not None and doc.state == "ratified" and ratified is not None:
            integration = (doc.id, ratified.revision_id)
        return _QueueSources(
            tdd, low_level, plans, status, names, None if doc is None else doc.id, integration
        )

    async def _tdd_components(self, tdd_id: UUID) -> tuple[RatificationRow | None, dict[str, str]]:
        """The TDD's latest ratification and the component id -> name of its revision: the
        components that the work queue and the review of all plans read."""
        tdd = await self.latest_ratification(tdd_id)
        content = await self._ratified(tdd)
        return tdd, _component_names({} if content is None else content.structured)

    async def _queue_view(self, row: QueueRow, notes: tuple[str, ...] = ()) -> QueueView:
        """`row` as a view, with a notice for each document that changed after the build."""
        built, now = row.sources, await self._queue_sources(row.tdd_id)
        current = now.json()
        tdd = None if built["tdd"] is None else await self.stored_revision(UUID(built["tdd"]))
        names = _component_names({} if tdd is None else tdd.structured)
        plans = {e.component: (e.plan_id, e.plan_revision_id) for e in row.entries}
        notices = [] if current["tdd"] == built["tdd"] else ["The TDD changed after this build."]
        for c in dict.fromkeys([*names, *built["low_level"], *plans, *now.plans]):
            if c == INTEGRATION:
                continue  # its notices come from its own source below
            name = names.get(c) or c
            if c in built["low_level"] and current["low_level"].get(c) != built["low_level"][c]:
                notices.append(f"The {name} low-level TDD changed after this build.")
            if c in plans and now.plans.get(c) != plans[c]:
                notices.append(f"The {name} plan changed after this build.")
            if c in now.plans and c not in plans:
                notices.append(f"{name} has a ratified plan now.")
        # a queue stored before the integration plan has no such key: there was none
        was, is_ = built.get("integration_plan"), current["integration_plan"]
        integration = None
        if was is None or was["revision"] is None:
            integration = (
                "no integration plan" if was is None else "the integration plan is not ratified"
            )
            if is_ is not None and is_["revision"] is not None:
                notices.append("The integration plan was ratified after this build.")
        elif is_ != was:
            notices.append("The integration plan changed after this build.")
        return QueueView(
            tdd_id=row.tdd_id,
            built_at=row.built_at,
            built_by=row.built_by,
            entries=tuple(_queue_entry(r) for r in row.entries),
            plan_ids={c: plans[c][0] for c in dict.fromkeys([*names, *plans]) if c in plans},
            status=built["status"],
            names=names,
            integration=integration,
            notices=tuple(notices),
            notes=notes,
        )

    async def gate(self, document_id: UUID) -> GateStatus:
        """Read-only: why the latest revision cannot be ratified yet, in the order `ratify`
        checks. `ratify` refuses with the first reason. Raises `DocumentNotFound`."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        decl = load_declaration(latest.declaration_version) if latest is not None else None
        ancestors = await self._ancestors(doc)
        status, _ = await self._gate(document_id, latest, decl, ancestors)
        if is_deciding(self._declaration.document_type(doc.doc_type)):
            status = replace(status, not_checked=NOT_CHECKED)
        first = (
            await self._child_running(await self._store.children_of(document_id)),
            await self._parent_changed(doc) if ancestors else None,
            await self.decisions_notice(doc.parent_id) if doc.parent_id else None,
        )
        if reasons := tuple(r for r in first if r is not None):
            return replace(status, can_ratify=False, reasons=(*reasons, *status.reasons))
        return status

    async def raised_elsewhere(self, document_id: UUID) -> list[ThreadRow]:
        """The open items that the document raised on other documents: on its ancestors
        (`raised_on_parent`), and for an integration plan also on every document under its
        TDD (the review of all plans' findings, MERIDIAN-132), each once. A blocking one
        holds its Ratify (`_gate`). Raises `DocumentNotFound`."""
        doc = await self._document(document_id)
        found = {t.id: t for t in await self.raised_on_parent(document_id)}
        if doc.doc_type == "integration-plan" and doc.parent_id is not None:
            for home in await self._tdd_documents(doc.parent_id):
                for t in await self._store.open_threads(home.id):
                    if t.origin_document_id == document_id:
                        found.setdefault(t.id, t)
        return list(found.values())

    async def _tdd_documents(self, tdd_id: UUID) -> list[DocumentRow]:
        """The TDD, then each child (a low-level TDD with its plan, the integration plan),
        oldest first: what the review of all plans reads. A low-level TDD of a component that
        the TDD's latest ratified revision no longer has is left out, as in `_queue_sources`."""
        found = [await self._document(tdd_id)]
        _, names = await self._tdd_components(tdd_id)
        for child in await self._store.children_of(tdd_id):
            if child.doc_type != "low-level-tdd" or child.component in names:
                found += [child, *await self._store.children_of(child.id)]
        return found

    async def _tdd_latest(self, tdd_id: UUID) -> dict[UUID, RevisionRow]:
        """The latest revision of each of `_tdd_documents` that has one."""
        found: dict[UUID, RevisionRow] = {}
        for doc in await self._tdd_documents(tdd_id):
            if (latest := await self._store.latest_revision(doc.id)) is not None:
                found[doc.id] = latest
        return found

    async def tdd_item_homes(
        self, tdd_id: UUID
    ) -> tuple[dict[str, tuple[UUID, UUID]], frozenset[str]]:
        """Each item id of the latest revisions of the TDD, its low-level TDDs, their plans
        and its integration plan, mapped to (its document id, its block id); and the ids
        that two of these items hold (the first keeps the map). Raises `DocumentNotFound`."""
        return _homes(await self._tdd_latest(tdd_id))

    async def review_sources(self, tdd_id: UUID) -> dict[UUID, UUID]:
        """Document id -> latest revision id of the documents `tdd_item_homes` reads: what a
        review of all plans reads now. Raises `DocumentNotFound`."""
        return {doc: latest.id for doc, latest in (await self._tdd_latest(tdd_id)).items()}

    async def system_review_status(self, integration_plan_id: UUID) -> SystemReviewStatus:
        """The integration plan's review of all plans (MERIDIAN-132, "The gate"): the latest
        succeeded run, a failed run newer than it, and the documents whose latest revision is
        not the one that run read. Raises `DocumentNotFound`."""
        plan = await self._document(integration_plan_id)
        runs = [r for r in await self._store.runs_for(plan.id) if r.is_a(SYSTEM_REVIEW_VERB)]
        last = next((r for r in runs if r.state == "succeeded"), None)
        newer = runs[: runs.index(last)] if last is not None else runs
        failed = next((r for r in newer if r.state == "failed"), None)
        if last is None or plan.parent_id is None:
            return SystemReviewStatus(last, failed, False, ())
        read = (last.sources or {}).get("documents")
        assert isinstance(read, dict)  # a system-review run stores its sources at its start
        changed = tuple(
            doc
            for doc, revision in (await self.review_sources(plan.parent_id)).items()
            if read.get(str(doc)) != str(revision)
        )
        return SystemReviewStatus(last, failed, not changed, changed)

    async def store_system_review(
        self,
        run_id: UUID,
        findings: Sequence[tuple[str, ReviewItem]],
        author: Actor,
        *,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> list[ThreadRow]:
        """The review of all plans' result (MERIDIAN-132, "The findings"): each finding, by
        its item id, as a thread on the item's home document at that item, checked at the
        item level there, with the integration plan as its origin (none on the integration
        plan itself) and `anchor_meta` naming the review and the run; the home keeps its
        state. The threads and the run marked succeeded land in one transaction. Raises
        `SourcesChanged` when a document read has a newer revision, `ChecksFailed` (an id
        that no document or two documents hold, `review-anchor-unresolved`; a failed item
        check) -- nothing stored, the run stays running -- and `RunInProgress` while another
        run works on a home document, `LookupError` (unknown run)."""
        run = await self._store.get_run(run_id)
        plan = await self._document(run.document_id)
        assert plan.parent_id is not None  # an integration plan's parent is its TDD
        latest = await self._tdd_latest(plan.parent_id)
        read = (run.sources or {}).get("documents")
        if {str(doc): str(revision.id) for doc, revision in latest.items()} != read:
            raise SourcesChanged("A document changed while the review ran")
        homes, twice = _homes(latest)
        problems = [
            _finding(
                "review-anchor-unresolved",
                "item",
                f"two documents hold item {item}"
                if item in twice
                else f"no document has item {item}",
            )
            for item, _ in findings
            if item not in homes or item in twice
        ]
        meta = {"raised_by": SYSTEM_REVIEW_VERB, "run": str(run_id)}
        pairs = []
        for item, finding in findings if not problems else ():
            home = homes[item][0]
            content = StoredContent.model_validate(latest[home].content)
            section = next(s for s, entries in content.structured.items()
                           if any(str(e.get("id")) == item for e in entries))  # fmt: skip
            anchored = finding.model_copy(
                update={"section": section, "item": item, "parent_item": None}
            )
            try:
                [(thread, message)] = self._item_threads(
                    home, content, [anchored], author, revision=latest[home]
                )
            except ChecksFailed as failed:
                problems += failed.findings
                continue
            origin = None if home == plan.id else plan.id
            pairs.append((replace(thread, origin_document_id=origin, anchor_meta=meta), message))
        if problems:
            raise ChecksFailed(problems)
        return await self._store.insert_threads(
            [t for t, _ in pairs],
            [m for _, m in pairs],
            run_id,
            succeed_on=plan.id,
            attempts=attempts,
            usage=usage,
        )

    async def system_review_threads(self, integration_plan_id: UUID) -> list[ThreadRow]:
        """Every item, open or closed, that a review of all plans raised on the TDD of the
        integration plan or a document under it. Raises `DocumentNotFound`."""
        plan = await self._document(integration_plan_id)
        assert plan.parent_id is not None  # an integration plan's parent is its TDD
        return [
            t
            for doc in await self._tdd_documents(plan.parent_id)
            for t in await self._store.threads(doc.id)
            if _from_system_review(t)
        ]

    async def _named(self, doc: DocumentRow, names: Mapping[str, str]) -> str:
        """The document as "<component name> <type>" for a low-level TDD or a plan whose
        component has a name in `names`, else as its type's name."""
        component = doc.component
        if component is None and doc.parent_id is not None:
            component = (await self._document(doc.parent_id)).component
        name = names.get(component or "")
        return f"{name} {type_name(doc.doc_type)}" if name else type_name(doc.doc_type)

    async def _review_reasons(self, plan: DocumentRow, names: Mapping[str, str]) -> list[str]:
        """The integration plan's gate reason while its review of all plans is not current."""
        status = await self.system_review_status(plan.id)
        if status.last is None:
            return ["The plans are not reviewed together: review all plans"]
        if status.current:
            return []
        named = [await self._named(await self._document(d), names) for d in status.changed]
        listed = ", ".join(named[:3]) + (f" and {len(named) - 3} more" if len(named) > 3 else "")
        return [f"The {listed} changed after the review of all plans: review all plans again"]

    async def raised_on_parent(self, document_id: UUID) -> list[ThreadRow]:
        """The open items that the document raised on any ancestor (design-evidence §2):
        a blocking one holds its Ratify (`_gate`). Not the findings of a review of all plans:
        this feeds the document's own review, and `raised_elsewhere` counts those. Raises
        `DocumentNotFound`."""
        homes = await self._ancestor_latest(await self._document(document_id))
        return [
            t
            for home in homes
            for t in await self._store.open_threads(home)
            if t.origin_document_id == document_id and not _from_system_review(t)
        ]

    async def _ancestor_latest(self, doc: DocumentRow) -> dict[UUID, RevisionRow]:
        """The latest revision of each ancestor of `doc`, parent first."""
        found: dict[UUID, RevisionRow] = {}
        while doc.parent_id is not None:
            doc = await self._document(doc.parent_id)
            latest = await self._store.latest_revision(doc.id)
            assert latest is not None  # a child is made from its parent's ratified revision
            found[doc.id] = latest
        return found

    async def ancestor_item_homes(self, document_id: UUID) -> dict[str, UUID]:
        """Each item id of each ancestor's latest revision, mapped to that ancestor's
        document id; parent first, so an id that two ancestors hold maps to the nearer one.
        Raises `DocumentNotFound`."""
        homes: dict[str, UUID] = {}
        for home, revision in (
            await self._ancestor_latest(await self._document(document_id))
        ).items():
            for entries in StoredContent.model_validate(revision.content).structured.values():
                for entry in entries:
                    homes.setdefault(str(entry.get("id")), home)
        return homes

    async def ancestor_item_places(self, document_id: UUID) -> dict[str, tuple[UUID, UUID]]:
        """Each item id of each ancestor's latest revision, mapped to (that ancestor's
        document id, the item's block id); parent first, so the nearer ancestor wins.
        Raises `DocumentNotFound`."""
        places: dict[str, tuple[UUID, UUID]] = {}
        for home, revision in (
            await self._ancestor_latest(await self._document(document_id))
        ).items():
            for entries in StoredContent.model_validate(revision.content).structured.values():
                for entry in entries:
                    places.setdefault(str(entry.get("id")), (home, UUID(str(entry["block_id"]))))
        return places

    async def _child_running(self, children: Sequence[DocumentRow]) -> str | None:
        """The gate reason while a run works on a child (journey §7; the first such child),
        else None."""
        for child in children:
            if any(r.state == "running" for r in await self._store.runs_for(child.id)):
                return f"The {type_name(child.doc_type)} has a run working; wait for it to finish"
        return None

    async def parent_status(self, document_id: UUID) -> ParentStatus | None:
        """The parent's latest revision seq and whether its latest ratification covers
        it, or None for a document without a parent. Raises `DocumentNotFound`."""
        return await self._parent_status(await self._document(document_id))

    async def _parent_status(self, doc: DocumentRow) -> ParentStatus | None:
        if doc.parent_id is None:
            return None
        latest = await self._store.latest_revision(doc.parent_id)
        assert latest is not None  # a child is extracted from a ratified revision
        ratification = await self._parent_ratification(doc)
        covered = ratification is not None and ratification.revision_id == latest.id
        return ParentStatus(doc.parent_id, latest.seq, covered)

    async def parent_notice(self, document_id: UUID) -> str | None:
        """The gate reason while the parent, or any document above it, is draft, else None
        (the page's notice; DEC-0016 rules 3 and 4). Raises `DocumentNotFound`."""
        return await self._parent_changed(await self._document(document_id))

    async def _parent_changed(self, doc: DocumentRow) -> str | None:
        """The gate reason while the parent is draft (journey §7), or while a document
        further up is draft (DEC-0016, upstream notice), else None."""
        status = await self._parent_status(doc)
        if status is None:
            return None
        parent = await self._document(status.parent_id)
        if not status.ratified:
            return f"The {type_name(parent.doc_type)} changed (revision {status.latest_seq}, not ratified)"
        # The state is computed one level at a time, so walk up to the nearest draft ancestor.
        while parent.state != "draft":
            if parent.parent_id is None:
                return None
            parent = await self._document(parent.parent_id)
        return (
            f"The {type_name(parent.doc_type)} is draft until a change above it is ratified;"
            " this document may be out of date"
        )

    async def parent_diff_base(self, document_id: UUID) -> UUID | None:
        """The parent revision a `parent_changed` review's diff starts from (journey §7):
        the one the document's latest ratification pins, or, before any, the parent's last
        ratified one when the document was created (an extraction or Start reads it). None
        for a document without a parent. Raises `DocumentNotFound`, and `ValueError` when no
        ratified parent revision was saved before the document (not expected: the child is
        created from the parent's latest ratified revision)."""
        doc = await self._document(document_id)
        if doc.parent_id is None:
            return None
        parent = await self._store.ratifications(doc.parent_id)
        ratified = await self._store.ratifications(document_id)
        if ratified:
            pinned = ratified[-1].parent_ratification_id
            return next(r.revision_id for r in parent if r.id == pinned)
        # Compare two database times; `ratified_at` is the host's clock, which can drift.
        for ratification in reversed(parent):
            revision = await self._store.get_revision(ratification.revision_id)
            if revision is not None and revision.created_at <= doc.created_at:
                return revision.id
        raise ValueError("no ratified parent revision was saved before this document")

    async def parent_diff_revisions(self, document_id: UUID) -> tuple[RevisionRow, RevisionRow]:
        """The parent revisions a `parent_changed` review compares, (from, to): the
        `parent_diff_base` one and the parent's latest ratified one. Raises
        `DocumentNotFound`; the document must have a parent with a ratification."""
        doc = await self._document(document_id)
        base_id = await self.parent_diff_base(document_id)
        ratification = await self._parent_ratification(doc)
        assert base_id is not None and ratification is not None  # a child has both
        base = await self._store.get_revision(base_id)
        to = await self._store.get_revision(ratification.revision_id)
        assert base is not None and to is not None  # both ids come from stored rows
        return base, to

    async def _gate(
        self,
        document_id: UUID,
        latest: RevisionRow | None,
        decl: Declaration | None,
        ancestors: Mapping[str, StoredContent],
    ) -> tuple[GateStatus, list[ThreadRow]]:
        """The gate and the one thread read it was judged on (the store re-checks that read)."""
        reasons: list[str] = []
        threads: list[ThreadRow] = []
        if latest is None:
            reasons.append("No saved revision yet")
        if await self._store.live_proposal(document_id) is not None or any(
            s.state == "waiting" for s in await self._store.suggestions(document_id)
        ):
            reasons.append("A suggestion is waiting")
        if any(r.completed_at is None for r in await self._store.review_requests(document_id)):
            reasons.append("Review needed")
        # Only a routed item whose rating gates holds the child: an advisory one does not
        # (owner ruling 2026-11-27; advisory never refuses Ratify, design-evidence §2a).
        gating = {r.id for r in (decl or self._declaration).ratings if r.ratification != "none"}
        routed = [t for t in await self.raised_elsewhere(document_id) if t.severity in gating]
        doc = await self._document(document_id)
        # An integration plan names the component of each home (the review of all plans).
        names = _names(ancestors) if doc.doc_type == "integration-plan" else {}
        # The nearest ancestor first; an integration plan's homes under its TDD after them.
        for home in dict.fromkeys(t.document_id for t in routed):
            n = sum(t.document_id == home for t in routed)
            reasons.append(
                f"The {await self._named(await self._document(home), names)} has {n} open "
                f"item{'s' if n > 1 else ''} from this document"
            )
        if latest is not None and decl is not None:
            # `decl` is the rules the revision was written under (piece 2 §3). Which ratings gate is the declaration's fact. "acknowledge" gates like "refuse":
            # the acknowledgement was removed by owner ruling (2026-11-15).
            gates = [r.id for r in decl.ratings if r.ratification != "none"]
            threads = await self._store.threads(document_id)
            n = sum(t.state == "open" and t.severity in gates for t in threads)
            if n:
                reasons.append(f"{n} blocking item{'s' if n > 1 else ''} open")
            stored = StoredContent.model_validate(latest.content)
            titles = {s.id: s.title for s in decl.document_type(stored.document_type).sections}
            if _CLARIFICATIONS in titles and _HOME_FIELD in _field_names(decl, stored):
                # An answer that is only in its thread never reaches the coding agent
                # (plan-clarifications §8). The count is the check: no id links the two.
                asked = sum(
                    t.kind == "question" and t.state == "accepted" and t.class_ != CALLS_CLASS
                    for t in threads
                )
                kept = sum(
                    e.get("source") == "owner" for e in stored.structured.get(_CLARIFICATIONS, ())
                )
                if (n := asked - kept) > 0:
                    reasons.append(
                        f"{titles[_CLARIFICATIONS]}: {n} accepted question"
                        f"{'s have' if n > 1 else ' has'} no entry with the source `owner`;"
                        " start the answer run on the question, or write the entry"
                    )
            reasons += _rests_on_no_fact(decl, stored, ancestors)
            content = stored.as_document_content()
            parts = await self.parts_for(document_id)
            system = placement(decl, content).system
            placed = (
                check_systems(decl, content, await self._system_repos(system))
                if system is not None and self._system_repos is not None
                else []
            )
            # Every finding against the parent gates: a save may keep a known failure (journey §7).
            reasons += [
                f"{titles.get(f.section or '', f.section)}: {f.message}"
                for f in [
                    *(
                        f
                        for f in check_document(decl, content)
                        if f.code in COMPLETENESS_CODES | OWNER_GATE_CODES | DEPENDENCY_CODES
                    ),
                    *placed,
                    *check_against_parent(decl, content, ancestors),
                    *check_across_components(decl, content, ancestors, parts),
                    *check_integration(decl, content, ancestors, parts, _names(ancestors)),
                ]
            ]
        if doc.doc_type == "integration-plan":
            reasons += await self._review_reasons(doc, names)
        status = GateStatus(not reasons, tuple(reasons), latest.seq if latest else None)
        return status, threads

    async def ratify(
        self,
        document_id: UUID,
        *,
        revision_seq: int,
        actor: Actor,
        parent_ratification_id: UUID | None = None,
    ) -> RatificationRow:
        """Ratify the latest revision (spec §6; human-only).

        The gate, in order: no live proposal and no waiting suggestion; `revision_seq` is the latest revision; no
        incomplete review request (a review is in progress); no open item that the document
        raised elsewhere (`raised_elsewhere`) with a rating that gates; no open item whose rating's
        `ratification` effect, in the revision's declaration, is other than "none" --
        blocking items, which leave the gate only by being closed (deferred included);
        advisory items have no effect (FR-1.6); no required section empty, no target
        uncovered and no reference into the parent unresolved (`gate` reads these, as `ratify`
        does); the stored hash. The row snapshots every
        thread (open and closed) and attests the stored hash by recomputing it. The outbox
        payload is written in the same transaction by the store, which re-checks the
        proposal and the waiting suggestions, the revision, the review requests and the
        snapshot (the one read the gate was judged on) against a race. Raises `RatificationRefused`,
        `ValueError` (agent actor), `DocumentNotFound`.

        A document whose clarifications have the home `design` first gives them to its
        parent as an amendment (`_amend_parent`), and then pins that new ratification.

        A document with a parent pins the parent's latest ratification as
        `parent_ratification_id` (the argument is not read), is gated against that
        ratification's revision, and is refused while the parent has none. Without a parent,
        `parent_ratification_id` is stored as given.
        """
        _require_human(actor, "ratify")
        doc = await self._document(document_id)
        children = await self._store.children_of(document_id)
        if (running := await self._child_running(children)) is not None:
            raise RatificationRefused(running)
        latest = await self._store.latest_revision(document_id)
        if latest is not None and latest.seq != revision_seq:
            raise RatificationRefused(
                f"revision {revision_seq} is stale; the latest is {latest.seq}"
            )
        if doc.parent_id is not None:
            ratification = await self._parent_ratification(doc)
            if ratification is None:
                parent_doc = await self._document(doc.parent_id)
                raise RatificationRefused(f"The {type_name(parent_doc.doc_type)} is not ratified")
            if (changed := await self._parent_changed(doc)) is not None:
                raise RatificationRefused(changed)
            if (unfinished := await self.decisions_notice(doc.parent_id)) is not None:
                raise RatificationRefused(unfinished)
            parent_ratification_id = ratification.id
        decl = load_declaration(latest.declaration_version) if latest is not None else None
        status, threads = await self._gate(document_id, latest, decl, await self._ancestors(doc))
        if not status.can_ratify:
            raise RatificationRefused(status.reasons[0])
        assert latest is not None and decl is not None  # no reasons means a revision exists
        rules = decl.normalization
        stored = StoredContent.model_validate(latest.content)
        digest = content_hash(stored, rules)
        if digest != latest.content_hash:
            raise RatificationRefused(
                f"revision {latest.seq} does not match its stored hash; refusing to attest it"
            )
        if await self._child_running([doc]) is not None:  # before the parent is amended
            raise RatificationRefused("A run works on the document; wait for it to finish")
        if doc.parent_id is not None and await self._amend_parent(doc, stored, actor):
            # the entries are only added, so what the gate read of the parent holds
            ratification = await self._parent_ratification(doc)
            assert ratification is not None
            parent_ratification_id = ratification.id
        now = datetime.now(UTC)
        outbox = {
            "payload_version": 1,
            "markdown": render_markdown(decl, doc.title, stored, layer="normalized"),
            "content": canonical_form(stored, rules),
            "content_hash": digest,
            "declaration_version": latest.declaration_version,
        }
        try:
            row = await self._store.record_ratification(
                NewRatification(
                    id=uuid4(),
                    document_id=document_id,
                    revision_id=latest.id,
                    content_hash=digest,
                    ratified_by=actor.as_str(),
                    ratified_at=now,
                    items_snapshot=items_snapshot(
                        threads, await self._store.thread_messages(document_id)
                    ),
                    parent_ratification_id=parent_ratification_id,
                ),
                outbox,
            )
        except SuggestionWaiting as exc:
            raise RatificationRefused("A suggestion is waiting") from exc
        except LiveProposal as exc:
            raise RatificationRefused("a proposal is live; save or reject it first") from exc
        except StaleRevision as exc:
            raise RatificationRefused(f"revision {revision_seq} is stale: {exc}") from exc
        except StaleThreads as exc:
            raise RatificationRefused(
                "the threads changed, or a review was requested, while ratifying; review"
                " them and ratify again"
            ) from exc
        for child in children:
            if child.doc_type == "low-level-tdd" and await self._settled(child):
                continue
            # shortcut: the child's items and request commit after the ratification, so a
            # crash, or a run started on the child, between the two leaves the parent
            # ratified with the child unchecked; one transaction when the store gains it.
            await self._check_child(child)
        return row

    async def _settled(self, child: DocumentRow) -> bool:
        """The child's latest ratification covers its latest revision, and it is not draft
        now (read after the parent's new ratification): no item it cites changed. A child
        with no ratification, or edited since its last one, is not settled."""
        ratified = await self._store.ratifications(child.id)
        latest = await self._store.latest_revision(child.id)
        if not ratified or latest is None or ratified[-1].revision_id != latest.id:
            return False
        return (await self._document(child.id)).state != "draft"

    async def _check_child(self, child: DocumentRow) -> None:
        """At a parent ratification (journey §7): the child's latest revision checked at
        the save level against its ancestors, each failure raised as an open `engine:`
        blocking conflict finding on its block (one already open with the same note on the same
        block is not raised again), and a `parent_changed` review request."""
        latest = await self._store.latest_revision(child.id)
        if latest is None:
            return
        content = StoredContent.model_validate(latest.content)
        ancestors = await self._ancestors(child)
        meridian = engine()
        # The code is not stored on a thread; the note (the finding's message) encodes it.
        first: dict[UUID, ThreadMessageRow] = {}
        for message in await self._store.thread_messages(child.id):
            first.setdefault(message.thread_id, message)
        raised = {
            (t.block_id, first[t.id].body)
            for t in await self._store.open_threads(child.id)
            if t.id in first and first[t.id].author == meridian.as_str()
        }
        # Under the rules that the child was saved with, as the gate reads it: a child of an
        # older declaration must not get a finding for a rule that it could not know.
        rules = load_declaration(latest.declaration_version)
        document = content.as_document_content()
        items = [
            item
            for f in _save_findings(
                check_document(rules, document) + check_against_parent(rules, document, ancestors)
            )
            if f.section is not None
            and (item_anchor(content, item := _conflict(f)), item.note) not in raised
        ]
        if items:
            pairs = self._item_threads(child.id, content, items, meridian, revision=latest)
            await self._store.insert_threads([t for t, _ in pairs], [m for _, m in pairs])
        await self._store.add_review_request(
            NewReviewRequest(uuid4(), child.id, latest.id, "parent_changed")
        )

    async def complete_review(
        self, document_id: UUID, request_id: UUID, *, actor: Actor
    ) -> ReviewRequestRow:
        """Record a review request complete (spec §6), which ratification waits for.

        `engine:` actors only: Meridian's own code records completion after the agent
        call returns, so the agent never marks its own work done and the operator never
        waives it (`ValueError` otherwise). Completing a request also completes every open
        request on the same or an earlier revision requested no later than it, which the
        review covered, so a superseded request never blocks ratification; a rejection
        made while the review ran stays open. Raises `ReviewRequestNotFound` (no
        such request on the document) and `ReviewAlreadyComplete` (recorded once)."""
        if actor.kind != "engine" or not actor.id.strip():
            raise ValueError(f"only the engine completes a review; got {actor.as_str()}")
        return await self._store.complete_review(document_id, request_id, actor.as_str())

    async def review_requests(self, document_id: UUID) -> list[ReviewRequestRow]:
        """Every review request of the document, complete or not, oldest first."""
        return await self._store.review_requests(document_id)

    async def request_review(
        self, document_id: UUID, actor: Actor, full: bool = False
    ) -> ReviewRequestRow:
        """The operator's Review: request the agent's review of the latest revision
        (reason 'requested') when no request is open, else return the oldest open one,
        which the next review answers anyway. `full` (the owner's Full review) always writes
        a request with the reason 'full', which makes the next review full
        (design-review-loop §4). Human only. Raises `ValueError` (no revision yet),
        `DocumentNotFound`, `RunInProgress`."""
        _require_human(actor, "request a review")
        await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            raise ValueError("the document has no saved revision yet; nothing to review")
        if full:
            return await self._store.add_review_request(
                NewReviewRequest(uuid4(), document_id, latest.id, "full")
            )
        return await self._store.request_review(
            NewReviewRequest(uuid4(), document_id, latest.id, "requested")
        )

    async def start_run(
        self,
        document_id: UUID,
        verb: str,
        base_revision_id: UUID | None,
        item_id: UUID | None = None,
        *,
        sources: Mapping[str, object] | None = None,
    ) -> RunRow:
        """Record a running run, which takes the document's run lock (journey §2); an answer
        run names its item `item_id`, a system-review run its `sources`. Raises
        `RunInProgress` and `DocumentNotFound`; after `use_actions`, first `ValueError` for a
        `verb` that is no action with a run."""
        if self._is_run is not None and not self._is_run(verb):
            raise ValueError(f"unknown action '{verb}'")
        return await self._store.start_run(
            document_id, verb, base_revision_id, item_id, sources=sources
        )

    async def succeed_run(
        self, run_id: UUID, document_id: UUID, attempts: int, usage: dict[str, object] | None
    ) -> None:
        """Mark a running run succeeded, which releases the lock (a run whose result lives
        outside this store). Raises `ValueError` (not running on the document)."""
        await self._store.succeed_run(run_id, document_id, attempts, usage)

    async def latest_ratification(self, document_id: UUID) -> RatificationRow | None:
        """The document's latest ratification, or None. Raises `DocumentNotFound`."""
        await self._document(document_id)
        ratified = await self._store.ratifications(document_id)
        return ratified[-1] if ratified else None

    async def ratified_revision(self, document_id: UUID) -> RevisionRow | None:
        """The revision of the document's latest ratification, or None. Raises
        `DocumentNotFound`."""
        ratification = await self.latest_ratification(document_id)
        return (
            None
            if ratification is None
            else await self._store.get_revision(ratification.revision_id)
        )

    async def ratified_placement(self, tdd_id: UUID) -> Placement:
        """The system and components of the TDD's latest ratified revision (none before one)."""
        ratification = await self.latest_ratification(tdd_id)
        row = (
            None
            if ratification is None
            else await self._store.get_revision(ratification.revision_id)
        )
        if row is None:
            return Placement(None, [])
        content = StoredContent.model_validate(row.content).as_document_content()
        return placement(load_declaration(row.declaration_version), content)

    async def stored_revision(self, revision_id: UUID) -> StoredContent:
        """The content of revision `revision_id`. Raises `LookupError` for an unknown one."""
        row = await self._store.get_revision(revision_id)
        if row is None:
            raise LookupError(f"no revision {revision_id}")
        return StoredContent.model_validate(row.content)

    async def revision_block_hashes(self, document_id: UUID) -> list[tuple[int, dict[str, str]]]:
        """(seq, block hashes) of each revision of the document, oldest first: the one read
        of the review loop for "which blocks changed in which revision" (`block_hashes`)."""
        rules = self._declaration.normalization
        return [
            (row.seq, block_hashes(StoredContent.model_validate(row.content), rules))
            for row in await self._store.revisions(document_id)
        ]

    async def changed_since(self, document_id: UUID, revision_id: UUID) -> frozenset[str]:
        """The block ids that differ between revision `revision_id` and the latest revision
        (`block_hashes`): a changed block, and a new or a removed one (design-review-loop §4,
        the changed set). A block that only Meridian's attach revisions changed is not in
        it: a cite that code attached changes no statement (§6). Raises `LookupError` for
        an unknown revision."""
        rules = self._declaration.normalization
        rows = await self._store.revisions(document_id)
        start = next((n for n, r in enumerate(rows) if r.id == revision_id), None)
        if start is None:
            raise LookupError(f"no revision {revision_id}")
        hashes = [block_hashes(StoredContent.model_validate(r.content), rules) for r in rows]
        old, new = hashes[start], hashes[-1]
        touched = {
            b
            for n in range(start + 1, len(rows))
            if rows[n].saved_by != engine().as_str()
            for b in hashes[n - 1].keys() | hashes[n].keys()
            if hashes[n - 1].get(b) != hashes[n].get(b)
        }
        return frozenset(b for b in old.keys() | new.keys() if old.get(b) != new.get(b)) & touched

    async def evidence_gaps(self, document_id: UUID) -> dict[str, str]:
        """The `evidence-required` gaps of the latest revision ({} for none): each block id
        with the field that needs a cite (design-review-loop §6; owner ruling 2026-11-26:
        the review must claim each, the owner's own items too)."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            return {}
        stored = StoredContent.model_validate(latest.content)
        return self._evidence_gaps(stored, await self._ancestors(doc))

    def _evidence_gaps(
        self, stored: StoredContent, ancestors: Mapping[str, StoredContent]
    ) -> dict[str, str]:
        content = stored.as_document_content()
        gaps: dict[str, str] = {}
        for f in self._checks(content, ancestors):
            if f.code != "evidence-required" or f.section is None or f.field is None:
                continue
            items: Sequence[Mapping[str, object]] = stored.structured.get(f.section, [])
            item = next(
                (i for n, i in enumerate(items, 1) if f.item in (i.get("id"), f"#{n}")), None
            )
            if item is not None:
                gaps.setdefault(str(item["block_id"]), f.field)
        return gaps

    async def attach_evidence(
        self, document_id: UUID, run_id: UUID, attaches: Sequence[tuple[str, str, str]]
    ) -> RevisionRow | None:
        """Meridian attaches the cites that review run `run_id` found true
        (design-review-loop §6): each `(block id, quote, cite)` puts `[evidence: <cite>]`
        after the sentence that holds the quote; on a block with an `evidence-required` gap,
        in the field that needs it (a list field, as Current Architecture's `evidence`,
        gets the bare cite). One revision by `engine:meridian` on the run's revision, with
        the note "Meridian attached N evidence markers (review <run>)", and no review
        request (else the loop never ends) and no owner Accept (owner ruling). None for no
        attach. Raises `StaleBase` when a revision came after the run's, `LookupError`."""
        if not attaches:
            return None
        doc = await self._document(document_id)
        run = await self._store.get_run(run_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None or latest.id != run.base_revision_id:
            raise StaleBase(f"a revision came after the one that run {run_id} reviewed")
        stored = StoredContent.model_validate(latest.content)
        gaps = self._evidence_gaps(stored, await self._ancestors(doc))
        rules = self._declaration.normalization
        places = quotable_places(self._declaration, stored)
        content = stored
        for block, quote, cite in attaches:
            normalized = folded(quote, rules)  # as `_check_claims` found it
            place = next(
                (p for b, p, t in places if b == block and normalized in t.replace("`", "")), None
            )
            op = _attach_op(self._declaration, content, block, place, quote, cite, gaps.get(block))
            content = apply_changes(content, [op], engine().as_str(), declaration=self._declaration)
        n = len(attaches)
        note = f"Meridian attached {n} evidence marker{'s' if n > 1 else ''} (review {run_id})"
        revision = self._new_revision(
            uuid4(), doc.id, doc.doc_type, latest.seq, content, engine(), attach_note=note
        )
        return await self._store.attach_revision(revision)

    def research_base(self, doc: DocumentRow, latest: RevisionRow | None) -> StoredContent:
        """The content that research is stored on: the latest revision, or for a document with
        no revision (a PRD before its draft) the empty skeleton of its type, which then holds
        only the Research section (research.md §4.5)."""
        if latest is not None:
            return StoredContent.model_validate(latest.content)
        skeleton, _ = build_first_draft(
            self._declaration, doc.doc_type, doc.prefix, {}, engine().as_str()
        )
        return skeleton

    async def store_research(
        self,
        document_id: UUID,
        run_id: UUID,
        claims: Sequence[Mapping[str, object]],
        subjects: Sequence[str],
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> RevisionRow | None:
        """Meridian stores the checked `claims` of research run `run_id`
        (docs/components/research.md §4.5): the claims that the Research section has for
        `subjects` are replaced, each new claim gets its id (an id is never used again), and
        the result is one revision by `engine:meridian` with no review request, because code
        checked each cite. A document with no revision (a PRD before its draft) gets revision 1,
        which holds only the Research section (research.md §4.5). A claim whose text names an id of no item is not stored; the note
        of the revision gives the count. Each subject of `skipped` with no claim gets one
        `skipped` claim with its reason, in the same revision (research-skip spec): the
        owner's wording for the subjects of `by_owner`, else the rule's.
        None when nothing changes. Raises `ValueError` (the
        type has no Research section, `run_id` is not a
        running research run of the document), `StaleBase`, `DocumentNotFound`."""
        doc = await self._document(document_id)
        if all(
            s.id != RESEARCH_SECTION for s in self._declaration.document_type(doc.doc_type).sections
        ):
            raise ValueError("Only a document with a Research section has research")
        run = await self._store.get_run(run_id)
        if not run.is_a(RESEARCH_VERB) or (run.document_id, run.state) != (document_id, "running"):
            raise ValueError(f"run {run_id} is not a running research run of the document")
        latest = await self._store.latest_revision(document_id)
        content = self.research_base(doc, latest)
        known = _item_ids(await self._ancestors(doc))
        used = await self._store.used_item_ids(doc.id)
        changes: list[dict[str, object]] = [
            {"section": RESEARCH_SECTION, "action": "delete", "block_id": str(old["block_id"])}
            for old in content.structured.get(RESEARCH_SECTION, ())
            if old.get("subject") in subjects
        ]
        kept, refused = 0, 0
        for claim in claims:
            insert = {"section": RESEARCH_SECTION, "action": "insert", "block_id": None,
                      "after": None, "item": dict(claim)}  # fmt: skip
            try:  # one claim at a time: a text that names an id of no item skips only its claim
                ops = to_change_ops(
                    self._declaration, doc.doc_type, [*changes, insert], content, known, used
                )
            except LabelsInvalid:
                refused += 1
                continue
            content = apply_changes(
                content, ops, engine().as_str(), declaration=self._declaration, by_code=True
            )
            changes, kept = [], kept + 1
        deleted = bool(changes)
        if changes:  # no claim was stored: the old claims of the subjects still go
            ops = to_change_ops(self._declaration, doc.doc_type, changes, content, known, used)
            content = apply_changes(
                content, ops, engine().as_str(), declaration=self._declaration, by_code=True
            )
        content, left = await self._skipped(doc, content, skipped or {}, engine(), by_owner)
        if not (kept or deleted or left):
            return None
        note = f"Research: {kept} claim{'s' if kept != 1 else ''} ({', '.join(subjects)})"
        if refused:
            note += f"; {refused} not stored (the text names an id of no item)"
        if left:
            note += f"; skipped: {', '.join(left)}"
        revision = self._new_revision(
            uuid4(),
            doc.id,
            doc.doc_type,
            None if latest is None else latest.seq,
            content,
            engine(),
            attach_note=note,
        )
        return await self._store.attach_revision(revision, run_id)

    async def skip_research(
        self, document_id: UUID, reason: str, actor: Actor
    ) -> RevisionRow | None:
        """The owner skips the research (docs/components/research.md §4.5, the `ask` mode):
        each subject of the type that has no claim gets one claim with the status `skipped`
        and the owner's `reason`, so the gate before the next run passes. A subject with
        claims keeps them. On a document with a revision: one revision by `actor`, with no
        review request (a skip states no fact). On a document with no revision (a PRD before
        its draft): no revision; the skip is a research run that skipped each subject, and
        each first draft carries the `skipped` claims (`creation_skip`, research.md §4.7).
        Raises `ValueError` (not a human, a blank reason, a type that takes no research,
        each subject has research or a skip), `RunInProgress`, `StaleBase`,
        `DocumentNotFound`."""
        doc = await self._document(document_id)
        self.check_skip(doc, reason, actor)
        return await self._skip(doc, " ".join(reason.split()), actor)

    async def skip_by_rule(
        self, document_id: UUID, reasons: Mapping[str, str]
    ) -> RevisionRow | None:
        """The rule skips the research (research-skip spec, `rule` mode): each subject of
        `reasons` that has no claim gets one `skipped` claim with its own reason, by
        `engine:meridian`. Else as `skip_research`: on a document with no revision the skip
        is a research run, and each first draft carries it (`creation_skip`). Raises
        `ValueError` (a blank reason, an unknown subject, a type that takes no research,
        each subject of `reasons` has research or a skip), `RunInProgress`, `StaleBase`,
        `DocumentNotFound`."""
        doc = await self._document(document_id)
        for reason in reasons.values():
            self._check_reason(doc, reason)
        return await self._skip(doc, {s: " ".join(r.split()) for s, r in reasons.items()}, engine())

    async def _skip(
        self, doc: DocumentRow, reason: str | Mapping[str, str], actor: Actor
    ) -> RevisionRow | None:
        """The skip of `skip_research` (the owner's `reason`) and of `skip_by_rule` (the
        rule's reason of each subject)."""
        latest = await self._store.latest_revision(doc.id)
        if latest is None and await self.creation_skip(doc.id) is not None:
            raise ValueError("Each subject has research or a skip; nothing is left to skip")
        content, left = await self._skipped(doc, self.research_base(doc, latest), reason, actor)
        if not left:
            raise ValueError("Each subject has research or a skip; nothing is left to skip")
        if latest is None:
            # shortcut: the run's start and its success are two transactions; a crash between
            # them leaves a running run until the restart sweep (low probability)
            run = await self._store.start_run(doc.id, RESEARCH_VERB, None, None)
            by = "the owner" if isinstance(reason, str) else "the rule"
            usage: dict[str, object] = {
                "research": {
                    "skipped": reason if isinstance(reason, str) else {s: reason[s] for s in left},
                    "by": actor.as_str(),
                },
                "result": f"Research skipped by {by}: {', '.join(left)}.",
            }
            await self._store.succeed_run(run.id, doc.id, 1, usage)
            return None
        revision = self._new_revision(
            uuid4(),
            doc.id,
            doc.doc_type,
            latest.seq,
            content,
            actor,
            attach_note=f"Research skipped: {', '.join(left)}",
        )
        return await self._store.attach_revision(revision)

    async def creation_skip(
        self, document_id: UUID
    ) -> tuple[str | Mapping[str, str], Actor] | None:
        """The skip of the research of a document that has no revision yet (a PRD before its
        draft), from the newest research run that skipped: the owner's reason and the owner
        (`skip_research`), or the rule's reason of each subject and the engine
        (`skip_by_rule`). None when the newest research run did research, or there is none."""
        for run in await self._store.runs_for(document_id):  # newest first
            if not run.is_a(RESEARCH_VERB) or run.state != "succeeded":
                continue
            record = (run.usage or {}).get("research")
            if not isinstance(record, dict):
                return None
            skipped, by = record.get("skipped"), record.get("by")
            if isinstance(skipped, str) and isinstance(by, str):
                return skipped, operator(by)  # the owner's skip is a human's (`check_skip`)
            if isinstance(skipped, dict) and by == engine().as_str():
                return skipped, engine()  # the rule's skip (`skip_by_rule`)
            return None
        return None

    async def skip_reasons(
        self, document_id: UUID, reasons: Mapping[str, str], by_owner: Collection[str] = ()
    ) -> dict[str, str]:
        """The reasons of a research run's skipped subjects (`store_research`), checked before
        the run starts and with their whitespace joined: each is not blank and plain text, the
        type takes research, and no claim they make names an id of no item (tried on the
        latest content, so a refused store cannot lose the run's claims). Raises
        `ValueError`, `DocumentNotFound`."""
        doc = await self._document(document_id)
        for reason in reasons.values():
            self._check_reason(doc, reason)
        joined = {s: " ".join(r.split()) for s, r in reasons.items()}
        latest = await self._store.latest_revision(doc.id)
        await self._skipped(doc, self.research_base(doc, latest), joined, engine(), by_owner)
        return joined

    async def research_check(self, document_id: UUID) -> ResearchCheck | None:
        """The newest research-skip check of the document while its research step waits (no
        claim in the Research section and no skip before any revision), else None. Its
        sources are read back with no repeat, sorted."""
        check = next(
            (r for r in await self._store.runs_for(document_id) if r.is_a(RESEARCH_SKIP_VERB)),
            None,
        )
        if check is None:
            return None
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            if await self.creation_skip(document_id) is not None:
                return None
        elif StoredContent.model_validate(latest.content).structured.get(RESEARCH_SECTION):
            return None
        record = (check.usage or {}).get("research_skip")
        if not isinstance(record, dict):  # running or failed: no verdicts
            record = {}
        return ResearchCheck(
            run_id=check.id,
            state=check.state,
            verdicts=list(record.get("verdicts", [])),
            always=list(record.get("always", [])),
            sources=sorted(set(record.get("sources", []))),
            reason=check.reason,
        )

    def check_skip(self, doc: DocumentRow, reason: str, actor: Actor) -> None:
        """Raises `ValueError` unless `actor` may skip the research of `doc` with `reason`:
        a human, a reason that is not blank and plain text, a document that takes research."""
        _require_human(actor, "skip the research")
        self._check_reason(doc, reason)

    def _check_reason(self, doc: DocumentRow, reason: str) -> None:
        """Raises `ValueError` unless `reason` is not blank and plain text and `doc` takes
        research."""
        if not reason.strip():
            raise ValueError("a skip needs a reason")
        _require_plain(reason, "the reason")
        if refusal := research_refusal(self._declaration.document_type(doc.doc_type), doc.state):
            raise ValueError(refusal)

    async def _skipped(
        self,
        doc: DocumentRow,
        content: StoredContent,
        reason: str | Mapping[str, str],
        actor: Actor,
        by_owner: Collection[str] = (),
    ) -> tuple[StoredContent, list[str]]:
        """`content` with one `skipped` claim for each subject that has no claim, and those
        subjects (none: `content` as it is): with the owner's `reason` (a string: each
        subject), or with the reason of each subject of `reason` (a mapping: only those
        subjects; the owner's wording for the subjects of `by_owner`, else the rule's).
        Raises `ValueError` (an unknown subject; the reason names an id of no item)."""
        section = self._declaration.document_type(doc.doc_type).section(RESEARCH_SECTION)
        assert section.item is not None  # the declaration's research section holds claims
        done = {c.get("subject") for c in content.structured.get(RESEARCH_SECTION, ())}
        subjects = next(f.values for f in section.item.fields if f.name == "subject")
        if isinstance(reason, str):
            claims = {s: f"Skipped by the owner: {' '.join(reason.split())}" for s in subjects}
        else:
            if unknown := sorted(set(reason) - set(subjects)):
                raise ValueError(
                    f"unknown subject {unknown[0]!r}; the subjects are {', '.join(subjects)}"
                )
            claims = {
                s: f"Skipped by {'the owner' if s in by_owner else 'the rule'}: {r}"
                for s, r in reason.items()
            }
        left = [s for s in subjects if s not in done and s in claims]
        if not left:
            return content, left
        changes = [
            {"section": RESEARCH_SECTION, "action": "insert", "block_id": None, "after": None,
             "item": {"subject": s, "claim": claims[s], "status": "skipped"}}
            for s in left
        ]  # fmt: skip
        try:
            ops = to_change_ops(
                self._declaration,
                doc.doc_type,
                changes,
                content,
                _item_ids(await self._ancestors(doc)),
                await self._store.used_item_ids(doc.id),
            )
        except LabelsInvalid:
            raise ValueError(
                "the reason names an id of no item; write the reason without that id"
            ) from None
        content = apply_changes(
            content, ops, actor.as_str(), declaration=self._declaration, by_code=True
        )
        return content, left

    async def answer_fixes_since(
        self, document_id: UUID, started_at: datetime
    ) -> list[tuple[SuggestionRow, ThreadRow]]:
        """Each suggestion of an answer run (`RunRow.item_id`) accepted at or after
        `started_at`, oldest first, with the item it answers (design-review-loop §4)."""
        answers = {r.id: r.item_id for r in await self._store.runs_for(document_id) if r.item_id}
        threads = {t.id: t for t in await self._store.threads(document_id)}
        return sorted(
            (
                (s, threads[answers[s.run_id]])
                for s in await self._store.suggestions(document_id)
                if s.state == "accepted"
                and s.decided_at is not None
                and s.decided_at >= started_at
                and answers.get(s.run_id) in threads
            ),
            key=lambda pair: pair[0].decided_at or started_at,
        )

    async def fail_run(
        self, run_id: UUID, reason: str, attempts: int, usage: dict[str, object] | None
    ) -> RunRow:
        """Mark a running run failed, which releases the lock. Raises `LookupError` (no such
        run) and `ValueError` (not running)."""
        return await self._store.fail_run(run_id, reason, attempts, usage)

    async def add_run_usage(self, run_id: UUID, usage: dict[str, object]) -> None:
        """Merge `usage` into run `run_id`'s usage, key by key. Raises `LookupError`."""
        await self._store.add_run_usage(run_id, usage)

    async def fail_running_runs(self, reason: str) -> int:
        """Mark every running run failed (at start); returns how many."""
        return await self._store.fail_running_runs(reason)

    async def list_documents(self) -> list[DocumentRow]:
        """Every document with its derived state, newest first."""
        return await self._store.list_documents()

    async def thread_messages(self, document_id: UUID) -> list[ThreadMessageRow]:
        """Every message of every thread of the document, oldest first. Raises
        `DocumentNotFound`."""
        await self._document(document_id)
        return await self._store.thread_messages(document_id)

    async def threads(self, document_id: UUID) -> list[ThreadRow]:
        """Every thread of the document, open or closed, oldest first. Raises
        `DocumentNotFound`."""
        await self._document(document_id)
        return await self._store.threads(document_id)

    async def changed_blocks(self, document_id: UUID) -> set[UUID]:
        """The settled items whose block changed since they were decided: the block's
        (for an item on a section heading, its whole section's) normalized content in the latest revision differs from (or is gone since) that in
        `decided_on_revision`, each revision read under its own declaration, and a revision
        other than Meridian's attach revisions changed it. An open item,
        or one with no deciding revision or no such block in it, is never in the set.
        Raises `DocumentNotFound`."""
        threads = await self.threads(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            return set()
        contents = {latest.id: _block_contents(latest)}
        rows: list[RevisionRow] | None = None
        changed = set()
        for thread in threads:
            decided = thread.decided_on_revision
            if thread.state == "open" or decided is None:
                continue
            if decided not in contents:
                row = await self._store.get_revision(decided)
                contents[decided] = {} if row is None else _block_contents(row)
            then = contents[decided].get(thread.block_id)
            if then is None or contents[latest.id].get(thread.block_id) == then:
                continue
            if rows is None:
                rows = await self._store.revisions(document_id)
            # A block that only Meridian's attach revisions changed is unchanged (§6).
            start = next((n for n, r in enumerate(rows) if r.id == decided), len(rows))
            after = rows[start:]
            for before, now in itertools.pairwise(after):
                if now.saved_by == engine().as_str():
                    continue
                for r in (before, now):
                    if r.id not in contents:
                        contents[r.id] = _block_contents(r)
                if contents[before.id].get(thread.block_id) != contents[now.id].get(
                    thread.block_id
                ):
                    changed.add(thread.id)
                    break
        return changed

    async def get_run(self, run_id: UUID) -> RunRow:
        """Raises `LookupError` for an unknown run."""
        return await self._store.get_run(run_id)

    async def runs_for(self, document_id: UUID) -> list[RunRow]:
        """Every run of the document, newest first."""
        return await self._store.runs_for(document_id)

    async def running_runs(self) -> list[RunRow]:
        """The newest run of each document, when it is running."""
        return await self._store.running_runs()

    async def insert_evidence_checks(self, rows: Sequence[EvidenceCheck]) -> None:
        """Store a review run's evidence rows (design-evidence §1.4 rule 4)."""
        await self._store.insert_evidence_checks(rows)

    async def set_explanations(self, rows: Sequence[tuple[UUID, Json]]) -> None:
        """Write the explain session's explanation of each thread of `rows` (readable-items
        §3.5), in one transaction."""
        await self._store.set_explanations(rows)

    async def set_owner_brief(self, revision_id: UUID, brief: Json) -> None:
        """Write the owner brief of reviewed revision `revision_id` (owner-brief §3.5)."""
        await self._store.set_owner_brief(revision_id, brief)

    async def owner_brief(self, document_id: UUID) -> tuple[int, Json] | None:
        """The seq and the owner brief of the document's newest revision that has one; None
        when none has (owner-brief §3.5)."""
        return await self._store.owner_brief(document_id)

    async def verified_evidence(
        self, document_id: UUID
    ) -> dict[tuple[str, str | None], str | None]:
        """Each (cite, block hash) that a review read and found true, with the commit it was
        read at."""
        return await self._store.verified_evidence(document_id)

    async def open_evidence_findings(self, document_id: UUID) -> dict[tuple[str, str | None], UUID]:
        """Each (cite, block hash) with an open finding item, and that item."""
        return await self._store.open_evidence_findings(document_id)

    async def latest_evidence_checks(self, document_id: UUID) -> list[EvidenceCheck]:
        """The evidence rows of the document's latest succeeded review run ([] for none)."""
        return await self._store.latest_evidence_checks(document_id)

    async def document_view(self, document_id: UUID) -> DocumentView:
        """The document with its derived state, latest revision, live proposal and open
        threads. Raises `DocumentNotFound`."""
        return DocumentView(
            document=await self._document(document_id),
            latest_revision=await self._store.latest_revision(document_id),
            live_proposal=await self._store.live_proposal(document_id),
            open_threads=tuple(await self._store.open_threads(document_id)),
        )

    async def latest_and_open_threads(
        self, document_id: UUID
    ) -> tuple[RevisionRow | None, list[ThreadRow]]:
        """The latest revision and the open threads of a document that the caller has read:
        no check that it exists."""
        return (
            await self._store.latest_revision(document_id),
            await self._store.open_threads(document_id),
        )

    async def diff_view(
        self, document_id: UUID, *, against_seq: int | None = None
    ) -> tuple[BlockChange, ...]:
        """With `against_seq`: the latest revision against that one. Without: the live
        proposal against the latest revision. Raises `ValueError` when neither is
        available (no live proposal and no `against_seq`, or no such revision) and
        `DocumentNotFound`.

        Two revisions are each read under their own declaration's normalization rules
        (piece-2 §3), so two revisions saved under one older version show no change that
        version never had. The latest revision is likewise read under its own rules
        against a live proposal, and the proposal as its save will freeze it: re-derived
        under the current rules (`_current`), so a declaration change shows here first."""
        await self._document(document_id)
        rules = self._declaration.normalization
        latest = await self._store.latest_revision(document_id)
        if against_seq is not None:
            old = await self._store.revision(document_id, against_seq)
            if old is None or latest is None:
                raise ValueError(f"revision {against_seq} does not exist")
            return diff(
                StoredContent.model_validate(old.content),
                StoredContent.model_validate(latest.content),
                rules=load_declaration(latest.declaration_version).normalization,
                base_rules=load_declaration(old.declaration_version).normalization,
            )
        live = await self._store.live_proposal(document_id)
        if live is None:
            raise ValueError("no live proposal to diff; name a revision with against_seq")
        return diff(
            StoredContent.model_validate(latest.content) if latest is not None else None,
            self._current(StoredContent.model_validate(live.content), latest),
            rules=rules,
            base_rules=(
                load_declaration(latest.declaration_version).normalization
                if latest is not None
                else None
            ),
        )

    def _current(self, content: StoredContent, latest: RevisionRow | None) -> StoredContent:
        """`content` with its narrative text re-derived under this declaration's rules
        when the latest revision was saved under another version: a draft moves to the
        latest version at its next save (piece-2 §3), so its untouched blocks must not keep
        the old rules' text. A proposal records no version; one with no revision under it
        is re-derived too, a no-op when it was written under these rules."""
        # An item of a section that got its id pattern in a later version gets its id here.
        # Also for a revision of this version: a save that does not come through here (a
        # review's evidence marks) can move a document to this version with no ids.
        content = with_item_ids(self._declaration, content)
        if latest is not None and latest.declaration_version == self._declaration.version:
            return content
        return renormalized(content, self._declaration.normalization)

    async def _save_closes(
        self,
        document_id: UUID,
        revision_id: UUID,
        seq: int,
        final: StoredContent,
        edited: Sequence[BlockChange],
        live: ProposalRow | None,
        moved: Mapping[str, str],
        old: StoredContent | None,
    ) -> tuple[list[ThreadClose], list[ThreadReanchor]]:
        """The thread closes and moves riding in a save. `edited` is the operator's edits
        only (final against the content before them), so the agent's own change never
        closes the items raised on its proposal. A comment closes by citation or by hand,
        never by an edit. A thread on a deleted block follows its successor (`moved`: the
        block newly minted in its section with the same normalized content), noted on the
        thread, and is judged there; with none, it is withdrawn -- except an item a child
        raised on a deleted item of `old` (the latest revision before the save), which moves
        to its section header with "<id> (now removed)" before its text and in its note, and
        stays open (design-evidence §2)."""
        cited = {
            str(ref)
            for op in (live.change_list or [] if live is not None else [])
            for ref in op.get("addresses", ())
        }
        changed = {c.block_id for c in edited if c.kind == "text_changed"}
        present = final.block_ids()
        closes: dict[UUID, ThreadClose] = {}
        reanchors: list[ThreadReanchor] = []
        for thread in await self._store.open_threads(document_id):
            anchor = thread.block_id if thread.block_id in present else moved.get(thread.block_id)
            if anchor is None and thread.origin_document_id is not None and old is not None:
                section, item_id = _item_at(old, thread.block_id)
                if section is not None:
                    anchor = final.section_headers[section]
                    body = (
                        f"{item_id} (now removed): the item was deleted in revision {seq}."
                        f" Re-anchored from block {thread.block_id} to the section header."
                    )
                    note = NewThreadMessage(uuid4(), thread.id, body, _ENGINE)
                    prefix = f"{item_id} (now removed): "
                    reanchors.append(ThreadReanchor(thread.id, anchor, note, prefix))
                    continue
            if anchor is not None and anchor != thread.block_id:
                reanchors.append(_reanchor(thread, anchor, f"revision {seq}"))
            if thread.kind == "comment" and str(thread.id) in cited:
                state, reason = "addressed", f"addressed in revision {seq}"
            elif anchor is None:
                state, reason = "withdrawn", f"block deleted in revision {seq}"
            elif anchor in changed and thread.kind != "comment":
                state = "answered" if thread.kind == "question" else "edited"
                reason = f"{state} in revision {seq}"
            else:
                continue
            closes[thread.id] = ThreadClose(thread.id, state, reason, revision_id)
        return list(closes.values()), reanchors

    async def comment(self, document_id: UUID, block_id: str, body: str, actor: Actor) -> ThreadRow:
        """A comment, by the operator or an agent (spec §7), on any block of the current
        revision or the live proposal, headers included. It records where it was raised:
        the live proposal when that holds the block, else the latest revision. The thread
        and its message land in one transaction. Raises `ValueError` (blank body, unknown
        block) and `DocumentNotFound`."""
        if not body.strip():
            raise ValueError("a comment needs text")
        _require_plain(body, "the comment")
        await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        on_proposal = on_revision = None
        if live is not None and block_id in StoredContent.model_validate(live.content).block_ids():
            on_proposal = live.id
        elif (
            latest is not None
            and block_id in StoredContent.model_validate(latest.content).block_ids()
        ):
            on_revision = latest.id
        else:
            raise ValueError(f"unknown block {block_id!r}")
        new = NewThread(
            id=uuid4(),
            document_id=document_id,
            block_id=block_id,
            kind="comment",
            raised_on_proposal=on_proposal,
            raised_on_revision=on_revision,
        )
        message = NewThreadMessage(id=uuid4(), thread_id=new.id, body=body, author=actor.as_str())
        (thread,) = await self._store.insert_threads([new], [message])
        return thread

    async def raise_items(
        self,
        document_id: UUID,
        review_items: Sequence[ReviewItem],
        author: Actor,
        *,
        run_id: UUID | None = None,
    ) -> list[ThreadRow]:
        """Review items raised with no content change (spec §7; piece 4's review mode).
        `run_id` is the run making the write, exempt from its own lock.

        They are what the live proposal is reviewed for when one is live, else the latest
        revision: anchors resolve against that content (spec §5's translation at the
        door), the items are checked like a submission's (kinds, ratings, anchors, forced
        ratings), and each thread records where it was raised. Threads and their first
        messages land in one transaction. Raises `ValueError` (no items, no content yet),
        `ChecksFailed` (nothing stored; a control character in a note is a `door-control`
        finding), `DocumentNotFound`.
        """
        if not review_items:
            raise ValueError("no review items to raise")
        doc = await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        row: ProposalRow | RevisionRow | None = live if live is not None else latest
        if row is None:
            raise ValueError("the document has no content yet; nothing to review")
        content = StoredContent.model_validate(row.content)
        local, pairs = await self._routed(doc, review_items, author)
        if local:
            pairs = (
                self._item_threads(
                    document_id, content, local, author, proposal=live, revision=latest
                )
                + pairs
            )
        return await self._store.insert_threads(
            [t for t, _ in pairs], [m for _, m in pairs], run_id
        )

    def _item_threads(
        self,
        document_id: UUID,
        content: StoredContent,
        review_items: Sequence[ReviewItem],
        author: Actor,
        *,
        proposal: ProposalRow | None = None,
        revision: RevisionRow | None = None,
    ) -> list[tuple[NewThread, NewThreadMessage]]:
        """The items checked at the item level (kinds, ratings, anchors, forced ratings)
        against `content`, as threads with their first messages, raised on `proposal` when
        given, else on `revision`. An item on an operation is anchored on its contract first
        (`op_anchor`), so the checks and the threads use the same anchor. Raises
        `ChecksFailed`."""
        review_items = [op_anchor(i) for i in review_items]
        findings = review_item_findings(self._declaration, content, review_items)
        if findings:
            raise ChecksFailed(findings)
        pairs = []
        for item in review_items:
            thread = NewThread(
                id=uuid4(),
                document_id=document_id,
                block_id=item_anchor(content, item),
                kind=item.kind,
                severity=_severity(item.rating),
                class_=item.class_,
                raised_on_proposal=proposal.id if proposal is not None else None,
                raised_on_revision=(
                    revision.id if proposal is None and revision is not None else None
                ),
            )
            message = NewThreadMessage(
                id=uuid4(), thread_id=thread.id, body=item.note, author=author.as_str()
            )
            pairs.append((thread, message))
        return pairs

    async def _routed(
        self, doc: DocumentRow, review_items: Sequence[ReviewItem], author: Actor
    ) -> tuple[list[ReviewItem], list[tuple[NewThread, NewThreadMessage]]]:
        """The items with no `parent_item`, and the others as threads on the
        ancestor that holds the item (design-evidence §2): each anchored on its item in that
        ancestor's latest revision, checked at the item level there, with `doc` as its origin. It keeps the review's
        rating (§2.1, owner ruling 2026-11-29). Raises `ChecksFailed` (`doc` has no parent, or an item no ancestor's
        latest revision has, a failed item check)."""
        review_items = [op_anchor(i) for i in review_items]
        local = [i for i in review_items if i.parent_item is None]
        routed = [i for i in review_items if i.parent_item is not None]
        if not routed:
            return local, []
        if doc.parent_id is None:
            raise ChecksFailed(
                [
                    _finding(
                        "review-anchor-unresolved",
                        "parent_item",
                        f"a {type_name(doc.doc_type)} has no parent; give no parent_item",
                    )
                    for i in routed
                ]
            )
        latest_of = await self._ancestor_latest(doc)
        homes = await self.ancestor_item_homes(doc.id)
        missing = [i for i in routed if i.parent_item not in homes]
        if missing:
            raise ChecksFailed(
                [
                    _finding(
                        "review-anchor-unresolved",
                        "parent_item",
                        f"no ancestor's latest revision has item {i.parent_item}",
                    )
                    for i in missing
                ]
            )
        by_home: dict[UUID, list[tuple[int, ReviewItem]]] = {}
        for n, i in enumerate(routed):
            assert i.parent_item is not None  # `routed` has only such items
            by_home.setdefault(homes[i.parent_item], []).append((n, i))
        built: dict[int, tuple[NewThread, NewThreadMessage]] = {}
        for home, group in by_home.items():
            content = StoredContent.model_validate(latest_of[home].content)
            section_of = {
                str(entry.get("id")): section
                for section, entries in content.structured.items()
                for entry in entries
            }
            anchored = [
                i.model_copy(
                    update={
                        "section": section_of[str(i.parent_item)],
                        "item": i.parent_item,
                        "parent_item": None,
                    }
                )
                for _, i in group
            ]
            pairs = self._item_threads(home, content, anchored, author, revision=latest_of[home])
            built.update({n: p for (n, _), p in zip(group, pairs, strict=True)})
        pairs = [built[n] for n in range(len(routed))]
        # The child's own place of each finding, so that a rejection with `fix_in_child`
        # can raise it there (the ancestor is right, the child changes).
        places = [{"child_section": i.section, "child_item": i.item} for i in routed]
        return local, [
            (replace(t, origin_document_id=doc.id, anchor_meta=place), m)
            for (t, m), place in zip(pairs, places, strict=True)
        ]

    async def thread(self, thread_id: UUID) -> ThreadRow:
        """One item. Raises `ThreadNotFound`."""
        return await self._thread(thread_id)

    async def reply(
        self, thread_id: UUID, body: str, actor: Actor, *, run_id: UUID | None = None
    ) -> ThreadMessageRow:
        """A reply on a thread, from the operator or the agent; `run_id` is the run making
        the write, exempt from its own lock. Raises `ThreadNotFound`
        and `ValueError` for a blank body."""
        if not body.strip():
            raise ValueError("a reply needs text")
        _require_plain(body, "the reply")
        await self._thread(thread_id)
        return await self._store.add_message(
            NewThreadMessage(id=uuid4(), thread_id=thread_id, body=body, author=actor.as_str()),
            run_id,
        )

    async def accept_item(
        self, thread_id: UUID, actor: Actor, calls: Collection[int] | None = None
    ) -> None:
        """Accept an open review item. A comment is closed, so it raises `ValueError`. A
        question is accepted once the owner has replied to it: the owner closes an answered
        question with Accept when the answer is final (owner ruling B, 2026-11-26); one with
        no owner reply raises `ValueError`. A reopened item of any kind is accepted ("Accept
        the point", DEC-0019), and so is the list "The agent's calls" (`CALLS_CLASS`): the
        owner keeps the list (design-evidence §3)."""
        thread = await self._open_thread(thread_id, actor, "accept")
        if (
            thread.kind == "question"
            and thread.reopened_at is None
            and thread.class_ != CALLS_CLASS
            and not any(
                m.thread_id == thread_id and m.author.startswith("human:")
                for m in await self._store.thread_messages(thread.document_id)
            )
        ):
            raise ValueError("a question with no owner reply is answered, rejected or deferred")
        if thread.kind == "comment":
            raise ValueError("a comment is closed with close_comment, not accepted")
        if thread.class_ == CALLS_CLASS:
            # before the close: a refused save keeps it open
            await self._keep_calls(thread, actor, calls)
        await self._store.set_thread_state(
            thread_id, "accepted", f"accepted by {actor.as_str()}", None
        )

    async def _keep_calls(
        self, thread: ThreadRow, actor: Actor, selected: Collection[int] | None = None
    ) -> None:
        """The owner keeps the calls list `thread` of a plan (plan-clarifications §8): each
        line that code wrote (`CALL_MARK`) becomes an item of Clarifications with the source
        `call` and the home `plan`, and its work order names it in `keeps`. A call that the
        section has already is not written again. A line whose work order is gone, or whose
        text names an id of no item, is not kept; the note of the revision gives the count. Nothing for a list with no
        such line (a design round's list), or a type whose Clarifications have no home. The
        revision opens no review request: the review read each call, and the owner kept it.

        `selected` (the page's check boxes): the numbers of the calls to keep; None keeps
        each call. A call that is not selected is not written. Raises `ValueError` for a
        number that the list does not have, and for an empty selection, before any write."""
        doc = await self._document(thread.document_id)
        orders = work_order_section(self._declaration.document_type(doc.doc_type))
        latest = await self._store.latest_revision(doc.id)
        first = next(
            (m.body for m in await self._store.thread_messages(doc.id) if m.thread_id == thread.id),
            "",
        )
        numbered = [(int(n), rest) for n, *rest in _CALL_LINE.findall(first)]
        if selected is not None and numbered and not selected:
            raise ValueError("select the calls to keep first")
        if selected is not None and (unknown := set(selected) - {n for n, _ in numbered}):
            raise ValueError(f"the list has no call {min(unknown)}")
        lines = [rest for n, rest in numbered if selected is None or n in selected]
        if orders is None or orders.item is None or latest is None or not lines:
            return
        stored = StoredContent.model_validate(latest.content)
        if _HOME_FIELD not in _field_names(self._declaration, stored):
            return
        with _nesting_as_finding():
            before = self._current(stored, latest)
        known = _item_ids(await self._ancestors(doc))
        used = await self._store.used_item_ids(doc.id)
        content, kept, skipped = before, 0, 0
        for order_id, question, call in lines:
            entries = content.structured.get(_CLARIFICATIONS, ())
            if any((e.get("about"), e.get("question")) == (order_id, question) for e in entries):
                continue  # kept before: a second Accept after a failed close
            order = next(
                (o for o in content.structured.get(orders.id, ()) if o.get("id") == order_id), None
            )
            if order is None:  # a fix run removed the work order: no `keeps` can name the call
                skipped += 1
                continue
            entry = {"label": "NEW-1", "about": order_id, "question": question, "answer": call,
                     "source": "call", "home": "plan"}  # fmt: skip
            item = {f.name: order[f.name] for f in orders.item.fields if f.name in order}
            item["keeps"] = [*listed(order.get("keeps")), "NEW-1"]
            changes: list[dict[str, object]] = [
                {"section": _CLARIFICATIONS, "action": "insert", "block_id": None, "after": None,
                 "item": entry},
                {"section": orders.id, "action": "replace", "block_id": str(order["block_id"]),
                 "after": None, "item": item},
            ]  # fmt: skip
            try:  # one call at a time: a text that names an id of no item skips only its line
                ops = to_change_ops(self._declaration, doc.doc_type, changes, content, known, used)
            except LabelsInvalid:
                skipped += 1
                continue
            content = apply_changes(content, ops, actor.as_str(), declaration=self._declaration)
            kept += 1
        if not kept:
            return
        note = f"Kept calls: {kept} clarification{'s' if kept > 1 else ''} added"
        if left := len(numbered) - len(lines):
            note += f"; {left} not selected"
        if skipped:
            note += (
                f"; {skipped} not kept (the work order is gone, or the text names an id of no item)"
            )
        await self._store.attach_revision(
            self._new_revision(
                uuid4(), doc.id, doc.doc_type, latest.seq, content, actor, attach_note=note
            )
        )

    async def reject_item(
        self, thread_id: UUID, reason: str, actor: Actor, *, fix_in_child: bool = False
    ) -> None:
        """Reject an open item with a typed reason (`ValueError` when blank).

        Rejecting a blocking item requests the agent's review of the latest
        revision in the same transaction (reason 'rejection', naming the thread): the
        agent's one response comes from it (piece-4 decision 6), and ratification waits
        for it. An advisory rejection is not re-examined and requests nothing; nor does a
        rejection before the first save, whose review then carries the response. A
        reopened item cannot be rejected again (`ValueError`; DEC-0019).

        With `fix_in_child`, on an item that a child raised on this document: this
        document is right, so the child changes. The same finding is raised on the child, as a
        blocking conflict at the child's recorded place (its section when the item is
        gone), so that it does not disappear with the rejection. `ValueError` for a local
        item, or a routed one with no recorded place."""
        if not fix_in_child:
            await self._settle(thread_id, "rejected", reason, actor)
            return
        _require_plain(reason, "the reason")
        thread = await self._thread(thread_id)
        if thread.origin_document_id is None:
            raise ValueError(
                "fix_in_child applies only to an item that a child raised on an ancestor"
            )
        place = thread.anchor_meta if isinstance(thread.anchor_meta, dict) else {}
        if not place.get("child_section"):
            raise ValueError(
                "this item has no recorded place in the child; reject it and raise the"
                " finding on the child by hand"
            )
        pairs = await self._child_conflict(thread, place, reason)
        # One transaction: a rejection whose child finding could not be saved would lose it.
        await self._settle(thread_id, "rejected", reason, actor, also=pairs)

    async def _child_conflict(
        self, thread: ThreadRow, place: Mapping[str, object], reason: str
    ) -> list[tuple[NewThread, NewThreadMessage]]:
        """The child thread of a `fix_in_child` rejection, checked before anything is saved:
        a blocking conflict at the child's place, with the finding and the owner's reason."""
        assert thread.origin_document_id is not None
        child = await self._document(thread.origin_document_id)
        latest = await self._store.latest_revision(child.id)
        if latest is None:
            raise ValueError("the child has no revision")
        content = StoredContent.model_validate(latest.content)
        parent = type_name((await self._document(thread.document_id)).doc_type)
        finding = next(
            (m.body for m in await self._store.thread_messages(thread.document_id)
             if m.thread_id == thread.id),
            "",
        )  # fmt: skip
        note = (
            f"The owner rejected this on the {parent}: the {parent} is right, so this document"
            f" changes. The finding: {finding} The owner's reason: {reason}"
        )
        item = ReviewItem.model_validate(
            {"kind": self._declaration.classed_kind, "rating": "blocking", "class": "conflict",
             "section": place["child_section"], "item": place.get("child_item"), "note": note}
        )  # fmt: skip
        try:
            return self._item_threads(child.id, content, [item], engine(), revision=latest)
        except ChecksFailed:
            if item.item is None:
                raise
            # The child's item is gone since: the finding goes on its section.
            section_item = item.model_copy(update={"item": None})
            return self._item_threads(child.id, content, [section_item], engine(), revision=latest)

    async def defer_item(self, thread_id: UUID, reason: str, actor: Actor) -> None:
        """Defer an open item, a blocking one included except in a low-level TDD: the
        recorded lowering that takes it out of the ratification gate (`ValueError` when the
        reason is blank). A blocking deferral requests a review like a rejection (reason
        'deferral'; DEC-0019), and a reopened item cannot be deferred again. A blocking item
        of a low-level TDD, or one a child raised on an ancestor, is not deferred
        (`can_defer`): it is answered or rejected."""
        await self._settle(thread_id, "deferred", reason, actor)

    async def reopen_item(
        self, thread_id: UUID, evidence: str, actor: Actor, *, run_id: UUID | None = None
    ) -> ThreadRow:
        """The review's challenge of a reason (DEC-0019): reopen a rejected or deferred
        blocking item, once, with `evidence` as a reply; it gates again. Engine
        or agent only; `run_id` is the run making the write, exempt from its own lock.
        Raises `ValueError` (a human actor, blank evidence, any other item, a second
        reopen), `ThreadNotFound`, `RunInProgress`."""
        if actor.kind not in ("engine", "agent") or not actor.id.strip():
            raise ValueError(f"only the review reopens an item, not a human; got {actor.as_str()}")
        if not evidence.strip():
            raise ValueError("a reopen needs evidence")
        _require_plain(evidence, "the evidence")
        thread = await self._thread(thread_id)
        if thread.severity != "blocking":
            raise ValueError("only a blocking item is reopened")
        return await self._store.reopen_thread(
            NewThreadMessage(id=uuid4(), thread_id=thread_id, body=evidence, author=actor.as_str()),
            run_id,
        )

    async def overrule_item(self, thread_id: UUID, reason: str, actor: Actor) -> ThreadRow:
        """Overrule a reopened item with a typed reason: it closes `overruled`, final, with
        no second round (DEC-0019). Human only. Raises `ValueError` (blank reason, an item
        that is not open and reopened), `ThreadNotFound`, `RunInProgress`."""
        if not reason.strip():
            raise ValueError("an overrule needs a typed reason")
        _require_plain(reason, "the reason")
        thread = await self._open_thread(thread_id, actor, "overrule")
        if thread.reopened_at is None:
            raise ValueError("only a reopened item is overruled")
        await self._store.set_thread_state(thread_id, "overruled", reason, None)
        return await self._thread(thread_id)

    async def close_comment(self, thread_id: UUID, actor: Actor) -> None:
        """Close an open operator comment as addressed (`ValueError` for any other kind)."""
        thread = await self._open_thread(thread_id, actor, "close a comment")
        if thread.kind != "comment":
            raise ValueError(f"{thread.kind} items are settled, not closed; only comments close")
        await self._store.set_thread_state(
            thread_id, "addressed", f"closed by {actor.as_str()}", None
        )

    async def _settle(
        self,
        thread_id: UUID,
        state: str,
        reason: str,
        actor: Actor,
        *,
        also: Sequence[tuple[NewThread, NewThreadMessage]] = (),
    ) -> None:
        _require_human(actor, state)
        if not reason.strip():
            raise ValueError(f"{state} needs a typed reason")
        _require_plain(reason, "the reason")
        thread = await self._open_thread(thread_id, actor, state)
        if thread.kind == "comment":
            raise ValueError("a comment is closed with close_comment")
        if thread.reopened_at is not None:
            raise ValueError("A reopened item can only be accepted or overruled")
        routed = thread.origin_document_id is not None
        if state == "deferred" and not can_defer(
            (await self._document(thread.document_id)).doc_type, thread.severity, routed=routed
        ):
            raise ValueError(
                "A blocking item from another document is answered or rejected, not deferred"
                if routed
                else "A blocking item of a low-level TDD is answered or rejected, not deferred"
            )
        review = None
        # The revision the item is decided on: the review reads whether its block changed
        # since (`changed_blocks`).
        latest = await self._store.latest_revision(thread.document_id)
        # Which rejections and deferrals the review judges is DEC-0019, a separate fact
        # from which ratings gate (the declaration's ratification effects).
        # A review of the home reads only it and the documents above it, so it would judge a
        # rejected finding of the review of all plans without the other components (MERIDIAN-132).
        final = state == "rejected" and _from_system_review(thread)
        if thread.severity == "blocking" and latest is not None and not final:
            reason_ = "rejection" if state == "rejected" else "deferral"
            review = NewReviewRequest(uuid4(), thread.document_id, latest.id, reason_, thread.id)
        await self._store.set_thread_state(
            thread_id, state, reason, latest.id if latest is not None else None, review, also
        )

    async def _open_thread(self, thread_id: UUID, actor: Actor, act: str) -> ThreadRow:
        _require_human(actor, act)
        thread = await self._thread(thread_id)
        if thread.state != "open":
            raise ValueError(f"thread {thread_id} is {thread.state}, not open")
        return thread

    async def _thread(self, thread_id: UUID) -> ThreadRow:
        thread = await self._store.get_thread(thread_id)
        if thread is None:
            raise ThreadNotFound(str(thread_id))
        return thread

    async def _document(self, document_id: UUID) -> DocumentRow:
        doc = await self._store.get_document(document_id)
        if doc is None:
            raise DocumentNotFound(str(document_id))
        return doc

    async def _propose(
        self,
        doc: DocumentRow,
        content: StoredContent,
        items: Sequence[ReviewItem],
        change_list: list[dict[str, object]] | None,
        author: Actor,
        live: ProposalRow | None = None,
        *,
        run_id: UUID | None = None,
        attempts: int = 1,
        usage: dict[str, object] | None = None,
    ) -> ProposalRow:
        """Check, translate the items to threads, then store; refuses before storing."""
        items, routed = await self._routed(doc, items, author)
        view = content.as_document_content().model_copy(update={"review_items": tuple(items)})
        ancestors, parts = await self._ancestors(doc), await self._parts_for(doc)
        base = live if live is not None else await self._store.latest_revision(doc.id)
        # An unused operation that the base already has is the owner's: it gates Ratify only.
        # A cycle across components, and an integration failure, that the base has is refused
        # only at Ratify, as at a save (the plan run's repair loop names it).
        left = (
            {
                f
                for f in self._checks(
                    StoredContent.model_validate(base.content).as_document_content(),
                    ancestors,
                    parts,
                )
                if f.code in OWNER_GATE_CODES | _CYCLES_ACROSS | INTEGRATION_CODES
            }
            if base is not None
            else set()
        )
        findings = (
            _door_findings(content, self._declaration.normalization)
            + _note_findings(items)
            + [f for f in _save_findings(self._checks(view, ancestors, parts)) if f not in left]
        )
        if findings:
            raise ChecksFailed(findings)
        anchors = [(item, item_anchor(content, item)) for item in items]
        latest = await self._store.latest_revision(doc.id)
        live = live if live is not None else await self._store.live_proposal(doc.id)
        orphans, reanchors = (
            await self._orphans(doc.id, live, latest, content, "superseded")
            if live is not None
            else ([], [])
        )
        proposal_id = uuid4()
        threads = []
        for item, block_id in anchors:
            thread = NewThread(
                id=uuid4(),
                document_id=doc.id,
                block_id=block_id,
                kind=item.kind,
                severity=_severity(item.rating),
                class_=item.class_,
                raised_on_proposal=proposal_id,
            )
            message = NewThreadMessage(
                id=uuid4(), thread_id=thread.id, body=item.note, author=author.as_str()
            )
            threads.append((thread, message))
        threads += routed
        return await self._store.insert_proposal(
            NewProposal(
                id=proposal_id,
                document_id=doc.id,
                base_revision_id=latest.id if latest is not None else None,
                content=content.model_dump(mode="json"),
                authored_by=author.as_str(),
                change_list=change_list,
            ),
            orphans,
            threads,
            reanchors,
            run_id=run_id,
            attempts=attempts,
            usage=usage,
        )

    async def _orphans(
        self,
        document_id: UUID,
        live: ProposalRow,
        latest: RevisionRow | None,
        successor: StoredContent | None,
        fate: str,
    ) -> tuple[list[ThreadClose], list[ThreadReanchor]]:
        """Open threads anchored to a block only `live` holds: not in the latest revision,
        not in the successor proposal (when there is one). Each follows the block the
        successor newly minted in its section with the same normalized content when there
        is one (spec §5; the move is noted on the thread), and is withdrawn otherwise."""
        kept: set[str] = set()
        if latest is not None:
            kept |= StoredContent.model_validate(latest.content).block_ids()
        with _nesting_as_finding():
            live_content = self._current(StoredContent.model_validate(live.content), latest)
        moved: dict[str, str] = {}
        if successor is not None:
            kept |= successor.block_ids()
            moved = successors(live_content, successor, rules=self._declaration.normalization)
        only_live = live_content.block_ids() - kept
        reason = f"withdrawn: proposal {live.id} was {fate}"
        closes: list[ThreadClose] = []
        reanchors: list[ThreadReanchor] = []
        for thread in await self._store.open_threads(document_id):
            if thread.block_id not in only_live:
                continue
            if thread.block_id in moved:
                reanchors.append(_reanchor(thread, moved[thread.block_id], "the new proposal"))
            else:
                closes.append(ThreadClose(thread.id, "withdrawn", reason, None))
        return closes, reanchors


def _severity(rating: str) -> str:
    """The stored severity: a revision under a declaration before v15 may rate `major`,
    which is stored as `blocking` (migration 0014; both refuse Ratify)."""
    return "blocking" if rating == "major" else rating


def can_defer(doc_type: str, severity: str | None, *, routed: bool = False) -> bool:
    """False for a blocking item of a low-level TDD (its plan needs the answer) and for a
    blocking item that a child raised on an ancestor (`routed`; design-evidence §2.1)."""
    return not (severity == "blocking" and (routed or doc_type == "low-level-tdd"))


def _from_system_review(thread: ThreadRow) -> bool:
    """Whether a review of all plans raised the item (its `anchor_meta`)."""
    meta = thread.anchor_meta
    return isinstance(meta, dict) and meta.get("raised_by") == SYSTEM_REVIEW_VERB


def _homes(
    latest: Mapping[UUID, RevisionRow],
) -> tuple[dict[str, tuple[UUID, UUID]], frozenset[str]]:
    """Each item id of the revisions, mapped to (its document id, its block id), the first
    holder kept; and the ids that two items hold."""
    homes: dict[str, tuple[UUID, UUID]] = {}
    twice: set[str] = set()
    for doc, revision in latest.items():
        for entries in StoredContent.model_validate(revision.content).structured.values():
            for entry in entries:
                if (item := entry.get("id")) is None:
                    continue
                if str(item) in homes:
                    twice.add(str(item))
                else:
                    homes[str(item)] = (doc, UUID(str(entry["block_id"])))
    return homes, frozenset(twice)


def _item_at(content: StoredContent, block_id: str) -> tuple[str | None, str]:
    """(section, item id) of the structured item with block `block_id`, else (None, "")."""
    for section, entries in content.structured.items():
        for entry in entries:
            if entry.get("block_id") == block_id:
                return section, str(entry.get("id"))
    return None, ""


def _reanchor(thread: ThreadRow, block_id: str, where: str) -> ThreadReanchor:
    """The move of `thread` to `block_id`, with the engine's note recording it."""
    body = (
        f"Re-anchored from block {thread.block_id} to block {block_id}: the block was "
        f"deleted and its content reinserted in {where}."
    )
    note = NewThreadMessage(id=uuid4(), thread_id=thread.id, body=body, author=_ENGINE)
    return ThreadReanchor(thread.id, block_id, note)


def parent_covers(doc_type: DocumentType) -> list[tuple[Section, Field]]:
    """Each (section, field) whose field is a ref into an ancestor that covers its targets
    (every target dotted): the FRD's `goals`, the TDD's `realizes` and `nfr`."""
    return [
        (section, field)
        for section in doc_type.sections
        if section.item is not None
        for field in section.item.fields
        if field.type == "ref" and field.covers and all("." in t for t in field.targets)
    ]


def detail_sections(doc_type: DocumentType) -> set[str]:
    """The ids of the sections whose items get the run "Draft details" (journey §6): a
    section that covers an ancestor (`parent_covers`), whose items have ids, and that
    another section of the type covers in its turn (an FRD's features, which its
    requirements name). A plan's work orders cover the design, but nothing is drafted
    under a work order, so they are not one."""
    covered_here = {
        target
        for section in doc_type.sections
        if section.item is not None
        for field in section.item.fields
        if field.type == "ref" and field.covers
        for target in field.targets
        if "." not in target
    }
    return {
        s.id
        for s, _ in parent_covers(doc_type)
        if s.item and s.item.id_pattern and s.id in covered_here
    }


def _item_ref(child: DocumentType) -> Field | None:
    """The ref field of the child's system section that names one parent item (the
    low-level TDD's component), or None: the child type is then not per-item."""
    return next(
        (
            field
            for section in child.sections
            if section.populated_by == "system" and section.item is not None
            for field in section.item.fields
            if field.type == "ref" and all(t.startswith(f"{child.parent}.") for t in field.targets)
        ),
        None,
    )


def listed(value: object) -> list[object]:
    """A ref field's value as a list: one id, or many; none for a missing value."""
    if isinstance(value, list | tuple):
        return list(value)
    return [] if value is None else [value]


#: Findings that refuse an agent's save but never the owner's own edit; the gate reads them
#: (fix ruling a: the owner may add a contract before the flow that uses it; an uncited fact
#: about today: the evidence checks read only an agent's cites, design-review-loop §6).
OWNER_GATE_CODES: frozenset[str] = frozenset({"contract-op-unused", "evidence-required"})
#: The checks across components that read the other documents (`parts`).
_CYCLES_ACROSS: frozenset[str] = frozenset({"flow-cycle", "work-order-cycle-across"})


#: The end of a sentence: a stop before white space or the end, or the end of a line.
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|(?=\n)")


def _after_sentence(text: str, quote: str, marker: str) -> str:
    """`text` with `marker` after the sentence that holds `quote`."""
    at = text.find(quote)
    if at < 0:
        # shortcut: a quote that matches only when normalized (folded space, emphasis) gets
        # the marker at the end of its text; find it in the raw text when a trial shows it.
        return f"{text.rstrip()} {marker}"
    found = _SENTENCE_END.search(text, at + len(quote) - 1)
    cut = found.end() if found is not None else len(text)
    return f"{text[:cut]} {marker}{text[cut:]}"


def _attach_op(
    declaration: Declaration,
    content: StoredContent,
    block: str,
    place: Place | None,
    quote: str,
    cite: str,
    gap: str | None,
) -> ReplaceBlock:
    """The replace that attaches `cite` to `block` (`attach_evidence`). Raises `ValueError`
    when the quote is not in the block."""
    marker = f"[evidence: {cite}]"
    for blocks in content.narrative.values():
        for blk in blocks:
            if blk.block_id == block:
                if place is None:
                    raise ValueError(f"the quote {quote!r} is not in block {block}")
                return ReplaceBlock(
                    block_id=block, markdown=_after_sentence(blk.markdown, quote, marker)
                )
    for section_id, items in content.structured.items():
        for item in items:
            if item.get("block_id") != block:
                continue
            fields = {k: v for k, v in item.items() if k not in ("id", "block_id", "authored_by")}
            if gap is not None and place != (gap,):  # the cite goes where the gate needs it
                section = declaration.document_type(content.document_type).section(section_id)
                assert section.item is not None
                many = any(f.name == gap and f.many for f in section.item.fields)
                value = fields.get(gap)
                if isinstance(value, list) or (value is None and many):
                    fields[gap] = [*(value or []), cite]  # a bare cite, as `evidence_in` reads it
                else:
                    fields[gap] = f"{str(value or '').rstrip()} {marker}".strip()
            elif place is None or not place:
                raise ValueError(f"the quote {quote!r} is not in block {block}")
            elif len(place) == 1:
                fields[str(place[0])] = _after_sentence(str(fields[str(place[0])]), quote, marker)
            else:
                name, n, sub = str(place[0]), int(place[1]), str(place[2])
                records = [dict(r) for r in fields[name]]  # type: ignore[attr-defined]
                records[n][sub] = _after_sentence(str(records[n][sub]), quote, marker)
                fields[name] = records
            return ReplaceBlock(block_id=block, fields=fields)
    raise ValueError(f"no block {block}")


def _save_findings(findings: list[DocFinding]) -> list[DocFinding]:
    """What refuses a save: everything but completeness, which only the gate reads."""
    return [f for f in findings if f.code not in COMPLETENESS_CODES]


def _block_contents(revision: RevisionRow) -> dict[str, object]:
    """block id -> its normalized content (a narrative block's text, an item's fields)
    under the revision's own declaration. A section header's content is its whole
    section's (the blocks' texts, the items' fields, without block ids): an item on a
    section heading is about the section."""
    rules = load_declaration(revision.declaration_version).normalization
    form = canonical_form(StoredContent.model_validate(revision.content), rules)
    found: dict[str, object] = {
        b["block_id"]: b["text"] for blocks in form["narrative"].values() for b in blocks
    }
    found |= {i["block_id"]: i for items in form["structured"].values() for i in items}
    for section, header in form["section_headers"].items():
        found[header] = (
            [b["text"] for b in form["narrative"].get(section, ())],
            [
                {k: v for k, v in i.items() if k != "block_id"}
                for i in form["structured"].get(section, ())
            ],
        )
    return found


def _reply_messages(
    threads: Mapping[str, ThreadRow], replies: Sequence[_Reply], author: Actor
) -> tuple[list[NewThreadMessage], list[DocFinding]]:
    """Each reply as a message on its thread, and a finding ("reply 2: ...") for each reply
    to an unknown item or with a blank or control character in its body."""
    messages: list[NewThreadMessage] = []
    problems: list[DocFinding] = []
    for n, r in enumerate(replies, 1):
        if (thread := threads.get(r.item)) is None:
            problems.append(_finding("review-target-unknown", f"reply {n}", f"no item {r.item!r}"))
        elif (bad := _text_problem(r.body)) is not None:
            problems.append(_finding(bad[0], f"reply {n}", f"the body {bad[1]}"))
        else:
            messages.append(NewThreadMessage(uuid4(), thread.id, r.body, author.as_str()))
    return messages, problems


def _answered_closes(
    decl: Declaration,
    stored: StoredContent,
    latest: RevisionRow,
    threads: Mapping[str, ThreadRow],
    answered: Sequence[_Answered],
) -> tuple[list[ThreadClose], list[DocFinding]]:
    """Each answered item closed `answered` on `latest` with its quote as the reason, and a
    finding ("answered 2: ...") for each that is skipped: an unknown item, a comment, the
    list "The agent's calls" (`CALLS_CLASS`: only the owner closes it), an item that is not
    open (or is closed twice), a quote not in the normalized text of a narrative block or an
    item's field of `stored`."""
    texts = quotable_texts(decl, stored)
    closes: list[ThreadClose] = []
    problems: list[DocFinding] = []
    for n, a in enumerate(answered, 1):
        where = f"answered {n}"
        thread = threads.get(a.item)
        if thread is None:
            problems.append(_finding("review-target-unknown", where, f"no item {a.item!r}"))
        elif thread.kind == "comment":
            problems.append(
                _finding("review-target-illegal", where, "a comment is closed by the operator")
            )
        elif thread.class_ == CALLS_CLASS:
            problems.append(
                _finding(
                    "review-target-illegal",
                    where,
                    "only the owner closes The agent's calls, with Accept",
                )
            )
        elif thread.state != "open" or any(c.thread_id == thread.id for c in closes):
            problems.append(_finding("review-target-illegal", where, f"item {a.item} is not open"))
        elif not quoted(a.quote, texts, decl.normalization):
            problems.append(
                _finding(
                    "review-quote-missing",
                    where,
                    f"the quote {a.quote!r} does not occur in the document",
                )
            )
        else:
            closes.append(
                ThreadClose(thread.id, "answered", f"Answered by: “{a.quote}”", latest.id)
            )
    return closes, problems


def _finding(code: str, where: str, message: str) -> DocFinding:
    """A finding on a part of an agent's output, named by `where` ("answered 2")."""
    return DocFinding(code=code, section=None, item=None, field=None, message=f"{where}: {message}")


def _text_problem(text: str) -> tuple[str, str] | None:
    """What is wrong with an agent's reply or evidence, as (finding code, what), or None."""
    if not text.strip():
        return "review-text-blank", "is blank"
    if CONTROL_CHARS.search(text):
        return "door-control", "contains a control character (only tab and newline)"
    return None


def folded(text: object, rules: Normalization) -> str:
    """`text` normalized as a block is, with no backticks (the normalizer keeps code spans,
    and a quote often drops them); "" for a text too long or too deep to be one block's."""
    try:
        return normalize_markdown(str(text or ""), rules).replace("`", "")
    except ValueError:
        return ""


def quoted(quote: str, texts: Sequence[str], rules: Normalization) -> bool:
    """Whether `quote`, `folded`, occurs in one of the normalized `texts`, backticks not
    counted."""
    normalized = folded(quote, rules)
    return bool(normalized) and any(normalized in text.replace("`", "") for text in texts)


def _require_plain(text: str, what: str) -> None:
    if CONTROL_CHARS.search(text):
        raise ValueError(f"{what} contains a control character (only tab and newline)")


def _forgery(text: str, *, owns_first_line: bool) -> str | None:
    """What `text` would forge in the rendered markdown, or None. `owns_first_line` says
    whether its first line starts a line of the rendering (a narrative block) or follows
    other text on it (a field value, the title).

    A narrative block's lines are read at the top level until one opens a container (a
    block quote or list item) or an HTML block; from there on, as a field's later lines
    always are, any indentation counts and any fence line is refused, since where such a
    fence ends is the container's business. Before that a fence may open if the block
    closes it: a closer is the opener's character, at least as many, and nothing after; a
    backtick line with a backtick in its info string is inline code, not a fence. Lines
    inside a fence are still checked. (A block's first line has no indentation:
    `split_paragraphs` strips every paragraph.)

    Each line is also read after every container prefix it opens with (`_nested_forgery`):
    what follows starts a line inside those containers."""
    if _MARKER.search(text):
        return "a block marker ('<!-- mdid:')"
    fence: tuple[str, int] | None = None  # the open fence's character and length
    contained = not owns_first_line  # a field's later lines sit inside its item
    start = 0  # where the next line starts in `text`
    for index, line in enumerate(text.split("\n")):
        offset, start = start, start + len(line) + 1
        if index == 0 and not owns_first_line:
            continue
        forgeries, html_until = (
            (_FIELD_FORGERIES, _FIELD_HTML_UNTIL)
            if contained
            else (_BLOCK_FORGERIES, _BLOCK_HTML_UNTIL)
        )
        for opens, pattern, on_first_line in forgeries:
            if (index > 0 or on_first_line) and pattern.match(line):
                return f"a line that opens {opens}"
        for html_open, end in html_until:
            if html_open.match(line) and text.find(end, offset) == -1:
                return f"an HTML comment or declaration with no '{end}' after it"
        nested = _nested_forgery(text, line, offset, index, contained, fence is not None)
        if nested is not None:
            return nested
        if fence is not None:
            closer = _FENCE_CLOSE.match(line)
            if closer is not None and closer[1][0] == fence[0] and len(closer[1]) >= fence[1]:
                fence = None
        elif contained:
            if _FIELD_FENCE.match(line):
                return "a line that opens a code fence"
        elif (opener := _FENCE_OPEN.match(line)) is not None and not (
            opener[1][0] == "`" and "`" in opener[2]
        ):
            fence = (opener[1][0], len(opener[1]))
        elif _CONTAINER.match(line):
            contained = True
    if fence is not None:
        return "a code fence that does not close within it"
    return None


def _nested_forgery(
    text: str, line: str, offset: int, index: int, contained: bool, in_fence: bool
) -> str | None:
    """What `line` forges after a run of container prefixes (`- # h`, `> - id: X`, a
    quoted fence), or None. Past a prefix the line sits inside a container, so it is read as a
    field's later lines are: any indentation, and any fence line refused (a fence inside a
    container ends where the container does) -- except inside a code fence, where a
    fence-like line is the code's text. A setext underline counts only after block quotes
    alone: after a list marker it starts the item, with no paragraph above it to underline.
    `offset` is where `line` starts in `text`, `index` its line number."""
    prefix, quotes_only, start = (_FIELD_PREFIX if contained else _BLOCK_PREFIX), True, 0
    while (found := prefix.match(line, start)) is not None:
        prefix, start = _FIELD_PREFIX, found.end()
        quotes_only = quotes_only and found[1] is not None
        for opens, pattern, on_first_line in _FIELD_FORGERIES:
            if opens == "a setext heading" and not quotes_only:
                continue
            if (index > 0 or on_first_line) and pattern.match(line, start):
                return f"a line that opens {opens} inside a container"
        for html_open, end in _FIELD_HTML_UNTIL:
            if html_open.match(line, start) and text.find(end, offset) == -1:
                return f"an HTML comment or declaration with no '{end}' after it"
        if not in_fence and _FIELD_FENCE.match(line, start):
            return "a line that opens a code fence inside a container"
    return None


def _door_problem(texts: Iterable[str], *, owns_first_line: bool) -> tuple[str, str] | None:
    """The first door refusal among `texts` as (finding code, what is wrong), or None."""
    for text in texts:
        if CONTROL_CHARS.search(text):
            return "door-control", "a control character (only tab and newline)"
        if (forged := _forgery(text, owns_first_line=owns_first_line)) is not None:
            return "door-forgery", forged
    return None


def review_item_findings(
    declaration: Declaration,
    content: StoredContent,
    items: Sequence[ReviewItem | Mapping[str, object]],
) -> list[DocFinding]:
    """The item-level checks of a review's new `items` on `content`, the reviewed revision:
    each validated as a `ReviewItem` (raises `ValidationError` on a wrong shape) and anchored
    by `op_anchor`, then the note rule (`_note_findings`) and the `ITEM_CODES` findings of
    `check_document`. `apply_review` checks its local items with it, and the completeness pass
    each gap (completeness-pass §3.4), so a gap that passes here is never refused there."""
    checked = [op_anchor(ReviewItem.model_validate(i)) for i in items]
    view = content.as_document_content().model_copy(update={"review_items": tuple(checked)})
    return _note_findings(checked) + [
        f for f in check_document(declaration, view) if f.code in ITEM_CODES
    ]


def _note_findings(items: Iterable[ReviewItem]) -> list[DocFinding]:
    """The door's control-character rule on each review item's note, located at the item's
    anchor, so the agent that wrote it (a CRLF, say) has a finding to repair."""
    return [
        DocFinding(
            code="door-control",
            section=item.section,
            item=item.item,
            field="note",
            message="a review item's note contains a control character (only tab and newline)",
        )
        for item in items
        if CONTROL_CHARS.search(item.note)
    ]


def _item_ids(ancestors: Mapping[str, StoredContent]) -> frozenset[str]:
    """Every item id the ancestors hold: the ids the document's text may cite of them."""
    return frozenset(
        i
        for content in ancestors.values()
        for items in content.structured.values()
        for item in items
        if isinstance(i := item.get("id"), str)
    )


def _door_findings(content: StoredContent, rules: Normalization) -> list[DocFinding]:
    """The door rules on everything a submission or save would store, as findings: both
    layers of each narrative block, and every string (keys included) inside each structured
    item, raw and normalized (the payload renders the normalized layer). One finding per
    block, and per item field. A structured string over the normalizer's size bound raises
    `ValueError`, before it is stored; block markdown already met it when normalized."""
    findings: list[DocFinding] = []
    problem: tuple[str, str] | None
    for section, blocks in content.narrative.items():
        for position, block in enumerate(blocks, 1):
            problem = _door_problem((block.markdown, block.text or ""), owns_first_line=True)
            if problem is not None:
                code, wrong = problem
                findings.append(
                    DocFinding(
                        code=code, section=section, item=f"#{position}", field=None,
                        message=f"narrative block {block.block_id} contains {wrong}",
                    )
                )  # fmt: skip
    for section, items in content.structured.items():
        for position, item in enumerate(items, 1):
            label = item.get("id") if isinstance(item.get("id"), str) else f"#{position}"
            for key, value in item.items():
                texts = [*_strings(key), *_strings(value)]
                for text in texts:
                    if len(text) > MAX_BLOCK_LENGTH:
                        raise ValueError(
                            f"structured {section!r} item {label} has a value longer than "
                            f"{MAX_BLOCK_LENGTH}"
                        )
                try:
                    normalized = [normalize_markdown(text, rules) for text in texts]
                except MarkersTooDeep as exc:
                    problem = ("door-nesting", str(exc))
                else:
                    problem = _door_problem([*texts, *normalized], owns_first_line=False)
                if problem is not None:
                    code, wrong = problem
                    findings.append(
                        DocFinding(
                            code=code, section=section, item=str(label), field=str(key),
                            message=f"field {key!r} contains {wrong}",
                        )
                    )  # fmt: skip
    return findings


def _new_door_findings(
    final: StoredContent, before: StoredContent, rules: Normalization
) -> list[DocFinding]:
    """The door findings of `final` that `before` does not already have: a normalization-rule
    change must not wedge a document on blocks nobody touched (the pattern of `_new_failures`)."""
    found = _door_findings(final, rules)
    if not found:
        return found
    try:
        had = set(_door_findings(before, rules))
    except (MarkersTooDeep, ValueError):
        return found  # the base itself cannot be doored under the current rules
    return [f for f in found if f not in had]


@contextmanager
def _nesting_as_finding() -> Iterator[None]:
    """A block nested past the normalizer's pass cap, as a finding the agent can repair:
    at the block's section and position (`#n`, where the op or draft put it), naming its
    id when it already had one."""
    try:
        yield
    except MarkersTooDeep as exc:
        which = f"narrative block {exc.block_id}" if exc.block_id else "a narrative block"
        position = f"#{exc.position}" if exc.position is not None else None
        finding = DocFinding(
            code="door-nesting", section=exc.section, item=position, field=None,
            message=f"{which} has {exc} (more than {MAX_STRIP_PASSES} strip passes)",
        )  # fmt: skip
        raise ChecksFailed([finding]) from exc


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, entry in value.items():
            yield from _strings(key)
            yield from _strings(entry)
    elif isinstance(value, list | tuple):
        for entry in value:
            yield from _strings(entry)


#: The statuses of a research claim that state no fact (research.md §4.5).
_NO_FACT = frozenset({"nothing-found", "skipped"})


def _rests_on_no_fact(
    decl: Declaration, stored: StoredContent, ancestors: Mapping[str, StoredContent]
) -> list[str]:
    """The gate reasons of `stored` for each item whose field `research` names a claim (of
    the document or of an ancestor) that states no fact: a decision cannot rest on it
    (research.md §4.5, rule 10)."""

    def claims(target: str) -> dict[str, str]:
        """The status of each claim of `target`: `research` (the document's own) or
        `<type>.research` (an ancestor's, as the field's `to` names it)."""
        owner, _, _ = target.rpartition(".")
        content = stored if not owner else ancestors.get(owner)
        held = () if content is None else content.structured.get(RESEARCH_SECTION, ())
        return {str(c["id"]): str(c.get("status")) for c in held if isinstance(c.get("id"), str)}

    reasons = []
    for section in decl.document_type(stored.document_type).sections:
        field = next(
            (f for f in (section.item.fields if section.item else ()) if f.name == "research"),
            None,
        )
        if field is None:
            continue
        status = {k: v for target in field.targets for k, v in claims(target).items()}
        for item in stored.structured.get(section.id, ()):
            for claim in listed(item.get("research")):
                if (found := status.get(str(claim))) in _NO_FACT:
                    reasons.append(
                        f"{section.title}: {item.get('id', 'an item')} rests on {claim},"
                        f" which states no fact ({found})"
                    )
    return reasons


def _names(ancestors: Mapping[str, StoredContent]) -> dict[str, str]:
    """The component names of the TDD in `ancestors`: the TDD's latest ratification, which
    `ratified_parts` reads too; {} without a TDD."""
    tdd = ancestors.get("tdd")
    return {} if tdd is None else _component_names(tdd.structured)


def _component_names(tdd: Mapping[str, Sequence[object]]) -> dict[str, str]:
    """The TDD's component id -> name, in the TDD's order."""
    return {
        str(c["id"]): str(c.get("name", ""))
        for c in tdd.get("components", ())
        if isinstance(c, Mapping)
    }


def _queue_entry(row: QueueEntryRow) -> Entry:
    return Entry(
        ref=(row.component, row.work_order),
        title=row.title,
        wave=row.wave,
        rank=row.rank,
        order=row.order,
        moved=row.moved,
        waiting=None if row.waiting is None else Waiting(**row.waiting),
        needs=tuple((c, wo) for c, wo in row.needs),
        modules=tuple(row.modules),
        tier=row.tier,
        tier_reason=row.tier_reason,
        tier_set=row.tier_set,
    )


def _queue_entry_row(entry: Entry, plan_id: UUID, plan_revision_id: UUID) -> QueueEntryRow:
    return QueueEntryRow(
        plan_id=plan_id,
        plan_revision_id=plan_revision_id,
        component=entry.ref[0],
        work_order=entry.ref[1],
        title=entry.title,
        wave=entry.wave,
        rank=entry.rank,
        order=entry.order,
        moved=entry.moved,
        waiting=None if entry.waiting is None else asdict(entry.waiting),
        needs=[list(n) for n in entry.needs],
        modules=list(entry.modules),
        tier=entry.tier,
        tier_reason=entry.tier_reason,
        tier_set=entry.tier_set,
    )


def _require_human(actor: Actor, act: str) -> None:
    if actor.kind != "human":
        raise ValueError(f"only a human can {act}; got {actor.as_str()}")
    if not actor.id.strip():
        raise ValueError(f"cannot {act}: {actor.as_str()!r} names no one")


def _edit_op(edit: BlockEdit) -> ReplaceBlock:
    """An operator edit as a replace op. `apply_changes` bars `block_id` in fields and
    headers; `id` is barred here too, since only the agent may restate an item's id. A
    blank edit is refused here, in the operator's terms: there is no delete edit to point
    them at."""
    if edit.fields is not None and "id" in edit.fields:
        raise IllegalOp(f"edit of {edit.block_id!r}: operator edits may not change 'id'")
    if edit.markdown is not None and not edit.markdown.strip():
        raise IllegalOp(f"edit of {edit.block_id!r}: the markdown is blank; an edit needs text")
    return ReplaceBlock(block_id=edit.block_id, markdown=edit.markdown, fields=edit.fields)


def _conflict(finding: DocFinding) -> ReviewItem:
    """A save-level failure as Meridian's open item on it (journey §7)."""
    assert finding.section is not None
    return ReviewItem.model_validate(
        {
            "kind": "finding",
            "rating": "blocking",
            "section": finding.section,
            "item": finding.item,
            "note": finding.message,
            "class": "conflict",
        }
    )


def op_anchor(item: ReviewItem) -> ReviewItem:
    """An item on an operation (`CON-PRI-06.add_failed_cleanups` in `item` or `parent_item`)
    anchored on its contract item, with the operation's name kept in the note
    (design-review-loop §2a). A dotted id (`AC-ACME-01.1`) ends in digits: it stays."""
    for key in ("item", "parent_item"):
        head, dot, name = (getattr(item, key) or "").rpartition(".")
        if dot and head and RECORD_KEY.fullmatch(name):
            item = item.model_copy(update={key: head, "note": f"Operation {name}: {item.note}"})
    return item


def item_anchor(content: StoredContent, item: ReviewItem) -> str:
    """The block id a review item's `(section, item)` anchor names (spec §5)."""
    if item.section not in content.section_headers:
        raise ValueError(f"review item names unknown section {item.section!r}")
    if item.item is None:
        return content.section_headers[item.section]
    structured = content.structured.get(item.section, ())
    for position, entry in enumerate(structured, 1):
        if item.item in (entry.get("id"), f"#{position}"):
            return str(entry["block_id"])
    raise ValueError(f"review item {item.item!r} not found in section {item.section!r}")
