"""The change list: ops over stored content, the first-draft build and the diff.

Spec §4: a first draft arrives as full content; every later round is a list of
ops naming block ids. Ops apply strictly in order against the evolving content,
Meridian mints every new id, header blocks, system-populated sections and the
`block_id` key are untouchable, a markdown payload with blank lines is applied
as a split, and a blank one is refused (deleting is what `delete` is for).
`addresses` carries the comment ids an op answers (spec §5). Pure functions;
nothing here does I/O.
"""

import copy
import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from meridian.domain.authoring.model import StoredContent, _normalize_value, mint_block_id
from meridian.domain.authoring.normalize import (
    MarkersTooDeep,
    normalize_markdown,
    split_paragraphs,
)
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    DocumentType,
    Normalization,
    ReviewItem,
    Section,
    format_id,
    id_regex,
    stem,
)
from meridian.domain.docmodel import Field as DocField
from meridian.domain.docmodel.content import NarrativeBlock

_FROZEN = ConfigDict(frozen=True, extra="forbid")
#: The label form an agent is told to use; the only label form read in text (FR-1.3a).
_NEW_LABEL: Final = r"NEW-\d+"


class UnknownBlock(ValueError):
    """An op named a block id the evolving content does not hold."""


class IllegalOp(ValueError):
    """An op the change list never allows."""


class LabelsInvalid(ValueError):
    """A first draft's labels do not resolve: a reference or review-item anchor names no
    label of its target section (`ref-unresolved`), or a label is used twice
    (`id-duplicate`). `findings` says where, in the terms `check_document` uses, so the
    caller can report them as findings the agent repairs."""

    def __init__(self, findings: tuple[DocFinding, ...]) -> None:
        super().__init__("; ".join(f"{f.code}: {f.message}" for f in findings))
        self.findings = findings


class ReplaceBlock(BaseModel):
    """New markdown for a narrative block, or the whole new field set of an item."""

    model_config = _FROZEN

    op: Literal["replace"] = "replace"
    block_id: str
    markdown: str | None = None
    fields: Mapping[str, object] | None = None
    addresses: tuple[str, ...] = ()


class InsertAfter(BaseModel):
    """A new block after `after`, or at the section start when `after` is None."""

    model_config = _FROZEN

    op: Literal["insert_after"] = "insert_after"
    section_id: str
    after: str | None = None
    markdown: str | None = None
    fields: Mapping[str, object] | None = None
    addresses: tuple[str, ...] = ()


class DeleteBlock(BaseModel):
    model_config = _FROZEN

    op: Literal["delete"] = "delete"
    block_id: str
    addresses: tuple[str, ...] = ()


ChangeOp = Annotated[ReplaceBlock | InsertAfter | DeleteBlock, Field(discriminator="op")]


class BlockChange(BaseModel):
    model_config = _FROZEN

    block_id: str
    section_id: str
    kind: Literal["added", "removed", "text_changed", "moved"]


class _Draft:
    """The mutable working copy the ops are applied to."""

    def __init__(
        self,
        base: StoredContent,
        author: str,
        declaration: Declaration,
        mint: Callable[[], str],
        by_code: bool = False,
    ):
        self.base = base
        self.author = author
        self.rules = declaration.normalization
        self.mint = mint
        self.headers = {base.document_header, *base.section_headers.values()}
        self.section_headers = dict(base.section_headers)
        # a section the declaration has and the stored content has no header for: a document
        # drafted under an older declaration gets the sections that a newer one adds
        self.declared = {
            section.id for section in declaration.document_type(base.document_type).sections
        }
        self.system_sections = {
            section.id
            for section in declaration.document_type(base.document_type).sections
            if section.populated_by != "agent" and not (by_code and section.populated_by == "code")
        }
        self.narrative = {s: list(blocks) for s, blocks in base.narrative.items()}
        self.structured = {s: [dict(i) for i in items] for s, items in base.structured.items()}

    def locate(
        self, index: int, block_id: str
    ) -> tuple[Literal["narrative", "structured"], str, int]:
        """Where a block lives; headers and system-section blocks are illegal targets,
        absent ids unknown."""
        if block_id in self.headers:
            raise IllegalOp(f"op {index}: header block {block_id!r} is immutable")
        for section, blocks in self.narrative.items():
            for position, block in enumerate(blocks):
                if block.block_id == block_id:
                    return "narrative", self.writable(index, section), position
        for section, items in self.structured.items():
            for position, item in enumerate(items):
                if item["block_id"] == block_id:
                    return "structured", self.writable(index, section), position
        raise UnknownBlock(f"op {index}: unknown block {block_id!r}")

    def writable(self, index: int, section: str) -> str:
        """`section`, unless the system populates it: no change list writes there."""
        if section in self.system_sections:
            raise IllegalOp(f"op {index}: section {section!r} is system-populated")
        return section

    def blocks(
        self, index: int, markdown: str, first_id: str | None, section: str, at: int
    ) -> list[NarrativeBlock]:
        """One block per paragraph, the first landing at index `at` of `section`;
        `first_id` (if any) goes to the first."""
        parts = split_paragraphs(markdown)
        if not parts:
            raise IllegalOp(f"op {index}: the markdown is blank; delete the block instead")
        return [
            NarrativeBlock(
                block_id=first_id if (offset == 0 and first_id is not None) else self.mint(),
                markdown=part,
                text=_block_text(
                    part, self.rules, section, at + offset + 1, first_id if offset == 0 else None
                ),
                authored_by=self.author,
            )
            for offset, part in enumerate(parts)
        ]

    def item(
        self, index: int, fields: Mapping[str, object], block_id: str, keep_id: object
    ) -> dict[str, object]:
        if "block_id" in fields:
            raise IllegalOp(f"op {index}: fields may not carry 'block_id'")
        item: dict[str, object] = {**fields, "block_id": block_id, "authored_by": self.author}
        if "id" not in fields and keep_id is not None:
            item["id"] = keep_id
        return item

    def result(self) -> StoredContent:
        return self.base.model_copy(
            update={
                "section_headers": self.section_headers,
                "narrative": {s: tuple(b) for s, b in self.narrative.items()},
                "structured": {s: tuple(i) for s, i in self.structured.items()},
            }
        )


