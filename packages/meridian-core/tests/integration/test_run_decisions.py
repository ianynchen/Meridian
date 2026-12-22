"""The promoted decisions a run reads: selected by its modules and systems (MERIDIAN-222)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID, uuid4

import pytest
from test_decisions_waiting import World, awaiting_design, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import C1, C2, Design, design, service  # noqa: F401 (fixtures)
from test_review_decisions import review_prompt
from test_revise_runner import saved_prd

from meridian.application.authoring import AuthoringService
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.identity import operator
from meridian.application.placement.step import PlacementStep
from meridian.application.systems.service import SystemsService


@pytest.fixture
async def placed(
    world: World, systems: SystemsService, service: AuthoringService
) -> dict[str, UUID]:
    """Decisions on module Api, module Store, system Shop, system Cart (lists Api) and one not
    pinned; the TDD is placed in Shop."""
    cart = await systems.create_system("Cart", None)
    await systems.add_modules(cart.id, [world.api.id])
    await PlacementStep(service, systems).try_now(world.design.tdd)
    return {
        "api": await world.long_term("api", ("module", world.api.id)),
        "store": await world.long_term("store", ("module", world.store_module.id)),
        "shop": await world.long_term("shop", ("system", world.shop.id)),
        "cart": await world.long_term("cart", ("system", cart.id)),
        "free": await world.long_term("free"),
    }


@pytest.fixture
def runs(world: World, systems: SystemsService, scopes: DocumentScopes) -> RunDecisions:
    awaiting = awaiting_design(world.store, world.meridian)
    return RunDecisions(scopes, awaiting, systems, world.sweep)


def ids(found: list) -> set[UUID]:  # type: ignore[type-arg]
    return {d.decision_id for d in found}


async def test_a_low_level_tdd_gets_its_module_its_systems_and_the_not_pinned(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_document(world.design.low[C1])
    assert ids(got) == {placed[k] for k in ("api", "shop", "cart", "free")}


async def test_a_tdd_gets_its_system_and_the_modules_of_its_components(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_document(world.design.tdd)
    assert ids(got) == set(placed.values())


async def test_a_work_order_gets_the_module_of_its_component(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_work_order(world.design.tdd, C1)
    assert ids(got) == ids(await runs.for_document(world.design.low[C1]))
    assert placed["store"] not in ids(got)


async def test_a_prd_with_no_design_gets_only_the_not_pinned(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    prd = await saved_prd(service)  # no FRD, no TDD below it
    assert ids(await runs.for_document(prd)) == {placed["free"]}


async def test_a_prd_gets_the_scope_of_its_ratified_tdd(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    docs = await world.meridian.list_documents()
    prd = next(d.id for d in docs if d.doc_type == "prd")
    assert ids(await runs.for_document(prd)) == set(placed.values())


async def test_more_than_fifty_decisions_of_a_module_are_all_read(
    world: World, runs: RunDecisions
) -> None:
    made = {await world.long_term(f"d{n}", ("module", world.api.id)) for n in range(51)}
    assert made <= ids(await runs.for_document(world.design.low[C1]))


async def test_a_discarded_decision_is_not_read(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    await Discarder(world.store).discard(placed["api"], "Not a decision.", operator())
    assert placed["api"] not in ids(await runs.for_document(world.design.low[C1]))


async def test_the_line_of_a_decision(world: World) -> None:
    did = await world.long_term("Use X")
    (d,) = await world.store.get_many([did])
    assert decision_line(d) == f"- {did}: Use X (context: s)"


async def test_a_tdd_review_reads_the_decisions_of_its_modules_only(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    other = await world.long_term("elsewhere", ("module", uuid4()))
    prompt = await review_prompt(service, world.sweep, world.design.tdd, runs)
    lines = {k: decision_line((await world.store.get_many([i]))[0]) for k, i in placed.items()}
    (far,) = await world.store.get_many([other])
    assert lines["api"] in prompt and decision_line(far) not in prompt
