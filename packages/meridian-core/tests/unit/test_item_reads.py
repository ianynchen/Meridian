"""`read_items`: the full text of items and blocks, and the blocks the run has seen."""

from docmodel_fixtures import lltdd_fixture, tdd_fixture

from meridian.application.assistants.item_reads import ItemReads
from meridian.application.docmodel import load_declaration

DECL = load_declaration()


def reads() -> ItemReads:
    return ItemReads(DECL, "T", lltdd_fixture(), {"tdd": tdd_fixture()})


async def test_read_items_returns_full_text_and_records_the_block() -> None:
    r = reads()
    out = await r.read_items(["CD-PRI4-02", "blk-CON-PRI-05"])  # an item id, a block id
    assert "contract: CON-PRI-05" in out  # the item of the document
    assert "detail: d" in out
    assert "id: CON-PRI-05" in out  # the item of the ancestor
    assert "EH-PRI4-17" not in out  # only what was asked for
    assert r.seen == {"blk-CD-PRI4-02", "blk-CON-PRI-05"}


async def test_read_items_names_an_unknown_id() -> None:
    r = reads()
    out = await r.read_items(["EH-PRI4-17", "NOPE-1"])
    assert "NOPE-1" in out
    assert "failure: f" in out
    assert r.seen == {"blk-EH-PRI4-17"}