def _payload(index: int, markdown: str | None, fields: Mapping[str, object] | None) -> str:
    """Which payload an op carries: exactly one of markdown and fields."""
    if (markdown is None) == (fields is None):
        raise IllegalOp(f"op {index}: needs exactly one of markdown and fields")
    return "narrative" if markdown is not None else "structured"


def _replace(d: _Draft, index: int, op: ReplaceBlock) -> None:
    part, section, position = d.locate(index, op.block_id)
    if _payload(index, op.markdown, op.fields) != part:
        raise IllegalOp(f"op {index}: {part} block {op.block_id!r} takes the other payload")
    if op.markdown is not None:
        d.narrative[section][position : position + 1] = d.blocks(
            index, op.markdown, op.block_id, section, position
        )
    else:
        assert op.fields is not None
        old = d.structured[section][position]
        d.structured[section][position] = d.item(index, op.fields, op.block_id, old.get("id"))


def _insert(d: _Draft, index: int, op: InsertAfter) -> None:
    part = _payload(index, op.markdown, op.fields)
    if op.section_id not in d.section_headers:
        if op.section_id not in d.declared:
            raise IllegalOp(f"op {index}: unknown section {op.section_id!r}")
        d.section_headers[op.section_id] = d.mint()  # its first block gets the section a header
    d.writable(index, op.section_id)
    other = d.structured if part == "narrative" else d.narrative
    if op.section_id in other:
        raise IllegalOp(f"op {index}: section {op.section_id!r} does not hold {part} blocks")
    at = 0
    if op.after is not None:
        found, section, position = d.locate(index, op.after)
        if section != op.section_id or found != part:
            raise IllegalOp(f"op {index}: {op.after!r} is not in section {op.section_id!r}")
        at = position + 1
    if op.markdown is not None:
        d.narrative.setdefault(op.section_id, [])[at:at] = d.blocks(
            index, op.markdown, None, op.section_id, at
        )
    else:
        assert op.fields is not None
        d.structured.setdefault(op.section_id, []).insert(
            at, d.item(index, op.fields, d.mint(), None)
        )


def _delete(d: _Draft, index: int, op: DeleteBlock) -> None:
    part, section, position = d.locate(index, op.block_id)
    del (d.narrative if part == "narrative" else d.structured)[section][position]


def apply_changes(
    base: StoredContent,
    changes: Sequence[ChangeOp],
    author: str,
    *,
    declaration: Declaration,
    mint: Callable[[], str] = mint_block_id,
    by_code: bool = False,
) -> StoredContent:
    """Apply `changes` in order against the evolving content; `base` is untouched.

    `declaration` is the one the content is checked under: its normalization rules
    normalize the text of every block the ops write, and its section table says which
    sections the system populates -- an op writing one is an `IllegalOp`. With `by_code`
    (Meridian's own code, after its checks) an op can write a `populated_by: code` section.
    """
    draft = _Draft(base, author, declaration, mint, by_code)
    for index, op in enumerate(changes, 1):
        if isinstance(op, ReplaceBlock):
            _replace(draft, index, op)
        elif isinstance(op, InsertAfter):
            _insert(draft, index, op)
        else:
            _delete(draft, index, op)
    return draft.result()


