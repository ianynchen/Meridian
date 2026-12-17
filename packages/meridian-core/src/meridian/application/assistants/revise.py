"""The writing verbs of the agent runner (journey §2; tdd-decide-first; low-level-tdd): the
revise run, which is also the answer, detail, describe, options, design, design-details and
low-level-design run, with its prompt, its checks and the explanations of its questions.
"""

import asyncio
import itertools
import logging
import re
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Mapping,
    Sequence,
)
from dataclasses import replace
from typing import Literal
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import Limits, fit, size_for
from meridian.application.assistants.engine import (
    AgentSession,
)
from meridian.application.assistants.fix_loop import PENDING as FIX_PENDING
from meridian.application.assistants.groups import (
    Group,
    coherence_groups,
    groups_part,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.passes import _Passes
from meridian.application.assistants.prompts import (
    revise_prompt,
    systems_part,
)
from meridian.application.assistants.sessions import (
    DESCRIBE_SECTION,
    _coherence_findings,
    _items,
    _json,
    _named,
    _Sessions,
    _Sources,
    _suggestions,
    _tool_limit_item,
    _Verb,
)
from meridian.application.assistants.sources import check_evidence
from meridian.application.authoring import (
    CALLS_CLASS,
    FIX_VERB,
    RESEARCH_SECTION,
    ChecksFailed,
    parent_covers,
    render_markdown,
)
from meridian.application.authoring.render import quotable_texts
from meridian.application.authoring.service import (
    AuthoringService,
    listed,
    op_anchor,
    quoted,
)
from meridian.application.docmodel import (
    ItemGraph,
    check_against_parent,
    check_document,
    choice_section,
    flow_coverage,
    item_graph,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.dependencies import check_across_components
from meridian.application.docmodel.evidence import evidence_in
from meridian.application.docmodel.integration import INTEGRATION_CODES, check_integration
from meridian.application.docmodel.placement import has_placement
from meridian.application.identity import agent
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import (
    DocumentRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.application.sweep import DecisionSweep
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    DocumentType,
    Normalization,
    ReviewItem,
    Section,
)

logger = logging.getLogger(__name__)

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
_CLARIFICATIONS = "clarifications"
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
        "design-summary",  # `proven_elsewhere`: an AC that no scenario of this component proves
        "integration-scenarios",
        "nfr-conformance",
        "risks",
        "architecture-delta",
    ),
    "plan": ("work-orders", _CLARIFICATIONS),  # and the Plan Summary, its gate section
    FIX_VERB: (
        "work-orders",
        _CLARIFICATIONS,
    ),  # the fix of a plan review's blocking findings (plan §5.5)
}
#: The type whose plan run asks the owner nothing (integration plan spec, "The run").
_INTEGRATION_PLAN = "integration-plan"
#: The sections a plan run (and its fix) on an integration plan changes, besides the
#: Integration Summary, its gate section.
_INTEGRATION_SECTIONS = ("system-scenarios", "integration-work-orders")
#: The Design Summary field that lists the ACs that no scenario of the component can prove.
_PROVEN_ELSEWHERE = "proven_elsewhere"
#: The section whose item ends the design rounds: the design is drafted.
_SCENARIOS_SECTION = "integration-scenarios"
#: The ancestor sections an answer run sees in full: every answer checks them (spec §1 rule 4).
_ALWAYS_FULL = ("non-goals", "constraints-assumptions", "nfrs", "feature-nfrs")
#: An option line of a design question: "- **A. In the run table.**" or "- A. In the run table."
_OPTION = re.compile(r"^[\s>]*(?:[-*]\s*)?(?:\*\*)?([A-E])\.(?:\*\*)?\s")


def option_texts(text: str) -> dict[str, str]:
    """Letter -> the option's text, markup kept: from its line to the next option or to the
    recommendation. shortcut: one note with two questions merges their options by letter;
    split the note when a trial shows it."""
    options: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        if match := _OPTION.match(line):
            current = options.setdefault(match.group(1), [])
        elif line.lstrip("*> ").startswith("Recommendation"):
            current = None
        if current is not None:
            current.append(line)
    return {letter: "\n".join(lines) for letter, lines in options.items()}


