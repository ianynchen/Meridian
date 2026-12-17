"""What the entries and the shared run code both need to read a document's content and an answer's
items."""

import re
from collections.abc import Mapping, Sequence
from typing import NamedTuple

from meridian.application.authoring import RESEARCH_SECTION, ChecksFailed, research_refusal
from meridian.application.ports import ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentType, ReviewItem

#: The section a describe run changes, and the only one (high-level TDD §2). Every run on a
#: document of the `design` stream reads the sources (owner decision 6, 2026-11-18); this
#: section is the high-level TDD's, and only a type that has it gets the prompt sentences and
#: the tool-limit finding about it.
DESCRIBE_SECTION = "current-architecture"
#: An item of this section ends the design of a TDD, and design 1 of a low-level TDD.
SUMMARY_SECTION = "design-summary"
#: An item of this section ends the details of a TDD.
DELTA_SECTION = "architecture-delta"
NFR_SECTION = "nfr-conformance"
#: The section whose item ends the design of a low-level TDD.
SCENARIOS_SECTION = "integration-scenarios"
#: The Design Summary field that lists the ACs that no scenario of the component can prove.
PROVEN_ELSEWHERE = "proven_elsewhere"


def can_research(doc_type: DocumentType, state: str) -> bool:
    """Whether a `doc_type` document in `state` allows research, a run or a skip
    (research.md §4.3, `research_refusal`). The revision and the run lock are the caller's."""
    return research_refusal(doc_type, state) is None


def research_waits(
    doc_type: DocumentType, stored: StoredContent | None, threads: Sequence[ThreadRow]
) -> str | None:
    """Why the options run of a `doc_type` document with the content `stored` waits for its
    research (research.md §4.5), or None: the Research section is empty (no research and no
    skip), or a blocking question on that section is open. None for a type that research
    does not take."""
    if not can_research(doc_type, "draft"):  # the type rule; a ratified one has no options open
        return None
    if stored is None or not stored.structured.get(RESEARCH_SECTION):
        return "Run the research or skip it first: the next step rests on its claims"
    header = stored.section_headers.get(RESEARCH_SECTION)
    n = sum(
        t.kind == "question" and t.state == "open" and t.severity == "blocking"
        and t.block_id == header
        for t in threads
    )  # fmt: skip
    if n:
        return (
            f"The research has {n} open blocking question{'s' if n > 1 else ''}: answer"
            f" {'them' if n > 1 else 'it'} first"
        )
    return None


def after(
    structured: Mapping[str, Sequence[Mapping[str, object]]],
    changes: Sequence[Mapping[str, object]],
) -> dict[str, list[Mapping[str, object]]]:
    """The items of each section once `changes` apply, as far as the checks need them:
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


def content_after(
    declaration: Declaration,
    stored: StoredContent,
    changes: Sequence[Mapping[str, object]],
) -> tuple[StoredContent, set[str]]:
    """The content once `changes` apply, and the blocks that `changes` write. In the content
    after (`after`), a replaced item keeps its block id and id, and an inserted item gets a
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
    return stored.model_copy(update={"structured": after(stored.structured, structured)}), changed


def sections_after(
    declaration: Declaration,
    stored: StoredContent,
    changes: Sequence[Mapping[str, object]],
) -> dict[str, Sequence[Mapping[str, object]]]:
    """The items of every section once `changes` apply: a narrative section has one for each of
    its blocks. An item keeps its id, a new item has its label as its id (`content_after`; the
    flow coverage reads ids)."""
    blocks = {s: [{"block_id": b.block_id} for b in bs] for s, bs in stored.narrative.items()}
    structured = content_after(declaration, stored, changes)[0].structured
    return {**after(blocks, changes), **structured}


class Phase(NamedTuple):
    """The sections of one phase of a design action, besides the gate sections."""

    may_change: tuple[str, ...]
    #: These must have an item when the run ends (trial-drive fixes, Task 1), as each section of
    #: `may_change` that the declaration says is `required`. Empty for a round that asks.
    must_have: tuple[str, ...] = ()


def phase_missing(
    key: str,
    phase: Phase,
    doc_type: DocumentType,
    after: Mapping[str, Sequence[Mapping[str, object]]],
) -> list[DocFinding]:
    """The findings (`{key}-missing`) of a run in `phase` whose output leaves the document
    (`after`, from `sections_after`) without the sections of the phase: each section of
    `must_have` and each `required` section of the phase with no item (a narrative section: no
    block)."""
    need = [
        s
        for s in doc_type.sections
        if s.id in phase.must_have or (s.id in phase.may_change and s.required and s.role != "gate")
    ]
    return [
        DocFinding(
            code=f"{key}-missing",
            section=s.id,
            item=None,
            field=None,
            message=f"a {key} run writes {s.title}: it has no"
            f" {'block' if s.part == 'narrative' else 'item'}",
        )
        for s in need
        if not after.get(s.id)
    ]


def header_finding(section: str, note: str) -> ReviewItem:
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


#: The question item that lists the agent's calls (`low-level-design.md` step 6) starts with
#: these words, after Markdown marks and a label such as "Q4.".
CALLS_START = re.compile(r"[\s*#_>]*(?:Q\d+[.:)]?[\s*_]*)?the agent['’]s calls", re.IGNORECASE)
_CALLS_WORDS = re.compile(r"agent['’]s calls", re.IGNORECASE)


def calls_item(items: Sequence[ReviewItem]) -> ReviewItem | None:
    """The question item of `items` that is the list "The agent's calls", or None. Raises
    `ChecksFailed` (`low-level-calls`) for a question whose first line names the calls but
    does not start with them: the code marks the list by its start (`CALLS_CLASS`)."""
    questions = [i for i in items if i.kind == "question"]
    bad = [
        i
        for i in questions
        if _CALLS_WORDS.search(i.note.split("\n", 1)[0]) and not CALLS_START.match(i.note)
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
    return next((i for i in questions if CALLS_START.match(i.note)), None)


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
