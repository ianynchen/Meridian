"""Start the TDD: a child created from its ratified parent, not extracted (TDD slice 1)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from test_frd import G2, goal_block, latest, reviewed
from test_store_parent_state import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.authoring import service as service_module
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import ChildExists


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def add_feature(service: AuthoringService, store: MeridianStore, frd_id: UUID) -> int:
    """An operator save on the FRD; returns the new revision's seq."""
    prd_id = (await service.parent_status(frd_id)).parent_id  # type: ignore[union-attr]
    block = await goal_block(store, prd_id, G2)
    item = {"name": "Late alerts", "summary": "Warns.", "goals": [G2], "derived_from": [block]}
    base = await store.latest_revision(frd_id)
    assert base is not None
    saved = await service.add_item(frd_id, "features", item, base_seq=base.seq, actor=operator())
    return saved.seq


async def test_start_child_on_a_ratified_frd_makes_the_tdd(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    tdd = await service.start_child(frd_id, operator())
    assert (tdd.doc_type, tdd.parent_id, tdd.title, tdd.prefix) == ("tdd", frd_id, "Acme", "ACME")
    assert await service.children_of(frd_id) == [tdd]
    [revision] = [await meridian_store.latest_revision(tdd.id)]
    assert revision is not None
    assert (revision.seq, revision.saved_by) == (1, operator().as_str())
    [link] = (await latest(meridian_store, tdd.id)).structured["parent-frd-link"]
    assert (link["frd"], link["authored_by"]) == (str(frd_id), engine().as_str())


async def test_start_child_refuses_an_unratified_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    await add_feature(service, meridian_store, frd_id)
    with pytest.raises(
        ValueError, match="^Start the TDD needs the FRD's latest revision ratified$"
    ):
        await service.start_child(frd_id, operator())


async def test_start_child_refuses_an_agent_and_a_document_without_such_a_child(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    with pytest.raises(ValueError, match="only a human can"):
        await service.start_child(frd_id, agent())
    with pytest.raises(ValueError, match="^Only a document with a child type created from it"):
        await service.start_child(prd_id, operator())


async def test_second_start_raises_child_exists(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    await service.start_child(frd_id, operator())
    with pytest.raises(ChildExists, match="already has its TDD"):
        await service.start_child(frd_id, operator())


async def test_extract_base_refuses_a_ratified_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    with pytest.raises(ValueError, match="^Only a document with a child type can be extracted$"):
        await service.extract_base(frd_id)


async def test_an_frd_save_makes_the_tdd_draft_with_the_frd_message(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    tdd = await service.start_child(frd_id, operator())
    seq = await add_feature(service, meridian_store, frd_id)
    reason = f"The FRD changed (revision {seq}, not ratified)"
    assert await service.parent_notice(tdd.id) == reason
    assert reason in (await service.gate(tdd.id)).reasons


async def test_the_frd_gate_names_a_running_tdd_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    tdd = await service.start_child(frd_id, operator())
    await service.start_run(tdd.id, "revise", None)
    expected = "The TDD has a run working; wait for it to finish"
    assert expected in (await service.gate(frd_id)).reasons


async def test_migration_0007_accepts_describe_runs(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    tdd = await service.start_child(frd_id, operator())
    revision = await meridian_store.latest_revision(tdd.id)
    assert revision is not None
    run = await service.start_run(tdd.id, "describe", revision.id)
    assert run.verb == "describe"


class _HostAhead(datetime):
    """The host clock an hour ahead of the database's."""

    @classmethod
    def now(cls, tz=None):  # type: ignore[no-untyped-def,override]
        return datetime.now(UTC) + timedelta(hours=1)


async def test_the_diff_base_does_not_compare_the_host_clock_with_the_database_clock(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    with monkeypatch.context() as clock:
        clock.setattr(service_module, "datetime", _HostAhead)
        _, frd_id = await ratified_frd(service, meridian_store)  # ratified_at: an hour late
    base = await meridian_store.latest_revision(frd_id)
    assert base is not None
    tdd = await service.start_child(frd_id, operator())
    feat = (await latest(meridian_store, frd_id)).structured["features"][0]
    fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
    saved = await service.save(
        frd_id, base_seq=base.seq, proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(feat["block_id"]), fields={**fields, "name": "Late"})],
    )  # fmt: skip
    await reviewed(service, frd_id)
    await service.ratify(frd_id, revision_seq=saved.seq, actor=operator())

    assert await service.parent_diff_base(tdd.id) == base.id
