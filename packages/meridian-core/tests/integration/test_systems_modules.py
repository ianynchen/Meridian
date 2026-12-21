"""The acts of a person on a module and the Modules view (MERIDIAN-219), against the real store."""

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.ports import ModuleRow, NameTaken, RepoRow, ScannedModule, SystemRow
from meridian.application.systems.service import SystemsService, Tag


@pytest.fixture
async def service(meridian_store: MeridianStore, tmp_path: Path):
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    yield made
    await made.aclose()


async def repo_of(store: MeridianStore, name: str = "shop") -> RepoRow:
    return await store.add_repo(f"git@h:o/{name}.git", "main", None, name)


def scanned(key: str, inbound: dict[str, int] | None = None) -> ScannedModule:
    return ScannedModule(key, key, key, inbound or {}, "#")


async def scan(store: MeridianStore, repo: RepoRow, *modules: ScannedModule) -> list[ModuleRow]:
    """A successful scan that finds `modules`; the repo's modules after it."""
    (row,) = await store.queue_scans([repo.id])
    await store.start_scan(row.id)
    await store.finish_scan(row.id, "c" * 40, "0.3.0", None, None, list(modules))
    return await store.modules([repo.id])


async def migrated(store: MeridianStore, repo: RepoRow, name: str, system: SystemRow) -> UUID:
    """A proposed module as 0048 makes it: no `seen_at`, a note of the repo's old system."""
    module = uuid4()
    async with store._tx() as conn:
        await conn.execute(
            store._q(
                "INSERT INTO {s}.module (id, repo_id, name, key, path, state, proposed_system_id)"
                " VALUES (%s, %s, %s, %s, %s, 'proposed', %s)"
            ),
            (module, repo.id, name, name, name, system.id),
        )
    return module


async def test_confirm_puts_a_migrated_module_into_its_noted_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    module = await migrated(meridian_store, await repo_of(meridian_store), "core", system)
    [repo_modules] = await service.modules_view()
    [view] = repo_modules.modules
    assert view.proposed_system == system
    assert view.tag == Tag("you", "confirm the module", "From the documents of an earlier scan.")
    assert (view.kind_why, view.acts) == (
        "not known: scan the repo, or set it", ("edit", "confirm", "ignore"),
    )  # fmt: skip
    row = await service.confirm_module(module)
    assert row.state == "confirmed" and row.proposed_system_id is None
    assert await meridian_store.members(system.id) == [module]
    [view] = (await service.modules_view())[0].modules
    assert view.systems == (system,) and view.proposed_system is None


async def test_confirm_with_a_deleted_noted_system_confirms_into_no_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    module = await migrated(meridian_store, await repo_of(meridian_store), "core", system)
    await service.delete_system(system.id)
    [view] = (await service.modules_view())[0].modules
    assert view.proposed_system is None
    row = await service.confirm_module(module)
    assert (row.state, row.proposed_system_id) == ("confirmed", None)
    assert await meridian_store.systems_of_modules([module]) == {module: []}


