"""What the entries and the shared run code both need to read a document's content."""

from collections.abc import Mapping, Sequence

from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, ReviewItem

#: The section a describe run changes, and the only one (high-level TDD §2). Every run on a
#: document of the `design` stream reads the sources (owner decision 6, 2026-11-18); this
#: section is the high-level TDD's, and only a type that has it gets the prompt sentences and
#: the tool-limit finding about it.
DESCRIBE_SECTION = "current-architecture"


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
