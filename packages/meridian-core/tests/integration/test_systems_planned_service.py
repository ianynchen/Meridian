"""The planned component of Systems (MERIDIAN-229), against the real store."""

from pathlib import Path
from uuid import uuid4

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.docmodel.placement import Component, Placement
from meridian.application.ports import ScannedModule
from meridian.application.systems.service import SystemsService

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
    assert other == place().components[2]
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
    assert out.components[2] == place().components[2]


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