async def test_confirm_with_a_taken_name_is_refused(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    [first] = await scan(meridian_store, await repo_of(meridian_store, "a"), scanned("core"))
    [second] = await scan(meridian_store, await repo_of(meridian_store, "b"), scanned("core"))
    await service.confirm_module(first.id)
    with pytest.raises(NameTaken, match="^A module named core exists: give this one another name$"):
        await service.confirm_module(second.id)
    assert (await meridian_store.module(second.id)) == second  # nothing changed
    assert (await service.confirm_module(second.id, " billing-core ")).name == "billing-core"


async def test_a_module_name_is_one_short_line(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    [module] = await scan(meridian_store, await repo_of(meridian_store), scanned("core"))
    for name, text in (
        ("  ", "A module needs a name"),
        ("a\nb", "A module name is one line"),
        ("x" * 81, "A module name is at most 80 characters"),
    ):
        with pytest.raises(ValueError, match=f"^{text}$"):
            await service.confirm_module(module.id, name)
    assert (await meridian_store.module(module.id)) == module


async def test_only_a_proposed_module_is_confirmed_or_ignored(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    [module] = await scan(meridian_store, await repo_of(meridian_store), scanned("core"))
    await service.confirm_module(module.id)
    with pytest.raises(ValueError, match="^Only a proposed module can be confirmed$"):
        await service.confirm_module(module.id)
    with pytest.raises(ValueError, match="^Only a proposed module can be ignored$"):
        await service.ignore_module(module.id)
    with pytest.raises(LookupError):
        await service.confirm_module(uuid4())


async def test_two_confirms_at_the_same_moment_pass_once(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    module = await migrated(meridian_store, await repo_of(meridian_store), "core", system)
    results = await asyncio.gather(
        service.confirm_module(module), service.confirm_module(module), return_exceptions=True
    )
    assert sorted(type(r).__name__ for r in results) == ["ModuleRow", "ValueError"]
    assert await meridian_store.members(system.id) == [module]


async def test_an_ignored_module_is_not_proposed_by_the_next_scan(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    [module] = await scan(meridian_store, repo, scanned("core"))
    await service.ignore_module(module.id)
    await scan(meridian_store, repo, scanned("core"))  # a second scan returns the same key
    assert [v.module.key for r in await service.modules_view() for v in r.modules] == []
    assert [m.state for m in await meridian_store.modules([repo.id])] == ["ignored"]


async def test_a_kind_set_by_a_person_shows_the_scan_value(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    [module] = await scan(meridian_store, await repo_of(meridian_store), scanned("core"))
    await service.update_module(module.id, module.name, "service")  # the scan said library
    [view] = (await service.modules_view())[0].modules
    assert (view.module.kind, view.kind_why) == ("service", "the scan says library")
    row = await service.update_module(module.id, "core-lib", None)  # back to the scan's kind
    assert (row.name, row.kind, row.kind_source) == ("core-lib", "library", "scan")


async def test_a_rename_keeps_an_unknown_kind_unknown(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    module = await migrated(meridian_store, await repo_of(meridian_store), "core", system)
    row = await service.update_module(module, "core-lib", None)
    assert (row.name, row.kind, row.kind_source) == ("core-lib", None, None)


async def test_the_scan_kind_cannot_be_taken_when_the_scan_gave_none(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    added = await service.add_module(repo.id, "web", "apps/web", "service")
    with pytest.raises(ValueError, match="^The scan gave no kind for this module: choose one$"):
        await service.update_module(added.id, "web", None)


async def test_the_kind_line_of_a_scanned_service(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    await scan(meridian_store, repo, scanned("apps/api", {"rest": 41}))
    [repo_modules] = await service.modules_view()
    [view] = repo_modules.modules
    assert view.kind_why == "from the scan: 41 inbound endpoints (REST)"
    assert repo_modules.repo == repo and repo_modules.last_ok is not None
    seen = view.module.seen_at
    assert seen is not None
    when = seen.astimezone()
    assert view.tag.why == f"The scan found it on {when.day} {when:%b}."


async def test_a_module_added_by_hand(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    row = await service.add_module(repo.id, "Meridian web", "apps/meridian-web", "service")
    assert (row.key, row.state, row.kind_source) == (None, "confirmed", "person")
    [view] = (await service.modules_view())[0].modules
    assert view.tag == Tag("none", "not scanned") and view.acts == ("edit", "retire")
    assert view.kind_why == ""
    with pytest.raises(ValueError, match="^A module at apps/meridian-web exists in shop$"):
        await service.add_module(repo.id, "Other", "apps/meridian-web", "library")
    with pytest.raises(NameTaken, match="^A module named Meridian web exists: give"):
        await service.add_module(repo.id, "Meridian web", "apps/other", "library")


async def test_a_path_that_leaves_the_repo_is_refused(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    for path in ("../other", "/etc", "apps/../../x"):
        with pytest.raises(ValueError, match="A path stays inside the repo"):
            await service.add_module(repo.id, "x", path, "library")


async def test_a_path_has_one_form_for_the_duplicate_check(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    row = await service.add_module(repo.id, "Web", "./apps/web/", "service")
    assert row.path == "apps/web"
    with pytest.raises(ValueError, match="^A module at apps/web exists in shop$"):
        await service.add_module(repo.id, "Other", "apps/web", "library")
    root = await service.add_module(repo.id, "Root", ".", "library")
    assert root.path == ""
    with pytest.raises(ValueError, match="^A module at the repo root exists in shop$"):
        await service.add_module(repo.id, "Again", "", "library")


async def test_a_rename_to_the_name_of_a_confirmed_module_is_refused(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    await service.add_module(repo.id, "Web", "apps/web", "service")
    other = await service.add_module(repo.id, "Api", "apps/api", "service")
    with pytest.raises(NameTaken, match="^A module named Web exists: give this one another name$"):
        await service.update_module(other.id, "Web", "service")


async def test_a_kind_is_a_service_or_a_library(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    with pytest.raises(ValueError, match="^A module is a service or a library$"):
        await service.add_module(repo.id, "Web", "apps/web", "app")  # type: ignore[arg-type]
    row = await service.add_module(repo.id, "Web", "apps/web", "service")
    with pytest.raises(ValueError, match="^A module is a service or a library$"):
        await service.update_module(row.id, "Web", "app")  # type: ignore[arg-type]


async def test_link_gives_a_renamed_module_its_new_key(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    repo = await repo_of(meridian_store)
    [old] = await scan(meridian_store, repo, scanned("apps/old-name"))
    await service.confirm_module(old.id)
    await meridian_store.add_members(system.id, [old.id])
    modules = await scan(meridian_store, repo, scanned("apps/new-name", {"grpc": 2}))
    found = next(m for m in modules if m.key == "apps/new-name")
    [view_found, view_old] = (await service.modules_view())[0].modules  # by name
    assert view_old.tag == Tag(
        "you", "not found in the last scan", "Link it to a module, or retire it."
    )
    assert (view_old.acts, view_found.module.id) == (("link", "retire"), found.id)

    row = await service.link_module(old.id, found.id)
    assert (row.id, row.key, row.state) == (old.id, "apps/new-name", "confirmed")
    assert (row.path, row.inbound, row.scan_kind, row.seen_at) == (
        "apps/new-name", {"grpc": 2}, "service", found.seen_at,
    )  # fmt: skip
    assert await meridian_store.module(found.id) is None
    assert await meridian_store.members(system.id) == [old.id]
    [doc] = await meridian_store.documents([repo.id])
    assert doc.module_id == old.id


async def test_link_needs_a_not_found_module_and_a_proposed_one_of_its_repo(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    repo = await repo_of(meridian_store)
    [old] = await scan(meridian_store, repo, scanned("apps/old"))
    with pytest.raises(ValueError, match="^Only a module not found in the last scan can be"):
        await service.link_module(old.id, old.id)
    await service.confirm_module(old.id)
    modules = await scan(meridian_store, repo, scanned("apps/new"))
    found = next(m for m in modules if m.key == "apps/new")
    [elsewhere] = await scan(meridian_store, await repo_of(meridian_store, "b"), scanned("x"))
    with pytest.raises(ValueError, match="^Link it to a proposed module of the same repo$"):
        await service.link_module(old.id, elsewhere.id)
    with pytest.raises(LookupError):
        await service.link_module(old.id, uuid4())
    assert (await meridian_store.module(found.id)) == found


async def test_retire_takes_the_module_out_of_every_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    other = await service.create_system("Ops", None)
    [module] = await scan(meridian_store, await repo_of(meridian_store), scanned("core"))
    await service.confirm_module(module.id)
    await meridian_store.add_members(system.id, [module.id])
    await meridian_store.add_members(other.id, [module.id])
    await service.retire_module(module.id)
    assert await meridian_store.members(system.id) == []
    assert await meridian_store.members(other.id) == []
    assert [v for r in await service.modules_view() for v in r.modules] == []
    with pytest.raises(
        ValueError, match="^Only a confirmed, planned or not found module can be retired$"
    ):
        await service.retire_module(module.id)


async def test_a_member_is_removed_from_one_system(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("Shop", None)
    [module] = await scan(meridian_store, await repo_of(meridian_store), scanned("core"))
    await meridian_store.confirm_module(module.id, None)
    await meridian_store.add_members(system.id, [module.id, module.id])
    await meridian_store.remove_member(system.id, module.id)
    assert await meridian_store.members(system.id) == []


async def test_the_view_has_every_repo_and_its_last_scan(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    await repo_of(meridian_store, "b")
    await repo_of(meridian_store, "a")
    view = await service.modules_view()
    assert [(r.repo.name, r.last_ok, r.modules) for r in view] == [("a", None, ()), ("b", None, ())]
