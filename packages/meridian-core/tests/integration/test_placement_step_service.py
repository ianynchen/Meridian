"""The placement step with the real authoring service, store and Systems (MERIDIAN-229)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from uuid import UUID

from test_tdd_placement_gate import service, systems, tdd  # noqa: F401 (fixtures)
from test_tdd_ratify import ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.placement.step import PlacementState, PlacementStep
from meridian.application.systems.service import SystemsService


async def settled(step: PlacementStep, document_id: UUID) -> PlacementState:
    for _ in range(500):
        found = await step.state(document_id)
        if found.state != "waiting":
            return found
        await asyncio.sleep(0.01)
    raise AssertionError("the step did not reach state B")


async def entries(store: MeridianStore) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    systems = [(s.name, s.state) for s in await store.systems()]
    return systems, [(m.name, m.state) for m in await store.plan_rows()]


async def test_ratify_ends_in_state_b_with_the_entries(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    step = PlacementStep(service, systems, waits=(0,))
    service.on_ratified(step.ratified)
    tdd_id = await tdd(service, meridian_store, system_op="new", module="Checkout", repo="shop")
    await ratify(service, meridian_store, tdd_id)
    assert await settled(step, tdd_id) == PlacementState("done", None, 2)
    assert await entries(meridian_store) == ([("Shop", "planned")], [("Checkout", "proposed")])
    await step.aclose()


async def test_a_document_of_a_type_with_no_placement_gets_no_try(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    told: list[UUID] = []
    service.on_ratified(told.append)
    tdd_id = await tdd(service, meridian_store, system_op="new", module="Checkout", repo="shop")
    await ratify(service, meridian_store, tdd_id)
    assert told == [tdd_id]  # the PRD and the FRD that the chain ratified are not in it
    step = PlacementStep(service, systems, waits=(0,))
    assert [r.document_id for r in await service.ratified_designs()] == [tdd_id]
    assert (await step.state(await _prd_of(meridian_store))).state == "none"


async def _prd_of(store: MeridianStore) -> UUID:
    return next(d.id for d in await store.list_documents() if d.doc_type == "prd")


async def test_a_restart_in_state_a_makes_the_entries(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    tdd_id = await tdd(service, meridian_store, system_op="new", module="Checkout", repo="shop")
    await ratify(service, meridian_store, tdd_id)  # no step yet: state A
    assert await entries(meridian_store) == ([], [])
    step = PlacementStep(service, systems, waits=(0,))
    assert (await step.state(tdd_id)).state == "waiting"
    await step.start()
    assert await settled(step, tdd_id) == PlacementState("done", None, 2)
    assert await entries(meridian_store) == ([("Shop", "planned")], [("Checkout", "proposed")])
    await step.aclose()