def build_first_draft(
    declaration: Declaration,
    type_id: str,
    prefix: str,
    agent_payload: Mapping[str, object],
    author: str,
    mint: Callable[[], str] = mint_block_id,
    known: frozenset[str] = frozenset(),
    kept: Mapping[str, frozenset[str]] | None = None,
) -> tuple[StoredContent, tuple[ReviewItem, ...]]:
    """The piece-2 agent output as stored content, plus its review items apart.

    Headers are minted for every declared section; only agent-populated
    sections are read from the payload (system sections are not agent content).
    Meridian assigns every item id (journey §2): the agent labels its items and
    refers to them by label, and `_assign_ids` numbers them and rewrites those
    references, in refs and in text. `known` is the item ids of the ancestors, which the
    text may cite. `kept` is section -> the ids of the items that the draft keeps from the
    revision it replaces (a PRD's research claims, research.md §16): a ref or the text may
    name them by id. Raises `LabelsInvalid` when a label does not resolve or repeats, or
    the text cites an id of no item.
    """
    doc_type = declaration.document_type(type_id)
    rules = declaration.normalization
    payload_narrative = _section_map(agent_payload.get("narrative"))
    payload_structured = _section_map(agent_payload.get("structured"))
    _reject_unplaceable(doc_type, payload_narrative, payload_structured)
    document_header = mint()
    section_headers = {section.id: mint() for section in doc_type.sections}
    narrative: dict[str, list[str]] = {}
    block_ids: dict[str, list[str]] = {}
    structured: dict[str, list[dict[str, object]]] = {}
    for section in doc_type.sections:
        if section.populated_by != "agent":
            continue
        if section.part == "narrative":
            paragraphs: list[str] = []
            given = payload_narrative.get(section.id, [])
            if not isinstance(given, list):
                raise ValueError(
                    f"narrative {section.id!r}: a list of paragraphs, not {type(given).__name__}"
                )
            for paragraph in given:
                if not isinstance(paragraph, str):
                    raise ValueError(  # noqa: TRY004 - contract is ValueError
                        f"narrative {section.id!r}: paragraph is not a string"
                    )
                paragraphs.extend(split_paragraphs(paragraph))
            narrative[section.id] = paragraphs
            block_ids[section.id] = [mint() for _ in paragraphs]
        else:
            built: list[dict[str, object]] = []
            for position, item in enumerate(payload_structured.get(section.id, []), 1):
                if not isinstance(item, Mapping):
                    raise ValueError(  # noqa: TRY004 - contract is ValueError
                        f"structured {section.id!r} item #{position} is not a mapping"
                    )
                built.append(
                    {**copy.deepcopy(dict(item)), "block_id": mint(), "authored_by": author}
                )
            structured[section.id] = built
    raw_items = agent_payload.get("review_items")
    review_items = tuple(
        ReviewItem.model_validate(raw) for raw in (raw_items if isinstance(raw_items, list) else [])
    )
    review_items = _assign_ids(
        declaration, doc_type, prefix, structured, review_items, narrative, known, kept or {}
    )
    stored = StoredContent(
        document_type=type_id,
        prefix=prefix,
        document_header=document_header,
        section_headers=section_headers,
        narrative={
            section_id: tuple(
                NarrativeBlock(
                    block_id=block_id,
                    markdown=paragraph,
                    text=_block_text(paragraph, rules, section_id, position, None),
                    authored_by=author,
                )
                for position, (block_id, paragraph) in enumerate(
                    zip(block_ids[section_id], paragraphs, strict=True), 1
                )
            )
            for section_id, paragraphs in narrative.items()
        },
        structured={section_id: tuple(items) for section_id, items in structured.items()},
    )
    return stored, review_items


def _assign_ids(
    declaration: Declaration,
    doc_type: DocumentType,
    prefix: str,
    structured: dict[str, list[dict[str, object]]],
    review_items: tuple[ReviewItem, ...],
    narrative: dict[str, list[str]],
    known: frozenset[str],
    kept: Mapping[str, frozenset[str]],
) -> tuple[ReviewItem, ...]:
    """Give every item of a section with an id pattern its id, in place, and rewrite the
    labels the payload refers to; returns the review items with their anchors rewritten.
    An id in `kept` (section -> ids) resolves as a label of that section, to itself.

    The `label` key is dropped from the stored item, and an `id` the payload carried is
    replaced: the agent never writes an item id. Same-document refs and review-item
    anchors that name a label become its id; a parent ref (`to: type.section`) and a
    `#<index>` anchor stay as written. A ref or anchor naming no label of its target
    section is `ref-unresolved`, a label used twice `id-duplicate`; all of them are
    raised together as `LabelsInvalid`. The narrative paragraphs and the items' text are
    rewritten in place as `_text_rewriter` says, and each review item's note likewise.
    """
    findings: list[DocFinding] = []
    labels = _number_items(doc_type, prefix, structured, findings)
    for section_id, kept_ids in kept.items():
        labels.setdefault(section_id, {}).update({i: i for i in kept_ids})
    _rewrite_refs(doc_type, structured, labels, findings)
    anchored = tuple(_rewrite_anchor(doc_type, review, labels, findings) for review in review_items)
    ids = (
        known
        | frozenset().union(*kept.values())
        | {
            i
            for items in structured.values()
            for item in items
            if isinstance(i := item.get("id"), str)
        }
    )
    rewrite = _text_rewriter(declaration, doc_type, labels, ids, findings)
    for section_id, paragraphs in narrative.items():
        paragraphs[:] = [str(rewrite(p, section_id, None, None)) for p in paragraphs]
    _rewrite_item_text(doc_type, structured, rewrite)
    noted = tuple(
        r.model_copy(update={"note": rewrite(r.note, r.section, r.item, "review item note")})
        for r in anchored
    )
    if findings:
        raise LabelsInvalid(tuple(findings))
    return noted


