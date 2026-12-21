"""The sweep against a real Binnacle on a scratch schema."""

from uuid import uuid4

import pytest
from binnacle_core import AuthorityViolation, Binnacle

from meridian.adapters.store import MeridianStore
from meridian.application.domains.service import DomainsService
from meridian.application.identity import agent, operator
from meridian.application.sweep import (
    DecisionSweep,
    Draft,
    NoOpenRequest,
    SweepItem,
    copy_in,
    decision_id,
)

DOC = uuid4()
RUN = uuid4()


@pytest.fixture
async def sweep(store: Binnacle, meridian_store: MeridianStore) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)


def _item(name: str) -> SweepItem:
    return SweepItem(name, f"blk-{name}", {"name": name}, ())


ITEMS = [_item("OPT-1"), _item("DD-1")]
DRAFTS = [
    Draft(i.item_id, f"ctx {i.item_id}", f"out {i.item_id}", "why", (("alt", "slow"),), "cons")
    for i in ITEMS
]


async def _record(sweep: DecisionSweep) -> None:
    await sweep.record(document_id=DOC, title="T", run_id=RUN, items=ITEMS, drafts=DRAFTS)


async def test_record_lists_waiting_with_refs(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep)
    listed = await sweep.listing(DOC)
    assert sorted((d.item, d.status) for d in listed) == [("DD-1", "waiting"), ("OPT-1", "waiting")]
    rec = (await store.get_many([decision_id(DOC, ITEMS[0])]))[0]
    assert rec.source == "meridian-portal"
    assert rec.metadata == {"item": "OPT-1", "document": "T"}
    assert [(r.role, r.kind, r.identifier, r.note) for r in rec.refs] == [
        ("evidence", "meridian-run", str(RUN), None),
        ("evidence", "meridian-document", str(DOC), None),
        ("evidence", "meridian-block", f"{DOC}#blk-OPT-1", "OPT-1"),
    ]
    assert len((await store.queue(kinds=["promote"])).items) == 2


async def test_record_is_idempotent(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep)
    await _record(sweep)
    assert len(await sweep.listing(DOC)) == 2
    assert len((await store.queue(kinds=["promote"])).items) == 2
    assert await sweep.pending(DOC, ITEMS) == []


async def test_decline(sweep: DecisionSweep) -> None:
    await _record(sweep)
    await sweep.decline(decision_id(DOC, ITEMS[1]), operator(), "Not ours")
    assert {d.item: d.status for d in await sweep.listing(DOC)} == {
        "OPT-1": "waiting",
        "DD-1": "declined",
    }


async def test_decline_files_a_missing_request(
    sweep: DecisionSweep, store: Binnacle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A decision recorded but never recommended: the run stopped between the two calls."""
    real = store.recommend

    async def lost(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(store, "recommend", lost)
    await _record(sweep)
    monkeypatch.setattr(store, "recommend", real)
    assert (await store.queue(kinds=["promote"])).items == []
    await sweep.decline(decision_id(DOC, ITEMS[1]), operator(), "Not ours")
    assert {d.item: d.status for d in await sweep.listing(DOC)} == {
        "OPT-1": "waiting",
        "DD-1": "declined",
    }


async def test_agent_cannot_decline(sweep: DecisionSweep) -> None:
    await _record(sweep)
    with pytest.raises(AuthorityViolation):
        await sweep.decline(decision_id(DOC, ITEMS[0]), agent(), "no")


async def test_decline_twice_has_no_open_request(sweep: DecisionSweep) -> None:
    await _record(sweep)
    await sweep.decline(decision_id(DOC, ITEMS[0]), operator(), "no")
    with pytest.raises(NoOpenRequest):
        await sweep.decline(decision_id(DOC, ITEMS[0]), operator(), "no")


async def test_context(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep)
    did = decision_id(DOC, ITEMS[0])
    source = (await store.get_many([did]))[0]
    await store.promote_refined([did], copy_in(source, "architecture"), operator())
    promoted, provisional = await sweep.context()
    assert [d.metadata["item"] for d in promoted] == ["OPT-1"]
    assert [d.metadata["item"] for d in provisional] == ["DD-1"]


async def test_exists_finds_a_record_by_its_store_id(sweep: DecisionSweep) -> None:
    await _record(sweep)
    assert await sweep.exists(str(decision_id(DOC, ITEMS[0])))
    assert not await sweep.exists(str(uuid4()))
    assert not await sweep.exists("meridian:DEC-9999")  # a global id that no ingest stored


async def test_record_text_gives_the_stored_record(sweep: DecisionSweep) -> None:
    await _record(sweep)
    did = str(decision_id(DOC, ITEMS[0]))
    assert await sweep.record_text(did) == (
        f"{did}: out OPT-1\nContext: ctx OPT-1\nReasoning: why\nConsequences: cons"
    )
    assert await sweep.record_text(str(uuid4())) is None