def options_without_conflicts(text: str) -> list[str]:
    """The letters of the options of a design question that name no conflicts (research.md
    §17): each option of a question with two or more options says 'Conflicts:'."""
    options = option_texts(text)
    if len(options) < 2:
        return []
    return [letter for letter, body in options.items() if "Conflicts:" not in body]


_LEADING_LETTER = re.compile(r"^[A-E]\.\s*")


def _plain(text: str) -> str:
    """An option's or a reply line's words: no `*`, no leading `>`/`-`, no leading letter,
    one space between words, lower case."""
    flat = " ".join(text.replace("*", "").split()).lstrip("> -")
    return _LEADING_LETTER.sub("", flat).casefold()


def chosen_options(question: str, reply: str) -> list[str]:
    """The letters the reply names, in the order of the options. The portal sends one
    "<letter>: <answer>" line per picked choice (explain.md), so a line that starts with the
    letter (then `.`, `:`, `)` or the line end) is the main path. Fallback: a line that equals
    an option's first line or its whole text. `[]` when the question has fewer than two options."""
    options = option_texts(question)
    if len(options) < 2:
        return []
    plain = {
        letter: {_plain(body), _plain(body.splitlines()[0])} for letter, body in options.items()
    }
    chosen: set[str] = set()
    for line in (raw.strip() for raw in reply.splitlines()):
        for letter in options:
            if re.match(rf"{letter}(?:[.:)]|$)", line, re.IGNORECASE) or (
                line and _plain(line) in plain[letter]
            ):
                chosen.add(letter)
    return [letter for letter in options if letter in chosen]


def conflicts_text(option: str) -> str | None:
    """The text after `Conflicts:` in an option, stripped; None when it has none."""
    _, found, rest = option.partition("Conflicts:")
    return " ".join(rest.split()) if found else None


#: An item id in a "Conflicts:" text, for example REQ-PRI-003 or CON-ACME-01.
_ITEM_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")


def _block_place(stored: StoredContent, block_id: str) -> tuple[str, str | None]:
    """(section, item) of block `block_id`: the item id (`#<index>` with no id) of a
    structured item, None for a narrative block or a section header."""
    for section, entries in stored.structured.items():
        for position, entry in enumerate(entries, 1):
            if entry.get("block_id") == block_id:
                return section, str(entry.get("id") or f"#{position}")
    for section, blocks in stored.narrative.items():
        if any(block.block_id == block_id for block in blocks):
            return section, None
    return next(s for s, header in stored.section_headers.items() if header == block_id), None