def _number_items(
    doc_type: DocumentType,
    prefix: str,
    structured: dict[str, list[dict[str, object]]],
    findings: list[DocFinding],
    *,
    counters: dict[tuple[str, int | None], int] | None = None,
    labels: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict[str, str]]:
    """Assign the ids; returns section -> label -> id, `labels` extended in place.

    Each pattern counts on from `counters` ((pattern, major) -> highest number used) in
    document order; a first draft passes none, so each counts from 001. A dotted pattern (`NNN.N`) takes the number of the
    item its single covers ref names and counts `.1`, `.2` within it, so the undotted
    patterns are numbered first. An item whose covers ref names no label gets no id; the
    unresolved ref is reported by `_rewrite_refs`.
    """
    numbered = [
        (section, section.item.id_pattern)
        for section in doc_type.sections
        if section.id in structured and section.item is not None and section.item.id_pattern
    ]
    # sorted is stable: undotted patterns first, document order within each group.
    numbered.sort(key=lambda pair: pair[1].endswith(".N"))
    labels = {} if labels is None else labels
    counters = {} if counters is None else counters
    for section, pattern in numbered:
        assert section.item is not None
        cover = section.item.stem_field or next(
            (f for f in section.item.fields if f.type == "ref" and f.covers and not f.many), None
        )
        items = structured[section.id]
        for position, item in enumerate(items):
            label = item.get("label")
            rest = {k: v for k, v in item.items() if k not in ("label", "id")}
            major: int | None = None
            if pattern.endswith(".N"):
                covered_stem = _major(labels, cover, item)
                if covered_stem is None:
                    items[position] = rest
                    continue
                major = int(covered_stem)
            count = counters[(pattern, major)] = counters.get((pattern, major), 0) + 1
            if major is None:
                item_id = format_id(pattern, prefix, count)
            else:
                item_id = format_id(pattern, prefix, major, count)
            items[position] = {"id": item_id, **rest}
            if not isinstance(label, str) or not label.strip():
                continue
            # Labels resolve per section, and `labels` may already hold the saved ids and
            # the labels of replaced items: a clash there would move a ref silently.
            if label in labels.get(section.id, {}):
                findings.append(DocFinding(
                    code="id-duplicate", section=section.id, item=item_id, field="label",
                    message=f"label {label!r} appears twice",
                ))  # fmt: skip
                continue
            labels.setdefault(section.id, {})[label] = item_id
    return labels


def _rewrite_refs(
    doc_type: DocumentType,
    structured: dict[str, list[dict[str, object]]],
    labels: Mapping[str, Mapping[str, str]],
    findings: list[DocFinding],
) -> None:
    """Rewrite every same-document ref that names a label to that label's id, in place.

    A value that is not a non-blank string is left for `check_document` to report."""
    for section in doc_type.sections:
        if section.id not in structured or section.item is None:
            continue
        # each same-document ref, and each such ref sub-field of a records field (R2)
        refs = [
            (f, records)
            for f, records in [(f, None) for f in section.item.fields]
            + [(sub, f.name) for f in section.item.fields for sub in f.fields]
            if f.type == "ref" and f.to and doc_type.ref_target(f.targets[0])[0] is None
        ]
        for position, item in enumerate(structured[section.id], 1):
            own_id = item.get("id")
            where = own_id if isinstance(own_id, str) else f"#{position}"

            for field, records in refs:
                for at, holder in _holders(item, field.name, records):
                    if field.name not in holder:
                        continue
                    value = holder[field.name]
                    listed = field.many and isinstance(value, list)
                    rewritten: list[object] = []
                    _, target, held = doc_type.ref_target(field.targets[0])
                    for entry in value if listed and isinstance(value, list) else [value]:
                        if held is not None:  # `<label>.<name>`: `check_contracts` resolves it
                            rewritten.append(_rewrite_op(labels, target, entry))
                            continue
                        found = _resolve(labels, target, entry)
                        if found is None and isinstance(entry, str) and entry.strip():
                            findings.append(DocFinding(
                                code="ref-unresolved", section=section.id, item=where,
                                field=at, message=f"{entry!r} names no label in {field.targets[0]}",
                            ))  # fmt: skip
                        rewritten.append(entry if found is None else found)
                    holder[field.name] = rewritten if listed else rewritten[0]


def _dropped(
    section: Section, old: Mapping[str, object], new: Mapping[str, object], remove: object
) -> list[DocFinding]:
    """`record-dropped` for each record of a records field of `old` (by its key) that the
    replace `new` leaves out and the change's `remove` list does not name (owner ruling B,
    2026-11-26). Only a change list reaches here: the owner's own edits are never refused."""
    assert section.item is not None
    listed = set(remove) if isinstance(remove, list) else set()
    findings = []
    for field in section.item.fields:
        if field.type != "records" or field.key is None:
            continue
        kept = {r.get(field.key) for r in _rows(new.get(field.name))}
        for row in _rows(old.get(field.name)):
            key = row.get(field.key)
            if isinstance(key, str) and key not in kept and key not in listed:
                findings.append(DocFinding(
                    code="record-dropped", section=section.id, item=str(old.get("id")),
                    field=field.name,
                    message=f"the change drops {key} from {field.name}: list it in remove to"
                    " delete it, or copy it back",
                ))  # fmt: skip
    return findings


