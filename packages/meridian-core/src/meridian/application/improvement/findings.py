"""A finding of a replayed review with its place (MERIDIAN-259): the text of a finding often does
not name the item that it is on."""

from dataclasses import dataclass

from meridian.application.authoring.render import item_lines
from meridian.application.docmodel.evidence import without_markers
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration


@dataclass(frozen=True)
class PlacedFinding:
    """`document`: the type of the document that holds it. `item`: the id of its item, else the
    title of the section. `text`: the item, or the prose of the section."""

    note: str
    document: str
    item: str
    text: str

    def described(self) -> str:
        """The finding and its place, for a reader who does not have the document."""
        return f"{self.note}\n(on {self.item} of the {self.document})\n{self.text}".rstrip()


def placed(
    declaration: Declaration, stored: StoredContent, block_id: str, note: str
) -> PlacedFinding:
    """The finding `note` on the block `block_id` of `stored`, with no evidence marker. Raises
    `LookupError` when a finding cannot be on that block."""
    clean = str(without_markers(note))
    for section in declaration.document_type(stored.document_type).sections:
        if stored.section_headers.get(section.id) == block_id:
            prose = "\n\n".join(b.markdown for b in stored.narrative.get(section.id, ()))
            text = str(without_markers(prose))
            return PlacedFinding(clean, stored.document_type, section.title, text)
        for values in stored.structured.get(section.id, ()):
            if section.item is not None and values["block_id"] == block_id:
                item = str(values.get("id", section.title))
                text = str(without_markers(item_lines(section.item, values)))
                return PlacedFinding(clean, stored.document_type, item, text)
    raise LookupError(f"no section and no item has the block {block_id}")
