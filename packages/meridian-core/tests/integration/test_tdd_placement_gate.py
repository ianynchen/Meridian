"""The TDD's system and each component's repo at Ratify, through the real service, store and
systems service (docs/superpowers/specs/2026-12-07-tickets-design.md, Part 1, "Checks")."""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_frd import latest, prd, reviewed
from test_low_level_state import edit
from test_tdd_ratify import add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import PlannedModule, Registered
from meridian.application.systems.service import SystemsService

SYSTEM = "Design Summary: Name the system that this design changes"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
async def systems(meridian_store: MeridianStore, tmp_path: Path):
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    yield made
    await made.aclose()


async def tdd(service: AuthoringService, store: MeridianStore, **placed: str | None) -> UUID:
    """A complete, reviewed TDD with the component Api (and, with `store_repo`, a second
    component Store with that repo)."""
    store_repo = placed.pop("store_repo", None)
    _, _, tdd_id = await chain(service, store)
    await complete_tdd(service, store, tdd_id, **placed)  # type: ignore[arg-type]
    if store_repo is not None:
        await add(service, store, tdd_id, "components",
                  {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps.",
                   "module": "Store", "module_op": "new", "repo": store_repo,
                   "repo_op": "new"})  # fmt: skip
    await reviewed(service, tdd_id)
    return tdd_id


async def refused(service: AuthoringService, store: MeridianStore, tdd_id: UUID) -> str:
    seq = (await store.latest_revision(tdd_id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused) as refusal:
        await service.ratify(tdd_id, revision_seq=seq, actor=operator())
    return refusal.value.reason


async def test_a_tdd_with_no_system_and_no_repo_saves_and_ratify_names_them(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    tdd_id = await tdd(service, meridian_store, system=None, repo=None)  # each save passed
    row = await meridian_store.latest_revision(tdd_id)
    assert row is not None and row.declaration_version == 29
    reasons = (await service.gate(tdd_id)).reasons
    assert SYSTEM in reasons
    assert "New & Changed Components: Name the repo of Api" in reasons
    assert await refused(service, meridian_store, tdd_id) == SYSTEM


async def test_a_v26_tdd_is_not_refused_for_its_system_or_repos(
    meridian_store: MeridianStore,
) -> None:
    v26 = AuthoringService(meridian_store, load_declaration(26))
    tdd_id = await tdd(v26, meridian_store, system=None, module=None, repo=None)
    assert (await v26.gate(tdd_id)).reasons == ()


async def test_with_no_systems_the_gate_names_the_system(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    tdd_id = await tdd(service, meridian_store)
    reason = "Design Summary: No system named Shop in Systems: add it in Systems, or mark it new"
    repo = (
        "New & Changed Components: Api: no repo named api in Systems: add it in Systems or mark"
        " it new"
    )
    assert (await service.gate(tdd_id)).reasons == (reason, repo)
    assert await refused(service, meridian_store, tdd_id) == reason


async def test_the_gate_checks_each_repo_against_the_system(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    await systems.create_system("Shop", None)
    await systems.add_repo("git@github.com:acme/orders.git", "main", None)
    tdd_id = await tdd(service, meridian_store, repo="web", store_repo="orders")
    unknown = (
        "New & Changed Components: Api: no repo named web in Systems: add it in Systems or mark"
        " it new"
    )
    exists = (
        "New & Changed Components: Store: a repo named orders exists in Systems: mark it existing"
    )
    assert (await service.gate(tdd_id)).reasons == (unknown, exists)
    await edit(service, meridian_store, tdd_id, "components", 0, repo="orders")
    await edit(service, meridian_store, tdd_id, "components", 1, repo="stock")
    await reviewed(service, tdd_id)
    assert (await service.gate(tdd_id)).reasons == ()
    await ratify(service, meridian_store, tdd_id)


async def test_a_repo_renamed_after_the_tdd_named_it_is_unknown(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    await systems.create_system("Shop", None)
    repo = await systems.add_repo("git@github.com:acme/api.git", "main", None)
    tdd_id = await tdd(service, meridian_store)
    assert (await service.gate(tdd_id)).reasons == ()
    await systems.update_repo(repo.id, repo.url, "main", None, "backend")
    reason = (
        "New & Changed Components: Api: no repo named api in Systems: add it in Systems or mark"
        " it new"
    )
    assert (await service.gate(tdd_id)).reasons == (reason,)
    assert await refused(service, meridian_store, tdd_id) == reason
    assert (await latest(meridian_store, tdd_id)).structured["components"][0]["repo"] == "api"


async def test_ratify_accepts_a_new_system_and_a_new_module(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    await systems.add_repo("git@github.com:acme/api.git", "main", None)
    tdd_id = await tdd(service, meridian_store, system="Fresh", system_op="new")
    assert (await service.gate(tdd_id)).reasons == ()
    await ratify(service, meridian_store, tdd_id)


async def test_ratify_refuses_an_unknown_module(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    await systems.create_system("Shop", None)
    tdd_id = await tdd(service, meridian_store, module="Ghost", module_op="existing")
    reason = (
        "New & Changed Components: Api: no module named Ghost in Systems: confirm it in Systems,"
        " or mark it new"
    )
    assert (await service.gate(tdd_id)).reasons == (reason,)
    assert await refused(service, meridian_store, tdd_id) == reason


async def test_a_new_revision_of_a_planned_system_is_refused_as_new(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> None:
    service.use_systems(systems.registered)
    await systems.add_repo("git@github.com:acme/api.git", "main", None)
    tdd_id = await tdd(service, meridian_store, system="Shop", system_op="new")
    await ratify(service, meridian_store, tdd_id)
    await meridian_store.record_plan(
        uuid4(), tdd_id, "Shop", "Shop", [PlannedModule("Api", None, "api")]
    )  # the entries of the first ratification
    await edit(service, meridian_store, tdd_id, "components", 0, responsibility="Serves.")
    await reviewed(service, tdd_id)
    reason = "Design Summary: Shop exists in Systems: mark it existing"
    assert reason in (await service.gate(tdd_id)).reasons
    assert await refused(service, meridian_store, tdd_id) == reason


async def test_the_gate_of_a_prd_does_not_read_the_registry(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    calls = []

    async def lookup() -> Registered:
        calls.append(1)
        return Registered(frozenset(), frozenset(), frozenset())

    service.use_systems(lookup)
    prd_id = await prd(service, ratify=False)
    await service.gate(prd_id)
    assert calls == []