def _rows(value: object) -> list[Mapping[str, object]]:
    return [r for r in value if isinstance(r, Mapping)] if isinstance(value, list | tuple) else []


def _holders(
    item: dict[str, object], name: str, records: str | None
) -> list[tuple[str, dict[str, object]]]:
    """Where field `name` lives, with the finding field for it: the item itself, or each
    record of the records field `records` (`<records>[<n>].<name>`)."""
    if records is None:
        return [(name, item)]
    rows = item.get(records)
    return [
        (f"{records}[{n}].{name}", row)
        for n, row in enumerate(rows if isinstance(rows, list) else [], 1)
        if isinstance(row, dict)
    ]


def _rewrite_anchor(
    doc_type: DocumentType,
    review: ReviewItem,
    labels: Mapping[str, Mapping[str, str]],
    findings: list[DocFinding],
) -> ReviewItem:
    """The review item anchored to the id its label names, in a section with an id
    pattern; any other anchor is left for `check_document`."""
    section = next((s for s in doc_type.sections if s.id == review.section), None)
    if (
        section is None
        or section.item is None
        or section.item.id_pattern is None
        or review.item is None
        or review.item.startswith("#")
    ):
        return review
    found = _resolve(labels, review.section, review.item)
    if found is None:
        findings.append(DocFinding(
            code="ref-unresolved", section=review.section, item=review.item, field=None,
            message=f"the review item's anchor {review.item!r} names no label in {review.section}",
        ))  # fmt: skip
        return review
    return review.model_copy(update={"item": found})


def _major(
    labels: Mapping[str, Mapping[str, str]],
    ref: DocField | None,
    item: Mapping[str, object],
) -> str | None:
    """The digits a dotted item is numbered under, or None when its ref names nothing."""
    if ref is None:
        return None
    value = item.get(ref.name)
    if ref.stem and (value is None or (isinstance(value, str) and not value.strip())):
        return "000"  # an empty stem field: no ref to number under
    if not isinstance(value, str):
        return None
    if "." in ref.targets[0]:
        return stem(value)  # a parent ref is already an id as written
    covered = _resolve(labels, ref.targets[0], value)
    return stem(covered) if covered else None


def _rewrite_op(labels: Mapping[str, Mapping[str, str]], section: str, entry: object) -> object:
    """An operation ref `<label>.<name>` as `<id>.<name>`; any other value as it is."""
    if not isinstance(entry, str):
        return entry
    label, dot, name = entry.rpartition(".")
    found = _resolve(labels, section, label)
    return f"{found}.{name}" if dot and found is not None else entry


def _resolve(
    labels: Mapping[str, Mapping[str, str]], section: str | None, label: object
) -> str | None:
    """The id `label` names in `section`, or None."""
    if section is None or not isinstance(label, str):
        return None
    return labels.get(section, {}).get(label)


