"""The agent runner for the PRD draft, revise, review, extract, detail, describe, options,
design and design-details verbs: one agent run, the repair loop and its outcome (journey §2,
§3, §6; high-level TDD §2 to §4).

A run takes the document's run lock (`start_run`) and ends in exactly one of two ways:
its result is stored and the run `succeeded` in one transaction (`submit_draft`,
`submit_suggestions`, `apply_review` or `submit_extraction` with the run id), or the run
`failed` with a reason and nothing is stored (`fail_run`). Either way releases the lock.
"""

import asyncio
import contextvars
import difflib
import hashlib
import itertools
import json
import logging
import re
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Coroutine,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from binnacle_core import Actor, Decision

from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
    ReadBudget,
    fit,
    limits_for,
)
from meridian.application.assistants.engine import (
    AgentEngine,
    AgentSession,
    EngineTool,
    WebScope,
)
from meridian.application.assistants.groups import (
    Group,
    coherence_groups,
    groups_part,
    touched,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.landed import _blocks, unlanded
from meridian.application.assistants.lookups import (
    LOOKUP_SCHEMA,
    check_lookup,
    fact_line,
    lookup_item,
    lookup_note,
    lookup_prompt,
    lookup_repair_prompt,
    lookup_retry_prompt,
    lookup_system,
    unchecked_facts,
)
from meridian.application.assistants.prompts import (
    answer_note,
    builder_prompt,
    builder_retry_prompt,
    builder_system,
    complete_prompt,
    complete_repair_prompt,
    complete_system,
    consistency_fix_note,
    consistency_prompt,
    consistency_repair_prompt,
    consistency_retry_prompt,
    consistency_system,
    decisions_prompt,
    decisions_repair_prompt,
    decisions_retry_prompt,
    decisions_system,
    describe_note,
    design_details_note,
    design_note,
    details_note,
    explain_prompt,
    explain_repair_prompt,
    explain_system,
    extract_prompt,
    extract_system,
    low_level_design_note,
    open_prompt_record,
    options_note,
    owner_brief_prompt,
    owner_brief_repair_prompt,
    owner_brief_system,
    parent_items_part,
    prd_draft_prompt,
    prd_draft_system,
    prompt_record,
    rate_prompt,
    rate_repair_prompt,
    rate_system,
    repair_prompt,
    retry_prompt,
    review_builder_part,
    review_decisions_part,
    review_evidence_part,
    review_no_binnacle_part,
    review_prompt,
    review_repair_prompt,
    review_retry_prompt,
    review_system,
    review_web_note,
    revise_prompt,
    revise_repair_prompt,
    revise_retry_prompt,
    revise_system,
    sources_part,
    ste_system,
)
from meridian.application.assistants.sources import (
    TOOL_SPECS,
    Evidence,
    SourceReads,
    check_evidence,
    evidence_changed,
    evidence_in,
    parse_cite,
    remote_commit,
    without_markers,
)
from meridian.application.authoring import (
    CALLS_CLASS,
    AuthoringService,
    ChecksFailed,
    parent_covers,
    render_markdown,
)
from meridian.application.authoring.render import quotable_places, quotable_texts
from meridian.application.authoring.service import (
    _CONTROL,
    NOT_CHECKED,
    _anchor,
    _op_anchor,
    folded,
    listed,
    quoted,
    review_item_findings,
)
from meridian.application.docmodel import (
    ItemGraph,
    builder_schema,
    choice_section,
    complete_schema,
    explain_schema,
    flow_coverage,
    format_instructions,
    item_graph,
    output_schema,
    rate_schema,
    review_criteria_part,
    review_schema,
    revise_schema,
    settle_section,
)
from meridian.application.identity import agent
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import (
    DocumentRow,
    EvidenceCheck,
    RatificationRow,
    ReviewRequestRow,
    RevisionRow,
    RunRow,
    SuggestionRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, is_deciding, sweep_items
from meridian.domain.authoring import IllegalOp, StoredContent, UnknownBlock
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    DocumentType,
    Normalization,
    ReviewItem,
    Section,
)

logger = logging.getLogger(__name__)

#: The section a describe run changes, and the only one (high-level TDD §2). Every run on a
#: document of the `design` stream reads the sources (owner decision 6, 2026-11-18); this
#: section is the high-level TDD's, and only a type that has it gets the prompt sentences and
#: the tool-limit finding about it.
DESCRIBE_SECTION = "current-architecture"
#: The PRD section whose text a describe run reads.
_PRD_CURRENT_STATE = "current-state"
#: The runner's finding when the broker refused a tool call at its cap (global constraints),
#: for a type with `DESCRIBE_SECTION`; `_tool_limit_item` gives the other types' form.
_TOOL_LIMIT_ITEM: dict[str, object] = {
    "kind": "finding",
    "rating": "advisory",
    "class": "missing",
    "section": DESCRIBE_SECTION,
    "item": None,
    "note": "The tool limit was reached before the agent read all the files it asked for."
    " Run Describe again, or add the missing entries by hand.",
}
_TOOL_LIMIT_NOTE = (
    "The tool limit was reached before the agent read all the files it asked for."
    " Run it again, or add the missing parts by hand."
)
#: The runner's finding, on the choice section's header, when an options run's document has
#: no Current Architecture entries (global constraints).
_NO_CURRENT_NOTE = "No current architecture: the options do not know the current system."
#: The runner's finding, on the Architecture Delta header, of every design-details run in
#: phase details 2, the delta (global constraints; FR-2.1, FR-3.5).
_NO_SEXTANT_NOTE = (
    "Sextant is absent: every delta entry is review-only, and no entry is checked against"
    " the code (FR-2.1, FR-3.5)."
)
#: The sections a design and a design-details run (by `_phase_verb` key) change, besides the
#: `role: gate` ones (the choice section is an options run's).
_VERB_SECTIONS = {
    "design": ("design-summary", "components", "design-decisions", "key-flows", "contracts"),
    # The split Details (design-review-loop §2): the phase comes from the content.
    "design-details-1": ("nfr-conformance", "cross-cutting-concerns", "risks"),
    "design-details-2": ("rollout", "architecture-delta"),
    "design-round": ("design-decisions",),  # a TDD design round that asks
    "low-level-round": ("design-decisions",),  # a low-level round that asks
    # The split design round (design-evidence §3): the phase comes from the content.
    "low-level-design-1": (
        "design-decisions",
        "design-summary",
        "internal-structure",
        "data-model",
        "contract-details",
        "error-handling",
        "flows",
    ),
    "low-level-design-2": (
        "design-decisions",  # a new choice of the design is a decision, not a question
        "integration-scenarios",
        "nfr-conformance",
        "risks",
        "architecture-delta",
    ),
}
#: The section whose item ends the design rounds: the design is drafted.
_SCENARIOS_SECTION = "integration-scenarios"
#: The ancestor sections an answer run sees in full: every answer checks them (spec §1 rule 4).
_ALWAYS_FULL = ("non-goals", "constraints-assumptions", "nfrs", "feature-nfrs")
#: The check of a design round: it holds a suggestion, an item, a close or a reply.
_EMPTY_ROUND = DocFinding(
    code="empty-round",
    section=None,
    item=None,
    field=None,
    message="A design round has no suggestion, item, close or reply",
)
#: The check of a low-level-design round: its output holds at most one suggestion.
_ONE_SUGGESTION = DocFinding(
    code="low-level-design-one",
    section=None,
    item=None,
    field=None,
    message="A low-level-design round makes at most one suggestion",
)
#: The check of a TDD's design phase: its output holds one suggestion.
_DESIGN_ONE = DocFinding(
    code="design-one",
    section=None,
    item=None,
    field=None,
    message="A design run makes one suggestion",
)
#: The check of a TDD's details phase: its output holds one suggestion.
_DETAILS_ONE = _DESIGN_ONE.model_copy(
    update={"message": "A design-details run makes one suggestion"}
)
#: The source of a question: the ids after a "from" that opens the source clause (after "("
#: or at the start of a sentence), up to the first word that is not an id ("(From
#: COMP-PRI-03 and DELTA-PRI-015: ..."); `low-level-design.md` asks for this form. A "from"
#: inside a sentence ("a call from COMP-PRI-03 times out") is not a source.
#: shortcut: a source named without "from" is not seen; widen it if a trial shows one.
_SOURCE = re.compile(
    r"(?:\(|^|[.?!]\s)\s*(?i:from)\s+"
    r"((?:[A-Z]+-[A-Z0-9]+-[\d.]+(?:[\s,;&]+(?:(?:and|or)\s+)?)?)+)",
    re.MULTILINE,
)
_COMP_ID = re.compile(r"\bCOMP-[A-Z][A-Z0-9]{1,7}-\d{2}\b")
#: The section a design-details run's finding is on; its item ends the details.
_DELTA_SECTION = "architecture-delta"
#: The section whose item ends phase details 1.
_AREAS_SECTION = "cross-cutting-concerns"
#: The section that a design-details run needs an item of: the design phase writes it.
_FLOWS_SECTION = "key-flows"
#: The section whose item a design run needs none of, and a design-details run needs one of.
_SUMMARY_SECTION = "design-summary"


def _has_describe_section(doc_type: DocumentType) -> bool:
    return any(section.id == DESCRIBE_SECTION for section in doc_type.sections)


def _section_blocks(stored: StoredContent, sections: Collection[str]) -> set[str]:
    """Every block of `sections` in `stored`: the header, the narrative blocks, the items."""
    blocks = {stored.section_headers[s] for s in sections if s in stored.section_headers}
    for section in sections:
        blocks |= {str(b.block_id) for b in stored.narrative.get(section, ())}
        blocks |= {str(i["block_id"]) for i in stored.structured.get(section, ())}
    return blocks


def _answer_full_set(
    graph: ItemGraph,
    stored: StoredContent,
    thread: ThreadRow,
    messages: Sequence[ThreadMessageRow],
) -> frozenset[str]:
    """The blocks an answer run on `thread` sees in full (spec §1 rules 1-3): the item's
    block (for an item on a section header, every block of that section), each block whose
    item id or block id its messages name, and one hop in `graph` from those."""
    headers = {block: section for section, block in stored.section_headers.items()}
    start = (
        _section_blocks(stored, [headers[thread.block_id]])
        if thread.block_id in headers
        else {thread.block_id}
    )
    text = "\n".join(m.body for m in messages if m.thread_id == thread.id)
    return graph.hop(start | graph.named_in(text))


def _named(graph: ItemGraph, full: Collection[str]) -> frozenset[str]:
    """`full` and each block it names: what an answer run sees in full of the ancestors
    (spec §1 rule 4)."""
    return frozenset(full).union(*(graph.names.get(block, ()) for block in full))


def _unseen(
    changes: Sequence[Mapping[str, object]],
    allowed: Collection[str],
    item_ids: Mapping[str, str] | None = None,
) -> list[DocFinding]:
    """An `answer-unseen` finding for each replace or delete of a block outside `allowed`
    (the full set and the blocks `read_items` returned); an insert may go after any block.
    The message names the block's item id from `item_ids` (block id -> item id), else the
    block id."""
    return [
        DocFinding(
            code="answer-unseen",
            section=str(change.get("section")),
            item=None,
            field=None,
            message=f"read {(item_ids or {}).get(str(block), block)} with read_items"
            " before you change it",
        )
        for change in changes
        if change.get("action") in ("replace", "delete")
        and (block := change.get("block_id")) not in allowed
    ]


def _outside_fix(changes: Sequence[Mapping[str, object]], fix: Collection[str]) -> list[DocFinding]:
    """A `consistency-outside` finding for each change of a fix run that is not a replace
    of a block in `fix` (consistency-pass §4.3): an insert, a delete or another block."""
    return [
        DocFinding(
            code="consistency-outside",
            section=str(change.get("section")),
            item=None,
            field=None,
            message=f"change only the blocks the note names: {block} is not one of them"
            if action == "replace"
            else f"change only the blocks the note names, with replace: do not {action}",
        )
        for change in changes
        if (action := change.get("action")) != "replace"
        or (block := change.get("block_id")) not in fix
    ]


#: The finding of a fix run that raised an item (consistency-pass §4.3).
_FIX_ITEM = DocFinding(
    code="consistency-item",
    section=None,
    item=None,
    field=None,
    message="raise no item: put each change in the suggestion",
)

#: The finding of a fix run with more than one suggestion (consistency-pass §4.3).
_FIX_ONE = _FIX_ITEM.model_copy(
    update={
        "code": "consistency-one-suggestion",
        "message": "make one suggestion that holds every change",
    }
)


_PILES = ("answered", "agent-call", "owner")


def _builder_questions(builder: RunRow | None) -> list[Mapping[str, object]]:
    """The questions of a succeeded builder run (design-review-loop §5); [] for none."""
    if builder is None or builder.state != "succeeded":
        return []
    built = (builder.usage or {}).get("builder")
    questions = built.get("questions") if isinstance(built, Mapping) else None
    return list(questions) if isinstance(questions, list) else []


def _builder_sort(
    asked: Sequence[Mapping[str, object]],
    sort: Sequence[Mapping[str, object]],
    texts: Sequence[str],
    rules: Normalization,
    stored: StoredContent,
    doc_type: DocumentType,
) -> tuple[list[DocFinding], list[dict[str, object]]]:
    """The check of a review's `builder_sort` (§5) and the items it raises. Each question
    needs one entry (`builder-unsorted`: none, two, an `n` of no question, or an
    `agent-call` with no call); an `answered` quote must be in `texts` (`builder-quote`).
    An `agent-call` raises an advisory `[plannable]` finding with the call, an `owner` a
    blocking one (with its call when it gives one), on the question's block or item id (one
    not in `stored`: the gate section)."""
    problems: list[tuple[str, str]] = []
    count = {n: sum(e.get("n") == n for e in sort) for n in range(1, len(asked) + 1)}
    problems += [
        ("builder-unsorted", f"question {n} has no entry") for n, c in count.items() if not c
    ]
    problems += [
        ("builder-unsorted", f"question {n} has {c} entries") for n, c in count.items() if c > 1
    ]
    problems += [
        ("builder-unsorted", f"builder_sort names no question {e.get('n')}")
        for e in sort
        if e.get("n") not in count
    ]
    anchors: dict[str, tuple[str, str | None]] = {
        v: (s, None) for s, v in stored.section_headers.items()
    }
    anchors.update({b: (s, a) for b, (s, a, _, _) in _blocks(stored).items()})
    # an item id in place of its block id (final review M4), as `read_items` takes either
    anchors.update({a: (s, a) for s, a, _, _ in _blocks(stored).values() if a and a[0] != "#"})
    gate = next(s.id for s in doc_type.sections if s.role == "gate")
    raised: list[dict[str, object]] = []
    for e in sort:
        n, pile, call, quote = e.get("n"), e.get("pile"), e.get("call"), e.get("quote")
        if not isinstance(n, int) or count.get(n) != 1:
            continue
        q = asked[n - 1]
        if pile == "answered":
            if not isinstance(quote, str) or not quoted(quote, texts, rules):
                problems.append(
                    ("builder-quote", f"question {n}: the quote {quote!r} is not in the text")
                )
            continue
        if pile == "agent-call" and not (isinstance(call, str) and call.strip()):
            problems.append(("builder-unsorted", f"question {n}: an agent-call needs its call"))
            continue
        section, item = anchors.get(str(q.get("block")), (gate, None))
        note = f"[plannable] {q.get('question')} {q.get('why')}"
        raised.append(
            {
                "kind": "finding",  # the declaration's classed kind
                "rating": "advisory" if pile == "agent-call" else "blocking",
                "class": "missing",
                "section": section,
                "item": item,
                # an `owner` entry may carry a call too, so the owner can accept it in one reply
                "note": note
                + (f" Proposed call: {call}" if isinstance(call, str) and call.strip() else ""),
            }
        )
    findings = [
        DocFinding(code=c, section=None, item=None, field=None, message=m) for c, m in problems
    ]
    return findings, raised


def _tool_limit_item(doc_type: DocumentType) -> dict[str, object]:
    """The finding at the tool cap: `_TOOL_LIMIT_ITEM` for a type with `DESCRIBE_SECTION`;
    for any other type the same item on the type's first `role: gate` section."""
    if _has_describe_section(doc_type):
        return _TOOL_LIMIT_ITEM
    gate = next(section for section in doc_type.sections if section.role == "gate")
    return {**_TOOL_LIMIT_ITEM, "section": gate.id, "note": _TOOL_LIMIT_NOTE}


@dataclass(frozen=True)
class _Sources:
    """What a run on a document of the `design` stream reads: `reads`, each source at its
    recorded commit (None: the run has no read tools), the configured sources skipped
    because they have no origin commit, whether the type has `DESCRIBE_SECTION` (the prompt
    says so only then) and `items`, the `read_items` tool over the document and its ancestors
    (it shares the read budget of `reads`)."""

    reads: SourceReads | None
    skipped: tuple[str, ...] = ()
    current_architecture: bool = True
    items: ItemReads | None = None

    @property
    def budget_reached(self) -> bool:
        return any(r.budget.reached for r in (self.reads, self.items) if r is not None)

    def tools(self) -> tuple[EngineTool, ...]:
        """The three read tools over `reads` (none without `reads`)."""
        return tuple(
            EngineTool(s.name, s.description, s.input_schema, getattr(self.reads, s.method))
            for s in (TOOL_SPECS if self.reads is not None else ())
        )

    def part(self, *, review: bool) -> str:
        """The `sources_part` of the run's first prompt."""
        return sources_part(
            "" if self.reads is None else _source_lines(self.reads),
            ", ".join(self.skipped),
            review=review,
            current_architecture=self.current_architecture,
        )


def _stored_evidence(content: StoredContent) -> dict[str, set[str]]:
    """The evidence cites of each block of `content`, by block id: a cite that a change keeps
    is not checked again (design-evidence §1.4)."""
    stored = {
        str(item.get("block_id")): set(evidence_in(item))
        for items in content.structured.values()
        for item in items
    }
    for blocks in content.narrative.values():
        stored |= {str(b.block_id): set(evidence_in(b.markdown)) for b in blocks}
    return stored


@dataclass(frozen=True)
class _Marker:
    """One evidence marker of a `verified` review's revision, at its first place (`section`,
    `item`: the anchor of a finding on it; None: the section header; `block_hash`: the hash
    of that block's text), with the code's result: `current`; `finding` with `thread`, the
    open item of an earlier finding; `note` when the code cannot check it (a finding); or
    none when the review reads it (never verified, or `changed` since its commit). `commit`
    is the source commit checked."""

    cite: Evidence
    section: str
    item: str | None
    block_hash: str
    thread: UUID | None = None
    commit: str | None = None
    result: str | None = None
    note: str | None = None
    changed: bool = False
    record: str | None = None  # a Binnacle cite's record text, for the review to read


#: What a block's hash leaves out: identity, provenance and the cites (`_text_hash`).
_UNHASHED = frozenset({"block_id", "authored_by", "evidence"})


def _text_hash(text: object) -> str:
    """The hash of a block's statements: an item's fields without its block id, author and
    `evidence`, or a narrative block's markdown, each with its markers left out. A cite that
    code attaches (design-review-loop §6) leaves the block's other cites verified."""
    if isinstance(text, Mapping):
        text = json.dumps(
            without_markers({k: v for k, v in text.items() if k not in _UNHASHED}),
            sort_keys=True,
        )
    return hashlib.sha256(str(without_markers(text)).encode()).hexdigest()


def _block_text_hashes(content: StoredContent) -> dict[str, str]:
    """Each block id of `content` with its `_text_hash`."""
    hashes = {str(i["block_id"]): _text_hash(i) for v in content.structured.values() for i in v}
    for blocks in content.narrative.values():
        hashes |= {str(b.block_id): _text_hash(b.markdown) for b in blocks}
    return hashes


def _marker_places(content: StoredContent) -> dict[str, tuple[str, str | None, str]]:
    """Each evidence cite of `content`, once, with the place where it first occurs and the
    hash of that block's text."""
    places: dict[str, tuple[str, str | None, str]] = {}
    hashes = _block_text_hashes(content)
    for section, items in content.structured.items():
        for position, item in enumerate(items, 1):
            for raw in evidence_in(item):
                where = str(item.get("id") or f"#{position}")
                places.setdefault(raw, (section, where, hashes[str(item["block_id"])]))
    for section, blocks in content.narrative.items():
        for block in blocks:
            for raw in evidence_in(block.markdown):
                places.setdefault(raw, (section, None, hashes[str(block.block_id)]))
    return places


def _to_read(markers: Sequence[_Marker]) -> str:
    """One line per marker the review reads: a Git cite with its source's commit (and
    whether its place changed), a Binnacle cite with its record text below it."""
    lines = []
    for m in markers:
        if m.result is not None or m.note is not None:
            continue
        if m.record is not None:
            text = m.record.replace("\n", "\n  ")
            lines.append(f"- {m.cite.raw}, the record as Binnacle holds it:\n  {text}")
        else:
            changed = "; the cited place changed" if m.changed else ""
            lines.append(f"- {m.cite.raw} (the source is now at {m.commit}{changed})")
    return "\n".join(lines)


def _names(note: object, cite: str) -> bool:
    """Whether `note` holds `cite` as a whole cite: `...api.py` is not in `...api.py#L10`, and
    `#L1` is not in `#L12` (an end of sentence may follow it)."""
    edge = r"(?=[.,;:)\]\"'`]*(?:\s|$))"
    return re.search(r"(?<![^\s(\[\"'`])" + re.escape(cite) + edge, str(note)) is not None


def _source_lines(reads: SourceReads) -> str:
    """One line per source: `name@commit`, its remote and, after a failed fetch, the caveat."""
    return "\n".join(
        f"- {name}@{commit} ({reads.remotes[name]}"
        + (", as of the last fetch)" if name in reads.stale else ")")
        for name, (_, commit) in reads.sources.items()
    )


def _design_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design run is not available for `doc_type` with `structured` content, or None:
    its choice section needs exactly one chosen item and its Design Summary no item."""
    section = choice_section(doc_type)
    if section is None or section.choice is None:
        return "Only a document with a choice section can be designed"
    rule = section.choice
    chosen = [i for i in structured.get(section.id, ()) if i.get(rule.field) == rule.chosen]
    if len(chosen) != 1:
        return f"{section.title} has no {rule.chosen} item"
    if structured.get(_SUMMARY_SECTION):
        return f"{doc_type.section(_SUMMARY_SECTION).title} has an item; the design is drafted"
    return None


def _details_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design-details run is not available, or None: the Design Summary and Key Flows
    need an item, no item of the settle section may be open, and a phase must be left
    (`_details_phase`)."""
    if choice_section(doc_type) is None:
        return "Only a document with a choice section can have details"
    section = settle_section(doc_type)
    if section is None or section.settle is None:
        return "Only a document with a settle section can have details"
    if not structured.get(_SUMMARY_SECTION):
        return f"{doc_type.section(_SUMMARY_SECTION).title} has no item"
    rule = section.settle
    if any(i.get(rule.field) == rule.open for i in structured.get(section.id, ())):
        return f"{section.title} has an item that is {rule.open}"
    if not structured.get(_FLOWS_SECTION):
        return f"{doc_type.section(_FLOWS_SECTION).title} has no item"
    if _details_phase(structured) is None:
        return f"{doc_type.section(_DELTA_SECTION).title} has an item; the details are drafted"
    return None


def _details_phase(
    structured: Mapping[str, Sequence[Mapping[str, object]]],
) -> Literal["details-1", "details-2"] | None:
    """The phase of a design-details run, from the document state (design-review-loop §2):
    "details-1" while Cross-cutting Concerns has no item, "details-2" while Architecture
    Delta has no item, else None (the details are drafted)."""
    if not structured.get(_AREAS_SECTION):
        return "details-1"
    return None if structured.get(_DELTA_SECTION) else "details-2"


def can_design(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` of a `doc_type` document allows a design run:
    exactly one chosen option and no Design Summary item. The revision and the run lock are
    the caller's."""
    return _design_refusal(doc_type, structured) is None


def can_design_details(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` allows a design-details run: a Design Summary and a
    Key Flows item, no `pending` decision, and a phase left (`_details_phase`). The revision
    and the run lock are the caller's."""
    return _details_refusal(doc_type, structured) is None


def can_low_level_design(service: AuthoringService, doc_type: DocumentType) -> bool:
    """Whether a `doc_type` document allows a low-level-design run: the type designs one
    item of its parent (`AuthoringService.item_section`). The revision and the run lock are
    the caller's."""
    return service.item_section(doc_type) is not None


#: The question item that lists the agent's calls (`low-level-design.md` step 6) starts with
#: these words, after Markdown marks and a label such as "Q4.".
_CALLS_START = re.compile(r"[\s*#_>]*(?:Q\d+[.:)]?[\s*_]*)?the agent['’]s calls", re.IGNORECASE)
_CALLS_WORDS = re.compile(r"agent['’]s calls", re.IGNORECASE)


def _calls_item(items: Sequence[ReviewItem]) -> ReviewItem | None:
    """The question item of `items` that is the list "The agent's calls", or None. Raises
    `ChecksFailed` (`low-level-calls`) for a question whose first line names the calls but
    does not start with them: the code marks the list by its start (`CALLS_CLASS`)."""
    questions = [i for i in items if i.kind == "question"]
    bad = [
        i
        for i in questions
        if _CALLS_WORDS.search(i.note.split("\n", 1)[0]) and not _CALLS_START.match(i.note)
    ]
    if bad:
        raise ChecksFailed(
            [
                DocFinding(
                    code="low-level-calls",
                    section=i.section,
                    item=i.item,
                    field="note",
                    message="start the text of the list with the words: The agent's calls",
                )
                for i in bad
            ]
        )
    return next((i for i in questions if _CALLS_START.match(i.note)), None)


def _off_lane(items: Sequence[ReviewItem], component: str | None) -> list[DocFinding]:
    """The findings (`low-level-round-lane`) of the question items of a low-level round that
    name another component than `component` as their source (`_SOURCE`). A question stays
    in its component's lane (owner ruling, 2026-11-26): a contract, a requirement or the
    component itself as the source passes; an item with `parent_item`, and the calls list
    (`_calls_item`), are not checked.
    A document with no component (not a low-level TDD) gives none."""
    if component is None:
        return []
    return [
        DocFinding(
            code="low-level-round-lane",
            section=i.section,
            item=i.item,
            field="note",
            message=f"a question of {component} names {other} as its source: ask only what"
            f" changes what {component} builds; for a part of another component, ask the"
            " value of the contract (CON-...), not its internals",
        )
        for i in items
        if i.kind == "question" and i.parent_item is None and not _CALLS_START.match(i.note)
        for other in sorted(
            {c for s in _SOURCE.findall(i.note) for c in _COMP_ID.findall(s)} - {component}
        )
    ]


def _settled(verb: str, doc_type: DocumentType, content: StoredContent) -> frozenset[str]:
    """The block ids (header and items) of the choice section of a `design` run's document
    once it has exactly one chosen item, else none. A question on them, such as the options
    question, is settled by the choice: it is not open for `_design_phase` and needs no Design
    Decision in `_unrecorded` (controller ruling, 2026-11-26)."""
    section = choice_section(doc_type)
    if verb != "design" or section is None or section.choice is None:
        return frozenset()
    rule = section.choice
    items = content.structured.get(section.id, ())
    if sum(i.get(rule.field) == rule.chosen for i in items) != 1:
        return frozenset()
    return frozenset({content.section_headers[section.id], *(str(i["block_id"]) for i in items)})


def _design_phase(
    structured: Mapping[str, Sequence[Mapping[str, object]]], threads: Sequence[ThreadRow]
) -> str:
    """The phase of a design or low-level-design run, from the document state
    (design-evidence §3): "design-2" when Design Summary has an item (a TDD's `design` is
    refused then); "rounds" while a question item other than
    the calls list is open, or the owner has not kept the calls list; else "design-1". The
    calls list is the question item that the code marked `CALLS_CLASS`; the owner keeps it
    by Accept (state `accepted`, a human act). A reply alone, or a close by an agent, does
    not keep it (owner ruling, 2026-11-26). The caller leaves out the questions that
    `_settled` settles."""
    if structured.get(_SUMMARY_SECTION):
        return "design-2"
    questions = [t for t in threads if t.kind == "question"]
    kept = any(t.class_ == CALLS_CLASS and t.state == "accepted" for t in questions)
    others_open = any(t.state == "open" for t in questions if t.class_ != CALLS_CLASS)
    return "design-1" if kept and not others_open else "rounds"


def _latest_full(runs: Sequence[RunRow]) -> RunRow | None:
    """The latest succeeded full review of `runs` (one with no stored scope was full), or
    None."""
    fulls = [
        r
        for r in runs
        if r.verb == "review"
        and r.state == "succeeded"
        and (r.usage or {}).get("review_scope", "full") == "full"
    ]
    return max(fulls, key=lambda r: r.started_at, default=None)


def _latest_review(runs: Sequence[RunRow]) -> RunRow | None:
    """The latest succeeded review of `runs`, of any scope, or None."""
    reviews = [r for r in runs if r.verb == "review" and r.state == "succeeded"]
    return max(reviews, key=lambda r: r.started_at, default=None)


#: The types that get the consistency pass before a later review (consistency-pass §4.1, §8):
#: the TDD too since trial 7, where its long tail of re-checks had no pass.
_CONSISTENCY_TYPES = frozenset({"tdd", "low-level-tdd"})


def consistency_due(
    runs: Sequence[RunRow],
    changed: frozenset[str],
    parent_changed: frozenset[str] = frozenset(),
) -> bool:
    """Whether a consistency pass runs before the next review (consistency-pass §4.1, §7.3):
    the document has a succeeded review, `changed` (the blocks changed since that review's base
    revision) or `parent_changed` (the parent's blocks changed since the document was last
    checked against it) is not empty, and no consistency run started since that review
    started."""
    latest = _latest_review(runs)
    return (
        latest is not None
        and bool(changed or parent_changed)
        and not any(r.verb == "consistency" and r.started_at > latest.started_at for r in runs)
    )


def review_scope(
    runs: Sequence[RunRow], requests: Sequence[ReviewRequestRow], threads: Sequence[ThreadRow]
) -> Literal["full", "narrow"]:
    """The scope of the next review (design-review-loop §4): "full" when the document has no
    succeeded full review, an open request has the reason `full` or `parent_changed` (R5), a
    blocking item was raised since the latest succeeded full review started (its own items
    too), or that review raised a new blocking item; else "narrow". A review run with no
    `review_scope` in its usage ran before the scope was stored, and was full. A blocking
    item reopened since that review started counts as raised then."""
    latest = _latest_full(runs)
    if latest is None:
        return "full"
    if any(r.completed_at is None and r.reason in ("full", "parent_changed") for r in requests):
        return "full"
    if any(
        t.severity == "blocking"
        and max(t.created_at, t.reopened_at or t.created_at) >= latest.started_at
        for t in threads
    ):
        return "full"
    if (latest.usage or {}).get("new_blocking", 0):
        return "full"
    return "narrow"


def _unrecorded(
    threads: Sequence[ThreadRow],
    messages: Sequence[ThreadMessageRow],
    structured: Mapping[str, Sequence[Mapping[str, object]]],
) -> list[tuple[str, str]]:
    """(ref, question text) of each question that the owner answered and accepted, and that
    no Design Decision records. Accept closes the question at once, so the next round cannot
    close it with a decision (owner ruling B). `ref` is the first 8 characters of the item id;
    a Design Decision records the question when its `rationale` holds the ref. The calls list
    is not one: its kept calls are recorded as the prompts say."""
    decisions = " ".join(
        str(d.get("rationale") or "") for d in structured.get("design-decisions", ())
    )
    found = []
    for t in threads:
        if t.kind != "question" or t.state != "accepted" or t.class_ == CALLS_CLASS:
            continue
        mine = [m for m in messages if m.thread_id == t.id]
        if (
            mine
            and any(m.author.startswith("human:") for m in mine)
            and str(t.id)[:8] not in decisions
        ):
            found.append((str(t.id)[:8], mine[0].body))
    return found


def _decision_missing(verb: str, missing: Sequence[tuple[str, str]]) -> list[DocFinding]:
    return [
        DocFinding(
            code=f"{verb}-decision-missing",
            section="design-decisions",
            item=None,
            field=None,
            message=f"the owner accepted the question {ref}: write a decided Design Decision"
            f" whose rationale starts with {ref}",
        )
        for ref, _ in missing
    ]


def _phase_verb(verb: str, phase: str) -> str:
    """The `_VERB_SECTIONS` key of a `verb` run in `phase` (`_design_phase`, `_details_phase`):
    a round that asks, or the design ("design", "low-level-design-1", "low-level-design-2"),
    or a details phase ("design-details-1", "design-details-2")."""
    if verb == "design-details":
        return f"design-{phase}"
    if verb == "design":
        return "design-round" if phase == "rounds" else "design"
    return "low-level-round" if phase == "rounds" else f"low-level-{phase}"


def _phase_asks(verb: str) -> DocFinding:
    """The finding of a design phase run (`_phase_verb` key `verb`) that raises an item on
    its own document. A design phase asks nothing (owner ruling, 2026-11-26): the code cannot
    tell a question in the words of a finding or a recommendation ("Confirm the choice ..."),
    so it refuses every local item. An item with `parent_item` (a defect of the parent)
    stays allowed. A details phase asks nothing either, except in details 1 a question item
    on Design Decisions for an area with no decision (`_details_asks`)."""
    if verb.startswith("design-details-"):
        return DocFinding(
            code=f"{verb}-scope",
            section=None,
            item=None,
            field=None,
            message=f"a {verb} run raises no item on this document, except in details 1 a"
            " question item on Design Decisions for an area that no decision answers; raise a"
            " defect of the parent with parent_item",
        )
    return DocFinding(
        code=f"{verb}-scope",
        section=None,
        item=None,
        field=None,
        message=f"a {verb} run asks no question and raises no item on this document; write a"
        " new choice as a decided Design Decision, and raise a defect of the parent with"
        " parent_item",
    )


def _details_asks(verb: str, items: Sequence[ReviewItem]) -> bool:
    """Whether a details phase (`_phase_verb` key `verb`) raises a local item that it may not
    (`_phase_asks`): details 1 may raise a question on Design Decisions."""
    return any(
        item.parent_item is None
        and not (
            verb == "design-details-1"
            and item.kind == "question"
            and item.section == "design-decisions"
        )
        for item in items
    )


#: The sections that a design phase (by `_phase_verb` key) must leave with an item
#: (trial-drive fixes, Task 1), besides the `required` sections of the phase in the
#: declaration. Contracts (detail) and NFR Conformance need items only for what the TDD
#: gives the component (`_phase_missing`). A TDD's design needs only its `required` ones.
_PHASE_SECTIONS: dict[str, tuple[str, ...]] = {
    "design": ("key-flows", "contracts"),
    "design-details-1": ("nfr-conformance", "cross-cutting-concerns", "risks"),
    "design-details-2": ("rollout", "architecture-delta"),
    "low-level-design-1": ("design-summary", "internal-structure", "error-handling", "flows"),
    "low-level-design-2": ("integration-scenarios", "risks", "architecture-delta"),
}
#: The section of design 2 that needs an item only when the TDD gives this component an NFR.
_NFR_SECTION = "nfr-conformance"


def _after(
    structured: Mapping[str, Sequence[Mapping[str, object]]],
    changes: Sequence[Mapping[str, object]],
) -> dict[str, list[Mapping[str, object]]]:
    """The items of each section once `changes` apply, as far as the gate below needs them:
    a replace or a delete drops its block, a replace or an insert adds its item (a narrative
    block: `{"markdown": ...}`). A bad block id is the save check's finding, not this one's."""
    after = {section: list(items) for section, items in structured.items()}
    for change in changes:
        items = after.setdefault(str(change.get("section")), [])
        if change.get("action") in ("replace", "delete"):
            items[:] = [i for i in items if i.get("block_id") != change.get("block_id")]
        item = change.get("item", change.get("markdown"))
        if change.get("action") in ("replace", "insert") and isinstance(item, Mapping | str):
            items.append(item if isinstance(item, Mapping) else {"markdown": item})
    return after


def _content_after(
    declaration: Declaration,
    stored: StoredContent,
    changes: Sequence[Mapping[str, object]],
) -> tuple[StoredContent, set[str]]:
    """The content once `changes` apply, and the blocks that `changes` write. In the content
    after (`_after`), a replaced item keeps its block id and id, and an inserted item gets a
    block id of its own (`+n`) and its label as its id (owner ruling, Task 9)."""
    parts = {s.id: s.part for s in declaration.document_type(stored.document_type).sections}
    ids = {str(i["block_id"]): i.get("id") for items in stored.structured.values() for i in items}
    changed: set[str] = set()
    structured: list[Mapping[str, object]] = []
    for n, change in enumerate(changes):
        block = f"+{n}" if change.get("action") == "insert" else str(change.get("block_id"))
        changed.add(block)
        if parts.get(str(change.get("section"))) != "structured":
            continue  # a narrative block is in no group; an unknown section is the save's finding
        item = change.get("item")
        if isinstance(item, Mapping):
            own = item.get("label") if change.get("action") == "insert" else ids.get(block)
            fields = {k: v for k, v in item.items() if k != "label"}
            item = {**fields, "block_id": block, **({"id": own} if isinstance(own, str) else {})}
        structured.append({**change, "item": item})
    return stored.model_copy(update={"structured": _after(stored.structured, structured)}), changed


def _changed_groups(
    declaration: Declaration,
    stored: StoredContent,
    ancestors: Mapping[str, StoredContent],
    changes: Sequence[Mapping[str, object]],
) -> tuple[list[Group], set[str]]:
    """The coherence groups of `stored` and of the content once `changes` apply (a group of
    both: the blocks of both), and the blocks that `changes` write (design-review-loop §3).
    The group of an item that the run adds is named by its label (`_content_after`)."""
    content, changed = _content_after(declaration, stored, changes)
    merged: dict[str, Group] = {}
    for each in (stored, content):
        graph = item_graph(declaration, each, ancestors)
        for group in coherence_groups(declaration, each, ancestors, graph):
            old = merged.get(group.id)
            merged[group.id] = (
                group if old is None else replace(group, blocks=old.blocks | group.blocks)
            )
    return list(merged.values()), changed


def _coherence_findings(
    groups: Sequence[Group],
    answers: Sequence[Mapping[str, object]],
    changed: Collection[str],
    *,
    may_raise: bool,
    items: Sequence[ReviewItem],
    quotes: Callable[[Group, ReviewItem], bool] | None = None,
) -> list[DocFinding]:
    """The self-check of a writing run (design-review-loop §3): `coherence-unanswered` for each
    group that holds a block of `changed` and has no answer; `coherence-conflict` for each
    `conflict` answer of a run that asks nothing (not `may_raise`), or of an answer run whose
    `items` have no finding of class `conflict`. With `quotes` (a review), each `conflict`
    group needs its own finding of class `conflict` for which `quotes(group, item)` holds."""
    given = {str(a.get("group")): a for a in answers}
    findings = [
        DocFinding(
            code="coherence-unanswered",
            section=None,
            item=None,
            field=None,
            message=(
                f"the review reads the group {g.id}; answer it in coherence"
                if quotes is not None
                else f"your change touches the group {g.id}; read it and answer it in coherence"
            ),
        )
        for g in touched(groups, changed)
        if g.id not in given
    ]
    conflicts = [g for g, a in given.items() if a.get("result") == "conflict"]
    if quotes is not None:
        by_id = {g.id: g for g in groups}
        conflicts = [
            g
            for g in conflicts
            if g in by_id and not any(i.class_ == "conflict" and quotes(by_id[g], i) for i in items)
        ]
    elif may_raise and any(i.class_ == "conflict" for i in items):
        conflicts = []
    findings += [
        DocFinding(
            code="coherence-conflict",
            section=None,
            item=None,
            field=None,
            message=f"the group {g} has a conflict: "
            + (
                "raise one finding of class `conflict` whose `quote` holds the exact words of"
                " one block of the group, and whose `quote_other` holds the exact words of"
                " another block of the group or of the parent; or answer ok"
                if quotes is not None
                else "make no change for that part and raise one finding of class `conflict` that"
                " quotes both texts, or write a text that agrees and answer ok"
                if may_raise
                else "fix it in the suggestion, or route it with `parent_item` when the parent"
                " is wrong; then answer ok"
            ),
        )
        for g in conflicts
    ]
    return findings


#: A Design Decision of the group: its id, whether the saved revision has it, its texts.
_Decision = tuple[str, bool, list[str]]


def _decision_group_findings(
    group: Group,
    answers: Sequence[Mapping[str, object]],
    calls: ReviewItem | None,
    decisions: Sequence[_Decision],
    rules: Normalization,
) -> tuple[list[DocFinding], ReviewItem | None]:
    """The group check of a round (design-review-loop §3) on `group`, which holds every Design
    Decision, those of the run included (`decisions`: saved ones in document order, then the
    new ones). A round that raises the calls list (`calls`) needs an answer for the group
    (`coherence-unanswered`). A `conflict` answer (`coherence-conflict`) must not come with
    the calls list, and its `quotes` must be exact texts of Design Decisions (`quoted`), at
    least two quotes held by two different decisions (a quote that several decisions hold
    counts for one). Then code returns the question item that asks the owner: on the last
    saved decision that a quote occurs in (none: the section header), its note the answer's
    note and the quotes. The model judges the group."""
    answer = next((a for a in answers if a.get("group") == group.id), None)
    if answer is None:
        gap = DocFinding(
            code="coherence-unanswered",
            section=None,
            item=None,
            field=None,
            message=f"read the group {group.id} (every Design Decision) together and answer it"
            ' in coherence before you raise the list "The agent\'s calls"',
        )
        return ([] if calls is None else [gap]), None
    if answer.get("result") != "conflict":
        return [], None

    def refuse(how: str) -> tuple[list[DocFinding], None]:
        message = f"the group {group.id} has a conflict: {how}"
        return [DocFinding(code="coherence-conflict", section=None, item=None, field=None,
                           message=message)], None  # fmt: skip

    if calls is not None:
        return refuse('do not raise the list "The agent\'s calls" in this round; Meridian asks it')
    given = answer.get("quotes")
    quotes = (
        list(dict.fromkeys(q for q in given if isinstance(q, str)))
        if isinstance(given, list)
        else []
    )
    held = {q: [d for d, _, texts in decisions if quoted(q, texts, rules)] for q in quotes}
    if absent := [q for q, ds in held.items() if not ds]:
        return refuse(
            f"`quotes` must be exact words of a Design Decision; not found: {absent[0]!r}"
        )
    if not any(
        a != b for x, y in itertools.combinations(quotes, 2) for a in held[x] for b in held[y]
    ):
        return refuse("`quotes` must hold at least two quotes of two different Design Decisions")
    involved = {d for ds in held.values() for d in ds}
    last = next((d for d, saved, _ in reversed(decisions) if saved and d in involved), None)
    lines = "\n".join(f'- {ds[0]}: "{q}"' for q, ds in held.items())
    note = f"{answer.get('note', '')}\n{lines}".strip()
    question = ReviewItem.model_validate(
        {
            "kind": "question",
            "rating": "blocking",
            "section": "design-decisions",
            "item": last,
            "note": note,
        }
    )
    return [], question


def _group_quotes(
    declaration: Declaration, stored: StoredContent, ancestors: Mapping[str, StoredContent]
) -> Callable[[Group, ReviewItem], bool]:
    """Whether a conflict finding quotes a group (design-review-loop §3, §6), as `answered`
    quotes are checked (`quoted`): one of `quote` and `quote_other` from a block of the
    group, the other from a block of the group or from any ancestor (as `_quote_rule`)."""
    whole = [t for content in ancestors.values() for t in quotable_texts(declaration, content)]

    def held(content: StoredContent, blocks: frozenset[str]) -> list[str]:
        narrative = {
            s: tuple(b for b in bs if b.block_id in blocks) for s, bs in content.narrative.items()
        }
        structured = {
            s: tuple(i for i in items if i.get("block_id") in blocks)
            for s, items in content.structured.items()
        }
        update = {"narrative": narrative, "structured": structured}
        return quotable_texts(declaration, content.model_copy(update=update))

    def quotes(group: Group, item: ReviewItem) -> bool:
        if item.quote is None or item.quote_other is None:
            return False
        texts = [t for c in (stored, *ancestors.values()) for t in held(c, group.blocks)]
        rules = declaration.normalization
        one, other = item.quote, item.quote_other
        return any(  # in either order: one quote in the group, the other in it or an ancestor
            quoted(a, texts, rules) and quoted(b, [*texts, *whole], rules)
            for a, b in ((one, other), (other, one))
        )

    return quotes


#: The start of the note of a finding that the quote rule set advisory (design-review-loop §6).
_QUOTE_NOT_FOUND = "(quote not found) "


def _quote_rule(
    items: Sequence[Mapping[str, object]],
    texts: Sequence[str],
    far: Sequence[str],
    rules: Normalization,
    false_claims: Sequence[str] = (),
) -> tuple[list[dict[str, object]], list[DocFinding]]:
    """The quote rule of a review (design-review-loop §6) on the model's new `items`: an item
    whose `quote` is not in `texts` (the document; for a routed item, `far` too, the
    ancestors) is set advisory and its note starts with `_QUOTE_NOT_FOUND`. A routed item
    (`parent_item`) gets a repair finding `review-quote-missing` instead, so that it reaches
    the parent with the parent's own words. A `conflict` needs both
    quotes, in either order: one so, the other in `texts` or `far`. Code findings are not
    given here."""
    everything = [*texts, *far]

    def held(quote: object, where: Sequence[str]) -> bool:
        return isinstance(quote, str) and quoted(quote, where, rules)

    out: list[dict[str, object]] = []
    problems: list[DocFinding] = []
    for n, item in enumerate(items, 1):
        one, other = item.get("quote"), item.get("quote_other")
        own = everything if item.get("parent_item") else texts
        found = (
            any(held(a, own) and held(b, everything) for a, b in ((one, other), (other, one)))
            if item.get("class") == "conflict"
            else held(one, own)
        ) or any(  # a false claim's finding quotes the claim, with no second document quote
            held(c, [folded(one, rules)]) for c in false_claims
        )
        if found:
            out.append(dict(item))
        elif item.get("parent_item"):
            out.append(dict(item))
            other_part = (
                ", and the other text in `quote_other`" if item.get("class") == "conflict" else ""
            )
            message = (
                f"new item {n}: the quote {one!r} is not in the text of this document or its parents; give"
                f" the exact words of the parent item{other_part}"
            )
            problems.append(
                DocFinding(
                    code="review-quote-missing",
                    section=None,
                    item=None,
                    field=None,
                    message=message,
                )
            )
        else:
            out.append(
                {**item, "rating": "advisory", "note": f"{_QUOTE_NOT_FOUND}{item.get('note')}"}
            )
    return out, problems


#: The rater's own time cap, the time it leaves the review's cap, and the least time left for
#: it to start (rating-pass §3.6), in seconds.
_RATE_SECONDS, _RATE_MARGIN, _RATE_LEAST = 300.0, 30.0, 60.0
#: The completeness session's own time cap, in seconds (completeness-pass §3.1).
_COMPLETE_SECONDS = 300.0
#: The start of a gap's note: the check that found it (completeness-pass §3.4).
_COMPLETE_CHECK = re.compile(r"\[complete: (endings|names|inputs|errors)\]")
#: The fields of a stored item that are not its text.
_NOT_TEXT = ("block_id", "authored_by")


def _rated(item: Mapping[str, object]) -> bool:
    """Whether the rating pass rates a review's own or `agent-call` item (rating-pass §3.2):
    not one that the quote rule set advisory, and not a `goals-fit` one (a prompt rule)."""
    note = str(item.get("note"))
    return not note.startswith(_QUOTE_NOT_FOUND) and not note.startswith("[goals-fit]")


def _entry_text(content: StoredContent | None, section: str | None, ref: str) -> object:
    """The fields of the item `ref` names (its id, `#n`, or `<id>.<operation>`) in `section`
    of `content` (None: any section), with its section; None when there is no such item."""
    if content is None:
        return None
    for sid, entries in content.structured.items():
        if section not in (None, sid):
            continue
        for n, e in enumerate(entries, 1):
            if ref in (e.get("id"), f"#{n}") or ref.rpartition(".")[0] == e.get("id"):
                return {"section": sid, **{k: v for k, v in e.items() if k not in _NOT_TEXT}}
    return None


def _rate_items(
    items: Sequence[Mapping[str, object]],
    wanted: Sequence[int],
    stored: StoredContent,
    parent: StoredContent | None,
    budget: int | None,
) -> str:
    """The rater's input (rating-pass §3.3), JSON: for each index in `wanted`, the item's `n`
    (index + 1), class, note and quotes, and `on`, the block it is on (the item's fields; for an
    item on a whole section, its narrative text and the first line of each of its items), or
    `parent`, the parent's item. Over `budget` (the size rule), the sections' item lines go."""
    parts: list[tuple[str, str | None]] = []
    for i in wanted:
        item = items[i]
        entry: dict[str, object] = {
            "n": i + 1,
            **{k: item.get(k) for k in ("class", "note", "quote", "quote_other")},
        }
        section = str(item.get("section"))
        if (ref := item.get("parent_item")) is not None:
            parts.append((_json({**entry, "parent": _entry_text(parent, None, str(ref))}), None))
        elif (ref := item.get("item")) is not None:
            parts.append((_json({**entry, "on": _entry_text(stored, section, str(ref))}), None))
        else:
            text = [b.text for b in stored.narrative.get(section, ())]
            lines = []
            for n, e in enumerate(stored.structured.get(section, ()), 1):
                first = next((v for k, v in e.items() if k not in ("id", *_NOT_TEXT)), "")
                lines.append(f"{e.get('id', f'#{n}')}: {' '.join(str(first).split())[:200]}")
            on = {"section": section, "text": text}
            parts.append(
                (_json({**entry, "on": {**on, "items": lines}}), _json({**entry, "on": on}))
            )
    texts, _ = fit(parts, budget)
    return "[\n" + ",\n".join(texts) + "\n]"


def _rating_problems(
    given: Sequence[Mapping[str, object]], numbers: Collection[int], ratings: Collection[str]
) -> list[str]:
    """The checks of a rater's output (rating-pass §3.4): one entry for each of `numbers`, a
    rating of `ratings`, and a `why` that is not empty and has no control character (the service
    refuses such a note)."""
    count = {n: sum(e.get("n") == n for e in given) for n in numbers}
    problems = [f"finding {n} has no entry" for n, c in count.items() if not c]
    problems += [f"finding {n} has {c} entries" for n, c in count.items() if c > 1]
    problems += [f"there is no finding {e.get('n')}" for e in given if e.get("n") not in count]
    problems += [
        f"finding {e.get('n')}: {e.get('rating')!r} is not a rating; give one of"
        f" {', '.join(ratings)}"
        for e in given
        if e.get("rating") not in ratings
    ]
    problems += [
        f"finding {e.get('n')}: why contains a control character (only tab and newline)"
        for e in given
        if _CONTROL.search(str(e.get("why")))
    ]
    problems += [
        f"finding {e.get('n')}: why is empty" for e in given if not str(e.get("why") or "").strip()
    ]
    return problems


#: The note of an answer run that made no suggestion and raised no item (MERIDIAN-99).
_NO_CHANGE = (
    "No change: this answer run found nothing to change for the reply. If the document"
    " already says it, accept the item. Otherwise reply again with the change spelled out."
)

#: The text an explanation gets when code dropped one of its quotes (readable-items §3.4).
_QUOTE_DROPPED = "(a quote was dropped: not in the text)"


def _explain_items(
    items: Sequence[Mapping[str, object]],
    wanted: Sequence[int],
    stored: StoredContent,
    parent: StoredContent | None,
    budget: int | None,
) -> str:
    """The explain session's items (readable-items §3.3), JSON: each entry of `_rate_items`
    (`n`, class, note, quotes and the block it is on). Over `budget` (the size rule), the
    items' blocks (`on`, `parent`) go, item by item; the item's own fields stay."""
    parts: list[tuple[str, str | None]] = []
    for i in wanted:
        [entry] = json.loads(_rate_items(items, [i], stored, parent, None))
        entry = {"n": entry.pop("n"), "kind": items[i].get("kind"), **entry}  # a question too
        bare = {k: v for k, v in entry.items() if k not in ("on", "parent")}
        parts.append((_json(entry), _json(bare)))
    texts, _ = fit(parts, budget)
    return "[\n" + ",\n".join(texts) + "\n]"


def _explain_problems(given: Sequence[Mapping[str, object]], numbers: Collection[int]) -> list[str]:
    """The checks of an explain session's output that get a repair turn (readable-items §3.4):
    one entry for each of `numbers`, and no control character in its text."""
    count = {n: sum(e.get("n") == n for e in given) for n in numbers}
    problems = [f"item {n} has no entry" for n, c in count.items() if not c]
    problems += [f"item {n} has {c} entries" for n, c in count.items() if c > 1]
    problems += [f"there is no item {e.get('n')}" for e in given if e.get("n") not in count]
    for e in given:
        says = e.get("says")
        texts = [e.get(k) for k in ("background", "plain", "absent", "effect")]
        texts += (
            [v for q in says if isinstance(q, Mapping) for v in q.values()]
            if isinstance(says, list)
            else []
        )
        if any(_CONTROL.search(t) for t in texts if isinstance(t, str)):
            problems.append(
                f"item {e.get('n')}: a text contains a control character (only tab and newline)"
            )
    return problems


def _explanation(
    entry: Mapping[str, object],
    texts: Sequence[str],
    in_item: Callable[[str, str], bool],
    rules: Normalization,
) -> tuple[dict[str, object], list[str]]:
    """The stored explanation of an explain session's `entry` (readable-items §3.4, §3.5): the
    four parts, without `n`. A `says` quote that is in none of `texts` is dropped, and `absent`
    ends with `_QUOTE_DROPPED`; a quote keeps its id only when `in_item(id, quote)`, else its
    id is None. Returns the explanation and the dropped quotes."""
    says: list[dict[str, object]] = []
    dropped: list[str] = []
    for q in entry["says"]:  # type: ignore[attr-defined]  # the schema's shape
        quote, at = str(q["quote"]), q["id"]
        if not quoted(quote, texts, rules):
            dropped.append(quote)
            continue
        says.append(
            {"id": at if at is not None and in_item(str(at), quote) else None, "quote": quote}
        )
    absent = entry.get("absent")
    if dropped:
        absent = f"{absent} {_QUOTE_DROPPED}" if absent else _QUOTE_DROPPED
    parts = {k: entry.get(k) for k in ("background", "plain")}
    return {**parts, "says": says, "absent": absent, "effect": entry.get("effect")}, dropped


#: The parts of an owner brief, each with the least and the most statements (owner-brief §3.3).
_BRIEF_PARTS = {
    "what": (3, 5),
    "how": (3, 8),
    "decisions": (0, 8),
    "risks": (0, 5),
    "not_built": (0, 5),
}
#: The text parts of an owner brief's entries: no item id in them (owner-brief §3.4).
_BRIEF_TEXTS = ("text", "background", "choice", "effect")
#: The document types whose review writes an owner brief (owner-brief §3.1).
_BRIEF_TYPES = frozenset({"tdd", "low-level-tdd"})


def _closed(properties: dict[str, object]) -> dict[str, object]:
    """A JSON Schema object in strict-mode style: closed, every property required."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


_CITES = {"type": "array", "items": {"type": "string"}}
_STATEMENTS = {
    "type": "array",
    "items": _closed({"text": {"type": "string"}, "cites": _CITES}),
}
#: An owner brief session's output (owner-brief §3.3): a list of one brief; each statement
#: `{text, cites}` (`cites`: block ids), each decision `{id, background, choice, effect, cites}`.
_OWNER_BRIEF_SCHEMA = _closed(
    {
        "owner_brief": {
            "type": "array",
            "items": _closed(
                {
                    **{part: _STATEMENTS for part in _BRIEF_PARTS},
                    "decisions": {
                        "type": "array",
                        "items": _closed(
                            {
                                **{k: {"type": "string"} for k in ("id", *_BRIEF_TEXTS[1:])},
                                "cites": _CITES,
                            }
                        ),
                    },
                }
            ),
        }
    }
)


def _owner_brief_problems(given: Sequence[Mapping[str, object]], graph: ItemGraph) -> list[str]:
    """The checks of an owner brief session's output that get a repair turn (owner-brief §3.4):
    a list of one, every part present with its count, and no control character and no id (an
    item id or a block id of `graph`, the document's and its ancestors') in a text part."""
    label = {block: item for item, block in graph.ids.items()}
    if len(given) != 1:
        return [f"the list has {len(given)} entries; give 1"]
    problems: list[str] = []
    for part, (least, most) in _BRIEF_PARTS.items():
        entries = given[0].get(part)
        if not isinstance(entries, list):
            problems.append(f"{part} is missing")
            continue
        if not least <= len(entries) <= most:
            problems.append(f"{part} has {len(entries)} entries; give {least} to {most}")
        for n, entry in enumerate(entries, 1):
            for key in _BRIEF_TEXTS:
                if not isinstance(text := entry.get(key), str):
                    continue
                if _CONTROL.search(text):
                    problems.append(
                        f"{part} {n}: {key} contains a control character (only tab and newline)"
                    )
                if named := sorted(label.get(b, b) for b in graph.named_in(text)):
                    problems.append(
                        f"{part} {n}: {key} names {named[0]}; put an id only in cites or id"
                    )
    return problems


def _block_places(content: StoredContent, document_id: UUID) -> dict[str, dict[str, str | None]]:
    """Each block of `content` with a section, as an owner brief's resolved citation
    `{document_id, section_id, block_id}` (owner-brief §3.5). A section's header block resolves
    to the section only (`block_id` None): the page has no anchor for a header."""
    places: dict[str, dict[str, str | None]] = {
        b: {"document_id": str(document_id), "section_id": s, "block_id": None}
        for s, b in content.section_headers.items()
    }
    for section_id, blocks in content.narrative.items():
        for block in blocks:
            if block.block_id is not None:
                places[block.block_id] = {"document_id": str(document_id),
                                          "section_id": section_id, "block_id": block.block_id}  # fmt: skip
    for section_id, items in content.structured.items():
        for item in items:
            b = str(item["block_id"])
            places[b] = {"document_id": str(document_id), "section_id": section_id, "block_id": b}
    return places


def _owner_brief(
    brief: Mapping[str, object],
    places: Mapping[str, Mapping[str, str | None]],
    decisions: Mapping[str, Mapping[str, str | None]],
) -> tuple[dict[str, list[dict[str, object]]], list[dict[str, object]]]:
    """The stored owner brief of a session's checked `brief` (owner-brief §3.4, §3.5): each
    citation resolved by `places` (a block id that is not in it is dropped), a statement with
    no citation left dropped, and a decision whose `id` is not in `decisions`, or is the id of an
    earlier kept decision, dropped; a kept decision gets the `block` of its id. Returns the brief and the drops (`part`, `n`,
    `reason`)."""
    out: dict[str, list[dict[str, object]]] = {}
    dropped: list[dict[str, object]] = []
    for part in _BRIEF_PARTS:
        kept: list[dict[str, object]] = []
        entries = brief[part]
        assert isinstance(entries, list)  # the schema's shape
        for n, entry in enumerate(entries, 1):
            cites = []
            for cite in entry["cites"]:
                if cite in places:
                    cites.append(places[cite])
                else:
                    dropped.append({"part": part, "n": n, "reason": f"{cite!r} is not a block"})
            if part == "decisions" and entry["id"] not in decisions:
                reason = f"{entry['id']!r} is not a Design Decision of the document or its follows"
                dropped.append({"part": part, "n": n, "reason": reason})
                continue
            if part == "decisions" and any(d["id"] == entry["id"] for d in kept):
                dropped.append({"part": part, "n": n, "reason": f"a second {entry['id']!r}"})
                continue
            if not cites:
                dropped.append({"part": part, "n": n, "reason": "no citation is left"})
                continue
            kept.append({**entry, "cites": cites})
            if part == "decisions":
                kept[-1]["block"] = decisions[entry["id"]]
        out[part] = kept
    return out, dropped


def _phase_missing(
    verb: str,
    doc_type: DocumentType,
    after: Mapping[str, Sequence[Mapping[str, object]]],
    component: Mapping[str, object],
    parent: Mapping[str, Sequence[Mapping[str, object]]],
    nfrs: Collection[str] = (),
    acs: Sequence[Mapping[str, object]] = (),
) -> list[DocFinding]:
    """The findings (`{verb}-missing`) of a design phase (`_phase_verb` key `verb`) whose
    output leaves the document without its sections: each section of `_PHASE_SECTIONS` and
    each `required` section of the phase with no item (a narrative section: no block). In
    details 1 each id of `nfrs` (the ancestors' NFRs) needs an NFR Conformance item. A TDD
    item names the `component` when its text holds the component's id or name as a whole
    word (the NFR Conformance `components` text). In design 2 NFR Conformance needs an
    item when a TDD `nfr-conformance` entry names the component in `components`. In design
    1 also: a Design Summary with an empty `realizes` when the TDD's `component` has
    `realizes`, each TDD contract whose `parties` ref holds the component with no Contracts
    (detail) item, and each operation of such a contract that no Contracts (detail)
    `operations` value names (design-review-loop §2a), and `flow_coverage` (low-level-flows
    §3.3, with its own codes). In design 2 also (§7): each FR of
    Design Summary `realizes` with no `positive` or no `negative` scenario whose
    `requirements` name the FR or one of its ACs (`acs`, the FRD's Acceptance Criteria); each
    scenario with no `contracts` and no `errors` (`low-level-design-2-scenario`); and each TDD
    delta entry of the component (its `contract` has the component in `parties`, or its
    `subject` names the component) that no `parent_entry` takes up."""
    code = f"{verb}-missing"
    names = [str(n) for n in (component.get("id"), component.get("name")) if n]
    party = re.compile("|".join(rf"\b{re.escape(n)}\b" for n in names), re.IGNORECASE)

    def named(items: Sequence[Mapping[str, object]], field: str) -> list[Mapping[str, object]]:
        return [i for i in items if names and party.search(str(i.get(field, "")))]

    own = set(_VERB_SECTIONS[verb])
    sections = set(_PHASE_SECTIONS[verb])
    if verb == "low-level-design-2" and named(parent.get(_NFR_SECTION, ()), "components"):
        sections.add(_NFR_SECTION)
    need = [
        s
        for s in doc_type.sections
        if s.id in sections or (s.id in own and s.required and s.role != "gate")
    ]
    findings = [
        DocFinding(
            code=code,
            section=s.id,
            item=None,
            field=None,
            message=f"a {verb} run writes {s.title}: it has no"
            f" {'block' if s.part == 'narrative' else 'item'}",
        )
        for s in need
        if not after.get(s.id)
    ]
    if verb == "design-details-1":
        named_nfrs = {item.get("nfr") for item in after.get(_NFR_SECTION, ())}
        findings += [
            DocFinding(
                code=code,
                section=_NFR_SECTION,
                item=nfr,
                field=None,
                message=f"add one NFR Conformance item for {nfr}",
            )
            for nfr in nfrs
            if nfr not in named_nfrs
        ]
    ours = {
        str(c.get("id"))
        for c in parent.get("contracts", ())
        if component.get("id") in listed(c.get("parties"))
    }
    if verb == "low-level-design-2":
        return findings + _design_2_missing(after, parent, ours, named, acs)
    if verb != "low-level-design-1":
        return findings
    if (realizes := listed(component.get("realizes"))) and any(
        not item.get("realizes") for item in after.get(_SUMMARY_SECTION, ())
    ):
        findings.append(
            DocFinding(
                code=code,
                section=_SUMMARY_SECTION,
                item=None,
                field="realizes",
                message="name in realizes the REQs that the TDD's item of this component"
                f" realizes: {', '.join(map(str, realizes))}",
            )
        )
    details = after.get("contract-details", ())
    detailed = {item.get("contract") for item in details}
    # an operation counts only in a detail of its own contract (fix ruling b)
    named_ops = {
        op
        for item in details
        for op in listed(item.get("operations"))
        if isinstance(op, str) and op.startswith(f"{item.get('contract')}.")
    }
    for contract in parent.get("contracts", ()):
        if contract.get("id") not in ours:
            continue
        if contract.get("id") not in detailed:
            findings.append(
                DocFinding(
                    code=code,
                    section="contract-details",
                    item=str(contract["id"]),
                    field=None,
                    message=f"add one Contracts (detail) item for {contract['id']}: its parties"
                    " name this component",
                )
            )
            continue
        findings += [
            DocFinding(
                code=code,
                section="contract-details",
                item=str(contract["id"]),
                field="operations",
                message=f"name {op} in the operations of a Contracts (detail) item",
            )
            for op in (
                f"{contract['id']}.{o.get('name')}"
                for o in listed(contract.get("operations"))
                if isinstance(o, Mapping)
            )
            if op not in named_ops
        ]
    # the Ratify gate's flow coverage, now (low-level-flows §3.3)
    return findings + flow_coverage(doc_type, after)


def _design_2_missing(
    after: Mapping[str, Sequence[Mapping[str, object]]],
    parent: Mapping[str, Sequence[Mapping[str, object]]],
    ours: Collection[str],
    named: Callable[[Sequence[Mapping[str, object]], str], list[Mapping[str, object]]],
    acs: Sequence[Mapping[str, object]],
) -> list[DocFinding]:
    """The design 2 rules of `_phase_missing` (design-review-loop §7): `ours` are the ids of
    the TDD contracts whose `parties` hold the component, `named` its name match."""
    code = "low-level-design-2-missing"
    fr_of = {str(a.get("id")): str(a.get("requirement")) for a in acs}
    scenarios = after.get(_SCENARIOS_SECTION, ())
    findings = [
        DocFinding(
            code=code,
            section=_SCENARIOS_SECTION,
            item=fr,
            field="kind",
            message=f"add a {kind} Integration Scenario whose requirements name {fr}"
            " or one of its ACs",
        )
        for fr in dict.fromkeys(
            str(r) for item in after.get(_SUMMARY_SECTION, ()) for r in listed(item.get("realizes"))
        )
        for kind in ("positive", "negative")
        if not any(
            s.get("kind") == kind
            and any(fr in (r, fr_of.get(str(r))) for r in listed(s.get("requirements")))
            for s in scenarios
        )
    ]
    findings += [
        DocFinding(
            code="low-level-design-2-scenario",
            section=_SCENARIOS_SECTION,
            item=(ref := str(s.get("id") or s.get("label") or s.get("name"))),
            field=None,
            message=f"name a contract detail in contracts or an error item in errors of {ref}",
        )
        for s in scenarios
        if not listed(s.get("contracts")) and not listed(s.get("errors"))
    ]
    taken = {item.get("parent_entry") for item in after.get(_DELTA_SECTION, ())}
    deltas = parent.get(_DELTA_SECTION, ())
    mine = [d for d in deltas if d.get("contract") in ours] + named(deltas, "subject")
    findings += [
        DocFinding(
            code=code,
            section=_DELTA_SECTION,
            item=entry,
            field="parent_entry",
            message=f"add one Architecture Delta item with parent_entry {entry}: the TDD entry"
            f" {entry} is of this component",
        )
        for entry in dict.fromkeys(str(d.get("id")) for d in mine)
        if entry not in taken
    ]
    return findings


def _header_finding(section: str, note: str) -> ReviewItem:
    """The runner's advisory finding of class `missing` on the header of `section`."""
    return ReviewItem.model_validate(
        {
            "kind": "finding",
            "rating": "advisory",
            "class": "missing",
            "item": None,
            "section": section,
            "note": note,
        }
    )


def _scope(doc_type: DocumentType, verb: str) -> list[Section]:
    """The sections a `verb` run may change, in declaration order: its own and the gate
    sections."""
    if verb == "options":
        section = choice_section(doc_type)
        assert section is not None  # `start_options` refused a type without it
        own: tuple[str, ...] = (section.id,)
    else:
        own = _VERB_SECTIONS[verb]
    return [s for s in doc_type.sections if s.id in own or s.role == "gate"]


_TEXT: dict[str, object] = {"type": "string", "minLength": 1}
#: The decisions verb's output: one text field of labelled records (decisions-system.md),
#: which `_decision_records` parses. Never an array of objects: with one, the API refused
#: the turn as `reasoning_extraction` in 11 of 15 runs, with one text field in 0 of 15
#: (MERIDIAN-86).
_DECISIONS_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["records"],
    "properties": {"records": _TEXT},
}
_RECORD_FIELDS = ("SCENARIO", "DECISION", "RATIONALE", "CONSEQUENCES")
_RECORD_LABEL = re.compile(  # markdown around a label and its case are allowed
    r"^[\s>#*_-]*(RECORD|SCENARIO|DECISION|RATIONALE|ALTERNATIVE|REJECTED BECAUSE|CONSEQUENCES)"
    r"[*_]*\s*:[*_]*\s*(.*)$",
    re.IGNORECASE,
)


def _decision_records(
    text: str,
) -> tuple[list[Draft], list[tuple[str, str | None, str]]]:
    """The drafts of a decisions output, one per `RECORD:` line (a record with a problem
    too, so the run's counts see it), and its format problems as (code, item, message).
    A line with no label continues the field before it. Text before the first record is
    ignored; unlabelled text after an empty line or a code fence is a problem, so that it
    is never stored."""
    records: list[list[tuple[str, str]]] = []
    stray: list[list[str]] = []  # each record's unlabelled lines that belong to no field
    gap = False  # an empty line or a code fence since the last line of a field
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("```"):
            gap = True
            continue
        m = _RECORD_LABEL.match(line)
        label = m.group(1).upper() if m else None
        if label == "RECORD":
            assert m is not None
            records.append([("RECORD", m.group(2).strip().strip("`").strip())])
            stray.append([])
        elif not records:
            pass  # text before the first record
        elif m and label:
            records[-1].append((label, m.group(2).strip()))
        elif len(records[-1]) == 1:
            stray[-1].append(f"the line `{line}` has no known label")
        elif gap:
            stray[-1].append(
                f"the text `{line}` is outside a field; write each field on its own lines,"
                " with no empty line inside it"
            )
        else:  # a continuation of the field before it
            name, value = records[-1][-1]
            records[-1][-1] = (name, f"{value}\n{line}".strip())
        gap = False
    if not records:
        return [], [("decisions-format", None, "the output has no RECORD: line")]
    drafts: list[Draft] = []
    problems: list[tuple[str, str | None, str]] = []
    for fields, notes in zip(records, stray, strict=True):
        item = fields[0][1]
        if not item:
            problems.append(("decisions-format", None, "a RECORD: line has no item id"))
            continue
        problems += [("decisions-format", item, f"{item}: {n}") for n in notes]
        values = {label: [v for x, v in fields[1:] if x == label] for label in _RECORD_FIELDS}
        for label in _RECORD_FIELDS:
            if not any(values[label]):
                problems.append(("decisions-format", item, f"{item} has no {label}"))
            elif len(values[label]) > 1:
                problems.append(("decisions-format", item, f"{item} has {label} twice"))
        pairs = [(x, v) for x, v in fields[1:] if x in ("ALTERNATIVE", "REJECTED BECAUSE")]
        options = tuple((pairs[k][1], pairs[k + 1][1]) for k in range(0, len(pairs) - 1, 2))
        if len(pairs) % 2 or any(
            x != want or not v
            for (x, v), want in zip(pairs, ("ALTERNATIVE", "REJECTED BECAUSE") * len(pairs))
        ):
            problems.append(
                (
                    "decisions-format",
                    item,
                    (
                        f"{item}: each ALTERNATIVE needs one REJECTED BECAUSE line after it,"
                        " or remove the ALTERNATIVE line if the document names no alternative"
                    ),
                )
            )
        first = {label: (values[label] or [""])[0] for label in _RECORD_FIELDS}
        drafts.append(
            Draft(
                item=item,
                scenario=first["SCENARIO"],
                decision=first["DECISION"],
                reasoning=first["RATIONALE"],  # the record keeps its name `reasoning`
                options_considered=options,
                consequences=first["CONSEQUENCES"],
            )
        )
    return drafts, problems


#: The consistency verb's output: one text field of BLOCK/TEXT/WHY records or NONE
#: (consistency-system.md), which `_stale_records` parses; one text field for the reason of
#: `_DECISIONS_SCHEMA` (MERIDIAN-86).
_CONSISTENCY_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["records"],
    "properties": {"records": _TEXT},
}
_STALE_LABEL = re.compile(  # markdown around a label and its case are allowed
    r"^[\s>#*_-]*(BLOCK|TEXT|WHY)[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE
)
_NONE = re.compile(r"^[\s>#*_`-]*NONE[*_`.]*$", re.IGNORECASE)


@dataclass(frozen=True)
class Stale:
    """One block that a consistency pass found stale: its block id, the label the pass
    named it by, the words that are now wrong and why."""

    block_id: str
    label: str
    text: str
    why: str


def _block_labels(
    declaration: Declaration, stored: StoredContent, ids: Mapping[str, str]
) -> dict[str, str]:
    """Label -> block id for each block of `stored`, the labels a consistency pass names
    blocks by: the item id (from `ids`, item id -> block id) when the block has one, else
    "<section>: <first field value>" (60 characters at most), else "<section> paragraph <n>"
    for a narrative block. A label that two blocks give gets " (2)", " (3)" on the later."""
    item_of = {block: item for item, block in ids.items()}
    labels: dict[str, str] = {}

    def add(label: str, block_id: str) -> None:
        unique, n = label, 1
        while unique in labels:
            n += 1
            unique = f"{label} ({n})"
        labels[unique] = block_id

    for section in declaration.document_type(stored.document_type).sections:
        for index, block in enumerate(stored.narrative.get(section.id, ()), 1):
            assert block.block_id is not None  # stored content is minted
            add(f"{section.id} paragraph {index}", block.block_id)
        for item in stored.structured.get(section.id, ()):
            block_id = str(item["block_id"])
            if block_id in item_of:
                add(item_of[block_id], block_id)
                continue
            first = next(
                (v for k, v in item.items() if k not in ("id", "block_id", "authored_by")), ""
            )
            # one line, so that the agent can write it after BLOCK:
            add(f"{section.id}: {' '.join(str(first).split())[:60].strip()}", block_id)
    return labels


def _stale_records(
    text: str, labels: Mapping[str, str], changed: Collection[str]
) -> tuple[list[Stale], list[DocFinding]]:
    """The stale blocks of a consistency output, one per block (the TEXT and WHY of records
    that name the same block joined by a line break), and its `consistency-format` findings.
    A line with no label continues the field before it, and so does each line inside a code
    fence (the fence lines dropped). Text before the first record, and unlabelled text
    outside a fence after an empty line, is ignored."""
    records: list[list[tuple[str, str]]] = []
    none = False
    gap = False  # an empty line outside a fence since the last labelled line
    fenced = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        if not line:
            gap = gap or not fenced
            continue
        m = _STALE_LABEL.match(line)
        if m and m.group(1).upper() == "BLOCK":
            name = m.group(2).strip()  # the label as written, else without markdown around it
            records.append([("BLOCK", name if name in labels else name.strip("`*_").strip())])
            gap = False
        elif not records:
            none = none or bool(_NONE.match(line))
        elif m:
            records[-1].append((m.group(1).upper(), m.group(2).strip()))
            gap = False
        elif fenced or not gap:
            field_name, value = records[-1][-1]
            records[-1][-1] = (field_name, f"{value}\n{line}".strip())

    def finding(message: str) -> DocFinding:
        return DocFinding(
            code="consistency-format", section=None, item=None, field=None, message=message
        )

    if not records:
        return [], [] if none else [finding("the output has no BLOCK: line and no NONE")]
    found: dict[str, Stale] = {}
    findings: list[DocFinding] = []
    for fields in records:
        label = fields[0][1]
        values = {x: "\n".join(v for k, v in fields[1:] if k == x and v) for x in ("TEXT", "WHY")}
        block_id = labels.get(label)
        if not label:
            findings.append(finding("a BLOCK: line names no block"))
        elif block_id is None:
            findings.append(finding(f"{label} is not a block label of the list"))
        elif block_id in changed:
            findings.append(
                finding(f"{label} is a block that the changes changed; name only other blocks")
            )
        elif missing := [x for x in ("TEXT", "WHY") if not values[x]]:
            findings += [finding(f"{label} has no {x}") for x in missing]
        elif (old := found.get(block_id)) is not None:
            found[block_id] = replace(
                old, text=f"{old.text}\n{values['TEXT']}", why=f"{old.why}\n{values['WHY']}"
            )
        else:
            found[block_id] = Stale(block_id, label, values["TEXT"], values["WHY"])
    return list(found.values()), findings


def _head(declaration: Declaration, doc_type: str) -> str:
    """The format instructions and the drafting criteria that open a write verb's prompt."""
    criteria = review_criteria_part(declaration, doc_type, drafting=True)
    return (
        format_instructions(declaration, doc_type) + "\n" + (criteria + "\n\n" if criteria else "")
    )


@dataclass(frozen=True)
class _Verb:
    """What a verb's session and repair turns need."""

    system: str
    schema: dict[str, object]
    retry: Callable[[str], str]
    repair: Callable[[list[DocFinding]], str]
    #: The prompt files read to build the verb, `{file: hash}`; each run of it records them.
    prompts: Mapping[str, str] = field(default_factory=dict)


def _built(make: Callable[[], _Verb]) -> _Verb:
    """`make()` with the prompt files it read, read in a copy of the context so that the
    caller's record (a run's) is not replaced."""

    def build() -> _Verb:
        record = open_prompt_record()
        return replace(make(), prompts=dict(record))

    return contextvars.copy_context().run(build)


#: The first turn: its prompt and the verb whose session it opens (revise and review read
#: the document's type first).
type _First = Callable[[], Awaitable[tuple[str, _Verb]]]

#: Takes the turn's structured output, the attempt, the usage so far and the session;
#: stores the result and marks the run succeeded, or raises what goes back to the agent.
type _Submit = Callable[
    [Mapping[str, object], int, dict[str, object], AgentSession], Awaitable[object]
]


def _attempts(limit: int | None) -> Iterable[int]:
    """The attempt numbers of a run: 1 to `limit`, or without end when `limit` is None."""
    return itertools.count(1) if limit is None else range(1, limit + 1)


def _log_failed_turn(run: RunRow, attempt: int, kind: str, detail: str) -> None:
    """One WARNING per failed turn (design-evidence §4): `kind` is `no-output`,
    `checks-failed` (detail: the finding codes) or `time-cap`."""
    logger.warning(
        "%s run %s turn failed: attempt=%d kind=%s: %s", run.verb, run.id, attempt, kind, detail
    )


@dataclass
class _Review:
    """What the tasks of one review run share (`_REVIEW_TASKS`): the facts of the run, and
    what its first prompt read. All of it holds for every attempt of the run."""

    run: RunRow
    sources: _Sources | None
    #: The builder run whose questions this review sorts (design-review-loop §5), or None.
    builder: RunRow | None
    #: The questions of `builder`; [] for none.
    asked: list[Mapping[str, object]]
    scope: Literal["full", "narrow"]
    reviewed_type: DocumentType
    #: The type has the `verified` review criterion: the review gives claims and evidence.
    verified: bool
    #: The end of the run's time cap, in loop time; None: no cap.
    deadline: float | None = None
    #: The completeness pass's checked gaps and its usage: once per run (completeness §3.1);
    #: `_CompletenessTask` sets it.
    complete: tuple[list[dict[str, object]], dict[str, object]] | None = None
    # The first prompt sets the fields below.
    stored: StoredContent | None = None
    #: The parent's content: a routed item's (rating); None for a document with no parent.
    parent: StoredContent | None = None
    groups: list[Group] = field(default_factory=list)
    quotes: Callable[[Group, ReviewItem], bool] | None = None
    #: The code's fix-landed findings of a narrow re-check.
    landed: list[ReviewItem] = field(default_factory=list)
    markers: list[_Marker] = field(default_factory=list)
    #: The texts an `answered` quote may come from: the document and every ancestor.
    sort_texts: list[str] = field(default_factory=list)
    #: The ancestors' texts: a routed or conflict quote's (§6).
    far_texts: list[str] = field(default_factory=list)
    #: The `evidence-required` gaps that need a claim (§6).
    gaps: dict[str, str] = field(default_factory=dict)

    @property
    def content(self) -> StoredContent:
        """The reviewed revision's content."""
        assert self.stored is not None  # the first prompt set it
        return self.stored


@dataclass
class _Turn:
    """One attempt's output of a review run on its way to the store: the tasks change
    `output` in their order."""

    output: dict[str, object]
    attempt: int
    usage: dict[str, object]
    session: AgentSession
    #: The findings of the checks; with one or more, the attempt goes back to the agent.
    found: list[DocFinding] = field(default_factory=list)
    #: The indexes of the items the rating pass may rate (rating-pass §3.2), and of those the
    #: explain session explains.
    rate_at: list[int] = field(default_factory=list)
    explain_at: list[int] = field(default_factory=list)
    #: The number of items when the checks passed: the evidence rows link to these.
    linked: int = 0
    #: The ids of the stored items, in the order of `items`; set by the store.
    threads: list[UUID] = field(default_factory=list)

    @property
    def items(self) -> list[Mapping[str, object]]:
        """The output's new items."""
        new = self.output["new_items"]
        assert isinstance(new, list)  # the schema's shape
        return new

    def add(
        self,
        items: Sequence[Mapping[str, object]],
        *,
        rate: Iterable[int] = (),
        explain: bool = False,
    ) -> None:
        """Append `items` that code made. The rating pass may rate those at an offset in
        `rate`; with `explain`, the explain session explains each one."""
        start = len(self.items)
        self.rate_at += [start + k for k in rate]
        if explain:
            self.explain_at += range(start, start + len(items))
        self.output = {**self.output, "new_items": [*self.items, *items]}


class _ReviewTask:
    """One task of a review run's submit (`DraftRunner.run_review`). A task has up to four
    steps; the run does each step of every task in the order of `_REVIEW_TASKS`, then the next
    step:

    1. `check`: on the agent's output, before the store. It changes `turn.output` and adds to
       `turn.found`; with a finding, the attempt goes back to the agent and no later step runs.
       A check that cannot go on raises `ChecksFailed` with `turn.found` and its own findings;
       the checks after it do not run in that attempt.
    2. `before_store`: after the checks passed. It can add items or change them (a side
       session). It must not raise for a failure of its own: the review goes on without it.
    3. `stored`: after the review is stored (`turn.threads`). It must not raise.
    4. `after`: after every `stored` step, at the same time as the other tasks' `after`. It
       must not raise.

    A new instance is made for each attempt, so a task keeps its own state between its steps
    on `self`. A task that `on()` refuses does no step.
    """

    #: The key of `usage` that says `{"state": "running"}` from the store until `after` ends
    #: (the page polls on it); None: no such key.
    pending: str | None = None

    def __init__(self, runner: "DraftRunner", review: _Review, turn: _Turn) -> None:
        self.runner, self.review, self.turn = runner, review, turn

    def on(self) -> bool:
        """Whether the task runs in this attempt."""
        return True

    async def check(self) -> None:
        """Step 1."""

    async def before_store(self) -> None:
        """Step 2."""

    async def stored(self) -> None:
        """Step 3."""

    async def after(self) -> None:
        """Step 4."""


class _QuoteTask(_ReviewTask):
    """The quote rule (design-review-loop §6) on the agent's items. First: it reads the
    agent's items only and the `claims` that `_ClaimsTask` takes out, and it starts the lists
    of the items to rate and to explain."""

    async def check(self) -> None:
        decl, turn = self.runner._declaration, self.turn
        given_claims = turn.output.get("claims", [])
        assert isinstance(given_claims, list)
        checked, found = _quote_rule(  # raised with the other findings: one repair turn
            turn.items,
            quotable_texts(decl, self.review.content),
            self.review.far_texts,
            decl.normalization,
            [str(c["quote"]) for c in given_claims if c.get("verdict") == "false"],
        )
        turn.found += found
        turn.output = {**turn.output, "new_items": checked}
        turn.rate_at = list(range(len(checked)))  # the agent's items (§3.2)
        turn.explain_at = list(turn.rate_at)  # owner items too


class _LandedTask(_ReviewTask):
    """The code's fix-landed findings of a narrow re-check (design-review-loop §4)."""

    def on(self) -> bool:
        return bool(self.review.landed)

    async def check(self) -> None:
        self.turn.add([i.model_dump(by_alias=True) for i in self.review.landed])


class _CoherenceTask(_ReviewTask):
    """The self-check's answers (design-review-loop §3): a full review answers every group,
    a narrow one the touched groups."""

    def on(self) -> bool:
        return bool(self.review.groups)

    async def check(self) -> None:
        turn, groups = self.turn, self.review.groups
        given = turn.output["coherence"]
        assert isinstance(given, list)
        turn.found += _coherence_findings(
            groups,
            given,
            {b for g in groups for b in g.blocks},
            may_raise=True,
            items=[ReviewItem.model_validate(i) for i in turn.items],
            quotes=self.review.quotes,
        )
        turn.output = {k: v for k, v in turn.output.items() if k != "coherence"}


class _BuilderSortTask(_ReviewTask):
    """The sort of the builder run's questions (design-review-loop §5): each question sorted
    once; code raises the items, and the builder run gets the counts by pile."""

    def on(self) -> bool:
        return bool(self.review.asked)

    async def check(self) -> None:
        turn, review = self.turn, self.review
        sort = turn.output["builder_sort"]
        assert isinstance(sort, list)
        self.sort: list[Mapping[str, object]] = sort
        problems, raised = _builder_sort(
            review.asked,
            sort,
            review.sort_texts,
            self.runner._declaration.normalization,
            review.content,
            review.reviewed_type,
        )
        turn.found += problems
        turn.output = {k: v for k, v in turn.output.items() if k != "builder_sort"}
        turn.add(
            raised,
            # an `agent-call` item; an `owner` one is blocking by rule (§3.2)
            rate=[k for k, i in enumerate(raised) if i["rating"] == "advisory"],
            explain=True,
        )

    async def stored(self) -> None:
        builder = self.review.builder
        assert builder is not None  # it has questions
        piles = {p: sum(e.get("pile") == p for e in self.sort) for p in _PILES}
        try:  # the owner sees the trend on the builder run (§5)
            await self.runner._service.add_run_usage(
                builder.id,
                {"builder": {"questions": self.review.asked, "piles": piles, "sort": self.sort}},
            )
        except Exception:
            logger.exception("run %s: the builder counts were not stored", self.review.run.id)


class _ToolLimitTask(_ReviewTask):
    """The finding at the tool cap or the read budget."""

    def on(self) -> bool:
        sources = self.review.sources
        return self.turn.session.tool_limit_reached or (
            sources is not None and sources.budget_reached
        )

    async def check(self) -> None:
        self.turn.add([_tool_limit_item(self.review.reviewed_type)])


class _ClaimsTask(_ReviewTask):
    """The claims and the evidence checks of a type with the `verified` criterion
    (design-review-loop §6): `claims` and `evidence_checks` are the runner's, not the
    service's. After the tasks that add items: a `false` claim needs a new blocking item."""

    def on(self) -> bool:
        return self.review.verified

    async def check(self) -> None:
        turn, review = self.turn, self.review
        claims = turn.output.get("claims", [])
        assert isinstance(claims, list)
        problems, self.attaches = await self.runner._check_claims(
            claims,
            turn.items,
            review.content,
            review.gaps,
            None if review.sources is None else review.sources.reads,
        )
        turn.found += problems
        output = {k: v for k, v in turn.output.items() if k != "claims"}
        try:
            turn.output, self.rows = self.runner._evidence_output(
                review.run, output, review.markers
            )
        except ChecksFailed as failed:
            raise ChecksFailed([*turn.found, *failed.findings]) from None

    async def stored(self) -> None:
        run, turn = self.review.run, self.turn
        try:  # after the run succeeded: a failed insert loses only the rows
            await self.runner._service.insert_evidence_checks(
                self.rows(turn.threads[: turn.linked])
            )
        except Exception:
            logger.exception("run %s: the evidence rows were not stored", run.id)
        if self.attaches:  # after the review is stored (§6); a failure loses only the attach
            try:
                await self.runner._attach(run, self.attaches, self.review.sources)
            except Exception:
                logger.exception("run %s: the evidence markers were not attached", run.id)


class _CompletenessTask(_ReviewTask):
    """The completeness pass of a full review of a low-level TDD (completeness-pass §3).
    Before `_RatingTask`: the rating pass rates its gaps."""

    def on(self) -> bool:
        review = self.review
        return (
            self.runner._completeness_pass
            and review.scope == "full"
            and review.reviewed_type.id == "low-level-tdd"
        )

    async def before_store(self) -> None:
        turn, review = self.turn, self.review
        if review.complete is None:  # a repeated attempt appends the same gaps (§3.1)
            review.complete = await self.runner._completeness_pass_on(
                review.run, turn.items, review.content, review.deadline
            )
        gaps, turn.usage["complete"] = review.complete
        turn.add(gaps, rate=range(len(gaps)), explain=True)


class _RatingTask(_ReviewTask):
    """The rating pass (rating-pass §3): before the count and the store; the order of the
    items stays (§3.1)."""

    def on(self) -> bool:
        return self.runner._rating_pass

    async def before_store(self) -> None:
        turn, review = self.turn, self.review
        rated, turn.usage["rating"] = await self.runner._rating_pass_on(
            turn.items, turn.rate_at, review.content, review.parent, review.deadline
        )
        turn.output = {**turn.output, "new_items": rated}


class _ExplainTask(_ReviewTask):
    """The explain session (readable-items §3): after the store and the rating (§3.1); the
    page polls until it ends (§3.5)."""

    pending = "explain"

    def on(self) -> bool:
        return self.runner._explain_pass

    async def after(self) -> None:
        turn, review = self.turn, self.review
        await self.runner._explain_pass_on(
            review.run,
            turn.items,
            turn.explain_at,
            turn.threads,
            review.content,
            review.parent,
            review.sort_texts,
            review.deadline,
        )


class _OwnerBriefTask(_ReviewTask):
    """The owner brief session of a TDD or a low-level TDD (owner-brief §3.1). It reads no
    item: at the same time as the explain session."""

    pending = "owner_brief"

    def on(self) -> bool:
        return self.runner._owner_brief_pass and self.review.reviewed_type.id in _BRIEF_TYPES

    async def after(self) -> None:
        review = self.review
        await self.runner._owner_brief_pass_on(review.run, review.content, review.deadline)


#: The tasks of a review run's submit, in their order. To change what a review does, change
#: this list: `_ReviewTask` says what each step may do, and each task's docstring says which
#: order it needs. Two tasks have a fixed place: `_QuoteTask` is the first check (it reads the
#: agent's items only), and `_ClaimsTask` is the last check (it reads every added item, and
#: it can raise).
_REVIEW_TASKS: tuple[type[_ReviewTask], ...] = (
    _QuoteTask,
    _LandedTask,
    _CoherenceTask,
    _BuilderSortTask,
    _ToolLimitTask,
    _ClaimsTask,
    _CompletenessTask,
    _RatingTask,
    _ExplainTask,
    _OwnerBriefTask,
)


class DraftRunner:
    """Runs the PRD draft, revise, review, extract, detail, describe and options verbs through an
    `AgentEngine`; `sources` are the configured source repositories a describe run reads.

    Concurrency: one instance serves the whole process. The store's run lock, not this
    class, keeps one run per document; `start_prd_draft` schedules the work on the running
    event loop and holds each task until it ends.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        sources: Mapping[str, Path] | None = None,
        sweep: DecisionSweep | None = None,
        web_lookups: bool = False,
        source_refs: Mapping[str, str] | None = None,
        prompt_chars: int | None = DEFAULT_PROMPT_CHARS,
        read_chars: int | None = DEFAULT_READ_CHARS,
        consistency_pass: bool = True,
        limits: Mapping[str, Limits] | None = None,
        rating_pass: bool = False,
        explain_pass: bool = False,
        completeness_pass: bool = False,
        owner_brief_pass: bool = False,
    ) -> None:
        self._limits = limits or {}
        self._prompt_chars = prompt_chars
        self._read_chars = read_chars
        self._source_refs = dict(source_refs or {})  # name -> branch; default "main"
        self._web_lookups = web_lookups
        self._consistency_pass = consistency_pass
        self._rating_pass = rating_pass
        self._explain_pass = explain_pass
        self._completeness_pass = completeness_pass
        self._owner_brief_pass = owner_brief_pass
        self._sweep = sweep
        self._service = service
        if sweep is not None:
            service.on_decisions_pending(self._decisions_left)
        self._sources = dict(sources or {})
        self._engine = engine
        self._declaration = declaration
        self._draft = _built(
            lambda: _Verb(
                _head(declaration, "prd") + prd_draft_system(),
                output_schema(declaration, "prd"),
                retry_prompt,
                repair_prompt,
            )
        )
        self._extract = _built(
            lambda: _Verb(
                _head(declaration, "frd") + extract_system(),
                revise_schema(declaration, "frd"),
                revise_retry_prompt,
                revise_repair_prompt,
            )
        )
        self._decisions = _built(
            lambda: _Verb(
                decisions_system(),
                _DECISIONS_SCHEMA,
                decisions_retry_prompt,
                decisions_repair_prompt,
            )
        )
        self._builder = _built(
            lambda: _Verb(
                builder_system(),
                builder_schema(),
                builder_retry_prompt,
                repair_prompt,  # never sent: a builder output has no check
            )
        )
        self._consistency = _built(
            lambda: _Verb(
                consistency_system(),
                _CONSISTENCY_SCHEMA,
                consistency_retry_prompt,
                consistency_repair_prompt,
            )
        )
        self._rate = _built(
            lambda: _Verb(
                rate_system("\n".join(f"- {r.id}: {r.meaning}" for r in declaration.ratings)),
                rate_schema(declaration),
                rate_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `rate_repair_prompt` too
            )
        )
        self._explain = _built(
            lambda: _Verb(
                explain_system(),
                explain_schema(),
                explain_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `explain_repair_prompt`
            )
        )
        self._owner_brief = _built(
            lambda: _Verb(
                owner_brief_system(),
                _OWNER_BRIEF_SCHEMA,
                owner_brief_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `owner_brief_repair_prompt`
            )
        )
        self._complete = _built(
            lambda: _Verb(
                complete_system("\n".join(f"- {r.id}: {r.meaning}" for r in declaration.ratings)),
                complete_schema(declaration, "low-level-tdd"),
                complete_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `complete_repair_prompt`
            )
        )
        #: The revise and review verbs of each document type, built on first use.
        self._typed: dict[tuple[str, str, bool, bool, bool], _Verb] = {}
        self._tasks: set[asyncio.Task[RunRow]] = set()

    @property
    def source_names(self) -> list[str]:
        """The names of the configured source repositories, sorted."""
        return sorted(self._sources)

    def _verb(
        self,
        verb: str,
        doc_type: str,
        *,
        coherence: bool = False,
        quotes: bool = False,
        builder: bool = False,
    ) -> _Verb:
        """The `revise`, `design` (a revise with the round fields) or `review` verb for
        `doc_type`, built once; with `coherence` the output has the self-check's answers, with `quotes` (a
        round) each answer also has the quotes of a conflict, with `builder` (a review after a
        builder pass) the review's output has `builder_sort`."""
        key = (verb, doc_type, coherence, quotes, builder)
        if key not in self._typed:
            instructions = (
                format_instructions(self._declaration, doc_type, reviewing=verb == "review") + "\n"
            )
            criteria = review_criteria_part(self._declaration, doc_type)
            review_head = instructions + (criteria + "\n" if criteria else "")
            self._typed[key] = _built(
                lambda: (
                    _Verb(
                        _head(self._declaration, doc_type) + revise_system(),
                        revise_schema(
                            self._declaration,
                            doc_type,
                            rounds=verb == "design",
                            coherence=coherence,
                            quotes=quotes,
                        ),
                        revise_retry_prompt,
                        revise_repair_prompt,
                    )
                    if verb in ("revise", "design")
                    else _Verb(
                        review_head + review_system(),
                        review_schema(
                            self._declaration, doc_type, coherence=coherence, builder=builder
                        ),
                        review_retry_prompt,
                        review_repair_prompt,
                    )
                )
            )
        return self._typed[key]

    async def start_prd_draft(self, document_id: UUID) -> RunRow:
        """Start a first-draft run in the background and return its `running` row.

        Raises `ValueError` when the document already has a revision or a suggestion
        waits (a draft is only ever the first content), `RunInProgress` when another run
        works on the document, and `DocumentNotFound`. Nothing is started when it raises.
        """
        open_prompt_record()
        view = await self._service.document_view(document_id)
        if view.latest_revision is not None:
            raise ValueError("the document has a revision; a first draft is not possible")
        if view.live_proposal is not None:
            raise ValueError("a suggestion waits for a decision; decide it first")
        run = await self._service.start_run(document_id, "draft", None)
        self._schedule(self.run_prd_draft(run))
        return run

    async def start_revise(self, document_id: UUID, note: str) -> RunRow:
        """Start a revise run in the background and return its `running` row; the agent
        reads the latest revision. Raises `ValueError` when the document has no revision
        or the note is blank, `RunInProgress` and `DocumentNotFound`. Nothing is started
        when it raises."""
        open_prompt_record()
        return await self._start_revise(document_id, note, "revise")

    async def start_details(self, document_id: UUID, feature_id: str) -> RunRow:
        """Start a revise run of verb `detail` that drafts the requirements, acceptance
        criteria and NFRs of feature `feature_id` (journey §6). Raises `ValueError` when
        no item of the document's features section has that id, else as `start_revise`."""
        open_prompt_record()
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if not any(
            item.get("id") == feature_id
            for section, _ in parent_covers(doc_type)
            for item in stored.get(section.id, ())
        ):
            raise ValueError(f"{feature_id} is not a feature of this document")
        return await self._start_revise(document_id, details_note(feature_id), "detail")

    async def start_describe(self, document_id: UUID, sources: Sequence[str]) -> RunRow:
        """Start a revise run of verb `describe` that reads the chosen `sources` (names)
        and suggests the document's Current Architecture entries (high-level TDD §2). Each
        source's commit is recorded first. Raises `ValueError` (no source, an unknown
        source, a source with no origin commit, a type without the section), else as
        `start_revise`."""
        open_prompt_record()
        if not sources:
            raise ValueError("Choose at least one source")
        for name in sources:
            if name not in self._sources:
                raise ValueError(f"unknown source {name!r}")
        doc = (await self._service.document_view(document_id)).document
        doc_type = self._declaration.document_type(doc.doc_type)
        if all(section.id != DESCRIBE_SECTION for section in doc_type.sections):
            raise ValueError("Only a document with a Current Architecture section can be described")
        reads = await self._read_sources(sorted(set(sources)))
        if len(reads.sources) < len(set(sources)):
            missing = min(set(sources) - set(reads.sources))
            ref = self._source_refs.get(missing, "main")
            raise ValueError(  # no path out
                f"source {missing!r} has no origin remote or no origin/{ref}"
            )
        chosen = _Sources(reads, items=await self._item_reads(document_id, reads.budget))
        # The PRD is the parent's parent: what the parent reads of its own parent.
        prd = None if doc.parent_id is None else await self._service.parent_content(doc.parent_id)
        current = "\n\n".join(
            block.markdown for block in (prd.narrative if prd else {}).get(_PRD_CURRENT_STATE, ())
        )
        note = describe_note(
            _source_lines(reads),
            current or "none",
            _today(),
        )
        return await self._start_revise(document_id, note, "describe", chosen)

    async def start_options(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `options` that suggests the candidates of the
        document's choice section (high-level TDD §3); the PRD, the document's grandparent,
        comes with the parent in its prompt. Raises `ValueError` when the type has no choice section
        or that section has a chosen item, else as `start_revise`."""
        open_prompt_record()
        view = await self._service.document_view(document_id)
        section = choice_section(self._declaration.document_type(view.document.doc_type))
        if section is None or section.choice is None:
            raise ValueError("Only a document with a choice section can have options")
        rule = section.choice
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if any(item.get(rule.field) == rule.chosen for item in stored.get(section.id, ())):
            raise ValueError(f"{section.title} has a {rule.chosen} item; options are closed")
        return await self._start_revise(document_id, options_note(), "options")

    async def start_design(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `design` (high-level TDD §4). Raises `ValueError` with
        the reason when the document has no one chosen option or has a Design Summary item,
        else as `start_revise`."""
        open_prompt_record()
        return await self._start_verb(document_id, _design_refusal, design_note(), "design")

    async def start_design_details(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `design-details` (high-level TDD §4). Raises
        `ValueError` with the reason when the document has no Design Summary item or has an
        pending decision, else as `start_revise`."""
        open_prompt_record()
        return await self._start_verb(
            document_id, _details_refusal, design_details_note(), "design-details"
        )

    async def start_low_level_design(self, document_id: UUID) -> RunRow:
        """Start a revise run of verb `low-level-design`, a decide-first round (low-level
        TDD §3, slice 3 §1). Raises `ValueError` when the document's type does not design one
        item of its parent or its Integration Scenarios has an item, else as `start_revise`."""
        open_prompt_record()

        def refusal(
            doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
        ) -> str | None:
            if not can_low_level_design(self._service, doc_type):
                return "Only a document that designs one item of its parent can draft this design"
            if structured.get(_SCENARIOS_SECTION):
                title = doc_type.section(_SCENARIOS_SECTION).title
                return f"{title} has an item; the design is drafted"
            return None

        return await self._start_verb(
            document_id, refusal, low_level_design_note(), "low-level-design"
        )

    async def _start_verb(
        self,
        document_id: UUID,
        refusal: Callable[[DocumentType, Mapping[str, Sequence[Mapping[str, object]]]], str | None],
        note: str,
        verb: str,
    ) -> RunRow:
        """Start the `verb` run unless `refusal` gives a reason for the latest revision."""
        view = await self._service.document_view(document_id)
        doc_type = self._declaration.document_type(view.document.doc_type)
        stored = (
            {}
            if view.latest_revision is None
            else StoredContent.model_validate(view.latest_revision.content).structured
        )
        if reason := refusal(doc_type, stored):
            raise ValueError(reason)
        return await self._start_revise(document_id, note, verb)

    async def _start_revise(
        self,
        document_id: UUID,
        note: str,
        verb: str,
        sources: _Sources | None = None,
        item_id: UUID | None = None,
        *,
        fix: frozenset[str] | None = None,
        pass_run: UUID | None = None,
    ) -> RunRow:
        """`start_revise`, recording the run with `verb`; a describe or fix run gives its
        `sources`, any other run reads `_sources_for` the document. An answer run names its item
        `item_id`; on a document outside the `design` stream it gets its own `read_items`. A
        fix run (`_start_fix`) gives its blocks `fix` and its consistency run `pass_run`."""
        if not note.strip():
            raise ValueError("a revise needs a note")
        latest = (await self._service.document_view(document_id)).latest_revision
        if latest is None:
            raise ValueError("the document has no revision; draft it first")
        if sources is None:
            sources = await self._sources_for(document_id)
        items = None
        if item_id is not None and sources is None:
            items = await self._item_reads(document_id, ReadBudget(self._read_chars))
        run = await self._service.start_run(document_id, verb, latest.id, item_id)
        self._schedule(self.run_revise(run, note, sources, items, fix=fix, pass_run=pass_run))
        return run

    async def _to_record(self, document_id: UUID) -> tuple[RatificationRow, list[SweepItem]] | None:
        """The latest ratification and the items of it that Binnacle does not hold yet;
        None for a document that is not of a deciding type, has no ratification, or has
        nothing left to record (or when there is no sweep)."""
        if self._sweep is None:
            return None
        doc = (await self._service.document_view(document_id)).document
        doc_type = self._declaration.document_type(doc.doc_type)
        if not is_deciding(doc_type):
            return None
        ratification = await self._service.latest_ratification(document_id)
        if ratification is None:
            return None
        stored = await self._service.stored_revision(ratification.revision_id)
        items = await self._sweep.pending(document_id, sweep_items(doc_type, stored.structured))
        return (ratification, items) if items else None

    async def _decisions_left(self, document_id: UUID) -> bool:
        return await self._to_record(document_id) is not None

    async def can_record_decisions(self, document_id: UUID) -> bool:
        """Whether `start_decisions` would start a run: a deciding type with a
        ratification, no run working on it and an item not yet in Binnacle."""
        if await self._to_record(document_id) is None:
            return False
        return all(r.state != "running" for r in await self._service.runs_for(document_id))

    async def start_decisions(self, document_id: UUID) -> RunRow | None:
        """Start a decisions run on the document's latest ratification in the background
        and return its `running` row; None when the type is not deciding or nothing is left
        to record. Raises `ValueError("The document is not ratified")`, `RunInProgress`
        and `DocumentNotFound`."""
        open_prompt_record()
        doc = (await self._service.document_view(document_id)).document
        if not is_deciding(self._declaration.document_type(doc.doc_type)):
            return None
        if await self._service.latest_ratification(document_id) is None:
            raise ValueError("The document is not ratified")
        found = await self._to_record(document_id)
        if found is None:
            return None
        ratification, items = found
        sources = await self._sources_for(document_id)
        run = await self._service.start_run(document_id, "decisions", ratification.revision_id)
        self._schedule(self.run_decisions(run, items, sources))
        return run

    async def _read_sources(self, names: Sequence[str]) -> SourceReads:
        """The sources `names` at `origin/<ref>` (default `main`), recorded now; a source with
        no `origin` or no `origin/<ref>` is left out."""
        commits, remotes, stale = {}, {}, []
        for name in names:
            path = self._sources[name]
            try:
                remote, commit, fetched = await remote_commit(
                    path, self._source_refs.get(name, "main")
                )
            except ValueError:
                continue
            commits[name], remotes[name] = (path, commit), remote
            if not fetched:
                stale.append(name)
        return SourceReads(commits, remotes, stale, read_chars=self._read_chars)

    async def _sources_for(self, document_id: UUID) -> _Sources | None:
        """Every configured source at its commit, recorded now, for a document of the
        `design` stream (a source with no origin commit is skipped and named in the prompt);
        None for any other document (a PRD or an FRD reads no source)."""
        doc = (await self._service.document_view(document_id)).document
        if doc.stream != "design":
            return None
        reads = await self._read_sources(sorted(self._sources))
        return _Sources(
            reads if reads.sources else None,
            tuple(name for name in sorted(self._sources) if name not in reads.sources),
            _has_describe_section(self._declaration.document_type(doc.doc_type)),
            await self._item_reads(document_id, reads.budget),
        )

    async def _item_reads(self, document_id: UUID, budget: ReadBudget) -> ItemReads | None:
        """`read_items` over the latest revision and the ancestors, and for a low-level TDD
        each ratified sibling (MERIDIAN-107: a caller names the builder's details by
        reference, and reads them); None before a revision."""
        view = await self._service.document_view(document_id)
        if view.latest_revision is None:
            return None
        siblings: list[tuple[str, StoredContent]] = []
        doc = view.document
        if doc.doc_type == "low-level-tdd" and doc.parent_id is not None:
            for child in await self._service.children_of(doc.parent_id):
                if child.id == doc.id or child.doc_type != "low-level-tdd":
                    continue
                if child.state != "ratified":  # a draft sibling still changes
                    continue
                other = await self._service.document_view(child.id)
                if other.latest_revision is not None:
                    content = StoredContent.model_validate(other.latest_revision.content)
                    siblings.append((other.document.title, content))
        return ItemReads(
            self._declaration,
            view.document.title,
            StoredContent.model_validate(view.latest_revision.content),
            await self._service.ancestors(document_id),
            budget,
            siblings,
        )

    async def start_extract(self, prd_id: UUID, operator: Actor) -> RunRow:
        """Start an extract run on PRD `prd_id` in the background and return its `running`
        row (journey §6; DEC-0021); `operator` pressed Extract and saves the FRD's first
        revision. Raises `ValueError` when the PRD's latest revision is not ratified or
        the PRD has an FRD, `RunInProgress` and `DocumentNotFound`. Nothing is started
        when it raises."""
        open_prompt_record()
        base = await self._service.extract_base(prd_id)
        if await self._service.children_of(prd_id):
            raise ValueError("This PRD already has an FRD")
        run = await self._service.start_run(prd_id, "extract", base.id)
        self._schedule(self.run_extract(run, operator))
        return run

    async def start_answer(self, item_id: UUID) -> RunRow:
        """Start a revise run that turns the owner's answer in item `item_id`'s replies
        into a suggestion, as `start_revise` does. Raises as `start_revise` does,
        `ThreadNotFound`, and `ValueError` when no human wrote on the item: the run puts the
        owner's answer into the document, so with none it could only change nothing
        (MERIDIAN-99)."""
        open_prompt_record()
        thread = await self._service.thread(item_id)
        if not any(
            m.thread_id == thread.id and m.author.startswith("human:")
            for m in await self._service.thread_messages(thread.document_id)
        ):
            raise ValueError("the item has no owner reply: reply first, then ask for a suggestion")
        return await self._start_revise(
            thread.document_id, answer_note(str(item_id)), "revise", item_id=thread.id
        )

    async def start_review(self, document_id: UUID) -> RunRow:
        """Start a run of the latest revision in the background and return its `running` row
        (a review, builder or consistency run; journey §3: the operator's Review writes a request
        first). Raises `ValueError` when no review request is open, `RunInProgress` and
        `DocumentNotFound`. Nothing is started when it raises."""
        open_prompt_record()
        if all(
            r.completed_at is not None for r in await self._service.review_requests(document_id)
        ):
            raise ValueError("no review request is open; request a review first")
        view = await self._service.document_view(document_id)
        latest = view.latest_revision
        assert latest is not None  # a review request names a revision
        sources = await self._sources_for(document_id)
        built: RunRow | None = None
        runs = await self._service.runs_for(document_id)  # newest first
        # R6: the builder pass, low-level only: the first review of a low-level TDD
        if view.document.doc_type == "low-level-tdd" and _latest_full(runs) is None:
            # A builder run on this revision (its review failed) is used again.
            built = next(
                (
                    r
                    for r in runs
                    if r.verb == "builder"
                    and r.state == "succeeded"
                    and r.base_revision_id == latest.id
                ),
                None,
            )
            if built is None:
                run = await self._service.start_run(document_id, "builder", latest.id)
                self._schedule(self._build_then_review(run, sources))
                return run  # the first review of a low-level TDD: the builder pass (§5)
        if view.document.doc_type in _CONSISTENCY_TYPES:
            since = _latest_review(runs)
            if (
                self._consistency_pass
                and since is not None
                and since.base_revision_id is not None
                and consistency_due(
                    runs,
                    await self._service.changed_since(document_id, since.base_revision_id),
                    (await self._parent_changes(document_id, runs))[2],
                )
            ):
                run = await self._service.start_run(document_id, "consistency", latest.id)
                self._schedule(self._consistency_then(run, sources))
                return run  # a later review: the consistency pass first (consistency-pass §4.1)
        run = await self._service.start_run(document_id, "review", latest.id)
        self._schedule(self.run_review(run, sources, built))
        return run

    async def _build_then_review(self, run: RunRow, sources: _Sources | None) -> RunRow:
        """The builder run `run`, then, when it has ended (failed too), the review run that
        sorts its questions (design-review-loop §5). Returns the review run; the builder run
        when the review cannot start (a run started in the gap: the request stays open)."""
        built = await self.run_builder(run, sources)
        open_prompt_record()  # the review's own record of prompt files
        try:  # the lock first: no other run starts in the gap
            latest = (await self._service.document_view(run.document_id)).latest_revision
            assert latest is not None
            review = await self._service.start_run(run.document_id, "review", latest.id)
        except Exception:
            logger.exception("run %s: the review after the builder pass did not start", run.id)
            return built
        try:
            sources = await self._sources_for(run.document_id)  # a fresh read budget
        except Exception as exc:  # noqa: BLE001 - as the reads of `run_review`
            return await self._fail(review, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        return await self.run_review(review, sources, built)

    async def _consistency_then(self, run: RunRow, sources: _Sources | None) -> RunRow:
        """The consistency run `run`, then, when it has ended (failed too: §4.4), the review
        run, as `_build_then_review`. Returns the review run; the consistency run when the
        review cannot start (a run started in the gap: the request stays open). With stale
        blocks it starts the fix run instead (`_start_fix`, with `sources`) and returns it; the
        review then waits for the owner's Accept (`review_after_fix`). The review reads its
        own sources."""
        if stale := await self.run_consistency(run):
            try:
                return await self._start_fix(run.document_id, stale, run, sources)
            except Exception:
                logger.exception("run %s: the fix of the stale blocks did not start", run.id)
                return await self._service.get_run(run.id)
        open_prompt_record()  # the review's own record of prompt files
        try:  # the lock first: no other run starts in the gap
            latest = (await self._service.document_view(run.document_id)).latest_revision
            assert latest is not None
            review = await self._service.start_run(run.document_id, "review", latest.id)
        except Exception:
            logger.exception("run %s: the review after the consistency pass did not start", run.id)
            return await self._service.get_run(run.id)
        try:
            sources = await self._sources_for(run.document_id)  # a fresh read budget
        except Exception as exc:  # noqa: BLE001 - as the reads of `run_review`
            return await self._fail(review, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        return await self.run_review(review, sources)

    async def _start_fix(
        self,
        document_id: UUID,
        stale: Sequence[Stale],
        pass_run: RunRow,
        sources: _Sources | None = None,
    ) -> RunRow:
        """Start the revise run (no item) that makes the `stale` blocks of consistency run
        `pass_run` agree (consistency-pass §4.3): its note lists each block by its label and mdid, with
        its TEXT and WHY, and it may only replace those blocks. Raises as `_start_revise`."""
        records = "\n\n".join(
            f"BLOCK: {s.label} (mdid:{s.block_id})\nTEXT: {s.text}\nWHY: {s.why}" for s in stale
        )
        return await self._start_revise(
            document_id,
            consistency_fix_note(records),
            "revise",
            sources,
            fix=frozenset(s.block_id for s in stale),
            pass_run=pass_run.id,
        )

    async def review_after_fix(self, suggestion_id: UUID) -> RunRow | None:
        """After the owner accepts suggestion `suggestion_id` (consistency-pass §4.4): start
        the review when its run is a consistency fix, a review request is open and no review
        run started after that fix run started (the real guard: an accept opens a save request,
        so a request is always open); else None. Raises `LookupError` for an
        unknown suggestion, and as `start_review` does."""
        suggestion = await self._service.get_suggestion(suggestion_id)
        fix = await self._service.get_run(suggestion.run_id)
        if "consistency_fix" not in (fix.usage or {}):
            return None
        document_id = suggestion.document_id
        requests = await self._service.review_requests(document_id)
        runs = await self._service.runs_for(document_id)
        if all(r.completed_at is not None for r in requests) or any(
            r.verb == "review" and r.started_at > fix.started_at for r in runs
        ):
            return None
        return await self.start_review(document_id)

    def _open_web(self, verb: str) -> WebScope | None:
        """The web search of a design round or a TDD review (tdd-decide-first §2.2): open,
        when web lookups are on and the verb's profile can search; else None."""
        if self._web_lookups and self._engine.capabilities(verb).web_search is not None:
            return WebScope("open", "")
        return None

    async def start_lookup(
        self,
        document_id: UUID,
        suggestion_id: UUID,
        fact: str,
        *,
        query: str | None = None,
        url: str | None = None,
    ) -> RunRow:
        """Start a web lookup of one marked `fact` of a waiting suggestion and return its
        `running` row (web-lookups §1, §3). `url` reads that page; else the search runs,
        with the approved `query` when the engine gates its searches, with none when the
        engine picks its own. Raises `ValueError` (lookups off, a fact the suggestion did not
        mark, a suggestion not waiting on this document, a wrong `query` or `url`, a scope the
        profile does not offer), `RunInProgress` and `DocumentNotFound`; nothing is stored
        when it raises."""
        open_prompt_record()
        if not self._web_lookups:
            raise ValueError("web lookups are off")
        row = next(
            (
                v.row
                for v in await self._service.suggestions(document_id)
                if v.row.id == suggestion_id
            ),
            None,
        )
        if row is None or row.state != "waiting":
            raise ValueError("the suggestion is not waiting on this document")
        fact = " ".join(fact.split())
        if fact not in unchecked_facts(row.reason):
            raise ValueError("the suggestion did not mark that fact as unchecked")
        if query is not None and url is not None:
            raise ValueError("give either a query or a url, not both")
        caps = self._engine.capabilities("lookup")
        scope: WebScope
        mode: Literal["gated", "observed", "url"]
        if url is not None:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError("the url must start with http:// or https://")
            if caps.fetch_url is None:
                raise ValueError("the lookup profile cannot read a page")
            scope, mode = WebScope("url", url), "url"
        elif caps.web_search == "gated":
            if not query or not query.strip():
                raise ValueError("a search needs a query")
            scope, mode = WebScope("search", query.strip()), "gated"
        elif caps.web_search == "observed":
            if query is not None:
                raise ValueError("this engine picks its own queries; give no query")
            scope, mode = WebScope("search", fact), "observed"
        else:
            raise ValueError("the lookup profile cannot search the web")
        run = await self._service.start_run(document_id, "lookup", None)
        self._schedule(self.run_lookup(run, row, fact, scope, mode))
        return run

    async def run_lookup(
        self,
        run: RunRow,
        suggestion: SuggestionRow,
        fact: str,
        scope: WebScope,
        mode: Literal["gated", "observed", "url"],
    ) -> RunRow:
        """Do the work of lookup run `run`, as `run_prd_draft` does. The verdict goes on the
        section of the suggestion's first change as one item; a URL lookup of a fact that has
        an item from an earlier lookup replies on that item, and a `contradicted` verdict also
        raises a new finding."""
        verb = _Verb(lookup_system(mode), LOOKUP_SCHEMA, lookup_retry_prompt, lookup_repair_prompt)
        use = {
            "gated": f"Use only this approved query: {scope.value}",
            "observed": "Pick your own queries.",
            "url": f"Read only this page: {scope.value}",
        }[mode]

        async def first_prompt() -> tuple[str, _Verb]:
            return lookup_prompt(fact, suggestion.reason, use), verb

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            if problems := check_lookup(output):
                raise ChecksFailed(
                    [
                        DocFinding(
                            code="lookup-output", section=None, item=None, field=None, message=p
                        )
                        for p in problems
                    ]
                )
            calls = await session.web_calls()
            section = str(suggestion.changes[0]["section"])
            earlier = (
                await self._earlier_item(run.document_id, fact) if scope.kind == "url" else None
            )
            if earlier is None:
                await self._service.raise_items(
                    run.document_id,
                    [lookup_item(section, fact, output, calls)],
                    engine_actor(),
                    run_id=run.id,
                )
            else:
                await self._service.reply(
                    earlier, lookup_note(fact, output, calls), engine_actor(), run_id=run.id
                )
                if output["verdict"] == "contradicted":
                    await self._service.raise_items(
                        run.document_id,
                        [lookup_item(section, fact, output, calls)],
                        engine_actor(),
                        run_id=run.id,
                    )
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            return None

        return await self._attempts(run, first_prompt, submit, web=scope)

    async def _earlier_item(self, document_id: UUID, fact: str) -> UUID | None:
        """The newest thread that an earlier lookup of `fact` raised: its first message is the
        engine's and has the fact's line."""
        messages = await self._service.thread_messages(document_id)
        first: dict[UUID, ThreadMessageRow] = {}
        for message in messages:
            first.setdefault(message.thread_id, message)
        mine = [
            t.id
            for t in await self._service.threads(document_id)
            if (m := first.get(t.id)) is not None
            and m.author == engine_actor().as_str()
            and fact_line(fact) in m.body.splitlines()
        ]
        return mine[-1] if mine else None  # threads come oldest first

    async def run_prd_draft(self, run: RunRow) -> RunRow:
        """Do the work of `run` and return its final row.

        Attempt 1 sends the title and brief. A turn with no structured output, or output
        that fails the checks, is an attempt; the reason or the findings go back in the
        same session, up to the verb's `max_attempts`. Any other error fails the run with
        `"<type>: <message>"`. The session is always closed. Does not raise for a failed
        run; a run already ended elsewhere (failed at restart) is logged and left as is.
        """

        async def first_prompt() -> tuple[str, _Verb]:
            doc = (await self._service.document_view(run.document_id)).document
            prompt = prd_draft_prompt(doc.title, doc.brief_problem or "", doc.brief_proposal or "")
            return prompt, self._draft

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            return await self._service.submit_draft(
                run.document_id, output, agent(), run_id=run.id, attempts=attempt, usage=usage
            )

        return await self._attempts(run, first_prompt, submit)

    async def run_revise(
        self,
        run: RunRow,
        note: str,
        sources: _Sources | None = None,
        items: ItemReads | None = None,
        *,
        fix: frozenset[str] | None = None,
        pass_run: UUID | None = None,
    ) -> RunRow:
        """Do the work of revise (or detail) run `run` with the owner's `note`, as
        `run_prd_draft` does, with the verb of the document's type. Attempt 1 sends the
        full saved document with its block markers, its parent's, every item with its
        state, reason and replies, the waiting suggestions and the note (journey §3, full
        context); a suggestion naming an unknown block or making an illegal change goes
        back as a finding, as failed checks do.

        With `sources` (a document of the `design` stream) the session has the three read
        tools over them and the time cap; a new or changed evidence cite in any change
        that `check_evidence` refuses (a cite of what the run did not read, a bad form, an
        unknown Binnacle record, a Sextant cite), or any agent entry in `DESCRIBE_SECTION`
        from a run without tools, goes back as a finding, as does, for a describe run, a
        change outside that section; at the tool cap the
        runner adds its finding to the review items. An options, design or design-details run may
        change only the sections of its verb and the gate sections; the runner adds its
        finding to an options run without Current Architecture entries and to every
        design-details run of phase details 2. A design-details run has the phase
        `_details_phase` (read once with the first prompt): it makes one suggestion, changes
        the sections of its phase, raises no local item except the area question of details 1
        (`_details_asks`) and leaves each section of its phase with an item (`_check_phase`).
        A design or low-level-design run has the phase `_design_phase`
        (read once with the first prompt): a round that asks changes only Design Decisions;
        a design phase changes the sections of its phase, raises no item on its own document
        (`_phase_asks`) and leaves each section of its phase with an item (`_check_phase`);
        the round's list "The agent's calls" is marked by `_calls_item`. A low-level-design
        round makes at most one suggestion, and its questions stay in the component's lane
        (`_off_lane`); a design phase of a TDD makes one suggestion. A design or
        low-level-design round gets the web
        search of `_open_web` and records its calls.

        An answer run (`run.item_id`) sees a slice (`_answer_prompt`) and has `read_items`
        (`items`, or the one in `sources`); a replace or delete of a block it has not seen in
        full goes back as `answer-unseen`.

        A fix run (`fix`, the stale blocks of consistency run `pass_run`) may only replace a
        block of `fix` (else `consistency-outside`), makes one suggestion (else
        `consistency-one-suggestion`) and raises no item of its own (else
        `consistency-item`); its usage records `consistency_fix`."""
        rounds = run.verb in ("design", "low-level-design")
        web = self._open_web(run.verb) if rounds else None
        phase = "rounds"  # of a design round: `first_prompt` sets it, `submit` reads it
        full: frozenset[str] = frozenset()  # of an answer run: `first_prompt` sets it
        item_ids: dict[str, str] = {}  # of an answer run: block id -> item id
        coherence = False  # a writing run on a document with groups: `first_prompt` sets it
        decision_group: Group | None = None  # of a round: the group of every Design Decision
        reads = items if items is not None else None if sources is None else sources.items

        async def first_prompt() -> tuple[str, _Verb]:
            nonlocal phase, full, item_ids, coherence, decision_group
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_revise` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            waiting = [
                {"reason": s.row.reason}
                for s in await self._service.suggestions(run.document_id)
                if s.row.state == "waiting"
            ]
            # Every part after the document is built first: the size rule weighs them all.
            tail: list[str] = []
            if sources is not None and run.verb != "describe":  # the describe note says it
                tail.append("\n\n" + sources.part(review=False))
            if run.verb == "low-level-design":
                tail.append("\n\n" + await self._parent_items(run.document_id))
            settled = _settled(
                run.verb, self._declaration.document_type(view.document.doc_type), stored
            )
            threads = [
                t for t in await self._service.threads(run.document_id) if t.block_id not in settled
            ]
            if rounds:
                phase = _design_phase(stored.structured, threads)
                shown = "design" if run.verb == "design" and phase != "rounds" else phase
                tail.append("\n\nPhase: " + shown.replace("-", " "))
                if run.verb == "low-level-design" and phase == "design-1":
                    tail += await self._realizes_line(run.document_id, view.document.component)
            elif run.verb == "design-details":
                # `start_design_details` refused a document with no phase left.
                phase = _details_phase(stored.structured) or "details-2"
                tail.append("\n\nPhase: " + phase.replace("-", " "))
            if run.item_id is not None or run.verb == "design-details" or phase != "rounds":
                ancestors = await self._service.ancestors(run.document_id)
                graph = item_graph(self._declaration, stored, ancestors)
                groups = coherence_groups(self._declaration, stored, ancestors, graph)
                coherence = bool(groups)
                if coherence:
                    tail.append(
                        "\n\nCoherence groups (the group id, its kind and the ids of its"
                        " blocks):\n" + groups_part(groups, graph)
                    )
            if rounds and phase == "rounds" and run.item_id is None:
                ancestors = await self._service.ancestors(run.document_id)
                graph = item_graph(self._declaration, stored, ancestors)
                decision_group = next(
                    (
                        g
                        for g in coherence_groups(self._declaration, stored, ancestors, graph)
                        if g.kind in ("choice", "summary")
                    ),
                    None,
                )  # the TDD group exists once an option is chosen
                coherence = decision_group is not None
                if decision_group is not None:
                    tail.append(
                        "\n\nDecision group (it holds every Design Decision; answer it in"
                        ' coherence before you raise the list "The agent\'s calls"):\n'
                        + groups_part([decision_group], graph)
                    )
            if rounds and (
                open_refs := [
                    t
                    for t in threads
                    if t.kind == "question" and t.state == "open" and t.class_ != CALLS_CLASS
                ]
            ):
                messages = await self._service.thread_messages(run.document_id)
                tail.append(
                    "\n\nOpen questions with their refs (a decided Design Decision that records"
                    " the answer to one starts its rationale with its ref):\n"
                    + "\n".join(
                        f"- {str(t.id)[:8]}: "
                        + next((m.body for m in messages if m.thread_id == t.id), "")
                        for t in open_refs
                    )
                )
            if rounds and (
                missing := _unrecorded(
                    threads,
                    await self._service.thread_messages(run.document_id),
                    stored.structured,
                )
            ):
                tail.append(
                    "\n\nAccepted questions with no Design Decision (write each as a"
                    " decided Design Decision whose rationale starts with its ref):\n"
                    + "\n".join(f"- {ref}: {text}" for ref, text in missing)
                )
            fixed = [revise_prompt("", "", "", "", ""), *tail]  # the template and every later part
            if run.item_id is not None:
                prompt, full, graph = await self._answer_prompt(
                    run.item_id, view.document, stored, _json(waiting), note, fixed
                )
                item_ids = {block: item for item, block in graph.ids.items()}
            else:
                document = render_markdown(self._declaration, view.document.title, stored)
                shown_items, parent = await self._fit_first(
                    view.document,
                    stored,
                    [document, _json(waiting), note, *fixed],
                    f"run {run.id}",
                )
                prompt = revise_prompt(document, shown_items, _json(waiting), note, parent)
            prompt += "".join(tail)
            verb = "design" if rounds else "revise"
            return prompt, self._verb(
                verb,
                view.document.doc_type,
                coherence=coherence,
                quotes=decision_group is not None,
            )

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            suggestions, items = _suggestions(output)
            # Final review I1: every stage's findings go back in one repair turn.
            found: list[DocFinding] = []
            if run.item_id is not None:
                found += _unseen(
                    [change for _, changes in suggestions for change in changes],
                    full | (set() if reads is None else reads.seen),
                    item_ids,
                )
            calls = None
            if rounds:
                if run.verb == "low-level-design" and len(suggestions) > 1:
                    raise ChecksFailed([_ONE_SUGGESTION])
                if run.verb == "design" and phase != "rounds" and len(suggestions) > 1:
                    raise ChecksFailed([_DESIGN_ONE])
                calls = _calls_item(items)
                if run.verb == "low-level-design" and phase == "rounds":
                    # the model's items only: the code's conflict question quotes its note (M1)
                    view = await self._service.document_view(run.document_id)
                    found += _off_lane(items, view.document.component)
                answers = output.get("coherence", [])
                assert isinstance(answers, list)  # the schema's
                if decision_group is not None:
                    group_found, asked = await self._check_decision_group(
                        run, decision_group, answers, suggestions, calls
                    )
                    found += group_found
                    if asked is not None:
                        items.append(asked)
                key = _phase_verb(run.verb, phase)
                if phase != "rounds" and any(item.parent_item is None for item in items):
                    found.append(_phase_asks(key))
                found += await self._check_scope(run.document_id, key, suggestions)
                if phase != "rounds":
                    found += await self._check_phase(run.document_id, key, suggestions)
                if phase in ("rounds", "design-1"):
                    found += await self._check_recorded(run, suggestions)
            elif run.verb == "design-details":
                key = _phase_verb(run.verb, phase)
                if len(suggestions) > 1:
                    raise ChecksFailed([_DETAILS_ONE])
                if _details_asks(key, items):
                    found.append(_phase_asks(key))
                found += await self._check_scope(run.document_id, key, suggestions)
                found += await self._check_phase(run.document_id, key, suggestions)
            elif run.verb in ("options", *_VERB_SECTIONS):
                found += await self._check_scope(run.document_id, run.verb, suggestions)
            if coherence and decision_group is None:
                found += await self._check_coherence(run, output, suggestions, items)
            if run.verb == "options":
                items.extend(await self._check_options(run.document_id))
            if run.verb == "design-details" and phase == "details-2":
                items.append(_header_finding(_DELTA_SECTION, _NO_SEXTANT_NOTE))
            if sources is not None:
                changes = [change for _, changes in suggestions for change in changes]
                latest = (await self._service.document_view(run.document_id)).latest_revision
                assert latest is not None  # the run lock keeps the revision
                found += await check_evidence(
                    changes,
                    sources.reads,
                    DESCRIBE_SECTION,
                    stored=_stored_evidence(StoredContent.model_validate(latest.content)),
                    binnacle_ids=None if self._sweep is None else self._sweep.exists,
                    describe=run.verb == "describe",
                )
            if fix is not None:
                assert pass_run is not None  # `_start_fix` gives both
                if len(suggestions) > 1:
                    found.append(_FIX_ONE)
                found += _outside_fix(
                    [change for _, changes in suggestions for change in changes], fix
                )
                if items:  # the model's own; the runner adds its tool-limit item below
                    found.append(_FIX_ITEM)
            if found:
                # the save's own findings of the same output, which it would raise next turn
                if suggestions:
                    found += await self._service.suggestion_findings(
                        run.document_id, suggestions, agent()
                    )
                raise ChecksFailed(found)
            # `reads` alone: the `read_items` of a PRD or FRD answer run
            used = (sources is not None and sources.budget_reached) or (
                reads is not None and reads.budget.reached
            )
            if (sources is not None or reads is not None) and (session.tool_limit_reached or used):
                doc = (await self._service.document_view(run.document_id)).document
                doc_type = self._declaration.document_type(doc.doc_type)
                items.append(ReviewItem.model_validate(_tool_limit_item(doc_type)))
            # The run's own questions for the owner (readable-items §3.8): not routed, not the list.
            asks = [  # as the store writes them: an operation's name goes in the note
                _op_anchor(i)
                for i in items
                if self._explain_pass
                and i.kind == "question"
                and i.parent_item is None
                and i is not calls
            ]
            before: set[UUID] = set()
            no_change = False  # of an answer run with no output: set on the revise path
            usage.pop("explain", None)  # a refused attempt's mark (the dict is shared)
            if asks:  # the page polls until the explain session ends (§3.5)
                usage["explain"] = {"state": "running"}
                before = {m.thread_id for m in await self._service.thread_messages(run.document_id)}
            if rounds:
                answered, replies = output["answered"], output["replies"]
                assert isinstance(answered, list) and isinstance(replies, list)  # the schema's
                if not (suggestions or items or answered or replies):
                    # moves nothing (drive 2); ask again. A tool-limit item counts: it tells the owner
                    raise ChecksFailed([_EMPTY_ROUND])
                stored_rows = await self._service.submit_round(
                    run.document_id,
                    suggestions,
                    items,
                    answered,
                    replies,
                    agent(),
                    run_id=run.id,
                    attempts=attempt,
                    usage=usage,
                    calls=calls,
                )
            else:
                if fix is not None:
                    usage["consistency_fix"] = {"blocks": sorted(fix), "pass_run": str(pass_run)}
                no_change = run.item_id is not None and not suggestions and not items
                if no_change:  # a success that changes nothing must say so (MERIDIAN-99)
                    usage["result"] = _NO_CHANGE
                stored_rows = await self._service.submit_suggestions(
                    run.document_id,
                    suggestions,
                    items,
                    agent(),
                    run_id=run.id,
                    attempts=attempt,
                    usage=usage,
                )
            if no_change:  # after the store, so a failed save writes no note
                assert run.item_id is not None
                try:
                    await self._service.reply(run.item_id, _NO_CHANGE, engine_actor())
                except Exception:  # the run is stored: a failure loses only the note
                    logger.exception("run %s: the no-change note was not stored", run.id)
            if asks:  # after the store: a failure loses only the explanations (§3.8)
                await self._explain_asks(run, asks, before, deadline)
            return stored_rows

        time_cap = limits_for(self._limits, run.verb).time_cap_seconds
        # As the review's: the run's cap starts in `_attempts`, a little later.
        deadline = None if time_cap is None else asyncio.get_running_loop().time() + time_cap
        extra = () if items is None else (items.tool(),)  # `sources` adds its own
        return await self._attempts(run, first_prompt, submit, sources, web, extra)

    async def _explain_asks(
        self,
        run: RunRow,
        asks: Sequence[ReviewItem],
        before: Collection[UUID],
        deadline: float | None,
    ) -> None:
        """The explain session of revise run `run` (readable-items §3.8) on `asks`, the
        questions it raised on its own document: each found by its note among the threads that
        are not in `before` (the run lock: only this run raised them), and explained against
        the latest revision, as a review's items are (`_explain_pass_on`). It never raises: the
        run is stored, so a failure loses only the explanations."""
        try:
            new = {
                m.body: m.thread_id
                for m in await self._service.thread_messages(run.document_id)
                if m.thread_id not in before
            }
            found = [(a, new[a.note]) for a in asks if a.note in new]
            view = await self._service.document_view(run.document_id)
            assert view.latest_revision is not None  # the run stored its result on it
            stored = StoredContent.model_validate(view.latest_revision.content)
            ancestors = await self._service.ancestors(run.document_id)
            texts = [
                t
                for c in (stored, *ancestors.values())
                for t in quotable_texts(self._declaration, c)
            ]
        except Exception as exc:
            logger.exception("run %s: the questions were not explained", run.id)
            try:  # else the stored "running" keeps the page waiting
                reason = f"{type(exc).__name__}: {exc}"
                await self._service.add_run_usage(
                    run.id, {"explain": {"state": "failed", "reason": reason}}
                )
            except Exception:
                logger.exception("run %s: the explain usage was not stored", run.id)
            return
        await self._explain_pass_on(
            run,
            [a.model_dump(by_alias=True) for a, _ in found],
            range(len(found)),
            [t for _, t in found],
            stored,
            next(iter(ancestors.values()), None),
            texts,
            deadline,
        )

    async def _fit_first(
        self,
        doc: DocumentRow,
        stored: StoredContent,
        rest: Sequence[str],
        label: str,
        full: Collection[str] | None = None,
        *,
        with_items: bool = True,
    ) -> tuple[str, str | None]:
        """The items part and the parent part of the first prompt of a full revise or review
        (spec §1, the size rule), as `_answer_prompt` does for a slice. `rest` is the text of
        the other parts, which is never reduced: the document, the requests, the diff. Over
        `prompt_chars`, code drops in order: the messages of closed items (`_items(short=True)`);
        the grandparents, then the parent, to the blocks that the document names in full and an
        outline line for the others. The `prompt_chars` of None reduces nothing. With `full` (a
        narrow re-check's slice), only the open items and the items on `full` are given, and the
        ancestors keep the blocks that `full` names. With no `with_items` (a builder run) the items
        part is ""."""
        threads = [
            t
            for t in await self._service.threads(doc.id)
            if full is None or t.state == "open" or t.block_id in full
        ]
        messages = await self._service.thread_messages(doc.id)
        changed = await self._service.changed_blocks(doc.id)
        graph = item_graph(self._declaration, stored, await self._service.ancestors(doc.id))
        named = _named(graph, stored.block_ids() if full is None else full)
        wide = await self._ancestor_markdowns(doc)
        narrow = await self._ancestor_markdowns(doc, named)
        parts: list[tuple[str, str | None]] = [
            (
                _json(_items(threads, messages, changed)) if with_items else "",
                _json(_items(threads, messages, changed, short=True)) if with_items else None,
            ),
            *zip(wide[1:], narrow[1:], strict=True),  # the grandparents first
            *zip(wide[:1], narrow[:1], strict=True),
            *((text, None) for text in rest),
        ]
        texts, fits = fit(parts, self._prompt_chars)
        if not fits:  # known issue: the document alone is over the budget; the run goes on
            logger.warning("%s: the first prompt is over the budget", label)
        items, *ancestors = texts[: len(wide) + 1]
        parent = "\n\n".join([*ancestors[-1:], *ancestors[:-1]]) or None
        return items, parent

    async def _answer_prompt(
        self,
        item_id: UUID,
        doc: DocumentRow,
        stored: StoredContent,
        waiting: str,
        note: str,
        fixed: Sequence[str] = (),
    ) -> tuple[str, frozenset[str], ItemGraph]:
        """The first prompt of an answer run on item `item_id`, its full set and its graph
        (spec §1): the document with the full set in full and every other block as an outline
        line; in the ancestors, the full set, the blocks it names and the `_ALWAYS_FULL`
        sections; the
        answered item and each open item on a block of the full set. Over `prompt_chars`, the
        grandparents and then the parent keep only the blocks the full set names. `fixed` is the
        text of the template and of every part the caller adds after: it counts in the budget
        and is never reduced."""
        thread = await self._service.thread(item_id)
        ancestors = await self._service.ancestors(doc.id)
        messages = await self._service.thread_messages(doc.id)
        graph = item_graph(self._declaration, stored, ancestors)
        full = _answer_full_set(graph, stored, thread, messages)
        threads = [
            t
            for t in await self._service.threads(doc.id)
            if t.id == thread.id or (t.state == "open" and t.block_id in full)
        ]
        items = _json(_items(threads, messages, await self._service.changed_blocks(doc.id)))
        always = {
            b for content in ancestors.values() for b in _section_blocks(content, _ALWAYS_FULL)
        }
        named = _named(graph, full)  # for the ancestors only; the scope check keeps `full`
        wide = await self._ancestor_markdowns(doc, named | always)
        narrow = await self._ancestor_markdowns(doc, named)
        document = render_markdown(self._declaration, doc.title, stored, full=full)
        parts: list[tuple[str, str | None]] = [
            (items, None),
            *zip(wide[1:], narrow[1:], strict=True),  # the grandparents first
            *zip(wide[:1], narrow[:1], strict=True),
            (document, None),
            (waiting, None),
            (note, None),
            *((text, None) for text in fixed),
        ]
        texts, fits = fit(parts, self._prompt_chars)
        if not fits:  # known issue: the slice alone is over the budget; the run goes on
            logger.warning("answer run on item %s: the first prompt is over the budget", item_id)
        items, *rest, document, waiting, note = texts[: len(texts) - len(fixed)]
        parent = "\n\n".join([*rest[-1:], *rest[:-1]]) or None
        return revise_prompt(document, items, waiting, note, parent), full, graph

    async def _check_scope(
        self,
        document_id: UUID,
        verb: str,
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
    ) -> list[DocFinding]:
        """The findings (`{verb}-scope`) of each change outside the sections of
        `verb` and the gate sections (a missing fact is an Open Questions entry; owner
        ruling, 2026-11-17)."""
        view = await self._service.document_view(document_id)
        allowed = _scope(self._declaration.document_type(view.document.doc_type), verb)
        titles = [s.title for s in allowed]
        scope = " and ".join([", ".join(titles[:-1]), titles[-1]] if len(titles) > 1 else titles)
        article = "an" if verb[0] in "aeiou" else "a"
        who = "a round that asks" if verb.endswith("-round") else f"{article} {verb} run"
        outside = [
            DocFinding(
                code=f"{verb}-scope",
                section=str(change.get("section")),
                item=None,
                field=None,
                message=f"{who} changes only {scope}",
            )
            for _, changes in suggestions
            for change in changes
            if change.get("section") not in {s.id for s in allowed}
        ]
        return outside

    async def _check_coherence(
        self,
        run: RunRow,
        output: Mapping[str, object],
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
        items: Sequence[ReviewItem],
    ) -> list[DocFinding]:
        """`_coherence_findings` of a writing run's output on the latest revision: the groups
        of the content before and after its changes (`_changed_groups`), with the full
        ancestor chain. An answer run may raise the conflict finding; a phase may not."""
        latest = (await self._service.document_view(run.document_id)).latest_revision
        assert latest is not None  # the run lock keeps the revision
        groups, changed = _changed_groups(
            self._declaration,
            StoredContent.model_validate(latest.content),
            await self._service.ancestors(run.document_id),
            [c for _, changes in suggestions for c in changes],
        )
        answers = output.get("coherence", [])
        assert isinstance(answers, list)  # the schema's
        return _coherence_findings(
            groups, answers, changed, may_raise=run.item_id is not None, items=items
        )

    async def _check_decision_group(
        self,
        run: RunRow,
        group: Group,
        answers: Sequence[Mapping[str, object]],
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
        calls: ReviewItem | None,
    ) -> tuple[list[DocFinding], ReviewItem | None]:
        """`_decision_group_findings` on the Design Decisions of `group` once the round's
        changes apply (`_content_after`), each with its texts as `_group_quotes` reads the
        texts of a block (`quotable_texts` of the content with that item only). The group is
        the saved one's; its blocks and the new blocks of the round are the decisions."""
        latest = (await self._service.document_view(run.document_id)).latest_revision
        assert latest is not None  # the run lock keeps the revision
        stored = StoredContent.model_validate(latest.content)
        after, _ = _content_after(
            self._declaration, stored, [c for _, changes in suggestions for c in changes]
        )
        saved = [str(i["block_id"]) for i in stored.structured.get("design-decisions", ())]
        held = sorted(
            (
                i
                for i in after.structured.get("design-decisions", ())
                if str(i["block_id"]) in group.blocks or str(i["block_id"]).startswith("+")
            ),
            key=lambda i: saved.index(b) if (b := str(i["block_id"])) in saved else len(saved),
        )
        decisions: list[_Decision] = [
            (
                str(item.get("id")),
                str(item["block_id"]) in saved,
                quotable_texts(
                    self._declaration,
                    after.model_copy(
                        update={"narrative": {}, "structured": {"design-decisions": (item,)}}
                    ),
                ),
            )
            for item in held
        ]
        return _decision_group_findings(
            group, answers, calls, decisions, self._declaration.normalization
        )

    async def _check_recorded(
        self,
        run: RunRow,
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
    ) -> list[DocFinding]:
        """The findings (`{verb}-decision-missing`) when the output leaves an
        owner-accepted question with no Design Decision (`_unrecorded`)."""
        view = await self._service.document_view(run.document_id)
        assert view.latest_revision is not None  # the run lock keeps the revision
        stored = StoredContent.model_validate(view.latest_revision.content)
        after = _after(stored.structured, [c for _, changes in suggestions for c in changes])
        settled = _settled(
            run.verb, self._declaration.document_type(view.document.doc_type), stored
        )
        if missing := _unrecorded(
            [t for t in await self._service.threads(run.document_id) if t.block_id not in settled],
            await self._service.thread_messages(run.document_id),
            after,
        ):
            return _decision_missing(run.verb, missing)
        return []

    async def _check_phase(
        self,
        document_id: UUID,
        verb: str,
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
    ) -> list[DocFinding]:
        """`_phase_missing` (`_phase_verb` key `verb`) of a design phase run's output on the
        latest revision, with the component and the contracts of the parent's latest
        ratified revision (a TDD has no component: it needs neither); in details 1 also the
        NFRs of the ancestors that NFR Conformance covers (the gate's `covers` targets); the
        FRD's Acceptance Criteria for the design 2 scenario rule."""
        view = await self._service.document_view(document_id)
        assert view.latest_revision is not None  # the run lock keeps the revision
        stored = StoredContent.model_validate(view.latest_revision.content)
        doc_type = self._declaration.document_type(view.document.doc_type)
        ancestors = await self._service.ancestors(document_id)
        parent = next(iter(ancestors.values()))
        nfrs: list[str] = []
        if verb == "design-details-1":
            for type_id, _, section_id in (
                t.partition(".")
                for section, field in parent_covers(doc_type)
                if section.id == _NFR_SECTION
                for t in field.targets
            ):
                if (content := ancestors.get(type_id)) is not None:
                    nfrs += [str(i["id"]) for i in content.structured.get(section_id, ())]
        blocks = {s: [{"block_id": b.block_id} for b in bs] for s, bs in stored.narrative.items()}
        component = next(
            (
                c
                for c in parent.structured.get("components", ())
                if c.get("id") == view.document.component
            ),
            {"id": view.document.component},
        )
        changes = [c for _, cs in suggestions for c in cs]
        # an item keeps its id, a new item has its label as its id (the flow coverage reads ids)
        structured = _content_after(self._declaration, stored, changes)[0].structured
        return _phase_missing(
            verb,
            doc_type,
            {**_after(blocks, changes), **structured},
            component,
            parent.structured,
            nfrs,
            frd.structured.get("acceptance-criteria", ()) if (frd := ancestors.get("frd")) else (),
        )

    async def _check_options(self, document_id: UUID) -> list[ReviewItem]:
        """The runner's review items of an options run: its finding when Current Architecture
        is empty."""
        view = await self._service.document_view(document_id)
        section = choice_section(self._declaration.document_type(view.document.doc_type))
        # `start_options` refused a type without the section; the run lock keeps the revision.
        assert section is not None and view.latest_revision is not None
        if StoredContent.model_validate(view.latest_revision.content).structured.get(
            DESCRIBE_SECTION
        ):
            return []
        return [_header_finding(section.id, _NO_CURRENT_NOTE)]

    async def _decisions_part(self) -> str:
        """The `review_decisions_part` of a deciding document's review prompt."""
        not_checked = "\n".join(f"- {line}" for line in NOT_CHECKED)
        if self._sweep is None:
            return review_no_binnacle_part(not_checked)
        promoted, provisional = await self._sweep.context()

        def lines(decisions: list[Decision]) -> str:
            return "\n".join(
                f"- {d.decision_id}: {d.outcome} (context: {d.scenario})" for d in decisions
            )

        return review_decisions_part(lines(promoted), lines(provisional), not_checked)

    async def _markers(
        self,
        content: StoredContent,
        reads: SourceReads | None,
        verified: Mapping[tuple[str, str | None], str | None],
        open_findings: Mapping[tuple[str, str | None], UUID],
    ) -> list[_Marker]:
        """The evidence markers of `content` with the code's result (design-evidence §1.4
        rule 2; owner ruling 2026-11-26, verify each cite once), each keyed on (cite, hash of
        the text of its block): a key in `verified` (a review found it true, at the commit
        given) is `current` while its place is unchanged since that commit at the run's
        commit of its source (a Binnacle record does not change); a key in `open_findings`
        is `finding` on that open item, not read again; any other cite goes to the review, a
        Binnacle cite with its record text. A cite the code cannot check or read (an old form)
        gets `note`, the text of its blocking finding. A Sextant cite is left out. When one
        marker of a block is to read, every `current` marker of that block is read too."""
        markers = []
        for raw, (section, item, block_hash) in _marker_places(content).items():
            key = (raw, block_hash)
            try:
                cite = parse_cite(raw)
            except ValueError as exc:  # a cite the code cannot read is a blocking finding too
                bad = _Marker(
                    Evidence(raw, "git", None, None, None, None, None), section, item, block_hash
                )
                if (thread := open_findings.get(key)) is not None:
                    markers.append(replace(bad, result="finding", thread=thread))
                else:
                    markers.append(replace(bad, note=f"evidence-form: {exc}."))
                continue
            marker = _Marker(cite, section, item, block_hash)
            if (thread := open_findings.get(key)) is not None:
                markers.append(replace(marker, result="finding", thread=thread))
                continue
            if cite.kind == "binnacle":
                if self._sweep is None:
                    note = f"{raw}: Binnacle is not connected, so the record is not checked."
                elif (text := await self._sweep.record_text(str(cite.record_id))) is not None:
                    result = "current" if key in verified else None
                    markers.append(replace(marker, result=result, record=text))
                    continue
                else:
                    note = f"{raw} names no record that Binnacle holds."
                markers.append(replace(marker, note=note))
            elif cite.kind == "git":
                names = [n for n, r in (reads.remotes if reads else {}).items() if r == cite.remote]
                if reads is None or not names:
                    note = (
                        f"{raw} names a source that this review did not read, so it is not checked."
                    )
                    markers.append(replace(marker, note=note))
                    continue
                path, commit = reads.sources[names[0]]
                try:
                    changed = await evidence_changed(path, cite, commit, verified.get(key))
                except ValueError as exc:
                    markers.append(replace(marker, commit=commit, note=f"{raw}: {exc}."))
                    continue
                skip = key in verified and not changed
                markers.append(
                    replace(
                        marker, commit=commit, result="current" if skip else None, changed=changed
                    )
                )
        # One cite of a block to read: read every cite of that block (design-review-loop §6).
        reread = {
            (m.section, m.item, m.block_hash)
            for m in markers
            if m.result is None and m.note is None
        }
        return [
            replace(m, result=None)
            if m.result == "current" and (m.section, m.item, m.block_hash) in reread
            else m
            for m in markers
        ]

    async def _check_claims(
        self,
        claims: Sequence[Mapping[str, object]],
        new_items: Sequence[Mapping[str, object]],
        stored: StoredContent,
        gaps: Mapping[str, str],
        reads: SourceReads | None,
    ) -> tuple[list[DocFinding], list[tuple[str, str, Evidence]]]:
        """The findings on a review's `claims` (design-review-loop §6), and the attaches of
        its true ones, each (block id, quote, cite). A quote is in the text of one block or
        field of `stored` (`claim-quote`; a true one in one block only, a gap block first); a
        `cited` claim's block holds a marker, and the cite of a `true` or `false` claim passes
        the save check of an agent's cite (`claim-cite`); a new blocking item quotes each
        `false` claim and names its cite in its note (`claim-unraised`); a true cite that its
        block holds already is not attached again; each block of `gaps` has a true or false claim
        (`claim-missing`, owner ruling 2026-11-26)."""
        rules = self._declaration.normalization
        places = quotable_places(self._declaration, stored)
        blocks = _blocks(stored)

        problems: list[DocFinding] = []

        def problem(code: str, message: str) -> None:
            problems.append(
                DocFinding(code=code, section=None, item=None, field=None, message=message)
            )

        attaches: list[tuple[str, str, Evidence]] = []
        claimed: set[str] = set()
        for n, claim in enumerate(claims, 1):
            where, quote, verdict = f"claim {n}", str(claim["quote"]), claim["verdict"]
            raw = str(claim.get("cite") or "").strip()
            text = folded(quote, rules)  # backticks do not count, as for `quoted`
            held = list(
                dict.fromkeys(b for b, _, t in places if text and text in t.replace("`", ""))
            )
            if not held:
                problem(
                    "claim-quote",
                    f"{where}: the quote {quote!r} is not in the text of one block or field",
                )
                continue
            if verdict == "cited":
                if not any(evidence_in(blocks[b][2]) for b in held if b in blocks):
                    problem(
                        "claim-cite",
                        f"{where}: the block of {quote!r} holds no [evidence: …] marker;"
                        " answer true with the cite that you read, or false",
                    )
                continue
            if not raw:
                problem("claim-cite", f"{where}: a {verdict} claim needs the cite that you read")
                continue
            target = [b for b in held if b in gaps] or held
            if verdict == "true" and len(target) > 1:
                problem(
                    "claim-quote", f"{where}: {quote!r} is in more than one block; quote more words"
                )
                continue
            try:
                evidence = parse_cite(raw)
            except ValueError as exc:
                problem("claim-cite", f"{where}: {exc}")
                continue
            refused = await check_evidence(
                [{"section": None, "markdown": f"[evidence: {raw}]"}],
                reads,
                DESCRIBE_SECTION,
                stored={},
                binnacle_ids=None if self._sweep is None else self._sweep.exists,
            )
            for f in refused:
                problem("claim-cite", f"{where}: {f.message}")
            if refused:
                continue
            if verdict == "false":  # a blocking finding with the cite (owner rule)
                claimed.update(held)
                if not any(
                    i.get("rating") == "blocking"
                    and _names(i.get("note"), raw)
                    and (q := folded(i.get("quote"), rules))
                    and (text in q or q in text)
                    for i in new_items
                ):
                    problem(
                        "claim-unraised",
                        f"{where} is false, but no new blocking item quotes {quote!r} with"
                        f" {raw} in its note: raise that finding",
                    )
                continue
            claimed.add(target[0])
            if raw not in evidence_in(blocks[target[0]][2]):  # a cite held is not attached again
                attaches.append((target[0], quote, evidence))
        for block, gap_field in gaps.items():
            if block not in claimed:
                label = blocks[block][1] if block in blocks else block
                problem(
                    "claim-missing",
                    f"{label} {gap_field} states a fact about today and has no cite: add a"
                    " claim on it, true with the cite that you read, or false with a finding",
                )
        return problems, attaches

    def _evidence_output(
        self, run: RunRow, output: Mapping[str, object], markers: Sequence[_Marker]
    ) -> tuple[dict[str, object], Callable[[list[UUID]], list[EvidenceCheck]]]:
        """The review output with the code's findings added and `evidence_checks` taken out,
        and the rows of `markers` given the new items' thread ids. A marker with an open
        finding item links to it. Raises `ChecksFailed` when a listed marker has no answer, or
        the answer `finding` and no new item that cites it."""
        given = output.get("evidence_checks", [])
        assert isinstance(given, list)  # the schema's shape
        answers = {str(a["evidence"]): str(a["result"]) for a in given}
        new = list(output["new_items"])  # type: ignore[call-overload]
        new += [
            {
                "kind": self._declaration.classed_kind,
                "rating": "blocking",
                "class": "missing",
                "section": m.section,
                "item": m.item,
                "note": m.note,
            }
            for m in markers
            if m.note is not None
        ]
        results, problems = [], []
        for m in markers:
            raw = m.cite.raw
            result = "finding" if m.note is not None else m.result or answers.get(raw)
            if result is None:
                problems.append(
                    f"{raw} is listed to read; add its answer to evidence_checks:"
                    " verified or finding"
                )
            elif result == "verified" and m.changed:
                result = "changed-true"  # true again after its place changed
            elif (
                result == "finding"
                and m.thread is None
                and not any(_names(i["note"], raw) for i in new)
            ):
                problems.append(
                    f"{raw} has the answer finding, but no new item cites it in its note"
                )
            results.append(result)
        if problems:
            raise ChecksFailed(
                [
                    DocFinding(
                        code="evidence-answer", section=None, item=None, field=None, message=p
                    )
                    for p in problems
                ]
            )
        out = {k: v for k, v in output.items() if k != "evidence_checks"}

        def rows(threads: list[UUID]) -> list[EvidenceCheck]:
            def thread(m: _Marker) -> UUID:
                if m.thread is not None:
                    return m.thread
                raw = m.cite.raw
                return next(t for i, t in zip(new, threads, strict=True) if _names(i["note"], raw))

            return [
                EvidenceCheck(
                    id=uuid4(),
                    document_id=run.document_id,
                    revision_id=run.base_revision_id,  # type: ignore[arg-type]  # a review's is set
                    run_id=run.id,
                    evidence=m.cite.raw,
                    kind=m.cite.kind,
                    remote=m.cite.remote,
                    commit_cited=m.cite.commit,
                    path=m.cite.path,
                    lines=m.cite.lines,
                    record_id=m.cite.record_id,
                    commit_checked=m.commit,
                    result=str(result),
                    thread_id=thread(m) if result == "finding" else None,
                    block_hash=m.block_hash,
                )
                for m, result in zip(markers, results, strict=True)
            ]

        return {**out, "new_items": new}, rows

    async def _attach(
        self, run: RunRow, attaches: Sequence[tuple[str, str, Evidence]], sources: _Sources | None
    ) -> None:
        """Attach the cites of review run `run`'s true claims in one revision, and write a
        `verified` row for each, with the hash of its block in that revision (§6)."""
        revision = await self._service.attach_evidence(
            run.document_id, run.id, [(b, q, e.raw) for b, q, e in attaches]
        )
        assert revision is not None  # `attaches` is not empty
        hashes = _block_text_hashes(StoredContent.model_validate(revision.content))
        reads = None if sources is None else sources.reads

        def commit(e: Evidence) -> str | None:
            at = [
                c
                for n, (_, c) in (reads.sources.items() if reads else ())
                if reads is not None
                and reads.remotes[n] == e.remote
                and c.startswith(str(e.commit))
            ]
            return at[0] if at else None

        await self._service.insert_evidence_checks(
            [
                EvidenceCheck(
                    id=uuid4(),
                    document_id=run.document_id,
                    revision_id=revision.id,
                    run_id=run.id,
                    evidence=e.raw,
                    kind=e.kind,
                    remote=e.remote,
                    commit_cited=e.commit,
                    path=e.path,
                    lines=e.lines,
                    record_id=e.record_id,
                    commit_checked=commit(e),
                    result="verified",
                    thread_id=None,
                    block_hash=hashes[block],
                )
                for block, _, e in attaches
            ]
        )

    async def run_builder(self, run: RunRow, sources: _Sources | None) -> RunRow:
        """Do the work of builder run `run` (design-review-loop §5), as `run_extract` does. A
        fresh planner session: attempt 1 sends the low-level TDD with its block markers and its
        ancestors under the size rule (`_fit_first`, with no item threads), and the read
        tools of `sources`. The output's `questions` are stored in `usage["builder"]`."""

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            document = render_markdown(self._declaration, view.document.title, stored)
            tail = "" if sources is None else "\n\n" + sources.part(review=False)
            _, parent = await self._fit_first(
                view.document,
                stored,
                [document, builder_prompt("", None), tail],
                f"run {run.id}",
                with_items=False,
            )
            return builder_prompt(document, parent) + tail, self._builder

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            questions = output["questions"]
            assert isinstance(questions, list)  # the schema's shape
            built: dict[str, object] = {"questions": questions}
            if session.tool_limit_reached or (sources is not None and sources.budget_reached):
                built["tool_limit"] = True
            usage["builder"] = built
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)

        return await self._attempts(run, first_prompt, submit, sources)

    async def _parent_changes(
        self, document_id: UUID, runs: Sequence[RunRow]
    ) -> tuple[UUID | None, UUID | None, frozenset[str]]:
        """(from, to, blocks) of the parent's changes since the document was last checked
        against it (consistency-pass §7.3): *to* is the parent's latest ratified revision,
        *from* the `parent_revision` that the latest succeeded consistency run recorded, else
        the `parent_diff_base`. No parent, or a draft parent: (from, None, empty)."""
        doc = (await self._service.document_view(document_id)).document
        if doc.parent_id is None:
            return None, None, frozenset()
        recorded: object = None
        for r in sorted(runs, key=lambda r: r.started_at, reverse=True):
            if r.verb != "consistency" or r.state != "succeeded":
                continue
            done = (r.usage or {}).get("consistency")
            if isinstance(done, dict) and done.get("parent_revision"):
                recorded = done["parent_revision"]
                break
        start = (
            UUID(str(recorded)) if recorded else await self._service.parent_diff_base(document_id)
        )
        parent = (await self._service.document_view(doc.parent_id)).document
        ratified = await self._service.latest_ratification(doc.parent_id)
        if parent.state == "draft" or ratified is None or start is None:
            return start, None, frozenset()
        if start == ratified.revision_id:
            return start, ratified.revision_id, frozenset()
        return start, ratified.revision_id, await self._service.changed_since(doc.parent_id, start)

    async def run_consistency(self, run: RunRow) -> list[Stale] | None:
        """Do the work of consistency run `run` (consistency-pass §4.2, §7), as
        `run_decisions` does, with no sources and no web. Attempt 1 sends the blocks changed
        since the latest succeeded review's base revision (each by its label, before and after
        as JSON, "added" or "removed" when it is not on that side), the parent's blocks changed
        since the document was last checked against it (`_parent_changes`, by the parent's
        labels), the whole latest document and the block labels; the output's records are
        parsed (`_stale_records`). The usage records the parent revision checked against.
        Returns the stale blocks, or None when the run failed."""
        labels: dict[str, str] = {}
        changed: set[str] = set()
        parent: dict[str, object] = {"changed": 0, "revision": None}
        stale: list[Stale] = []

        def described(
            base: StoredContent,
            stored: StoredContent,
            moved: Collection[str],
            ancestors: Mapping[str, StoredContent],
            prefix: str = "",
        ) -> tuple[dict[str, str], str]:
            """(label -> block of `stored`, the text of each block of `moved`, before and
            after, in document order; a removed block keeps the label it had in `base`).
            `prefix` goes before each label of the text: the parent's labels get "parent: ",
            so that none of them is a label of this document (the two share sections)."""
            old = _block_labels(
                self._declaration, base, item_graph(self._declaration, base, ancestors).ids
            )
            now_labels = _block_labels(
                self._declaration, stored, item_graph(self._declaration, stored, ancestors).ids
            )
            named = {b: label for label, b in (*old.items(), *now_labels.items())}
            then, now = (
                {b: {k: v for k, v in f.items() if k not in ("block_id", "authored_by")}
                 for b, (_, _, f, _) in _blocks(c).items()}
                for c in (base, stored)
            )  # fmt: skip

            def side(blocks: Mapping[str, Mapping[str, object]], block: str, absent: str) -> str:
                return _json(blocks[block]) if block in blocks else absent

            text = "\n\n".join(
                f"{prefix}{named[b]}\nbefore: {side(then, b, 'added')}"
                f"\nafter: {side(now, b, 'removed')}"
                for b in dict.fromkeys((*now_labels.values(), *old.values()))  # document order
                if b in moved
            )
            return now_labels, text

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            runs = await self._service.runs_for(run.document_id)
            since = _latest_review(runs)
            assert since is not None and since.base_revision_id is not None  # `consistency_due`
            base = await self._service.stored_revision(since.base_revision_id)
            changed.update(
                await self._service.changed_since(run.document_id, since.base_revision_id)
            )
            ancestors = await self._service.ancestors(run.document_id)
            now_labels, changes = described(base, stored, changed, ancestors)
            labels.update(now_labels)
            start, to, moved = await self._parent_changes(run.document_id, runs)
            parent["revision"] = str(to or start) if (to or start) else None
            parent_text = "None."
            if to is not None and moved:
                parent_id = view.document.parent_id
                assert parent_id is not None and start is not None  # `_parent_changes`
                parent["changed"] = len(moved)
                _, parent_text = described(
                    await self._service.stored_revision(start),
                    await self._service.stored_revision(to),
                    moved,
                    await self._service.ancestors(parent_id),
                    prefix="parent: ",
                )
            document = render_markdown(self._declaration, view.document.title, stored)
            prompt = consistency_prompt(changes, document, "\n".join(labels), parent_text)
            return prompt, self._consistency

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            raw = output["records"]
            assert isinstance(raw, str)  # the schema's shape
            found, findings = _stale_records(raw, labels, changed)
            if findings:
                raise ChecksFailed(findings)
            usage["consistency"] = {
                "stale": [s.label for s in found],
                "changed": len(changed),
                "parent_changed": parent["changed"],
                "parent_revision": parent["revision"],
            }
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            stale[:] = found

        done = await self._attempts(run, first_prompt, submit)
        return stale if done.state == "succeeded" else None

    async def run_review(
        self, run: RunRow, sources: _Sources | None = None, builder: RunRow | None = None
    ) -> RunRow:
        """Do the work of review run `run`, as `run_prd_draft` does, with the verb of the
        document's type. Attempt 1 sends the latest revision with its block markers, its
        parent's, every item with its state, reason, replies and reopen, and the open
        review requests (journey §3, full context); an illegal target or a quote not in
        the text goes back as a finding, as failed checks do. With `sources`, as
        `run_revise`: the read tools, the time cap and the tool-limit finding. A TDD or low-level TDD
        review gets the web search of `_open_web`. After the builder run `builder` (§5), the
        prompt lists its questions and the output sorts each one (`builder_sort`): code raises
        the `[plannable]` items and adds the counts by pile to the builder run's usage."""
        try:  # outside `_attempts`, so a failed read must fail the run here
            doc = (await self._service.document_view(run.document_id)).document
        except Exception as exc:  # noqa: BLE001 - as in `_attempts`
            return await self._fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        web = self._open_web("review") if doc.doc_type in ("tdd", "low-level-tdd") else None
        verified = any(
            c.id == "verified"
            for c in self._declaration.document_type(doc.doc_type).review_criteria
        )
        try:
            runs = [r for r in await self._service.runs_for(run.document_id) if r.id != run.id]
            scope = review_scope(
                runs,
                await self._service.review_requests(run.document_id),
                await self._service.threads(run.document_id),
            )
        except Exception as exc:  # noqa: BLE001 - as the read above
            return await self._fail(run, f"{type(exc).__name__}: {exc}", 0, {}, exc)
        since = _latest_full(runs) if scope == "narrow" else None
        review = _Review(
            run,
            sources,
            builder,
            _builder_questions(builder),
            scope,
            self._declaration.document_type(doc.doc_type),
            verified,
        )
        markers, groups, gaps, asked = review.markers, review.groups, review.gaps, review.asked

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            ancestors = await self._service.ancestors(run.document_id)
            graph = item_graph(self._declaration, stored, ancestors)
            groups[:] = coherence_groups(self._declaration, stored, ancestors, graph)
            review.quotes = _group_quotes(self._declaration, stored, ancestors)
            review.stored = stored
            review.parent = next(iter(ancestors.values()), None)
            review.sort_texts = [  # the document and every ancestor (the FRD's ACs too)
                t
                for c in (stored, *ancestors.values())
                for t in quotable_texts(self._declaration, c)
            ]
            review.far_texts = [
                t for c in ancestors.values() for t in quotable_texts(self._declaration, c)
            ]
            full: frozenset[str] | None = None  # a narrow re-check's slice (§4); None: all
            changed_part = "full"
            if verified:
                gaps.clear()
                gaps.update(await self._service.evidence_gaps(run.document_id))
            if since is not None:
                assert since.base_revision_id is not None  # a review's is set
                changed = await self._service.changed_since(run.document_id, since.base_revision_id)
                old = item_graph(
                    self._declaration,
                    await self._service.stored_revision(since.base_revision_id),
                    ancestors,
                )
                # A removed block's neighbours are read where it was.
                touch = changed | (old.hop(changed - stored.block_ids()) & stored.block_ids())
                groups[:] = touched(groups, touch)
                threads = await self._service.threads(run.document_id)
                full = (
                    graph.hop(touch)
                    | {t.block_id for t in threads if t.state == "open"}
                    | frozenset(gaps)  # a gap is claimed in a narrow re-check too
                )
                by_block = {b: i for g in (old, graph) for i, b in g.ids.items()}
                changed_part = _json(sorted(by_block.get(b, b) for b in changed))
                fixes = await self._service.answer_fixes_since(run.document_id, since.started_at)
                accepted = [
                    v.row
                    for v in await self._service.suggestions(run.document_id)
                    if v.row.state == "accepted"
                    and v.row.decided_at is not None
                    and v.row.decided_at >= since.started_at
                ]
                bases = {
                    r: await self._service.stored_revision(r)
                    for r in {s.base_revision_id for s in [*(f for f, _ in fixes), *accepted]}
                }
                first: dict[UUID, str] = {}
                for m in await self._service.thread_messages(run.document_id):
                    first.setdefault(m.thread_id, m.body)
                # A finding raised before, in any state (a rejected one too), is not raised again.
                raised = {(t.block_id, first.get(t.id)) for t in threads}
                review.landed = [
                    i.model_copy(update={"kind": self._declaration.classed_kind})
                    for i in unlanded(
                        fixes, accepted, stored, bases, self._declaration.normalization
                    )
                    if (_anchor(stored, i), i.note) not in raised
                ]
            requests = [
                {"reason": r.reason, "item": None if r.thread_id is None else str(r.thread_id)}
                for r in await self._service.review_requests(run.document_id)
                if r.completed_at is None
            ]
            document = render_markdown(self._declaration, view.document.title, stored, full=full)
            parent_diff = await self._parent_diff(run.document_id, requests)
            # Every part after the document is built first: the size rule weighs them all.
            tail: list[str] = []
            if sources is not None:
                tail.append("\n\n" + sources.part(review=True))
            if verified:
                markers[:] = await self._markers(
                    stored,
                    None if sources is None else sources.reads,
                    await self._service.verified_evidence(run.document_id),
                    await self._service.open_evidence_findings(run.document_id),
                )
                if to_read := _to_read(markers):
                    tail.append("\n\n" + review_evidence_part(to_read))
                if gaps:
                    held = _blocks(stored)
                    lines = "\n".join(
                        f"- {held[b][1] or b} {f} ({held[b][0]})" for b, f in gaps.items()
                    )
                    tail.append(
                        "\n\nStatements that need a cite (the item, the field and its section;"
                        " give each a claim, true or false):\n" + lines
                    )
            if is_deciding(self._declaration.document_type(view.document.doc_type)):
                tail.append("\n\n" + await self._decisions_part())
            if web is not None:
                tail.append("\n\n" + review_web_note())
            if view.document.doc_type == "low-level-tdd":
                tail.append("\n\n" + await self._parent_items(run.document_id))
            if groups:
                tail.append(
                    "\n\nCoherence groups (the group id, its kind and the ids of its blocks; a"
                    " component group is the child preview of that component):\n"
                    + groups_part(groups, graph)
                )
            if asked:
                listed = [{"n": n, **q} for n, q in enumerate(asked, 1)]
                tail.append("\n\n" + review_builder_part(_json(listed)))
            shown_items, parent = await self._fit_first(
                view.document,
                stored,
                [
                    document,
                    _json(requests),
                    parent_diff or "",
                    changed_part,
                    review_prompt("", "", "", "", None if parent_diff is None else "", ""),
                    *tail,
                ],
                f"run {run.id}",
                full,
            )
            prompt = review_prompt(
                document, shown_items, _json(requests), parent, parent_diff, changed_part
            )
            prompt += "".join(tail)
            return prompt, self._verb(
                "review", view.document.doc_type, coherence=bool(groups), builder=bool(asked)
            )

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            turn = _Turn(dict(output), attempt, usage, session)
            tasks = [t for t in (make(self, review, turn) for make in _REVIEW_TASKS) if t.on()]
            for task in tasks:  # the agent's items first: every code item is added after (§6)
                await task.check()
            if turn.found:
                raise ChecksFailed(turn.found)
            turn.linked = len(turn.items)  # the items the evidence rows link: gaps come after
            for task in tasks:
                await task.before_store()
            new_items = turn.items
            usage["review_scope"] = scope
            if builder is not None and builder.state == "failed":  # the page shows it (§5)
                usage["result"] = (
                    f"The builder pass failed: {builder.reason}. The review ran without the"
                    " planner's questions."
                )
            usage["new_blocking"] = sum(
                i.get("rating") == "blocking" and not i.get("parent_item") for i in new_items
            )
            if scope == "narrow":
                advisory = sum(
                    i.get("rating") == "advisory" and not i.get("parent_item") for i in new_items
                )
                usage["result"] = (
                    f"Narrow re-check: {usage['new_blocking']} blocking; {advisory} advisory"
                    " listed (not required for Ratify)"
                )
            for task in tasks:
                if task.pending is not None:
                    usage[task.pending] = {"state": "running"}
            turn.threads = await self._service.apply_review(
                run.document_id,
                turn.output,
                agent(),
                run_id=run.id,
                attempts=attempt,
                usage=usage,
                started_at=run.started_at,
            )
            for task in tasks:
                await task.stored()
            await asyncio.gather(*(task.after() for task in tasks))

        time_cap = limits_for(self._limits, run.verb).time_cap_seconds
        # The review's cap starts in `_attempts`, a little later: the rater's time is not more.
        review.deadline = None if time_cap is None else asyncio.get_running_loop().time() + time_cap
        return await self._attempts(run, first_prompt, submit, sources, web)

    async def _rating_pass_on(
        self,
        items: Sequence[Mapping[str, object]],
        candidates: Sequence[int],
        stored: StoredContent,
        parent: StoredContent | None,
        deadline: float | None,
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        """The rating pass of a review (rating-pass §3): one `rate` session rates each item of
        `items` at an index in `candidates` that `_rated` keeps. Returns the items in their
        order, each rated one with the rater's rating (a changed one's note ends with
        "(Rating pass: <why>)"), and `usage["rating"]`: the number rated, each change (`n`,
        `from`, `to`; `n` is the index + 1), the rater's `tokens` and the `state`. At most 2
        turns, the second a repair. The rater's time is the smaller of `_RATE_SECONDS` and the
        time to `deadline` (loop time; None: no cap) less `_RATE_MARGIN`; with less than
        `_RATE_LEAST` left it does not run. When both turns fail, the time ends or the engine
        fails, the items stay as they are and the state is `failed` with the `reason`."""
        out = [dict(i) for i in items]
        wanted = [i for i in candidates if _rated(items[i])]
        tokens: dict[str, object] = {}
        changes: list[dict[str, object]] = []
        record: dict[str, object] = {"rated": len(wanted), "changes": changes, "tokens": tokens}
        if not wanted:
            return out, {**record, "state": "ok"}
        ratings = [r.id for r in self._declaration.ratings]
        given = await self._side_session(
            "rate",
            "rater",
            self._rate,
            lambda: rate_prompt(_rate_items(items, wanted, stored, parent, self._prompt_chars)),
            "ratings",
            lambda given: _rating_problems(given, [i + 1 for i in wanted], ratings),
            deadline,
            tokens,
        )
        if isinstance(given, str):
            return out, {**record, "state": "failed", "reason": given}
        by_n = {e["n"]: e for e in given}
        for i in wanted:
            to, was = by_n[i + 1]["rating"], out[i].get("rating")
            if to != was:
                note = f"{out[i].get('note')} (Rating pass: {by_n[i + 1]['why']})"
                out[i] = {**out[i], "rating": to, "note": note}
                changes.append({"n": i + 1, "from": was, "to": to})
        return out, {**record, "state": "ok"}

    async def _completeness_pass_on(
        self,
        run: RunRow,
        items: Sequence[Mapping[str, object]],
        stored: StoredContent,
        deadline: float | None,
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        """The completeness pass of full review run `run` on a low-level TDD (completeness-pass
        §3): one `complete` session runs the four checks over the whole document `stored`, with
        the review's new `items` and the notes of the open items not to repeat. Each gap becomes
        a new item of the classed kind and class `missing`; the quote rule applies, then the item
        checks of `apply_review` (`review_item_findings`). A gap that fails them gets one repair
        turn; a gap that still fails is dropped alone. Returns the gaps and `usage["complete"]`:
        the number of gaps, the number by check (the note's prefix; `none` without one), the
        dropped ones (`n`, `problems`), the tokens and the state. The session's time is at most
        `_COMPLETE_SECONDS` and leaves `_RATE_LEAST` of `deadline` for the rating pass. It never
        raises: a failure gives no gaps, the state `failed` and the reason."""
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {
            "gaps": 0,
            "by_check": {},
            "dropped": dropped,
            "tokens": tokens,
        }
        decl = self._declaration
        texts = quotable_texts(decl, stored)

        def gap_items(given: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
            raw = [
                {
                    "kind": decl.classed_kind,
                    **{k: g[k] for k in ("rating", "section", "item", "note", "quote")},
                    "class": "missing",
                    "quote_other": None,
                }
                for g in given
            ]
            # with no `parent_item`, a quote not found never gives a repair finding (§3.4)
            out, _ = _quote_rule(raw, texts, (), decl.normalization)
            return out

        def failures(given: Sequence[Mapping[str, object]]) -> dict[int, list[str]]:
            found = {
                n: [f.message for f in review_item_findings(decl, stored, [i])]
                for n, i in enumerate(gap_items(given), 1)
            }
            return {n: ms for n, ms in found.items() if ms}

        repaired = False
        last: list[Mapping[str, object]] | None = None  # the last output with the schema's shape

        def check(given: list[Mapping[str, object]]) -> list[str]:
            nonlocal repaired, last
            last = given
            if repaired:  # one repair turn; then a gap that still fails is dropped alone
                return []
            repaired = True
            return [f"gap {n}: {m}" for n, ms in failures(given).items() for m in ms]

        try:
            title = (await self._service.document_view(run.document_id)).document.title
            ancestors = await self._service.ancestors(run.document_id)
            first: dict[UUID, str] = {}
            for message in await self._service.thread_messages(run.document_id):
                first.setdefault(message.thread_id, message.body)
            threads = await self._service.threads(run.document_id)
            open_notes = [first.get(t.id) for t in threads if t.state == "open"]
            listed_items = [
                {"n": n, **{k: i.get(k) for k in ("section", "item", "note")}}
                for n, i in enumerate(items, 1)
            ]
            reads = ItemReads(decl, title, stored, ancestors, ReadBudget(self._read_chars))
            given = await self._side_session(
                "complete",
                "completeness session",
                self._complete,
                lambda: complete_prompt(
                    render_markdown(decl, title, stored), _json(listed_items), _json(open_notes)
                ),
                "gaps",
                check,
                None if deadline is None else deadline - _RATE_LEAST,
                tokens,
                (reads.tool(),),
                seconds=_COMPLETE_SECONDS,
            )
        except Exception as exc:  # the review goes on with its own items (§3.1)
            logger.exception("run %s: the completeness pass failed", run.id)
            return [], {**record, "state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        if isinstance(given, str) and last is not None:
            given = last  # its repair was the last turn: each gap that fails is dropped alone
        if isinstance(given, str):
            return [], {**record, "state": "failed", "reason": given}
        failed = failures(given)
        dropped += [{"n": n, "problems": ms} for n, ms in failed.items()]
        kept = [g for n, g in enumerate(given, 1) if n not in failed]
        by_check: dict[str, int] = {}
        for g in kept:
            check_name = m.group(1) if (m := _COMPLETE_CHECK.match(str(g["note"]))) else "none"
            by_check[check_name] = by_check.get(check_name, 0) + 1
        gaps = gap_items(kept)
        return gaps, {**record, "gaps": len(gaps), "by_check": by_check, "state": "ok"}

    async def _side_session(
        self,
        verb: str,
        who: str,
        spec: _Verb,
        first: Callable[[], str],
        key: str,
        check: Callable[[list[Mapping[str, object]]], list[str]],
        deadline: float | None,
        tokens: dict[str, object],
        tools: Sequence[EngineTool] = (),
        seconds: float | None = None,
    ) -> list[Mapping[str, object]] | str:
        """A second session of a review run, `who` (rating-pass §3.6, readable-items §3.6): a
        `verb` session of `spec` with `tools`, whose first prompt is `first()` and whose output's
        `key` list must pass `check` (the problems, one each; none: it passes). At most 2 turns,
        the second a repair; the tokens are added to `tokens`. Its time is the smaller of
        `seconds` (None: `_RATE_SECONDS`) and the time to `deadline` (loop time; None: no cap) less
        `_RATE_MARGIN`; with less than `_RATE_LEAST` left it does not run. Returns the list, or
        the reason it failed: both turns failed, the time ended or the engine failed. It never
        raises; the session is closed."""
        seconds = _RATE_SECONDS if seconds is None else seconds
        if deadline is not None:
            left = deadline - asyncio.get_running_loop().time()
            if left < _RATE_LEAST:
                return f"{left:.0f} seconds left of the run's time cap"
            seconds = min(seconds, left - _RATE_MARGIN)
        prompt_record().update(spec.prompts)  # the run's record: only the review's so far
        first_prompt = first()
        cap = asyncio.timeout(seconds)
        session: AgentSession | None = None
        reason = "no turn"
        try:
            async with cap:
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + spec.system,
                    output_schema=spec.schema,
                    tools=tools,
                    verb=verb,
                )
                prompt = first_prompt
                for _ in range(2):
                    turn = await session.turn(prompt)
                    _add_usage(tokens, turn.usage)
                    if not turn.ok or turn.structured_output is None:
                        reason = turn.reason or "no structured output"
                        prompt = spec.retry(reason) + "\n\n" + first_prompt
                        continue
                    given = turn.structured_output[key]
                    assert isinstance(given, list)  # the schema's shape
                    if problems := check(given):
                        reason = "; ".join(problems[:3])
                        prompt = spec.retry("\n".join(f"- {p}" for p in problems))
                        continue
                    return given
        except Exception as exc:  # any engine error too: the review is not failed (§3.6)
            if isinstance(exc, TimeoutError) and cap.expired():
                reason = f"the {who} stopped at its time cap of {seconds:g} seconds"
            else:  # the engine's own timeout (an SDK or socket one) is an engine error
                logger.exception("the %s session failed", verb)
                reason = f"{type(exc).__name__}: {exc}"
        finally:
            if session is not None:
                try:  # a close error never fails the review
                    await session.close()
                except Exception:
                    logger.exception("the %s session did not close", verb)
        return reason

    async def _explain_pass_on(
        self,
        run: RunRow,
        items: Sequence[Mapping[str, object]],
        candidates: Sequence[int],
        threads: Sequence[UUID],
        stored: StoredContent,
        parent: StoredContent | None,
        texts: Sequence[str],
        deadline: float | None,
    ) -> None:
        """The explain session of review run `run` (readable-items §3), after its items are
        stored as `threads` (in the order of `items`): one `explain` session explains each item
        at an index in `candidates` that has a quote (not `(quote not found)`), and one store
        call writes the explanations (`_explanation`, its quotes checked against `texts`, the
        review's sort texts). `usage["explain"]` records the number explained, the dropped
        quotes (`n`, `quote`), the tokens and the state (`ok`, or `failed` with the reason).
        It never raises: a failure loses only the explanations."""
        wanted = [
            i for i in candidates if not str(items[i].get("note")).startswith(_QUOTE_NOT_FOUND)
        ]
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {"explained": 0, "dropped": dropped, "tokens": tokens}
        state: dict[str, object] = {"state": "ok"}
        try:
            if wanted:
                title = (await self._service.document_view(run.document_id)).document.title
                ancestors = await self._service.ancestors(run.document_id)
                document = render_markdown(self._declaration, title, stored)
                budget = (
                    None
                    if self._prompt_chars is None
                    else max(0, self._prompt_chars - len(document))
                )
                reads = ItemReads(
                    self._declaration, title, stored, ancestors, ReadBudget(self._read_chars)
                )
                given = await self._side_session(
                    "explain",
                    "explain session",
                    self._explain,
                    lambda: explain_prompt(
                        document, _explain_items(items, wanted, stored, parent, budget)
                    ),
                    "items",
                    lambda given: _explain_problems(given, [i + 1 for i in wanted]),
                    deadline,
                    tokens,
                    (reads.tool(),),
                )
                if isinstance(given, str):
                    state = {"state": "failed", "reason": given}
                else:
                    ids = item_graph(self._declaration, stored, ancestors).ids
                    by_block: dict[str, list[str]] = {}
                    for content in (stored, *ancestors.values()):
                        for block, _, text in quotable_places(self._declaration, content):
                            by_block.setdefault(block, []).append(text)
                    rules = self._declaration.normalization

                    def in_item(at: str, quote: str) -> bool:  # an item's id, never a block's
                        block = ids.get(at)
                        return block is not None and quoted(quote, by_block.get(block, ()), rules)

                    by_n = {e["n"]: e for e in given}
                    rows: list[tuple[UUID, dict[str, object]]] = []
                    for i in wanted:
                        explanation, lost = _explanation(by_n[i + 1], texts, in_item, rules)
                        dropped += [{"n": i + 1, "quote": q} for q in lost]
                        rows.append((threads[i], explanation))
                    await self._service.set_explanations(rows)
                    record["explained"] = len(rows)
        except Exception as exc:  # the review is stored: only the explanations are lost
            logger.exception("run %s: the explanations were not stored", run.id)
            state = {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        try:
            await self._service.add_run_usage(
                run.id, {"explain": {**record, **state}, "prompts": dict(prompt_record())}
            )
        except Exception:
            logger.exception("run %s: the explain usage was not stored", run.id)

    async def _owner_brief_pass_on(
        self, run: RunRow, stored: StoredContent, deadline: float | None
    ) -> None:
        """The owner brief session of review run `run` on a TDD or a low-level TDD (owner-brief
        §3), after its items are stored: one `owner_brief` session reads the reviewed revision
        `stored` whole, with the parent decisions its Design Summary `follows`, and code stores
        the checked brief (`_owner_brief`) on `run.base_revision_id`. `usage["owner_brief"]`
        records the counts per part, the drops, the tokens and the state (`ok`, or `failed`
        with the reason). It never raises: a failure loses only the owner brief."""
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {"counts": {}, "dropped": dropped, "tokens": tokens}
        state: dict[str, object] = {"state": "ok"}
        decl = self._declaration
        try:
            doc = (await self._service.document_view(run.document_id)).document
            title = doc.title
            ancestors = await self._service.ancestors(run.document_id)
            places: dict[str, dict[str, str | None]] = {}
            while doc.parent_id is not None:  # the ancestors are keyed by their type
                doc = (await self._service.document_view(doc.parent_id)).document
                if doc.doc_type in ancestors:
                    places.update(_block_places(ancestors[doc.doc_type], doc.id))
            places.update(_block_places(stored, run.document_id))
            summary = next(iter(stored.structured.get("design-summary", ())), {})
            follows = summary.get("follows")
            follows = follows if isinstance(follows, list) else []
            parent = ancestors.get("tdd")
            followed = [
                e
                for e in ([] if parent is None else parent.structured.get("design-decisions", []))
                if e.get("id") in follows
            ]
            decisions = {
                str(e["id"]): places[str(e["block_id"])]
                for e in [*stored.structured.get("design-decisions", ()), *followed]
                if "id" in e
            }
            follows_part = _json(
                [
                    {"block": e["block_id"], **{k: v for k, v in e.items() if k not in _NOT_TEXT}}
                    for e in followed
                ]
            )
            graph = item_graph(decl, stored, ancestors)
            reads = ItemReads(decl, title, stored, ancestors, ReadBudget(self._read_chars))
            given = await self._side_session(
                "owner_brief",
                "owner brief session",
                self._owner_brief,
                lambda: owner_brief_prompt(render_markdown(decl, title, stored), follows_part),
                "owner_brief",
                lambda given: _owner_brief_problems(given, graph),
                deadline,
                tokens,
                (reads.tool(),),
            )
            if isinstance(given, str):
                state = {"state": "failed", "reason": given}
            else:
                brief, lost = _owner_brief(given[0], places, decisions)
                dropped += lost
                record["counts"] = {part: len(brief[part]) for part in _BRIEF_PARTS}
                if empty := [part for part in ("what", "how") if not brief[part]]:
                    reason = f"no statement of {' and '.join(empty)} has a citation left"
                    state = {"state": "failed", "reason": reason}
                else:
                    assert run.base_revision_id is not None  # a review's is set
                    await self._service.set_owner_brief(run.base_revision_id, brief)
                    # This run's evidence attach (`_attach`, before this pass) saved the next
                    # revision with the same blocks: it is the latest, so it gets the brief too.
                    latest = (await self._service.document_view(run.document_id)).latest_revision
                    if (
                        latest is not None
                        and latest.id != run.base_revision_id
                        and latest.saved_by == engine_actor().as_str()
                        and (latest.note or "").endswith(f"(review {run.id})")
                    ):
                        await self._service.set_owner_brief(latest.id, brief)
        except Exception as exc:  # the review is stored: only the owner brief is lost
            logger.exception("run %s: the owner brief was not stored", run.id)
            state = {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        try:
            await self._service.add_run_usage(
                run.id, {"owner_brief": {**record, **state}, "prompts": dict(prompt_record())}
            )
        except Exception:
            logger.exception("run %s: the owner brief usage was not stored", run.id)

    async def run_extract(self, run: RunRow, operator: Actor) -> RunRow:
        """Do the work of extract run `run` on a PRD, as `run_prd_draft` does. Attempt 1
        sends the PRD's latest revision (ratified) with its block markers; the output is
        an FRD revise's, and `submit_extraction` creates the FRD from it, its revision 1
        saved by `operator`. A goal no feature claims goes back as a finding."""

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_extract` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            markdown = render_markdown(self._declaration, view.document.title, stored)
            return extract_prompt(markdown), self._extract

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            return await self._service.submit_extraction(
                run.document_id,
                *_suggestions(output),
                agent(),
                operator=operator,
                run_id=run.id,
                attempts=attempt,
                usage=usage,
            )

        return await self._attempts(run, first_prompt, submit)

    async def run_decisions(
        self, run: RunRow, items: Sequence[SweepItem], sources: _Sources | None = None
    ) -> RunRow:
        """Do the work of decisions run `run`, as `run_extract` does. Attempt 1 sends the
        ratified revision the run is based on and `items` as JSON; the output's text is
        parsed (`_decision_records`) and checked (each record has every field, each item
        has one record, no other item has one), recorded in Binnacle, and the
        run marked succeeded. A Binnacle error fails the run; a new run skips what is
        recorded."""
        assert self._sweep is not None
        sweep = self._sweep
        wanted = [i.item_id for i in items]

        async def first_prompt() -> tuple[str, _Verb]:
            assert run.base_revision_id is not None
            doc = (await self._service.document_view(run.document_id)).document
            stored = await self._service.stored_revision(run.base_revision_id)
            markdown = render_markdown(self._declaration, doc.title, stored)
            listed = [
                {
                    "item": i.item_id,
                    "fields": dict(i.fields),
                    "alternatives": [{"item": a, "why_rejected": why} for a, why in i.alternatives],
                }
                for i in items
            ]
            return decisions_prompt(markdown, _json(listed)), self._decisions

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            raw = output["records"]
            assert isinstance(raw, str)  # the schema's shape
            drafts, problems = _decision_records(raw)
            counts = {i: sum(d.item == i for d in drafts) for i in {d.item for d in drafts}}
            problems += [
                ("decisions-missing", i, f"{i} has no record") for i in wanted if i not in counts
            ]
            problems += [
                ("decisions-unknown", i, f"{i} is not a decision to record")
                for i in counts
                if i not in wanted
            ]
            problems += [
                ("decisions-twice", i, f"{i} has more than one record")
                for i, n in counts.items()
                if n > 1
            ]
            if problems:
                raise ChecksFailed(
                    [
                        DocFinding(code=c, section=None, item=i, field=None, message=m)
                        for c, i, m in problems
                    ]
                )
            doc = (await self._service.document_view(run.document_id)).document
            await sweep.record(
                document_id=run.document_id,
                title=doc.title,
                run_id=run.id,
                items=items,
                drafts=drafts,
            )
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            return None

        return await self._attempts(run, first_prompt, submit, sources)

    async def _parent_diff(
        self, document_id: UUID, requests: list[dict[str, str | None]]
    ) -> str | None:
        """The unified diff of the parent's rendered markdown that a `parent_changed`
        request asks about; None when no open request has that reason."""
        if not any(r["reason"] == "parent_changed" for r in requests):
            return None
        doc = await self._service.document_view(document_id)
        assert doc.document.parent_id is not None  # only a child has such a request
        parent = (await self._service.document_view(doc.document.parent_id)).document
        old, new = await self._service.parent_diff_revisions(document_id)

        def lines(rev: RevisionRow) -> list[str]:
            stored = StoredContent.model_validate(rev.content)
            return render_markdown(self._declaration, parent.title, stored).splitlines()

        name = parent.doc_type.upper()
        return "\n".join(
            difflib.unified_diff(
                lines(old),
                lines(new),
                fromfile=f"{name} revision {old.seq}",
                tofile=f"{name} revision {new.seq}",
                lineterm="",
            )
        )

    async def _realizes_line(self, document_id: UUID, component: str | None) -> list[str]:
        """The design 1 line that gives the `realizes` ids of the TDD's item of `component`
        (design-review-loop §7), or none when that item realizes nothing."""
        parent = await self._service.parent_content(document_id)
        item = next(
            (
                c
                for c in (parent.structured.get("components", ()) if parent else ())
                if c.get("id") == component
            ),
            {},
        )
        if not (ids := listed(item.get("realizes"))):
            return []
        line = f"The TDD's item {component} realizes: {', '.join(map(str, ids))}."
        return [f"\n\n{line} Copy these ids into Design Summary realizes."]

    async def _parent_items(self, document_id: UUID) -> str:
        """`parent_items_part` with the open items that the document raised on its parent."""
        routed = await self._service.raised_on_parent(document_id)
        messages = await self._service.thread_messages(routed[0].document_id) if routed else []
        return parent_items_part(_json(_items(routed, messages, set())))

    async def _parent_markdown(self, doc: DocumentRow) -> str | None:
        """What the document reads of its ancestors, with block markers: the parent's latest
        ratified revision, then each higher ancestor under a heading that names its type, as
        the ratification below pins it; None for a document without a ratified parent."""
        return "\n\n".join(await self._ancestor_markdowns(doc)) or None

    async def _ancestor_markdowns(
        self, doc: DocumentRow, full: Collection[str] | None = None
    ) -> list[str]:
        """The parts of `_parent_markdown`, parent first; with `full`, a block not in it is
        an outline line."""
        ancestors = await self._service.ancestors(doc.id)
        parts = []
        for index, (type_id, content) in enumerate(ancestors.items()):
            assert doc.parent_id is not None  # only a document with a parent reads one
            doc = (await self._service.document_view(doc.parent_id)).document
            markdown = render_markdown(self._declaration, doc.title, content, full=full)
            label = "parent" if index == 1 else "grandparent"
            parts.append(
                markdown
                if index == 0
                else f"## The {type_id.upper()}, the parent's {label}\n\n{markdown}"
            )
        return parts

    async def _attempts(
        self,
        run: RunRow,
        first_prompt: _First,
        submit: _Submit,
        sources: _Sources | None = None,
        web: WebScope | None = None,
        extra_tools: Sequence[EngineTool] = (),
    ) -> RunRow:
        """The repair loop of every verb (journey §2): up to the verb's `max_attempts` turns
        (None: until a turn passes) in one session, the reason or the findings of a failed turn
        sent back; after a turn that loses its session (an API refusal) the next attempt runs
        in a new session; see `run_prd_draft`. The turns stop at the verb's `time_cap_seconds`,
        which fails the run. With read tools in `sources` the session gets them. With `web` the
        usage holds the sessions' `web_calls`, on a failed run too."""
        tools = () if sources is None else sources.tools()
        limits = limits_for(self._limits, run.verb)
        time_cap = limits.time_cap_seconds
        if sources is not None and sources.items is not None:  # every design-stream run
            extra_tools = (*extra_tools, sources.items.tool())
        tools = (*tools, *extra_tools)
        record = prompt_record()  # opened by `start_*`; the live dict, so later reads land in it
        usage: dict[str, object] = {"prompts": record}
        attempt = 0
        reason = ""
        try:
            prompt, verb = await first_prompt()
            first = prompt
            record.update(verb.prompts)

            async def open_session(session_id: str) -> AgentSession:
                return await self._engine.open_session(
                    session_id=session_id,
                    system_prompt=ste_system() + "\n\n" + verb.system,
                    output_schema=verb.schema,
                    tools=tools,
                    verb=run.verb,
                    web=web,
                )

            session = await open_session(str(run.id))
            earlier_calls: list[str] = []  # the web calls of sessions that were lost
            lost = False  # the last turn lost its session (an API refusal)
            cap = asyncio.timeout(time_cap)
            try:
                async with cap:
                    for attempt in _attempts(limits.max_attempts):
                        if lost:  # opened only when an attempt follows; `finally` closes once
                            fresh = await open_session(str(uuid4()))
                            await session.close()
                            session, lost = fresh, False
                        turn = await session.turn(prompt)
                        _add_usage(usage, turn.usage)
                        if web is not None:  # every query and URL is recorded with the run
                            usage["web_calls"] = earlier_calls + await session.web_calls()
                        if not turn.ok or turn.structured_output is None:
                            reason = turn.reason or "no structured output"
                            _log_failed_turn(run, attempt, "no-output", reason)
                            _record_attempt(usage, attempt, "no-output", reason=reason)
                            if turn.session_lost:  # e.g. an API refusal: the session cannot go on
                                lost = True
                                if web is not None:
                                    earlier_calls += await session.web_calls()
                            # The model may have lost its task: send the whole input again.
                            prompt = verb.retry(reason) + "\n\n" + first
                            continue
                        try:
                            await submit(turn.structured_output, attempt, usage, session)
                        except (ChecksFailed, UnknownBlock, IllegalOp) as exc:
                            findings = _findings(exc)
                            reason = (
                                f"The {run.verb} failed after {attempt} attempts. Last problem: "
                                + ("; ".join(f.message for f in findings[:3]))
                            )
                            _log_failed_turn(
                                run, attempt, "checks-failed", ", ".join(f.code for f in findings)
                            )
                            _record_attempt(usage, attempt, "checks-failed", findings=findings)
                            prompt = verb.repair(findings)
                            continue
                        done = await self._service.get_run(run.id)
                        _log_outcome(done)
                        return done
            except TimeoutError:
                if not cap.expired():
                    raise
                reason = f"The {run.verb} stopped at its time cap of {time_cap:g} seconds"
                _log_failed_turn(run, attempt, "time-cap", reason)
                if web is not None:  # the calls of the turn that the cap stopped
                    # A lost session's calls are already in `earlier_calls`.
                    usage["web_calls"] = earlier_calls + ([] if lost else await session.web_calls())
            finally:
                await session.close()
        except Exception as exc:  # noqa: BLE001 - any error fails the run; _fail logs it
            return await self._fail(run, f"{type(exc).__name__}: {exc}", attempt, usage, exc)
        return await self._fail(run, reason, attempt, usage)

    def _schedule(self, work: Coroutine[object, object, RunRow]) -> None:
        """Run `work` in the background, holding its task until it ends."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_log_escaped)

    async def wait_idle(self) -> None:
        """Wait until every run this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # `gather` of finished tasks does not yield; without this a task that ended
            # but has not left the set yet would spin here, as its discard callback runs
            # only when the loop gets a turn.
            await asyncio.sleep(0)

    async def _fail(
        self,
        run: RunRow,
        reason: str,
        attempts: int,
        usage: dict[str, object],
        error: Exception | None = None,
    ) -> RunRow:
        """Record the failure. `error` is the unexpected exception, if any; it is logged
        only when this run was still running, because a run that already ended elsewhere
        (failed at restart) makes the submit raise as expected."""
        try:
            done = await self._service.fail_run(run.id, reason, attempts, usage)
        except ValueError:
            # Already ended elsewhere (failed at restart): that record stands.
            logger.warning(
                "%s run %s of document %s already ended", run.verb, run.id, run.document_id
            )
            return await self._service.get_run(run.id)
        if error is not None:
            logger.error(
                "%s run %s of document %s error", run.verb, run.id, run.document_id, exc_info=error
            )
        _log_outcome(done)
        return done


def _today() -> str:
    """Today's date, `YYYY-MM-DD`, for a describe run's `as_of` (tests replace it)."""
    return date.today().isoformat()


def _add_usage(total: dict[str, object], usage: dict[str, object]) -> None:
    """Add each numeric value of `usage` to `total`, key by key."""
    for key, value in usage.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            current = total.get(key, 0)
            assert isinstance(current, int | float)
            total[key] = current + value


#: Caps on what `attempt_log` keeps of one failed attempt.
_LOG_FINDINGS, _LOG_CHARS = 20, 300


def _record_attempt(
    usage: dict[str, object],
    attempt: int,
    outcome: str,
    *,
    reason: str | None = None,
    findings: Sequence[DocFinding] = (),
) -> None:
    """Add one failed attempt to the run's `usage["attempt_log"]`, so that a failed or a
    repaired run can be read later: its number, its outcome and its findings (or, for a
    turn with no usable output, the reason), each message cut to `_LOG_CHARS`."""
    entry: dict[str, object] = {"attempt": attempt, "outcome": outcome}
    if reason is not None:
        entry["reason"] = reason[:_LOG_CHARS]
    if findings:
        entry["findings"] = [
            {
                "code": f.code,
                **{
                    k: None if v is None else str(v)[:_LOG_CHARS]
                    for k, v in (("section", f.section), ("item", f.item), ("field", f.field))
                },
                "message": f.message[:_LOG_CHARS],
            }
            for f in findings[:_LOG_FINDINGS]
        ]
    log = usage.setdefault("attempt_log", [])
    assert isinstance(log, list)
    log.append(entry)


def _findings(exc: ChecksFailed | UnknownBlock | IllegalOp) -> list[DocFinding]:
    """What goes back to the agent: the checks' findings, or the change that has no place
    as one finding."""
    if isinstance(exc, ChecksFailed):
        return exc.findings
    code = "change-unknown-block" if isinstance(exc, UnknownBlock) else "change-illegal"
    return [DocFinding(code=code, section=None, item=None, field=None, message=str(exc))]


def _suggestions(
    output: Mapping[str, object],
) -> tuple[list[tuple[str, Sequence[Mapping[str, object]]]], list[ReviewItem]]:
    """A revise-shaped output's suggestions (reason, changes) and review items."""
    suggestions = output["suggestions"]
    items = output["review_items"]
    assert isinstance(suggestions, list) and isinstance(items, list)  # the schema's shape
    return (
        [(s["reason"], s["changes"]) for s in suggestions],
        [ReviewItem.model_validate(i) for i in items],
    )


def _items(
    threads: Sequence[ThreadRow],
    messages: Sequence[ThreadMessageRow],
    changed: set[UUID],
    *,
    short: bool = False,
) -> list[dict[str, object]]:
    """Every item as data for the revise and review prompts (`revise.md` and `review.md`
    explain the fields). With `short`, a closed item keeps its id, state, block and its first
    message cut to 200 characters (the size rule)."""
    items: list[dict[str, object]] = []
    for t in threads:
        own = [{"author": m.author, "body": m.body} for m in messages if m.thread_id == t.id]
        if short and t.state != "open":
            items.append(
                {
                    "id": str(t.id),
                    "state": t.state,
                    "block": t.block_id,
                    "messages": [{**m, "body": m["body"][:200]} for m in own[:1]],
                }
            )
            continue
        items.append(
            {
                "id": str(t.id),
                "kind": t.kind,
                "rating": t.severity,
                "class": t.class_,
                "block": t.block_id,
                "state": t.state,
                "state_reason": t.state_reason,
                "reopened_at": None if t.reopened_at is None else t.reopened_at.isoformat(),
                "reopened_reason": t.reopened_reason,
                "block_changed": t.id in changed,
                "messages": own,
            }
        )
    return items


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _log_outcome(run: RunRow) -> None:
    logger.info(
        "%s run %s of document %s ended: state=%s attempts=%s usage=%s reason=%s",
        run.verb,
        run.id,
        run.document_id,
        run.state,
        run.attempts,
        run.usage,
        run.reason,
    )


def _log_escaped(task: "asyncio.Task[RunRow]") -> None:
    """Log what a run could not record itself (the store failed while it
    recorded the failure), so no task error is lost."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("agent run task error", exc_info=exc)
