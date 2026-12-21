"""The scope that a document offers to its decisions (MERIDIAN-231), against the real store."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest
from test_low_level_state import C2, Design, design, service  # noqa: F401 (fixtures)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel.placement import Component, Placement
from meridian.application.placement.step import PlacementStep
from meridian.application.systems.service import SystemsService


@pytest.fixture
async def systems(meridian_store: MeridianStore, tmp_path: Path) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    yield made
    await made.aclose()


@pytest.fixture
def scopes(meridian_store: MeridianStore, systems: SystemsService) -> DocumentScopes:
    return DocumentScopes(DocumentReads(meridian_store), systems)


async def test_a_tdd_offers_its_system_and_its_modules(
    design: Design, scopes: DocumentScopes, systems: SystemsService, service: AuthoringService
) -> None:
    await systems.create_system("Shop", None)
    assert (await PlacementStep(service, systems).try_now(design.tdd)).state == "done"
    got = await scopes.of(design.tdd)
    assert got is not None and got.system is not None
    assert got.system.name == "Shop"
    assert [m.name for m in got.modules] == ["Api", "Store", "Web"]
    assert got.ids() == {got.system.id, *(m.id for m in got.modules)}


async def test_a_low_level_tdd_offers_its_component_module_and_the_system_of_its_parent(
    design: Design, scopes: DocumentScopes, systems: SystemsService, service: AuthoringService
) -> None:
    await systems.create_system("Shop", None)
    await PlacementStep(service, systems).try_now(design.tdd)
    got = await scopes.of(design.low[C2])
    assert got is not None and got.system is not None
    assert (got.system.name, [m.name for m in got.modules]) == ("Shop", ["Store"])


async def test_a_document_with_no_placement_has_no_scope(
    design: Design, scopes: DocumentScopes, meridian_store: MeridianStore
) -> None:
    prd = next(d.id for d in await meridian_store.list_documents() if d.doc_type == "prd")
    assert await scopes.of(prd) is None
    assert await scopes.of(design.frd) is None


async def test_names_that_match_no_row_give_no_scope(
    design: Design, scopes: DocumentScopes, systems: SystemsService, service: AuthoringService
) -> None:
    assert await scopes.of(design.tdd) is None  # nothing registered
    await PlacementStep(service, systems).try_now(design.tdd)  # modules proposed, no system "Shop"
    got = await scopes.of(design.tdd)
    assert got is not None and got.system is None  # the modules still resolve


async def test_one_module_that_resolves_is_the_scope(
    design: Design, scopes: DocumentScopes, systems: SystemsService, meridian_store: MeridianStore
) -> None:
    ratified = await DocumentReads(meridian_store).ratified_design(design.tdd)
    assert ratified is not None
    only = [c for c in ratified.place.components if c.module == "Store"]
    await systems.plan(
        ratified.ratification_id, design.tdd, replace(ratified.place, components=only)
    )
    got = await scopes.of(design.tdd)
    assert got is not None and got.system is None
    assert [m.name for m in got.modules] == ["Store"]


async def test_confirmed_modules_resolve_with_no_plan_record(
    design: Design, scopes: DocumentScopes, meridian_store: MeridianStore
) -> None:
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    await meridian_store.insert_module(repo.id, "Store", "st", "library")  # confirmed
    got = await scopes.of(design.tdd)
    assert got is not None and got.system is None
    assert [m.name for m in got.modules] == ["Store"]


async def test_a_plan_record_and_no_matching_name_gives_no_scope(
    design: Design, scopes: DocumentScopes, systems: SystemsService, meridian_store: MeridianStore
) -> None:
    ratified = await DocumentReads(meridian_store).ratified_design(design.tdd)
    assert ratified is not None
    other = Placement("Other", "new", [Component("C9", "X", "Nowhere", "new", "r", "new")], True)
    await systems.plan(ratified.ratification_id, design.tdd, other)
    assert await systems.planned(ratified.ratification_id) is not None
    assert await scopes.of(design.tdd) is None