def to_change_ops(
    declaration: Declaration,
    type_id: str,
    changes: Sequence[Mapping[str, object]],
    base: StoredContent,
    known: frozenset[str] = frozenset(),
    used: Collection[str] = (),
) -> tuple[ChangeOp, ...]:
    """One suggestion's changes, in the shape `revise_schema` gives them, as ops on `base`.

    `replace` and `delete` name a block of `base` by `block_id`; `insert` goes after
    `after`, or at the end of its section when `after` is None (DEC-0020). Meridian
    assigns the ids of inserted items as in a first draft (journey §2), counting on from
    the highest number that `base` or `used` holds. `used` is every item id that a revision
    of the document ever had: an id is never given to a second item, so a deleted item
    leaves a gap (MERIDIAN-116). Every same-document ref that names a label of
    the suggestion becomes that label's id; a replaced item keeps its id, and its label
    names it. The text the suggestion writes is rewritten and scanned as
    `_text_rewriter` says; `known` is the item ids of the ancestors, which it may cite.
    Raises `UnknownBlock` for a block id `base` does not hold, `IllegalOp` for a change
    with no place, and `LabelsInvalid` for a ref or a text token naming no label and no
    item.
    """
    doc_type = declaration.document_type(type_id)
    where: dict[str, str] = {}  # block id -> section, in document order
    for section_id, blocks in base.narrative.items():
        where |= {str(b.block_id): section_id for b in blocks}
    for section_id, items in base.structured.items():
        where |= {str(i["block_id"]): section_id for i in items}
    # Every saved id names itself, so a ref may cite a saved item as well as a label.
    labels: dict[str, dict[str, str]] = {
        section_id: {str(i["id"]): str(i["id"]) for i in items if isinstance(i.get("id"), str)}
        for section_id, items in base.structured.items()
    }
    inserted: dict[str, list[dict[str, object]]] = {}
    replaced: dict[str, list[dict[str, object]]] = {}
    saved: dict[int, str] = {}  # id() of a replaced item's fields -> the saved id it keeps
    # action, section, block, markdown, fields, slot of an inserted item
    steps: list[tuple[str, str, str | None, str | None, dict[str, object] | None, int]] = []
    # An insert at the end must not anchor to a block that this suggestion deletes.
    deleted = {c.get("block_id") for c in changes if c.get("action") == "delete"}
    findings: list[DocFinding] = []
    for index, change in enumerate(changes, 1):
        section_id, action = str(change.get("section")), change.get("action")
        try:
            section = doc_type.section(section_id)
        except KeyError:
            raise IllegalOp(f"change {index}: unknown section {section_id!r}") from None
        if action not in ("replace", "delete", "insert"):
            raise IllegalOp(f"change {index}: unknown action {action!r}")
        block = change.get("after" if action == "insert" else "block_id")
        if block is None and action == "insert":
            in_section = [b for b, s in where.items() if s == section_id and b not in deleted]
            block = in_section[-1] if in_section else None
        elif not isinstance(block, str):
            raise IllegalOp(f"change {index}: {action} needs a block id")
        if block is not None and block not in where:
            raise UnknownBlock(f"change {index}: unknown block {block!r}")
        if block is not None and where[block] != section_id:
            raise IllegalOp(f"change {index}: block {block!r} is not in section {section_id!r}")
        markdown: str | None = None
        fields: dict[str, object] | None = None
        slot = -1
        if action == "delete":
            pass
        elif section.part == "narrative":
            given = change.get("markdown")
            if not isinstance(given, str):
                raise IllegalOp(f"change {index}: needs markdown")
            markdown = given
        else:
            item = change.get("item")
            if not isinstance(item, Mapping):
                raise IllegalOp(f"change {index}: needs an item")
            fields = copy.deepcopy(dict(item))  # the ref rewrite also edits nested records
            if action == "insert":
                inserted.setdefault(section_id, []).append(fields)
                slot = len(inserted[section_id]) - 1
            else:
                label = fields.pop("label", None)
                fields.pop("id", None)  # the agent never writes an item id
                old = next(i for i in base.structured[section_id] if i["block_id"] == block)
                if isinstance(label, str) and isinstance(old.get("id"), str):
                    named = labels.setdefault(section_id, {})
                    if named.get(label, old["id"]) != old["id"]:  # it names another item
                        findings.append(DocFinding(
                            code="id-duplicate", section=section_id, item=str(old["id"]),
                            field="label", message=f"label {label!r} appears twice",
                        ))  # fmt: skip
                    else:
                        named[label] = str(old["id"])
                replaced.setdefault(section_id, []).append(fields)
                if isinstance(old.get("id"), str):
                    saved[id(fields)] = str(old["id"])
                findings += _dropped(section, old, fields, change.get("remove"))
        steps.append((str(action), section_id, block, markdown, fields, slot))
    _number_items(
        doc_type,
        base.prefix,
        inserted,
        findings,
        counters=_highest(doc_type, base, used),
        labels=labels,
    )
    written = {s: [*inserted.get(s, []), *replaced.get(s, [])] for s in {*inserted, *replaced}}
    _rewrite_refs(doc_type, written, labels, findings)
    ids = known | {
        i
        for items in (*base.structured.values(), *inserted.values())
        for item in items
        if isinstance(i := item.get("id"), str)
    }
    rewrite = _text_rewriter(declaration, doc_type, labels, ids, findings)
    _rewrite_item_text(doc_type, written, rewrite, saved)
    steps = [
        (a, s, b, m if m is None else str(rewrite(m, s, None, None)), f, slot)
        for a, s, b, m, f, slot in steps
    ]
    if findings:
        raise LabelsInvalid(tuple(findings))
    ops: list[ChangeOp] = []
    for action, section_id, block, markdown, fields, slot in steps:
        if slot >= 0:
            fields = inserted[section_id][slot]  # numbering replaced the dict
        if action == "delete":
            assert block is not None
            ops.append(DeleteBlock(block_id=block))
        elif action == "replace":
            assert block is not None
            ops.append(ReplaceBlock(block_id=block, markdown=markdown, fields=fields))
        else:
            insert = InsertAfter(
                section_id=section_id, after=block, markdown=markdown, fields=fields
            )
            # Each insert lands right after its anchor, so a later insert at the same
            # anchor is applied first: the agent's order is kept.
            at = next(
                (n for n, op in enumerate(ops) if isinstance(op, InsertAfter)
                 and (op.section_id, op.after) == (section_id, block)),
                len(ops),
            )  # fmt: skip
            ops.insert(at, insert)
    return tuple(ops)


