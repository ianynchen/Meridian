"""Where an item of a document above lives (MERIDIAN-132): its document and its block."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID

from test_frd import latest
from test_integration_plan_runner import components
from test_low_level_state import service  # noqa: F401 (fixture)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.identity import operator


async def test_places_reach_the_frd_from_an_integration_plan(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    plan = await service.start_child(ready.tdd, operator(), child_type="integration-plan")
    frd_id = (await meridian_store.get_document(ready.tdd)).parent_id  # type: ignore[union-attr]
    assert frd_id is not None
    places = await service.ancestor_item_places(plan.id)
    entries = (await latest(meridian_store, frd_id)).structured["acceptance-criteria"]
    entry = next(e for e in entries if e["id"] == ready.criterion)
    assert places[ready.criterion] == (frd_id, UUID(str(entry["block_id"])))


async def test_the_nearer_ancestor_wins(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    plan = await service.start_child(ready.tdd, operator(), child_type="integration-plan")
    places = await service.ancestor_item_places(plan.id)
    homes = await service.ancestor_item_homes(plan.id)
    assert {k: v[0] for k, v in places.items()} == homes
    flow = str((await latest(meridian_store, ready.tdd)).structured["key-flows"][0]["id"])
    assert places[flow][0] == ready.tdd