def _bare_options(items: Sequence[ReviewItem], calls: ReviewItem | None) -> list[DocFinding]:
    """A finding for each question of a design round whose options do not name their
    conflicts (`options_without_conflicts`): the run's own questions, not a routed item
    and not the list "The agent's calls"."""
    found = []
    for item in items:
        if item.kind != "question" or item.parent_item is not None or item is calls:
            continue
        if not (letters := options_without_conflicts(item.note)):
            continue
        title = next((line for line in item.note.splitlines() if line.strip()), "")[:80]
        many = len(letters) > 1
        found.append(
            DocFinding(
                code="option-conflicts",
                section=item.section,
                item=item.item,
                field="note",
                message=f"The question {title!r}: option{'s' if many else ''}"
                f" {', '.join(letters)} {'have' if many else 'has'} no 'Conflicts:'. Name each"
                " requirement,"
                " NFR, recorded decision, owner rule or rule of the current code (for example"
                " a table rule of a migration) that the option breaks, with its id or cite, or"
                " write 'Conflicts: none found'",
            )
        )
    return found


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
#: The checks of a plan run (plan §4, plan-clarifications §5): one suggestion; an output
#: with a suggestion, a question or a finding on the low-level TDD; an item on the plan is
#: a question item with its home. Code drops the suggestion of an output that asks.
_PLAN_ONE = DocFinding(
    code="plan-one",
    section=None,
    item=None,
    field=None,
    message="A plan run makes one suggestion: put the Plan Summary and every work order in it",
)
_PLAN_EMPTY = DocFinding(
    code="plan-empty",
    section=None,
    item=None,
    field=None,
    message="A plan run has no suggestion and no item: write the plan, ask your questions,"
    " or raise with parent_item the findings that say why the low-level TDD cannot be cut",
)
_PLAN_MIXED = DocFinding(
    code="plan-asks",
    section=None,
    item=None,
    field=None,
    message="An item on the plan is a question item: raise each gap as a question with its"
    ' Home line, or put it on the list "The agent\'s calls". Do not drop a gap to write the'
    " plan. Raise a fault of the design with parent_item",
)
#: The line of a plan question that proposes the home of its answer (plan-clarifications §3).
_HOME = re.compile(r"^[\s*_>`-]*Home:[\s*_`]*(design|plan)\b", re.IGNORECASE | re.MULTILINE)
_PLAN_ASKS = DocFinding(
    code="plan-asks",
    section=None,
    item=None,
    field=None,
    message="A plan-fix run raises no item on the plan: raise a missing fact as a finding on"
    " the low-level TDD with parent_item",
)
#: The one-suggestion check of a plan-fix run (plan §5.5), in its words.
_FIX_ONE_SUGGESTION = _PLAN_ONE.model_copy(
    update={"message": "A plan-fix run makes one suggestion: put every change in it"}
)
#: The result line of a plan run that asked.
_PLAN_WAITS = (
    "The plan is not written: the planner has questions. Answer and accept each question,"
    " and accept the list of the agent's calls. Then write the plan again."
)
#: The checks of a plan run on an integration plan: it asks the owner nothing, so an item on
#: the plan goes back; a question or a gap is a finding on the TDD.
_INTEGRATION_ASKS = _PLAN_ASKS.model_copy(
    update={
        "message": "An integration plan run asks the owner nothing and raises no item on the"
        " plan: raise a question, a gap or a fault of the design as a finding on the TDD with"
        " parent_item"
    }
)
_INTEGRATION_ONE = _PLAN_ONE.model_copy(
    update={
        "message": "An integration plan run makes one suggestion: put the Integration Summary,"
        " every system scenario and every integration work order in it"
    }
)
_INTEGRATION_EMPTY = _PLAN_EMPTY.model_copy(
    update={
        "message": "An integration plan run has no suggestion and no item: write the plan, or"
        " raise with parent_item the findings on the TDD that say why it cannot be written"
    }
)
#: The result line of an integration plan run that raised only findings on the TDD.
_INTEGRATION_NOT_WRITTEN = (
    "The integration plan is not written: the TDD lacks what a work order needs. The run"
    " raised its findings on the TDD. Close them there, then write the plan again."
)
#: The result line of a plan run that raised only findings on the low-level TDD.
_PLAN_NOT_WRITTEN = (
    "The plan is not written: the low-level TDD lacks what a work order needs. The run"
    " raised its findings on the low-level TDD. Close them there, then write the plan again."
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
_COMP_ID = re.compile(r"\bCOMP-[A-Z][A-Z0-9]{1,7}-\d{2,}\b")  # the width or more (MERIDIAN-124)
#: The section a design-details run's finding is on; its item ends the details.
_DELTA_SECTION = "architecture-delta"
#: The section whose item ends phase details 1.
_AREAS_SECTION = "cross-cutting-concerns"
#: The section whose item a design run needs none of, and a design-details run needs one of.
_SUMMARY_SECTION = "design-summary"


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


def _details_phase(
    structured: Mapping[str, Sequence[Mapping[str, object]]],
) -> Literal["details-1", "details-2"] | None:
    """The phase of a design-details run, from the document state (design-review-loop §2):
    "details-1" while Cross-cutting Concerns has no item, "details-2" while Architecture
    Delta has no item, else None (the details are drafted)."""
    if not structured.get(_AREAS_SECTION):
        return "details-1"
    return None if structured.get(_DELTA_SECTION) else "details-2"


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


#: The note of an answer run that made no suggestion and raised no item (MERIDIAN-99).
_NO_CHANGE = (
    "No change: this answer run found nothing to change for the reply. If the document"
    " already says it, accept the item. Otherwise reply again with the change spelled out."
)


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
    if verb not in ("low-level-design-1", "low-level-design-2"):
        return findings
    # In design 2 too: it can replace the Design Summary item (for `proven_elsewhere`), and
    # each coverage rule of the scenarios reads `realizes` from it.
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
    if verb == "low-level-design-2":
        return findings + _design_2_missing(after, parent, ours, named, acs)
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
    # An FR whose every AC the document gives as proven elsewhere needs no scenario here.
    elsewhere = {
        str(entry.get("criterion"))
        for item in after.get(_SUMMARY_SECTION, ())
        for entry in listed(item.get(_PROVEN_ELSEWHERE))
        if isinstance(entry, Mapping)
    }
    exempt = {
        fr for fr in fr_of.values() if all(ac in elsewhere for ac, of in fr_of.items() if of == fr)
    }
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
        if fr not in exempt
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
    elif doc_type.id == _INTEGRATION_PLAN and verb in ("plan", FIX_VERB):
        own = _INTEGRATION_SECTIONS
    else:
        own = _VERB_SECTIONS[verb]
    return [s for s in doc_type.sections if s.id in own or s.role == "gate"]


class _ReviseRuns:
    """The revise run and what only it reads and checks: an object that the runner holds.

    `sweep` reads the decisions of Binnacle (None: none); `limits` are the limits of each verb;
    `prompt_chars` is the prompt budget (None: no limit); with `explain_pass`, the questions of
    a round get explanations; `systems_text` gives the Systems list that a run on a type that
    names its system gets (None: no list). Concurrency: it keeps no state of a run.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        sessions: _Sessions,
        passes: _Passes,
        sweep: DecisionSweep | None,
        limits: Mapping[str, Limits],
        prompt_chars: int | None,
        explain_pass: bool,
        systems_text: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        self._systems_text = systems_text
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._passes = passes
        self._sweep = sweep
        self._limits = limits
        self._prompt_chars = prompt_chars
        self._explain_pass = explain_pass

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
        search of `_Sessions.open_web` and records its calls.

        An answer run (`run.item_id`) sees a slice (`_answer_prompt`) and has `read_items`
        (`items`, or the one in `sources`); a replace or delete of a block it has not seen in
        full goes back as `answer-unseen`.

        A fix run (`fix`, the stale blocks of consistency run `pass_run`) may only replace a
        block of `fix` (else `consistency-outside`), makes one suggestion (else
        `consistency-one-suggestion`) and raises no item of its own (else
        `consistency-item`); its usage records `consistency_fix`."""
        rounds = run.verb in ("design", "low-level-design")
        web = self._sessions.open_web(run.verb) if rounds else None
        phase = "rounds"  # of a design round: `first_prompt` sets it, `submit` reads it
        full: frozenset[str] = frozenset()  # of an answer run: `first_prompt` sets it
        item_ids: dict[str, str] = {}  # of an answer run: block id -> item id
        coherence = False  # a writing run on a document with groups: `first_prompt` sets it
        decision_group: Group | None = None  # of a round: the group of every Design Decision
        reads = items if items is not None else None if sources is None else sources.items
        integration = False  # a plan run on an integration plan: `first_prompt` sets it

        async def first_prompt() -> tuple[str, _Verb]:
            nonlocal phase, full, item_ids, coherence, decision_group, integration
            view = await self._service.document_view(run.document_id)
            integration = view.document.doc_type == _INTEGRATION_PLAN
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
            doc_type = self._declaration.document_type(view.document.doc_type)
            if self._systems_text is not None and has_placement(doc_type):
                tail.append("\n\n" + systems_part(await self._systems_text()))
            if run.verb == "low-level-design":
                tail.append("\n\n" + await self._sessions.parent_items(run.document_id))
            settled = _settled(run.verb, doc_type, stored)
            # an open advisory research question waits for the owner and is not the round's
            # frontier: it holds no round, and the round's list of open questions leaves it out
            # (research trial of 2026-12-02)
            research = stored.section_headers.get(RESEARCH_SECTION)
            threads = [
                t
                for t in await self._service.threads(run.document_id)
                if t.block_id not in settled
                and not (t.block_id == research and t.state == "open" and t.severity == "advisory")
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
            if (
                run.verb == "plan"
                and not integration
                and (answers := await self._plan_answers(run.document_id))
            ):
                tail.append(
                    "\n\nAnswered questions, with the list of your calls that the owner kept"
                    " (write each answer and each kept call as an item of Clarifications; the"
                    " label of the item starts with the ref):\n"
                    + "\n".join(f"- {ref}:\n  " + "\n  ".join(texts) for ref, texts in answers)
                )
            fixed = [revise_prompt("", "", "", "", ""), *tail]  # the template and every later part
            if run.item_id is not None:
                prompt, full, graph = await self._answer_prompt(
                    run.item_id, view.document, stored, _json(waiting), note, fixed
                )
                item_ids = {block: item for item, block in graph.ids.items()}
            else:
                document = render_markdown(self._declaration, view.document.title, stored)
                shown_items, parent = await self._sessions.fit_first(
                    view.document,
                    stored,
                    [document, _json(waiting), note, *fixed],
                    f"run {run.id}",
                    verb=run.verb,
                )
                prompt = revise_prompt(document, shown_items, _json(waiting), note, parent)
            prompt += "".join(tail)
            verb = "design" if rounds else "revise"
            return prompt, self._sessions.verb(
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
            elif run.verb in ("plan", FIX_VERB):
                fixes = run.verb == FIX_VERB
                if len(suggestions) > 1:
                    one = _INTEGRATION_ONE if integration else _PLAN_ONE
                    raise ChecksFailed([_FIX_ONE_SUGGESTION if fixes else one])
                if not suggestions and not items and not fixes:  # a fix can find no fault
                    found.append(_INTEGRATION_EMPTY if integration else _PLAN_EMPTY)
                local = [item for item in items if item.parent_item is None]
                if fixes:
                    found += [_PLAN_ASKS] if local else []
                elif integration:  # no owner question on this type
                    found += [_INTEGRATION_ASKS] if local else []
                else:
                    calls = _calls_item(items)
                    if any(i.kind != "question" for i in local):
                        found.append(_PLAN_MIXED)
                    elif local:
                        # An output that asks: the plan is written after the answers. A
                        # refusal made the planner drop its questions (trial, 2026-12-01).
                        suggestions = []
                    found += [
                        DocFinding(
                            code="plan-home",
                            section=i.section,
                            item=i.item,
                            field="note",
                            message="end the question with the line `Home: design` (the"
                            " answer matters to another component, an operator or a later"
                            " plan) or `Home: plan` (it matters only to the coder). Keep the"
                            " question: do not drop it to write the plan",
                        )
                        for i in local
                        if i.kind == "question" and i is not calls and not _HOME.search(i.note)
                    ]
                    found += await self._plan_unrecorded(run.document_id, suggestions)
                found += await self._check_scope(run.document_id, run.verb, suggestions)
                found += await self._plan_gaps(run.document_id, suggestions)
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
            if rounds and phase == "rounds":  # each option says what it breaks first
                found += _bare_options(items, calls)
            if fix is not None:
                assert pass_run is not None  # `start_fix` gives both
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
                    saved = await self._service.suggestion_findings(
                        run.document_id, suggestions, agent()
                    )
                    if run.verb in ("plan", FIX_VERB):  # `_plan_gaps` named each of them
                        named = {"work-order-cycle-across", *INTEGRATION_CODES}
                        saved = [f for f in saved if f.code not in named]
                    found += saved
                raise ChecksFailed(found)
            if run.item_id is not None:  # what the chosen option breaks (research.md §18)
                latest = (await self._service.document_view(run.document_id)).latest_revision
                assert latest is not None  # the run lock keeps the revision
                items += await self._chosen_conflicts(
                    run, StoredContent.model_validate(latest.content)
                )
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
                op_anchor(i)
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
            if run.verb == "plan" and calls is not None:  # the store marks the list
                usage["result"] = _PLAN_WAITS
                stored_rows = await self._service.submit_round(
                    run.document_id,
                    suggestions,
                    items,
                    [],
                    [],
                    agent(),
                    run_id=run.id,
                    attempts=attempt,
                    usage=usage,
                    calls=calls,
                )
            elif rounds:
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
                if run.verb == "plan" and not suggestions:  # the page must say why (plan §4)
                    waits = any(i.parent_item is None for i in items)
                    usage["result"] = (
                        _INTEGRATION_NOT_WRITTEN
                        if integration
                        else _PLAN_WAITS
                        if waits
                        else _PLAN_NOT_WRITTEN
                    )
                if run.verb == FIX_VERB and not suggestions:
                    usage["result"] = "The fix run changed nothing."
                if run.verb == FIX_VERB and suggestions:  # the loop applies it and reviews
                    usage[FIX_PENDING] = {"state": "running"}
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
        # As the review's: the run's cap starts in `_Sessions.attempts`, a little later.
        deadline = None if time_cap is None else asyncio.get_running_loop().time() + time_cap
        extra = () if items is None else (items.tool(),)  # `sources` adds its own
        return await self._sessions.attempts(run, first_prompt, submit, sources, web, extra)

    async def _chosen_conflicts(self, run: RunRow, stored: StoredContent) -> list[ReviewItem]:
        """The blocking conflict items of answer run `run` (research.md §18), on `stored`, the
        latest revision. For each option of the question that the latest human reply chooses
        (`chosen_options`) and whose "Conflicts:" is not "none found": one item on each id it
        names that this document holds (local) or an ancestor holds (`parent_item`); with no
        such id, one local item on the question's block. An item whose note is the first
        message of an open thread where it lands is left out. It never raises: the answer is
        never refused for it, so a failure is logged and gives none."""
        try:
            if run.item_id is None:
                return []
            thread = await self._service.thread(run.item_id)
            messages = [
                m
                for m in await self._service.thread_messages(run.document_id)
                if m.thread_id == thread.id
            ]
            replies = [m for m in messages if m.author.startswith("human:")]
            if thread.kind != "question" or not messages or not replies:
                return []
            question, reply = messages[0].body, replies[-1]
            user = reply.author.partition(":")[2]
            options = option_texts(question)
            first = next((line for line in question.splitlines() if line.strip()), "")
            bold = re.search(r"\*\*(.+?)\*\*", first)
            title = bold.group(1).strip() if bold else first.strip(" >*")
            section, item = _block_place(stored, thread.block_id)
            own = {
                str(entry.get("id")): s
                for s, entries in stored.structured.items()
                for entry in entries
            }
            homes = await self._service.ancestor_item_homes(run.document_id)
            opened: dict[UUID, set[str]] = {}  # where an item lands -> its open first messages
            for doc_id in {run.document_id, *homes.values()}:
                firsts: dict[UUID, str] = {}
                for m in await self._service.thread_messages(doc_id):
                    firsts.setdefault(m.thread_id, m.body)
                opened[doc_id] = {
                    firsts.get(t.id, "")
                    for t in await self._service.threads(doc_id)
                    if t.state == "open"
                }
            raised: list[ReviewItem] = []
            for letter in chosen_options(question, reply.body):
                text = conflicts_text(options[letter])
                if text is None or re.match(r"none\b", text, re.IGNORECASE):
                    continue
                said = (
                    f'{user} chose option {letter} of "{title}" ({item or section}), which names'
                    f" this conflict: {text.rstrip('.')}."
                )
                ids = [i for i in dict.fromkeys(_ITEM_ID.findall(text)) if i in own or i in homes]
                for target in ids or [None]:
                    change = (
                        f"Change {target} so that it agrees with the choice"
                        if target
                        else "Change the design or the code rule"
                    )
                    note = f"{said} {change}, or ask {user} to choose again."
                    local = target is None or target in own
                    if note in opened[run.document_id if local else homes[str(target)]]:
                        continue
                    raised.append(
                        ReviewItem.model_validate(
                            {
                                "kind": self._declaration.classed_kind,
                                "rating": "blocking",
                                "class": "conflict",
                                # a routed item keeps the question's place as its child place
                                "section": own[target] if local and target else section,
                                "item": target if local and target else item,
                                "parent_item": None if local else target,
                                "note": note,
                            }
                        )
                    )
            return raised
        except Exception:
            logger.exception("run %s: the chosen option's conflicts were not raised", run.id)
            return []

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
        the latest revision, as a review's items are (`_Passes.explain_pass_on`). It never
        raises: the run is stored, so a failure loses only the explanations."""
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
        await self._passes.explain_pass_on(
            run,
            [a.model_dump(by_alias=True) for a, _ in found],
            range(len(found)),
            [t for _, t in found],
            stored,
            list(ancestors.values()),
            texts,
            deadline,
        )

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
        wide = await self._sessions.ancestor_markdowns(doc, named | always)
        narrow = await self._sessions.ancestor_markdowns(doc, named)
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
        # an answer run is a `revise` run
        texts, fits = fit(
            parts, size_for(self._limits, "revise", "prompt_chars", self._prompt_chars)
        )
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

    async def _plan_answers(self, document_id: UUID) -> list[tuple[str, list[str]]]:
        """(ref, the texts of its messages, oldest first) of each question of the plan that
        the owner accepted, the list "The agent's calls" included. `ref` is the first 8
        characters of the item id."""
        messages = await self._service.thread_messages(document_id)
        return [
            (str(t.id)[:8], [f"{m.author}: {m.body}" for m in messages if m.thread_id == t.id])
            for t in await self._service.threads(document_id)
            if t.kind == "question" and t.state == "accepted"
        ]

    async def _plan_unrecorded(
        self,
        document_id: UUID,
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
    ) -> list[DocFinding]:
        """`plan-clarification-missing` for each accepted question of the plan that the
        plan's suggestion does not record: no new item of Clarifications has a label that
        starts with its ref (plan-clarifications §5). `[]` with no suggestion."""
        if not suggestions:
            return []
        labels = [
            str(item.get("label", ""))
            for _, changes in suggestions
            for c in changes
            if c.get("section") == _CLARIFICATIONS and isinstance(item := c.get("item"), Mapping)
        ]
        return [
            DocFinding(
                code="plan-clarification-missing",
                section=_CLARIFICATIONS,
                item=None,
                field=None,
                message=f"the owner accepted the question {ref}: write its answer as an item"
                f" of Clarifications whose label starts with {ref}",
            )
            for ref, _ in await self._plan_answers(document_id)
            if not any(label.startswith(ref) for label in labels)
        ]

    async def _plan_gaps(
        self,
        document_id: UUID,
        suggestions: list[tuple[str, Sequence[Mapping[str, object]]]],
    ) -> list[DocFinding]:
        """The coverage gaps of a plan run's suggestion (plan §5.1): the `COMPLETENESS_CODES`
        findings of the content after it, the ancestors' included (a flow or a scenario in
        no work order, a module or a data entity in no work order), and a cycle with the work
        orders of other plans, one the plan had before included. On an integration plan, also
        each failure of I4 to I7 (`check_integration`, on the ratified parts of its TDD). A
        save does not read them (a save refuses only a new failure), so without this only the
        Ratify gate would, after the run. `[]` with no suggestion."""
        if not suggestions:
            return []
        view = await self._service.document_view(document_id)
        assert view.latest_revision is not None  # the run lock keeps the revision
        stored = StoredContent.model_validate(view.latest_revision.content)
        changes = [c for _, cs in suggestions for c in cs]
        after = _content_after(self._declaration, stored, changes)[0].as_document_content()
        ancestors = await self._service.ancestors(document_id)
        doc = view.document
        if doc.doc_type == _INTEGRATION_PLAN and doc.parent_id is not None:
            parts, names = await self._service.ratified_parts(doc.parent_id)
        else:
            parts, names = await self._service.parts_for(document_id), {}
        return (
            [
                f
                for f in check_document(self._declaration, after)
                + check_against_parent(self._declaration, after, ancestors)
                if f.code in COMPLETENESS_CODES
            ]
            + check_across_components(self._declaration, after, ancestors, parts)
            + check_integration(self._declaration, after, ancestors, parts, names)
        )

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
