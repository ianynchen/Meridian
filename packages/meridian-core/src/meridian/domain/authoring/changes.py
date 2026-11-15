"""The change list: ops over stored content, the first-draft build and the diff.

Spec §4: a first draft arrives as full content; every later round is a list of
ops naming block ids. Ops apply strictly in order against the evolving content,
Meridian mints every new id, header blocks, system-populated sections and the
`block_id` key are untouchable, a markdown payload with blank lines is applied
as a split, and a blank one is refused (deleting is what `delete` is for).
`addresses` carries the comment ids an op answers (spec §5). Pure functions;
nothing here does I/O.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from meridian.domain.authoring.model import StoredContent, mint_block_id
from meridian.domain.authoring.normalize import (
    MarkersTooDeep,
    normalize_markdown,
    split_paragraphs,
)
from meridian.domain.docmodel import Declaration, DocumentType, Normalization, ReviewItem
from meridian.domain.docmodel.content import NarrativeBlock

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class UnknownBlock(ValueError):
    """An op named a block id the evolving content does not hold."""


class IllegalOp(ValueError):
    """An op the change list never allows."""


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


class SplitBlock(BaseModel):
    """Narrative only: the first part keeps the id."""

    model_config = _FROZEN

    op: Literal["split"] = "split"
    block_id: str
    parts: tuple[str, ...]
    addresses: tuple[str, ...] = ()


class MergeBlocks(BaseModel):
    """Narrative only: the first id survives, carrying `markdown`."""

    model_config = _FROZEN

    op: Literal["merge"] = "merge"
    block_ids: tuple[str, ...]
    markdown: str
    addresses: tuple[str, ...] = ()


ChangeOp = Annotated[
    ReplaceBlock | InsertAfter | DeleteBlock | SplitBlock | MergeBlocks, Field(discriminator="op")
]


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
    ):
        self.base = base
        self.author = author
        self.rules = declaration.normalization
        self.mint = mint
        self.headers = {base.document_header, *base.section_headers.values()}
        self.system_sections = {
            section.id
            for section in declaration.document_type(base.document_type).sections
            if section.populated_by != "agent"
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
    if op.section_id not in d.base.section_headers:
        raise IllegalOp(f"op {index}: unknown section {op.section_id!r}")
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


def _split(d: _Draft, index: int, op: SplitBlock) -> None:
    part, section, position = d.locate(index, op.block_id)
    if part != "narrative":
        raise IllegalOp(f"op {index}: split applies to narrative blocks only")
    if not op.parts:
        raise IllegalOp(f"op {index}: split needs at least one part")
    for part_text in op.parts:
        if len(split_paragraphs(part_text)) != 1:
            raise IllegalOp(f"op {index}: each split part must be exactly one paragraph")
    d.narrative[section][position : position + 1] = d.blocks(
        index, "\n\n".join(op.parts), op.block_id, section, position
    )


def _merge(d: _Draft, index: int, op: MergeBlocks) -> None:
    if not op.block_ids:
        raise IllegalOp(f"op {index}: merge needs block ids")
    if len(set(op.block_ids)) != len(op.block_ids):
        raise IllegalOp(f"op {index}: merge names a block id twice")
    where = [d.locate(index, block_id) for block_id in op.block_ids]
    if any(part != "narrative" for part, _, _ in where):
        raise IllegalOp(f"op {index}: merge applies to narrative blocks only")
    section = where[0][1]
    if any(s != section for _, s, _ in where):
        raise IllegalOp(f"op {index}: merge crosses sections")
    first = where[0][2]
    blocks = d.narrative[section]
    blocks[first : first + 1] = d.blocks(index, op.markdown, op.block_ids[0], section, first)
    gone = set(op.block_ids[1:])
    d.narrative[section] = [b for b in blocks if b.block_id not in gone]


def apply_changes(
    base: StoredContent,
    changes: Sequence[ChangeOp],
    author: str,
    *,
    declaration: Declaration,
    mint: Callable[[], str] = mint_block_id,
) -> StoredContent:
    """Apply `changes` in order against the evolving content; `base` is untouched.

    `declaration` is the one the content is checked under: its normalization rules
    normalize the text of every block the ops write, and its section table says which
    sections the system populates -- an op writing one is an `IllegalOp`.
    """
    draft = _Draft(base, author, declaration, mint)
    for index, op in enumerate(changes, 1):
        if isinstance(op, ReplaceBlock):
            _replace(draft, index, op)
        elif isinstance(op, InsertAfter):
            _insert(draft, index, op)
        elif isinstance(op, DeleteBlock):
            _delete(draft, index, op)
        elif isinstance(op, SplitBlock):
            _split(draft, index, op)
        else:
            _merge(draft, index, op)
    return draft.result()


def build_first_draft(
    declaration: Declaration,
    type_id: str,
    prefix: str,
    agent_payload: Mapping[str, object],
    author: str,
    mint: Callable[[], str] = mint_block_id,
) -> tuple[StoredContent, tuple[ReviewItem, ...]]:
    """The piece-2 agent output as stored content, plus its review items apart.

    Headers are minted for every declared section; only agent-populated
    sections are read from the payload (system sections are not agent content).
    """
    doc_type = declaration.document_type(type_id)
    rules = declaration.normalization
    payload_narrative = _section_map(agent_payload.get("narrative"))
    payload_structured = _section_map(agent_payload.get("structured"))
    _reject_unplaceable(doc_type, payload_narrative, payload_structured)
    document_header = mint()
    section_headers = {section.id: mint() for section in doc_type.sections}
    narrative: dict[str, tuple[NarrativeBlock, ...]] = {}
    structured: dict[str, tuple[Mapping[str, object], ...]] = {}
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
            narrative[section.id] = tuple(
                NarrativeBlock(
                    block_id=mint(),
                    markdown=paragraph,
                    text=_block_text(paragraph, rules, section.id, position, None),
                    authored_by=author,
                )
                for position, paragraph in enumerate(paragraphs, 1)
            )
        else:
            built: list[Mapping[str, object]] = []
            for position, item in enumerate(payload_structured.get(section.id, []), 1):
                if not isinstance(item, Mapping):
                    raise ValueError(  # noqa: TRY004 - contract is ValueError
                        f"structured {section.id!r} item #{position} is not a mapping"
                    )
                built.append({**item, "block_id": mint(), "authored_by": author})
            structured[section.id] = tuple(built)
    raw_items = agent_payload.get("review_items")
    review_items = tuple(
        ReviewItem.model_validate(raw) for raw in (raw_items if isinstance(raw_items, list) else [])
    )
    stored = StoredContent(
        document_type=type_id,
        prefix=prefix,
        document_header=document_header,
        section_headers=section_headers,
        narrative=narrative,
        structured=structured,
    )
    return stored, review_items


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
                k: v if k == "id" else _normalized(v, rules)
                for k, v in item.items()
                if k not in ("authored_by", "block_id")
            }
            layer[str(item["block_id"])] = (section, position, fields)
    return layer


def _normalized(value: object, rules: Normalization) -> object:
    if isinstance(value, str):
        return normalize_markdown(value, rules)
    if isinstance(value, list | tuple):
        return [_normalized(v, rules) for v in value]
    if isinstance(value, Mapping):
        return {k: _normalized(v, rules) for k, v in value.items()}
    return value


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
