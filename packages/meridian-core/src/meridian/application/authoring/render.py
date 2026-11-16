"""The one markdown assembly of a stored document (document-storage §2).

Reading and the outbox payload render through here: the authored layer for people, the
normalized layer for the payload. Every header and block is preceded by its
`<!-- mdid:... -->` marker, so a reader can map text back to a block. Structured items
follow the field layout `render_template` announces: id first (when the section's item
has an id pattern), then the declared fields, one line per item.
"""

from collections.abc import Mapping
from typing import Literal

from meridian.domain.authoring import StoredContent, canonical_form
from meridian.domain.docmodel import Declaration, Item

type Layer = Literal["authored", "normalized"]


def render_markdown(
    declaration: Declaration, title: str, stored: StoredContent, layer: Layer = "authored"
) -> str:
    """The document as markdown. Every declared section renders, empty or system-filled
    alike. A section with no stored header gets its heading without a marker in the authored
    layer; the normalized layer (the payload) raises `ValueError` instead."""
    structured = (
        canonical_form(stored, declaration.normalization)["structured"]
        if layer == "normalized"
        else stored.structured
    )
    # Marker and heading are one paragraph; blocks are separated by a blank line.
    parts = [f"{_marker(stored.document_header)}\n# {title}"]
    for section in declaration.document_type(stored.document_type).sections:
        header = stored.section_headers.get(section.id)
        heading = f"## {section.title}"
        if header is None and layer == "normalized":
            raise ValueError(f"section {section.id!r} has no header block id")
        parts.append(f"{_marker(header)}\n{heading}" if header is not None else heading)
        if section.part == "narrative":
            for blk in stored.narrative.get(section.id, ()):
                text = blk.markdown if layer == "authored" else blk.text
                parts.append(f"{_marker(blk.block_id)}\n{text}")
        elif section.item is not None:
            for item in structured.get(section.id, ()):
                parts.append(f"{_marker(item.get('block_id'))}\n{_item_line(section.item, item)}")
    return "\n\n".join(parts) + "\n"


def quotable_texts(declaration: Declaration, stored: StoredContent) -> list[str]:
    """The texts a quote of the document may come from, as the normalized layer renders
    them: each narrative block's text and each structured item's declared field values,
    one by one. Headings, markers and item ids are not among them."""
    structured = canonical_form(stored, declaration.normalization)["structured"]
    texts = [blk.text for blocks in stored.narrative.values() for blk in blocks if blk.text]
    for section in declaration.document_type(stored.document_type).sections:
        if section.item is None:
            continue
        for values in structured.get(section.id, ()):
            texts += [
                _value(values[f.name])
                for f in section.item.fields
                if values.get(f.name) is not None
            ]
    return texts


def _marker(block_id: object) -> str:
    return f"<!-- mdid:{block_id} -->"


def _item_line(item: Item, values: Mapping[str, object]) -> str:
    cells = []
    if item.id_pattern is not None and "id" in values:
        cells.append(f"id: {values['id']}")
    for field in item.fields:
        if field.name in values:
            cells.append(f"{field.name}: {_value(values[field.name])}")
    return "- " + "; ".join(cells)


def _value(value: object) -> str:
    if isinstance(value, Mapping):
        shape = value.get("shape")
        rest = ", ".join(f"{k}={v}" for k, v in value.items() if k != "shape")
        return f"{shape}: {rest}" if shape is not None else rest
    if isinstance(value, list | tuple):
        return ", ".join(_value(v) for v in value)
    return str(value)
