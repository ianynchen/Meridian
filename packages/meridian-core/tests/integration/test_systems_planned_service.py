"""The planned component of Systems (MERIDIAN-229), against the real store."""

from pathlib import Path
from uuid import uuid4

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.docmodel.placement import Component, Placement, Ratified, Step
from meridian.application.ports import ScannedModule
from meridian.application.systems.service import SystemsService, Tag

RAT, DOC = uuid4(), uuid4()


@pytest.fixture
async def service(meridian_store: MeridianStore, tmp_path: Path):
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    yield made
    await made.aclose()


def place() -> Placement:
    return Placement("Shop", "new", [
        Component("C1", "Cart", "Checkout", "new", "shop", "new"),
        Component("C2", "Lib", "Auth library", "existing", None, None),
        Component("C3", "Other", "Nowhere", "existing", None, None),
    ], modules_form=True)  # fmt: skip


async def test_plan_makes_the_planned_system_and_modules(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    assert await service.planned(RAT) is None
    assert await service.plan(RAT, DOC, place()) == 2
    [shop] = await meridian_store.systems()
    assert (shop.name, shop.state) == ("Shop", "planned")
    [checkout] = await meridian_store.plan_rows()
    assert (checkout.name, checkout.state, checkout.proposed_system_id) == (
        "Checkout", "proposed", shop.id
    )  # fmt: skip
    assert checkout.planned_by == DOC and checkout.key is None
    assert await service.planned(RAT) == 2


async def test_a_second_plan_returns_the_record_and_adds_nothing(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place())
    assert await service.plan(RAT, DOC, place()) == 2
    assert len(await meridian_store.systems()) == 1
    assert len(await meridian_store.plan_rows()) == 1


async def test_with_repos_in_state_a(service: SystemsService) -> None:
    out = await service.with_repos(place(), RAT)
    assert [c.why for c in out.components] == ["Systems entries are not made yet"] * 3


async def test_with_repos_gives_the_repo_or_the_act(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    lib = await meridian_store.insert_module(repo.id, "Auth library", "lib", "library")
    assert lib.state == "confirmed"
    await service.plan(RAT, DOC, place())
    out = await service.with_repos(place(), RAT)
    lib_c, checkout, other = out.components[1], out.components[0], out.components[2]
    assert (lib_c.repo, lib_c.repo_op, lib_c.why) == ("shop", "existing", None)
    assert checkout.why == "Give the repo of the module Checkout in Systems"
    assert other.why == "No module named Nowhere in Systems"
    assert (isinstance(checkout.why, Step), isinstance(other.why, Step)) == (True, False)
    [plan] = await meridian_store.plan_rows()
    with pytest.raises(LookupError):
        await service.give_repo(plan.id, uuid4())
    await service.give_repo(plan.id, repo.id)
    got = (await service.with_repos(place(), RAT)).components[0]
    assert (got.module, got.repo, got.repo_op) == ("Checkout", "shop", "existing")


async def test_the_old_form_is_returned_as_it_is(service: SystemsService) -> None:
    old = Placement("Shop", "new", [Component("C1", "A", None, None, "r", "new")], False)
    assert await service.with_repos(old, RAT) == old


async def test_confirm_system(service: SystemsService, meridian_store: MeridianStore) -> None:
    await service.plan(RAT, DOC, place())
    [shop] = await meridian_store.systems()
    assert (await service.confirm_system(shop.id)).state == "confirmed"
    with pytest.raises(ValueError, match="Only a planned system can be confirmed"):
        await service.confirm_system(shop.id)


async def test_a_plan_row_keeps_the_own_repo_of_the_component(service: SystemsService) -> None:
    await service.plan(RAT, DOC, place())
    got = (await service.with_repos(place(), RAT)).components[0]
    assert (got.repo, got.repo_op) == ("shop", "new")
    assert got.why == "Give the repo of the module Checkout in Systems"


async def test_a_registered_module_wins_over_a_plan_row(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place())
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    await meridian_store.insert_module(repo.id, "Checkout", "co", "library")  # confirmed
    got = (await service.with_repos(place(), RAT)).components[0]
    assert (got.module, got.repo, got.repo_op, got.why) == ("Checkout", "shop", "existing", None)


async def test_a_scanned_proposed_module_does_not_count(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place())
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    (row,) = await meridian_store.queue_scans([repo.id])
    await meridian_store.start_scan(row.id)
    scanned = ScannedModule("Nowhere", "Nowhere", "Nowhere", {}, "#")
    await meridian_store.finish_scan(row.id, "c" * 40, "0.3.0", None, None, [scanned])
    [seen] = [m for m in await meridian_store.modules([repo.id]) if m.name == "Nowhere"]
    assert seen.state == "proposed"
    out = await service.with_repos(place(), RAT)
    assert out.components[2].why == "No module named Nowhere in Systems"
    assert out.components[2].repo is None  # no repo of the TDD's own goes on


async def test_a_module_that_is_gone_from_the_names_has_no_repo(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    gone = "No module named Checkout in Systems"
    await service.plan(RAT, DOC, place())
    [row] = await meridian_store.plan_rows()
    await service.ignore_module(row.id)  # an ignored plan row
    assert (await service.with_repos(place(), RAT)).components[0].why == gone


async def test_a_retired_planned_module_is_not_a_name(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place())
    [row] = await meridian_store.plan_rows()
    await service.confirm_module(row.id)
    await service.retire_module(row.id)
    got = (await service.with_repos(place(), RAT)).components[0]
    assert (got.why, got.repo, got.repo_op) == (
        "No module named Checkout in Systems", "shop", "new"
    )  # fmt: skip


async def test_a_module_renamed_at_confirm_is_not_the_name_of_the_tdd(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place())
    [row] = await meridian_store.plan_rows()
    await service.confirm_module(row.id, "Cart")
    out = await service.with_repos(place(), RAT)
    assert out.components[0].why == "No module named Checkout in Systems"


async def test_the_old_form_plans_nothing(service: SystemsService) -> None:
    old = Placement("Shop", "new", [Component("C1", "A", None, None, "r", "new")], False)
    assert await service.plan(RAT, DOC, old) == 0
    assert await service.planned(RAT) == 0


async def test_with_repos_with_no_ratification(service: SystemsService) -> None:
    out = await service.with_repos(place(), None)
    assert [c.why for c in out.components] == ["Systems entries are not made yet"] * 3


async def test_confirm_a_system_that_does_not_exist(service: SystemsService) -> None:
    with pytest.raises(LookupError):
        await service.confirm_system(uuid4())


def place_two() -> Placement:
    return Placement("Shop", "new", [
        Component("C1", "Cart", "Checkout", "new", "shop", "new"),
        Component("C2", "Cat", "Catalog", "new", "shop", "new"),
    ], modules_form=True)  # fmt: skip


async def test_modules_view_ends_with_the_group_with_no_repo(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    assert [g.repo for g in await service.modules_view()] == [repo]  # no group with no plan row
    await service.plan(RAT, DOC, place_two())
    *_, last = await service.modules_view()
    assert (last.repo, last.last_ok) == (None, None)
    assert sorted(v.module.name for v in last.modules) == ["Catalog", "Checkout"]
    [shop] = await meridian_store.systems()
    view = last.modules[0]
    assert view.proposed_system == shop
    assert view.acts == ("give_repo", "edit", "confirm", "ignore")
    assert view.tag.text == "confirm the planned module"


async def test_overview_of_a_planned_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place_two())
    [overview] = await service.systems_overview()
    assert overview.tags[0] == Tag("you", "confirm the planned system")
    assert overview.planned_modules == ("Catalog", "Checkout")
    for row in await meridian_store.plan_rows():
        await service.confirm_module(row.id)
    [overview] = await service.systems_overview()
    # its members have no code yet: no scan can be "current"
    assert overview.tags == (Tag("you", "confirm the planned system"),)


async def test_planned_modules_are_the_proposed_plan_rows_and_planned_members(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place_two())
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    rows = {m.name: m for m in await meridian_store.plan_rows()}
    await service.give_repo(rows["Checkout"].id, repo.id)  # a proposed plan row WITH a repo
    await service.ignore_module(rows["Catalog"].id)
    [overview] = await service.systems_overview()
    assert overview.planned_modules == ("Checkout",)
    await service.confirm_module(rows["Checkout"].id)  # now a planned member: still once
    [overview] = await service.systems_overview()
    assert overview.planned_modules == ("Checkout",)


async def test_systems_text_marks_planned_and_lists_modules_in_no_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await service.plan(RAT, DOC, place_two())
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    await meridian_store.insert_module(repo.id, "Lib", "lib", "library")  # confirmed, no system
    [shop] = await meridian_store.systems()
    rows = {m.name: m for m in await meridian_store.plan_rows()}
    await service.give_repo(rows["Checkout"].id, repo.id)
    checkout = await service.confirm_module(rows["Checkout"].id)
    catalog = await service.confirm_module(rows["Catalog"].id)
    assert (checkout.state, catalog.state) == ("planned", "planned")
    await service.remove_module(shop.id, catalog.id)  # a confirm put both into Shop
    assert await service.systems_text() == (
        "Systems:\n"
        "Shop (planned): Checkout (planned, repo shop)\n"
        "In no system: Lib (library, repo shop), Catalog (planned, new repo shop)\n"
        "Repos:\n"
        "shop (git@h:o/shop.git)"
    )


async def test_systems_text_lists_a_not_found_module_in_no_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await meridian_store.create_system("Shop", None)
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    lost = await meridian_store.insert_module(repo.id, "Lost", "lost", "library")
    async with meridian_store._tx() as conn:
        await conn.execute(
            meridian_store._q("UPDATE {s}.module SET state = 'not_found' WHERE id = %s"),
            (lost.id,),
        )
    assert await service.systems_text() == (
        "Systems:\n"
        "Shop: no modules\n"
        "In no system: Lost (library, repo shop)\n"
        "Repos:\n"
        "shop (git@h:o/shop.git)"
    )


async def test_component_repos_has_only_the_components_with_a_repo(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    ratified = Ratified(DOC, RAT, place())
    assert await service.component_repos(None) == {}
    assert await service.component_repos(ratified) == {}  # no Systems entries yet
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    await meridian_store.insert_module(repo.id, "Auth library", "lib", "library")
    await service.plan(RAT, DOC, place())
    # C1 has a module with no repo (the TDD names one), C3 has no module
    assert await service.component_repos(ratified) == {"C2": "shop"}


async def test_component_repos_leaves_out_a_component_that_names_no_module(
    service: SystemsService,
) -> None:
    unnamed = Placement("Shop", "new", [Component("C1", "A", None, None, None, None)], True)
    await service.plan(RAT, DOC, unnamed)
    assert await service.component_repos(Ratified(DOC, RAT, unnamed)) == {}


async def test_component_repos_of_the_old_form_are_those_of_the_tdd(
    service: SystemsService,
) -> None:
    components = [
        Component("C1", "A", None, None, "shop", "existing"),
        Component("C2", "B", None, None, "mobile", "new"),
        Component("C3", "C", None, None, None, None),
    ]
    old = Ratified(DOC, RAT, Placement("Shop", "new", components, modules_form=False))
    assert await service.component_repos(old) == {"C1": "shop", "C2": "mobile"}