def _text_rewriter(
    declaration: Declaration,
    doc_type: DocumentType,
    labels: Mapping[str, Mapping[str, str]],
    ids: frozenset[str] | set[str],
    findings: list[DocFinding],
) -> Callable[[object, str, str | None, str | None], object]:
    """A function that rewrites the labels in one written value and scans its tokens.

    FR-1.3a: only a whole-word `NEW-<n>` label or a token matching an id pattern of
    the type or an ancestor type is read; no other wording. A `NEW-<n>` label of
    `labels` becomes its id; one that two sections declare is `id-duplicate`, a leftover
    one `ref-unresolved`, and an id-shaped token not in `ids` `ref-unresolved`. The
    value is a string, or a list or mapping of them (a shape's clauses; its `shape` key
    is a name, not text). The function appends findings to `findings` and takes the
    value, then the section, item and field the findings name.
    """
    declared: dict[str, set[str]] = {}
    for named in labels.values():
        for label, item_id in named.items():
            if re.fullmatch(_NEW_LABEL, label):
                declared.setdefault(label, set()).add(item_id)
    patterns: list[str] = []
    walk: DocumentType | None = doc_type
    while walk is not None:
        patterns += [s.item.id_pattern for s in walk.sections if s.item and s.item.id_pattern]
        walk = declaration.document_type(walk.parent) if walk.parent else None
    # Dotted before undotted, longer first, so a token is never matched in part.
    patterns.sort(key=lambda p: (not p.endswith(".N"), -len(p)))
    patterns = list(dict.fromkeys(patterns))
    alternatives = [_NEW_LABEL, *(id_regex(p, None).pattern for p in patterns)]
    token = re.compile(rf"(?<![\w-])(?:{'|'.join(alternatives)})(?![\w-]|\.\d)", re.ASCII)

    def rewrite(value: object, section: str, item: str | None, field: str | None) -> object:
        if isinstance(value, list):
            return [rewrite(v, section, item, field) for v in value]
        if isinstance(value, Mapping):
            return {
                k: v if k == "shape" else rewrite(v, section, item, field) for k, v in value.items()
            }
        if not isinstance(value, str):
            return value

        def resolve(match: re.Match[str]) -> str:
            found = match.group()
            named = declared.get(found)
            if named is not None and len(named) == 1:
                return next(iter(named))
            if named is not None:
                code, message = "id-duplicate", f"label {found!r} is declared in two sections"
            elif re.fullmatch(_NEW_LABEL, found):
                code, message = (
                    "ref-unresolved",
                    (
                        f"the text names {found!r}, a label of no item."
                        " Use a label that this change list declares."
                    ),
                )
            elif found not in ids:
                own = next(p for p in patterns if id_regex(p, None).fullmatch(found))
                code, message = (
                    "ref-unresolved",
                    (
                        f"the text names {found!r}, an id of no item."
                        f" To write an example id, use the pattern form, for example {own}."
                    ),
                )
            else:
                return found
            findings.append(
                DocFinding(code=code, section=section, item=item, field=field, message=message)
            )
            return found

        return token.sub(resolve, value)

    return rewrite


def _rewrite_item_text(
    doc_type: DocumentType,
    structured: Mapping[str, list[dict[str, object]]],
    rewrite: Callable[[object, str, str | None, str | None], object],
    saved: Mapping[int, str] = {},
) -> None:
    """`rewrite` applied, in place, to every text and shape field of the items given.

    A finding names an item by its own id, else by `saved` (the id a replaced item
    keeps), else by its position."""
    for section_id, items in structured.items():
        section = doc_type.section(section_id)
        if section.item is None:
            continue
        fields = [
            (f.name, None) for f in section.item.fields if f.type in ("text", "shape")
        ] + [  # the text sub-fields of a records field (R2)
            (sub.name, f.name)
            for f in section.item.fields
            for sub in f.fields
            if sub.type == "text"
        ]
        for position, item in enumerate(items, 1):
            own_id = item.get("id", saved.get(id(item)))
            where = own_id if isinstance(own_id, str) else f"#{position}"
            for name, records in fields:
                for at, holder in _holders(item, name, records):
                    if name in holder:
                        holder[name] = rewrite(holder[name], section_id, where, at)


def with_item_ids(declaration: Declaration, stored: StoredContent) -> StoredContent:
    """`stored` with an id for each item that has none in a section whose items have an id
    pattern: content saved before the section got its pattern (v18 gave ids to the modules
    and the data entities of a low-level TDD), moving to this declaration at its next save.
    Each pattern counts on from its highest id, in document order, so two reads give the
    same ids. A dotted pattern is left: its number comes from the item that it covers."""
    doc_type = declaration.document_type(stored.document_type)
    counters = _highest(doc_type, stored)
    structured = dict(stored.structured)
    for section in doc_type.sections:
        pattern = section.item.id_pattern if section.item is not None else None
        items = stored.structured.get(section.id, ())
        if not pattern or pattern.endswith(".N") or all("id" in item for item in items):
            continue
        numbered = []
        for item in items:
            if "id" not in item:
                count = counters[(pattern, None)] = counters.get((pattern, None), 0) + 1
                item = {"id": format_id(pattern, stored.prefix, count), **item}
            numbered.append(item)
        structured[section.id] = tuple(numbered)
    return stored.model_copy(update={"structured": structured})


def _highest(
    doc_type: DocumentType, base: StoredContent, used: Collection[str] = ()
) -> dict[tuple[str, int | None], int]:
    """(pattern, major) -> the highest number that `base` or `used` holds: a dotted id counts
    its minor under its major, any other id its number. `used` is the ids of the earlier
    revisions, of every section; each pattern takes the ids of its own form."""
    highest: dict[tuple[str, int | None], int] = {}
    for section in doc_type.sections:
        if section.item is None or section.item.id_pattern is None:
            continue
        pattern = section.item.id_pattern
        regex = id_regex(pattern, base.prefix)
        for item_id in (*(i.get("id") for i in base.structured.get(section.id, ())), *used):
            if not isinstance(item_id, str) or not regex.fullmatch(item_id):
                continue
            number = int(stem(item_id) or 0)  # a matching id always has digits
            key: tuple[str, int | None] = (pattern, None)
            value = number
            if pattern.endswith(".N"):
                key, value = (pattern, number), int(item_id.rsplit(".", 1)[1])
            highest[key] = max(highest.get(key, 0), value)
    return highest


