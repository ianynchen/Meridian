"""`read_items`: the full text of items and blocks, and the blocks the run has seen."""

from docmodel_fixtures import lltdd_fixture, tdd_fixture

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel.content import NarrativeBlock

DECL = load_declaration()


def reads() -> ItemReads:
    return ItemReads(DECL, "T", lltdd_fixture(), {"tdd": tdd_fixture()}, ReadBudget())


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


async def test_read_items_after_the_budget_answers_the_budget_text() -> None:
    budget = ReadBudget(100)
    r = ItemReads(DECL, "T", lltdd_fixture(), {"tdd": tdd_fixture()}, budget)
    assert await r.read_items(["CD-PRI4-02"]) != BUDGET_USED  # about 85 of 100 characters
    assert not budget.reached
    assert await r.read_items(["EH-PRI4-17"]) == BUDGET_USED
    assert budget.reached
    assert r.seen == {"blk-CD-PRI4-02"}  # a refused read records no block


async def test_a_known_block_that_is_not_rendered_is_named_unknown() -> None:
    blk = NarrativeBlock(block_id="blk-x", markdown="m", text="m", authored_by="agent:x")
    stored = lltdd_fixture().model_copy(update={"narrative": {"contract-details": (blk,)}})
    r = ItemReads(DECL, "T", stored, {}, ReadBudget())
    out = await r.read_items(["blk-x"])
    assert "blk-x" in out
    assert r.seen == set()
