"""The one markdown assembly of a stored document (document-storage §2).

Reading and the outbox payload render through here: the authored layer for people, the
normalized layer for the payload. Every header and block is preceded by its
`<!-- mdid:... -->` marker, so a reader can map text back to a block. Structured items
follow the field layout `render_template` announces: id first (when the section's item
has an id pattern), then the declared fields, one line per item.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal

from meridian.domain.authoring import StoredContent, canonical_form, normalize_markdown
from meridian.domain.docmodel import Declaration, Field, Item, Normalization

type Layer = Literal["authored", "normalized"]

OUTLINE_CHARS = 100


def render_markdown(
    declaration: Declaration,
    title: str,
    stored: StoredContent,
    layer: Layer = "authored",
    *,
    full: Collection[str] | None = None,
) -> str:
    """The document as markdown. Every declared section renders, empty or system-filled
    alike. A section with no stored header gets its heading without a marker in the authored
    layer; the normalized layer (the payload) raises `ValueError` instead. With `full` set,
    a block whose id is not in it renders as one outline line; `None` renders every block
    in full."""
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
                if full is not None and blk.block_id not in full:
                    text = _outline(text or "")
                parts.append(f"{_marker(blk.block_id)}\n{text}")
        elif section.item is not None:
            for item in structured.get(section.id, ()):
                outline = full is not None and item.get("block_id") not in full
                line = _item_line(section.item, item, outline=outline)
                parts.append(f"{_marker(item.get('block_id'))}\n{line}")
    return "\n\n".join(parts) + "\n"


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


def quotable_texts(declaration: Declaration, stored: StoredContent) -> list[str]:
    """The texts a quote of the document may come from, as the normalized layer renders
    them: each narrative block's text and each structured item's declared field values,
    one by one. Headings, markers and item ids are not among them."""
    return [text for _, _, text in quotable_places(declaration, stored)]


#: Where a quotable text sits in its block: () a narrative block's text, (field,) an item's
#: field, (field, n, sub) sub-field `sub` of record `n` of a records field.
type Place = tuple[str | int, ...]


def quotable_places(
    declaration: Declaration, stored: StoredContent
) -> list[tuple[str, Place, str]]:
    """Each text of `quotable_texts`, in its order, with its block id and its place."""
    structured = canonical_form(stored, declaration.normalization)["structured"]
    places: list[tuple[str, Place, str]] = [
        (str(blk.block_id), (), blk.text)
        for blocks in stored.narrative.values()
        for blk in blocks
        if blk.text
    ]
    for section in declaration.document_type(stored.document_type).sections:
        if section.item is None:
            continue
        for values in structured.get(section.id, ()):
            block = str(values.get("block_id"))
            for f in section.item.fields:
                value = values.get(f.name)
                if value is None:
                    continue
                if f.type != "records":
                    places.append((block, (f.name,), _value(value)))
                    continue
                for n, record in enumerate(value if isinstance(value, list | tuple) else ()):
                    if isinstance(record, Mapping):
                        places += [
                            (block, (f.name, n, k), _value(v))
                            for k, v in record.items()
                            if v is not None
                        ]
    return places


def _marker(block_id: object) -> str:
    return f"<!-- mdid:{block_id} -->"


def _outline(text: str) -> str:
    return " ".join(text.split())[:OUTLINE_CHARS] + "…"  # one line


def item_lines(item: Item, values: Mapping[str, object]) -> str:
    """One stored item, each field on its own line (`name: value`), with its id first. A field
    with no value is left out. The records of a records field follow it, one line each."""
    lines = [f"id: {values['id']}"] if item.id_pattern is not None and "id" in values else []
    for field in item.fields:
        if field.type == "records":
            if rows := _rows(values.get(field.name)):
                lines += [f"{field.name}:", *(_record_line(field, r) for r in rows)]
        elif (cell := _value(values.get(field.name))) not in ("", "None"):
            lines.append(f"{field.name}: {cell}")
    return "\n".join(lines)


def _item_line(item: Item, values: Mapping[str, object], *, outline: bool = False) -> str:
    cells = []
    if item.id_pattern is not None and "id" in values:
        cells.append(f"id: {values['id']}")
    records: list[str] = []
    for field in item.fields:
        if field.type == "records":
            if not outline:
                records += [_record_line(field, r) for r in _rows(values.get(field.name))]
            continue
        if field.name in values:
            cell = _value(values[field.name])
            cells.append(f"{field.name}: {_outline(cell) if outline else cell}")
            if outline:
                break
    return "\n".join(["- " + "; ".join(cells), *records])


def _rows(value: object) -> list[Mapping[str, object]]:
    rows = value if isinstance(value, list | tuple) else ()
    return [r for r in rows if isinstance(r, Mapping)]


def _record_line(field: Field, record: Mapping[str, object]) -> str:
    """One record of a records field, indented under its item (R2); empty sub-fields left out."""
    cells = [
        f"{sub.name}: {_value(record[sub.name])}"
        for sub in field.fields
        if record.get(sub.name) not in (None, "", [], ())
    ]
    return "  - " + "; ".join(cells)


def _value(value: object) -> str:
    if isinstance(value, Mapping):
        shape = value.get("shape")
        rest = ", ".join(f"{k}={v}" for k, v in value.items() if k != "shape")
        return f"{shape}: {rest}" if shape is not None else rest
    if isinstance(value, list | tuple):
        return ", ".join(_value(v) for v in value)
    return str(value)