def _block_text(
    paragraph: str, rules: Normalization, section: str, position: int, block_id: str | None
) -> str:
    """A narrative block's normalized text; a `MarkersTooDeep` says which block it was."""
    try:
        return normalize_markdown(paragraph, rules)
    except MarkersTooDeep as exc:
        raise MarkersTooDeep(
            str(exc), section=section, position=position, block_id=block_id
        ) from exc


def _reject_unplaceable(
    doc_type: DocumentType,
    payload_narrative: Mapping[str, list[object]],
    payload_structured: Mapping[str, list[object]],
) -> None:
    """Payload content with nowhere to land is an error, never silently dropped."""
    for part, payload in (("narrative", payload_narrative), ("structured", payload_structured)):
        for section_id in payload:
            try:
                section = doc_type.section(section_id)
            except KeyError:
                raise ValueError(
                    f"{part} {section_id!r}: no such section in {doc_type.id!r}"
                ) from None
            if section.part != part:
                raise ValueError(f"{part} {section_id!r}: that section is {section.part}")
            if section.populated_by != "agent":
                raise ValueError(f"{part} {section_id!r}: system-populated, not agent content")


def _section_map(value: object) -> Mapping[str, list[object]]:
    return value if isinstance(value, Mapping) else {}


def _layer(stored: StoredContent, rules: Normalization) -> dict[str, tuple[str, int, object]]:
    """block id -> (section, position within section, normalized content)."""
    layer: dict[str, tuple[str, int, object]] = {}
    for section, blocks in stored.narrative.items():
        for position, block in enumerate(blocks):
            if block.block_id is not None:
                layer[block.block_id] = (section, position, block.text)
    for section, items in stored.structured.items():
        for position, item in enumerate(items):
            fields = {
                k: v if k == "id" else _normalize_value(v, rules)
                for k, v in item.items()
                if k not in ("authored_by", "block_id")
            }
            layer[str(item["block_id"])] = (section, position, fields)
    return layer


def successors(old: StoredContent, new: StoredContent, *, rules: Normalization) -> dict[str, str]:
    """For each block of `old` that `new` no longer holds, the block `new` minted for the
    same content: a delete-and-reinsert. Its threads follow it there (spec §5): the
    equality is the one carry-forward uses, so re-minting an id around unchanged content
    cannot shed them.

    Only a block absent from `old` (newly minted) in the dropped block's own section
    qualifies: a block that already held the same text ("TBD.") was never deleted, and
    one elsewhere would gate the thread through an unrelated section. When several
    qualify, the first in document order wins, so the choice is deterministic. Blocks with
    no successor are absent from the result."""
    before = _layer(old, rules)
    after = _layer(new, rules)
    first_minted: dict[tuple[str, str], str] = {}
    for block_id, (section, _, content) in after.items():  # in order within each section
        if block_id not in before:
            first_minted.setdefault((section, _identity(content)), block_id)
    return {
        block_id: first_minted[(section, _identity(content))]
        for block_id, (section, _, content) in before.items()
        if block_id not in after and (section, _identity(content)) in first_minted
    }


def _identity(content: object) -> str:
    """A hashable stand-in for a layer's normalized content (text or field mapping)."""
    return json.dumps(content, sort_keys=True, default=str)


def diff(
    base: StoredContent | None,
    new: StoredContent,
    *,
    rules: Normalization,
    base_rules: Normalization | None = None,
) -> tuple[BlockChange, ...]:
    """Per-block-id changes over the normalized layer, for the diff view.

    `rules` normalizes structured fields (narrative `text` is already
    normalized), so fields always compare normalized; `base_rules`, when given,
    normalizes `base`'s instead (a revision stored under another declaration). A
    block is `moved` when its section changed or its place among the blocks both
    versions share did.
    """
    old = _layer(base, base_rules or rules) if base is not None else {}
    now = _layer(new, rules)

    def shared_order(layer: dict[str, tuple[str, int, object]], section: str) -> list[str]:
        members = [
            (pos, i) for i, (s, pos, _) in layer.items() if s == section and i in old and i in now
        ]
        return [i for _, i in sorted(members)]

    changes: list[BlockChange] = []
    for block_id, (section, _, content) in now.items():
        if block_id not in old:
            changes.append(BlockChange(block_id=block_id, section_id=section, kind="added"))
            continue
        old_section, _, old_content = old[block_id]
        if content != old_content:
            changes.append(BlockChange(block_id=block_id, section_id=section, kind="text_changed"))
        elif old_section != section or shared_order(old, section).index(block_id) != shared_order(
            now, section
        ).index(block_id):
            changes.append(BlockChange(block_id=block_id, section_id=section, kind="moved"))
    changes.extend(
        BlockChange(block_id=block_id, section_id=section, kind="removed")
        for block_id, (section, _, _) in old.items()
        if block_id not in now
    )
    return tuple(changes)
