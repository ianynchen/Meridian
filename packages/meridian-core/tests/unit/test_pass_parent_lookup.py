"""An item whose `parent_item` is on any ancestor gets that item's text in `parent`."""

import json

from meridian.application.assistants.passes import _explain_items, _rate_items
from meridian.domain.authoring.model import StoredContent


def _content(doc_type: str, entries: list[dict[str, object]]) -> StoredContent:
    return StoredContent(
        document_type=doc_type,
        prefix=doc_type.upper(),
        document_header=doc_type,
        section_headers={"s": "S"},
        narrative={},
        structured={"s": tuple(entries)},
    )


PARENT = _content(
    "tdd", [{"id": "TDD-1", "block_id": "b", "authored_by": "a", "text": "parent text"}]
)
GRAND = _content(
    "frd", [{"id": "FRD-1", "block_id": "b", "authored_by": "a", "text": "grandparent text"}]
)
OWN = _content("low", [{"id": "LOW-1", "block_id": "b", "authored_by": "a", "text": "own text"}])


def _item(ref: str) -> dict[str, object]:
    return {"section": "s", "class": "x", "note": "n", "quote": None, "parent_item": ref}


def test_rating_input_finds_a_grandparent_item():
    [entry] = json.loads(_rate_items([_item("FRD-1")], [0], OWN, [PARENT, GRAND], None))
    assert entry["parent"]["text"] == "grandparent text"


def test_the_nearest_ancestor_wins_and_the_parent_still_works():
    twin = _content("frd", [{"id": "TDD-1", "block_id": "b", "authored_by": "a", "text": "far"}])
    [entry] = json.loads(_rate_items([_item("TDD-1")], [0], OWN, [PARENT, twin], None))
    assert entry["parent"]["text"] == "parent text"


def test_explain_input_finds_a_grandparent_item():
    [entry] = json.loads(_explain_items([_item("FRD-1")], [0], OWN, [PARENT, GRAND], None))
    assert entry["parent"]["text"] == "grandparent text"
