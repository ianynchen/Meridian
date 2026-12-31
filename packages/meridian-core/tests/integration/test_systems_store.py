"""Systems, repos, scans, scanned documents and modules (migrations 0034, 0035, 0048)."""

import asyncio
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.ports import (
    ModuleRow,
    NameTaken,
    PlannedModule,
    RepoRow,
    ScanActive,
    ScannedModule,
    SystemRow,
)


async def _repo(store: MeridianStore, name: str = "a", url: str = "git@h:o/a.git") -> RepoRow:
    return await store.add_repo(url, "main", None, name)


async def _scan(store: MeridianStore, repo: RepoRow):
    (scan,) = await store.queue_scans([repo.id])
    return scan


def _module(key: str, markdown: str = "#", inbound: dict[str, int] | None = None) -> ScannedModule:
    return ScannedModule(key, key, key, inbound or {}, markdown)


async def _finish(store: MeridianStore, repo: RepoRow, modules: list[ScannedModule]) -> None:
    scan = await _scan(store, repo)
    await store.start_scan(scan.id)
    await store.finish_scan(scan.id, "c" * 40, "0.3.0", None, None, modules)


async def _set_module(store: MeridianStore, module_id: object, assign: str) -> None:
    async with store._tx() as conn:
        await conn.execute(
            store._q(f"UPDATE {{s}}.module SET {assign} WHERE id = %s"), (module_id,)
        )


async def test_system_crud_and_unique_name(meridian_store: MeridianStore) -> None:
    made: SystemRow = await meridian_store.create_system("core", "https://x.test/issues")
    assert await meridian_store.system(made.id) == made
    with pytest.raises(NameTaken):
        await meridian_store.create_system("core", None)
    other = await meridian_store.create_system("edge", None)
    with pytest.raises(NameTaken):
        await meridian_store.update_system(other.id, "core", None)
    renamed = await meridian_store.update_system(made.id, "core2", None)
    assert (renamed.name, renamed.issues_url) == ("core2", None)
    assert {s.name for s in await meridian_store.systems()} == {"core2", "edge"}
    await meridian_store.delete_system(made.id)
    assert await meridian_store.system(made.id) is None


async def test_repo_url_unique_among_all_repos(meridian_store: MeridianStore) -> None:
    second = await meridian_store.add_repo("git@h:o/s.git", "dev", None, "s")
    first = await meridian_store.add_repo("git@h:o/r.git", "main", None, "r")
    with pytest.raises(NameTaken):
        await meridian_store.add_repo("git@h:o/r.git", "main", None, "r3")
    with pytest.raises(NameTaken):
        await meridian_store.update_repo(second.id, "git@h:o/r.git", "dev", None, "s")
    moved = await meridian_store.update_repo(
        second.id, "git@h:o/t.git", "main", "https://i.test", "s"
    )
    assert (moved.url, moved.branch, moved.issues_url) == (
        "git@h:o/t.git", "main", "https://i.test",
    )  # fmt: skip
    assert [r.id for r in await meridian_store.repos()] == [first.id, second.id]  # by name
    assert await meridian_store.repo(first.id) == first
    assert await meridian_store.repo(uuid4()) is None


async def test_remove_repo_cascades_scans_documents(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    scan = await _scan(meridian_store, repo)
    await meridian_store.start_scan(scan.id)
    await meridian_store.finish_scan(scan.id, "abc", "0.1", None, None, [_module("m", "# m")])
    await meridian_store.remove_repo(repo.id)
    assert await meridian_store.repos() == []
    assert await meridian_store.documents([repo.id]) == []
    assert (await meridian_store.last_scans([repo.id]))[repo.id] == (None, None)


async def test_queue_scans_refuses_while_any_scan_is_active(
    meridian_store: MeridianStore,
) -> None:
    one = await _repo(meridian_store, "one", "git@h:o/1.git")
    two = await _repo(meridian_store, "two", "git@h:o/2.git")
    queued = await meridian_store.queue_scans([one.id])
    assert [s.state for s in queued] == ["queued"]
    with pytest.raises(ScanActive):
        await meridian_store.queue_scans([two.id])
    assert [s.id for s in await meridian_store.active_scans()] == [queued[0].id]


async def test_remove_repo_refused_while_its_scan_is_queued(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _scan(meridian_store, repo)
    with pytest.raises(ScanActive):
        await meridian_store.remove_repo(repo.id)


async def test_delete_system_keeps_the_repos_and_their_running_scan(
    meridian_store: MeridianStore,
) -> None:
    system = await meridian_store.create_system("core", None)
    repo = await _repo(meridian_store)
    scan = await _scan(meridian_store, repo)
    await meridian_store.start_scan(scan.id)
    await meridian_store.delete_system(system.id)
    assert await meridian_store.repos() == [repo]
    assert [s.id for s in await meridian_store.active_scans()] == [scan.id]


async def test_finish_scan_replaces_documents_in_one_transaction(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    first = await _scan(meridian_store, repo)
    await meridian_store.start_scan(first.id)
    await meridian_store.finish_scan(first.id, "c1", "0.1", None, None, [_module("old", "x")])
    second = await _scan(meridian_store, repo)
    await meridian_store.start_scan(second.id)
    enrich = {"accepted": 3, "refused": 1}
    await meridian_store.finish_scan(
        second.id, "c2", "0.2", enrich, "no deps", [_module("b", "# b"), _module("a", "# a")]
    )
    docs = await meridian_store.documents([repo.id])
    assert [(d.name, d.position, d.scan_id) for d in docs] == [
        ("b", 0, second.id), ("a", 1, second.id),
    ]  # fmt: skip
    good, last = (await meridian_store.last_scans([repo.id]))[repo.id]
    assert good is not None and good == last
    assert (good.state, good.commit, good.sextant_version, good.modules) == (
        "succeeded", "c2", "0.2", 2,
    )  # fmt: skip
    assert good.enrich == enrich and good.install_error == "no deps"
    assert good.started_at and good.finished_at


async def test_failed_scan_keeps_the_last_good_documents(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    first = await _scan(meridian_store, repo)
    await meridian_store.start_scan(first.id)
    await meridian_store.finish_scan(first.id, "c1", "0.1", None, None, [_module("m", "# m")])
    (second,) = await meridian_store.queue_scans([repo.id], "0.2")
    await meridian_store.start_scan(second.id)
    await meridian_store.fail_scan(second.id, "analyze failed", "c2")
    good, last = (await meridian_store.last_scans([repo.id]))[repo.id]
    assert good is not None and good.id == first.id
    assert last is not None and (last.id, last.state, last.error) == (
        second.id, "failed", "analyze failed",
    )  # fmt: skip
    # the clone worked: the failed scan records its commit and the version it was queued with
    assert (last.commit, last.sextant_version) == ("c2", "0.2")
    assert [d.name for d in await meridian_store.documents([repo.id])] == ["m"]


async def test_fail_active_scans_marks_queued_and_running_failed(
    meridian_store: MeridianStore,
) -> None:
    one = await _repo(meridian_store, "one", "git@h:o/1.git")
    scan = await _scan(meridian_store, one)
    assert await meridian_store.fail_active_scans("Meridian restarted") == 1
    assert await meridian_store.active_scans() == []
    _, last = (await meridian_store.last_scans([one.id]))[one.id]
    assert last is not None and (last.id, last.state, last.error) == (
        scan.id, "failed", "Meridian restarted",
    )  # fmt: skip
    await meridian_store.start_scan((await _scan(meridian_store, one)).id)
    assert await meridian_store.fail_active_scans("Meridian restarted") == 1


async def test_documents_lists_sizes_without_text(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    scan = await _scan(meridian_store, repo)
    await meridian_store.start_scan(scan.id)
    await meridian_store.finish_scan(scan.id, "c1", "0.1", None, None, [_module("m", "é# m")])
    (info,) = await meridian_store.documents([repo.id])
    assert info.size == 5  # bytes, not characters
    found = await meridian_store.document(info.id)
    assert found is not None
    assert (found.info, found.markdown, found.commit, found.sextant_version) == (
        info, "é# m", "c1", "0.1",
    )  # fmt: skip
    assert found.finished_at is not None
    assert await meridian_store.document(scan.id) is None


@pytest.mark.fresh_schema
async def test_migration_0035_fills_repo_names_and_rolls_back(
    meridian_store: MeridianStore,
) -> None:
    def migrate(action: str, ids: tuple[str, ...]) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        chosen = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id in ids)
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(chosen))
            else:
                backend.apply_migrations(backend.to_apply(chosen))

    # 0048 is built on the columns of 0035, and 0053 on a table of 0048: they go back first and
    # come again after the read
    await asyncio.to_thread(
        migrate, "rollback", ("0053-decision-check", "0048-modules", "0035-repo-names")
    )
    a = await meridian_store.create_system("a", None)
    b = await meridian_store.create_system("b", None)
    urls = [
        (a.id, "git@github.com:acme/orders.git"),
        (a.id, "https://github.com/acme/orders"),
        (a.id, "https://gitlab.com/other/orders.git"),
        (b.id, "https://github.com/acme/orders"),
    ]
    async with meridian_store._tx() as conn:
        for position, (system_id, url) in enumerate(urls):
            await conn.execute(
                meridian_store._q(
                    "INSERT INTO {s}.system_repo (id, system_id, url, position)"
                    " VALUES (%s, %s, %s, %s)"
                ),
                (uuid4(), system_id, url, position),
            )
    await asyncio.to_thread(migrate, "apply", ("0035-repo-names",))
    async with meridian_store._tx() as conn:
        cur = await conn.execute(
            meridian_store._q(
                "SELECT system_id, name FROM {s}.system_repo ORDER BY system_id, position"
            )
        )
        names = [(r["system_id"], r["name"]) for r in await cur.fetchall()]
    assert [n for s, n in names if s == a.id] == ["orders", "orders-2", "orders-3"]
    assert [n for s, n in names if s == b.id] == ["orders"]
    await asyncio.to_thread(migrate, "apply", ("0048-modules", "0053-decision-check"))


async def test_repo_name_unique_among_all_repos_and_changeable(
    meridian_store: MeridianStore,
) -> None:
    first = await meridian_store.add_repo("git@h:o/r.git", "main", None, "r")
    second = await meridian_store.add_repo("git@h:o/s.git", "main", None, "s")
    with pytest.raises(NameTaken):
        await meridian_store.add_repo("git@h:o/t.git", "main", None, "r")
    with pytest.raises(NameTaken):
        await meridian_store.update_repo(second.id, second.url, "main", None, "r")
    assert (await meridian_store.update_repo(first.id, first.url, "main", None, "r2")).name == "r2"
    with pytest.raises(CheckViolation):
        await meridian_store.update_repo(first.id, first.url, "main", None, "Bad")


async def test_check_command_fields_start_empty_and_a_confirm_survives_a_proposal(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    assert (repo.check_command, repo.check_proposed, repo.has_ci, repo.check_confirmed_at) == (
        None, None, None, None,
    )  # fmt: skip

    first = {"command": "make test", "has_ci": True, "files_hash": "h1"}
    await meridian_store.propose_check(repo.id, repo.url, first)
    (proposed,) = await meridian_store.repos()
    assert proposed.check_proposed == first and proposed.check_command is None

    confirmed = await meridian_store.confirm_check(repo.id, "make check", False)
    assert (confirmed.check_command, confirmed.has_ci) == ("make check", False)
    assert confirmed.check_confirmed_at is not None
    assert confirmed.check_proposed == first

    await meridian_store.propose_check(
        repo.id, repo.url, {"command": "make other", "files_hash": "h2"}
    )
    (after,) = await meridian_store.repos()
    assert after.check_proposed == {"command": "make other", "files_hash": "h2"}
    assert (after.check_command, after.has_ci) == ("make check", False)
    assert after.check_confirmed_at == confirmed.check_confirmed_at


async def test_a_new_url_clears_the_check_command_and_the_same_url_keeps_it(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await meridian_store.propose_check(
        repo.id, repo.url, {"command": "make test", "files_hash": "h"}
    )
    confirmed = await meridian_store.confirm_check(repo.id, "make test", True)

    kept = await meridian_store.update_repo(repo.id, repo.url, "dev", None, "b")
    assert (kept.check_command, kept.has_ci, kept.check_proposed) == (
        "make test", True, {"command": "make test", "files_hash": "h"},
    )  # fmt: skip
    assert kept.check_confirmed_at == confirmed.check_confirmed_at

    moved = await meridian_store.update_repo(repo.id, "git@h:o/other.git", "dev", None, "b")
    assert (moved.check_command, moved.check_proposed, moved.has_ci) == (None, None, None)
    assert moved.check_confirmed_at is None
    (stored,) = await meridian_store.repos()
    assert stored == moved


async def test_the_start_command_keeps_its_time_until_it_changes(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    assert (repo.start_command, repo.start_confirmed_at) == (None, None)

    none = await meridian_store.confirm_check(repo.id, "make check", False)
    assert (none.start_command, none.start_confirmed_at) == (None, None)

    first = await meridian_store.confirm_check(repo.id, "make check", False, "make up")
    assert first.start_command == "make up" and first.start_confirmed_at is not None
    again = await meridian_store.confirm_check(repo.id, "make all", True, "make up")
    assert again.start_confirmed_at == first.start_confirmed_at
    assert again.check_confirmed_at != first.check_confirmed_at

    other = await meridian_store.confirm_check(repo.id, "make all", True, "make serve")
    assert other.start_confirmed_at is not None
    assert other.start_confirmed_at > first.start_confirmed_at

    kept = await meridian_store.update_repo(repo.id, repo.url, "dev", None, "a")
    assert (kept.start_command, kept.start_confirmed_at) == ("make serve", other.start_confirmed_at)
    moved = await meridian_store.update_repo(repo.id, "git@h:o/other.git", "dev", None, "a")
    assert (moved.start_command, moved.start_confirmed_at) == (None, None)

    await meridian_store.confirm_check(repo.id, "make all", True, "make serve")
    cleared = await meridian_store.confirm_check(repo.id, "make all", True, None)
    assert (cleared.start_command, cleared.start_confirmed_at) == (None, None)
    assert await meridian_store.repo(repo.id) == cleared


async def test_a_proposal_for_an_old_url_is_dropped(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    await meridian_store.update_repo(repo.id, "git@h:o/other.git", "main", None, "a")
    await meridian_store.propose_check(repo.id, repo.url, {"command": "make", "files_hash": "h"})
    (stored,) = await meridian_store.repos()
    assert stored.check_proposed is None


async def test_modules_and_the_systems_they_are_in(meridian_store: MeridianStore) -> None:
    shop = await meridian_store.create_system("shop", None)
    ops = await meridian_store.create_system("ops", None)
    repo = await _repo(meridian_store)
    other = await _repo(meridian_store, "b", "git@h:o/b.git")
    web, api, lone = uuid4(), uuid4(), uuid4()
    async with meridian_store._tx() as conn:
        for module, repo_id, name, key, state in (
            (web, repo.id, "web", "apps/web", "confirmed"),
            (api, repo.id, "api", ".", "proposed"),
            (lone, other.id, "b", None, "confirmed"),
        ):
            await conn.execute(
                meridian_store._q(
                    "INSERT INTO {s}.module (id, repo_id, name, key, path, state,"
                    " proposed_system_id) VALUES (%s, %s, %s, %s, %s, %s, %s)"
                ),
                (module, repo_id, name, key, "" if key in (None, ".") else key, state, shop.id),
            )
        for system in (shop.id, ops.id):
            await conn.execute(
                meridian_store._q(
                    "INSERT INTO {s}.system_module (system_id, module_id) VALUES (%s, %s)"
                ),
                (system, web),
            )

    rows = await meridian_store.modules([repo.id])
    assert [(m.id, m.name, m.key, m.path, m.state) for m in rows] == [
        (api, "api", ".", "", "proposed"), (web, "web", "apps/web", "apps/web", "confirmed"),
    ]  # fmt: skip
    assert rows[0] == ModuleRow(
        api, repo.id, "api", ".", "", None, None, None, None, "proposed", shop.id, None
    )
    found = await meridian_store.systems_of_modules([web, api])
    assert {m: [s.name for s in systems] for m, systems in found.items()} == {
        web: ["ops", "shop"], api: [],
    }  # fmt: skip


async def test_remove_repo_gives_the_systems_that_hold_its_modules_and_keeps_it(
    meridian_store: MeridianStore,
) -> None:
    shop = await meridian_store.create_system("shop", None)
    ops = await meridian_store.create_system("ops", None)
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api"), _module("apps/web")])
    api, web = await meridian_store.modules([repo.id])
    await meridian_store.confirm_module(api.id, None)
    await meridian_store.confirm_module(web.id, None)
    await meridian_store.add_members(shop.id, [api.id, web.id])
    await meridian_store.add_members(ops.id, [web.id])
    assert await meridian_store.remove_repo(repo.id) == ["ops", "shop"]
    assert await meridian_store.repo(repo.id) == repo
    await meridian_store.remove_member(shop.id, api.id)
    await meridian_store.remove_member(shop.id, web.id)
    await meridian_store.remove_member(ops.id, web.id)
    assert await meridian_store.remove_repo(repo.id) == []
    assert await meridian_store.repo(repo.id) is None


async def test_a_repo_that_shares_its_url_since_0048_keeps_it_on_an_edit(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    async with meridian_store._tx() as conn:  # two systems held one URL before 0048
        await conn.execute(
            meridian_store._q("INSERT INTO {s}.repo (id, url, name) VALUES (%s, %s, 'a-2')"),
            (uuid4(), repo.url),
        )
    kept = await meridian_store.update_repo(repo.id, repo.url, "dev", None, "a")
    assert (kept.url, kept.branch) == (repo.url, "dev")
    with pytest.raises(NameTaken):
        await meridian_store.add_repo(repo.url, "main", None, "a-3")


async def test_finish_scan_stores_the_modules_and_their_documents(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api", "# api", {"rest": 2})])
    [m] = await meridian_store.modules([repo.id])
    assert (m.key, m.name, m.path, m.state, m.kind, m.kind_source, m.scan_kind, m.inbound) == (
        "apps/api", "apps/api", "apps/api", "proposed", "service", "scan", "service", {"rest": 2},
    )  # fmt: skip
    assert m.seen_at is not None and m.proposed_system_id is None
    [doc] = await meridian_store.documents([repo.id])
    assert (doc.name, doc.module_id) == ("apps/api", m.id)
    good, _ = (await meridian_store.last_scans([repo.id]))[repo.id]
    assert good is not None and (good.facts, good.modules) == (True, 1)


async def test_a_second_scan_keeps_a_kind_that_a_person_set(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api", inbound={"rest": 2})])
    [m] = await meridian_store.modules([repo.id])
    await _set_module(
        meridian_store, m.id, "state = 'confirmed', kind = 'service', kind_source = 'person'"
    )
    await _finish(meridian_store, repo, [_module("apps/api", inbound={})])
    [m] = await meridian_store.modules([repo.id])
    assert (m.state, m.kind, m.kind_source, m.scan_kind, m.inbound) == (
        "confirmed", "service", "person", "library", {},
    )  # fmt: skip


async def test_a_second_scan_sets_the_kind_that_the_scan_set(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api", inbound={"rest": 2})])
    await _finish(meridian_store, repo, [_module("apps/api", inbound={})])
    [m] = await meridian_store.modules([repo.id])
    assert (m.state, m.kind, m.kind_source, m.scan_kind) == (
        "proposed",
        "library",
        "scan",
        "library",
    )


async def test_a_scan_with_no_module_marks_confirmed_modules_not_found(
    meridian_store: MeridianStore,
) -> None:
    system = await meridian_store.create_system("shop", None)
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api"), _module("apps/new")])
    api, _new = await meridian_store.modules([repo.id])
    await _set_module(meridian_store, api.id, "state = 'confirmed'")
    async with meridian_store._tx() as conn:
        await conn.execute(
            meridian_store._q(
                "INSERT INTO {s}.system_module (system_id, module_id) VALUES (%s, %s)"
            ),
            (system.id, api.id),
        )
    await _finish(meridian_store, repo, [])
    # the confirmed module stays, not found; the proposed one goes
    assert [(m.id, m.state) for m in await meridian_store.modules([repo.id])] == [
        (api.id, "not_found")
    ]
    assert await meridian_store.members(system.id) == [api.id]  # it stays in its system
    assert await meridian_store.documents([repo.id]) == []


async def test_a_first_scan_replaces_the_placeholder_and_keeps_its_system_note(
    meridian_store: MeridianStore,
) -> None:
    system = await meridian_store.create_system("shop", None)
    repo = await _repo(meridian_store)
    async with meridian_store._tx() as conn:  # 0048's module for a repo with no scan
        await conn.execute(
            meridian_store._q(
                "INSERT INTO {s}.module (id, repo_id, name, key, path, state, proposed_system_id)"
                " VALUES (%s, %s, 'a', NULL, '', 'proposed', %s)"
            ),
            (uuid4(), repo.id, system.id),
        )
    await _finish(meridian_store, repo, [_module("apps/api"), _module("libs/core")])
    assert [
        (m.key, m.state, m.proposed_system_id) for m in await meridian_store.modules([repo.id])
    ] == [("apps/api", "proposed", system.id), ("libs/core", "proposed", system.id)]


async def test_a_first_scan_gives_the_note_of_a_migrated_keyed_root_to_the_new_root(
    meridian_store: MeridianStore,
) -> None:
    system = await meridian_store.create_system("shop", None)
    repo = await _repo(meridian_store)
    async with meridian_store._tx() as conn:  # 0048 keyed the root document by its old name
        await conn.execute(
            meridian_store._q(
                "INSERT INTO {s}.module (id, repo_id, name, key, path, state, proposed_system_id)"
                " VALUES (%s, %s, 'Meridian', 'Meridian', 'Meridian', 'proposed', %s)"
            ),
            (uuid4(), repo.id, system.id),
        )
    await _finish(meridian_store, repo, [ScannedModule(".", "a", "", {}, "#")])
    assert [
        (m.key, m.state, m.proposed_system_id) for m in await meridian_store.modules([repo.id])
    ] == [(".", "proposed", system.id)]


async def test_a_document_takes_the_name_of_its_stored_module(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _finish(meridian_store, repo, [_module("apps/api")])
    [m] = await meridian_store.modules([repo.id])
    await _set_module(meridian_store, m.id, "name = 'orders'")
    await _finish(meridian_store, repo, [_module("apps/api"), _module("apps/web")])
    docs = await meridian_store.documents([repo.id])
    assert [(d.name, d.module_id == m.id) for d in docs] == [("orders", True), ("apps/web", False)]


# -- planned systems and modules (0049, MERIDIAN-229) -------------------------

RAT, OTHER, DOC = uuid4(), uuid4(), uuid4()


async def _plan(store: MeridianStore, *names: str, rat=RAT, repo_id=None) -> int:
    return await store.record_plan(
        rat, DOC, "Shop", "Shop", [PlannedModule(n, repo_id, f"{n}-repo") for n in names]
    )


async def test_record_plan_is_idempotent(meridian_store: MeridianStore) -> None:
    assert await _plan(meridian_store, "Checkout") == 2
    assert await _plan(meridian_store, "Checkout") == 2
    [shop] = await meridian_store.systems()
    assert (shop.name, shop.state, shop.planned_by) == ("Shop", "planned", DOC)
    [checkout] = await meridian_store.plan_rows()
    assert (checkout.name, checkout.state, checkout.key, checkout.path, checkout.kind) == (
        "Checkout", "proposed", None, "", None
    )  # fmt: skip
    assert (checkout.proposed_system_id, checkout.planned_by) == (shop.id, DOC)
    assert await meridian_store.plan_record(RAT) == 2
    assert await meridian_store.plan_record(OTHER) is None


async def test_record_plan_writes_all_or_nothing(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    with pytest.raises(ForeignKeyViolation):  # the second module names a repo that is not there
        await meridian_store.record_plan(
            RAT, DOC, "Shop", "Shop",
            [PlannedModule("A", repo.id, "a"), PlannedModule("B", uuid4(), "b")],
        )  # fmt: skip
    assert await meridian_store.systems() == []
    assert await meridian_store.modules([repo.id]) == []
    assert await meridian_store.plan_record(RAT) is None


async def test_record_plan_skips_a_taken_name_and_a_known_system(
    meridian_store: MeridianStore,
) -> None:
    await meridian_store.create_system("Shop", None)
    repo = await _repo(meridian_store)
    await _set_module(
        meridian_store,
        (await meridian_store.insert_module(repo.id, "Held", "x", "library")).id,
        "state = 'confirmed'",
    )
    assert await _plan(meridian_store, "Held", "New") == 1
    assert [m.name for m in await meridian_store.plan_rows()] == ["New"]
    assert [s.state for s in await meridian_store.systems()] == ["confirmed"]


async def test_confirm_makes_a_plan_row_planned_and_a_member(
    meridian_store: MeridianStore,
) -> None:
    await _plan(meridian_store, "Checkout")
    [shop] = await meridian_store.systems()
    [checkout] = await meridian_store.plan_rows()
    row = await meridian_store.confirm_module(checkout.id, None)
    assert row.state == "planned"
    assert await meridian_store.members(shop.id) == [checkout.id]
    assert (await meridian_store.confirm_system(shop.id)).state == "confirmed"


async def test_a_planned_module_takes_the_scanned_module(meridian_store: MeridianStore) -> None:
    await _plan(meridian_store, "Checkout")
    [checkout] = await meridian_store.plan_rows()
    await meridian_store.confirm_module(checkout.id, None)
    repo = await _repo(meridian_store)
    await meridian_store.set_module_repo(checkout.id, repo.id)
    await _finish(meridian_store, repo, [_module("apps/api"), _module("apps/web")])
    scanned_row = next(m for m in await meridian_store.modules([repo.id]) if m.key == "apps/web")
    row = await meridian_store.link_module(checkout.id, scanned_row.id)
    assert (row.key, row.path, row.state, row.name) == (
        "apps/web",
        "apps/web",
        "confirmed",
        "Checkout",
    )
    assert row.scan_kind == "library" and row.seen_at is not None


async def test_a_module_with_no_repo_cannot_be_linked(meridian_store: MeridianStore) -> None:
    await _plan(meridian_store, "A", "B")
    a, b = await meridian_store.plan_rows()
    await meridian_store.confirm_module(a.id, None)
    with pytest.raises(ValueError):
        await meridian_store.link_module(a.id, b.id)


async def test_set_module_repo(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    await _plan(meridian_store, "Checkout")
    [plan] = await meridian_store.plan_rows()
    assert (await meridian_store.set_module_repo(plan.id, repo.id)).repo_id == repo.id
    assert await meridian_store.plan_rows() == []
    refused = "Only a planned module with no repo can get a repo"
    with pytest.raises(ValueError, match=refused):
        await meridian_store.set_module_repo(plan.id, repo.id)  # it has a repo now
    held = await meridian_store.insert_module(repo.id, "Held", "x", "library")
    with pytest.raises(ValueError, match=refused):
        await meridian_store.set_module_repo(held.id, repo.id)


async def test_a_planned_module_is_retired_and_leaves_its_system(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await meridian_store.record_plan(
        RAT, DOC, "Shop", "Shop",
        [PlannedModule("A", repo.id, "a"), PlannedModule("B", None, "b")],
    )  # fmt: skip
    [shop] = await meridian_store.systems()
    rows = [*await meridian_store.modules([repo.id]), *await meridian_store.plan_rows()]
    for row in rows:
        await meridian_store.confirm_module(row.id, None)
    assert len(await meridian_store.members(shop.id)) == 2
    for row in rows:
        await meridian_store.retire_module(row.id)
    assert await meridian_store.members(shop.id) == []


async def test_a_second_ratification_of_the_same_document_plans_nothing(
    meridian_store: MeridianStore,
) -> None:
    assert await _plan(meridian_store, "Checkout") == 2
    assert await _plan(meridian_store, "Checkout", rat=OTHER) == 0
    assert [s.name for s in await meridian_store.systems()] == ["Shop"]
    assert [m.name for m in await meridian_store.plan_rows()] == ["Checkout"]


async def test_a_planned_name_is_unique(meridian_store: MeridianStore) -> None:
    await _plan(meridian_store, "Checkout")
    [first] = await meridian_store.plan_rows()
    await meridian_store.confirm_module(first.id, None)
    await meridian_store.record_plan(OTHER, DOC, None, None, [PlannedModule("Other", None, "o")])
    [second] = [m for m in await meridian_store.plan_rows() if m.name == "Other"]
    with pytest.raises(NameTaken):
        await meridian_store.confirm_module(second.id, "Checkout")


async def test_a_scan_joins_the_one_planned_module_of_a_one_module_repo(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    await _plan(meridian_store, "Checkout", repo_id=repo.id)
    [plan] = await meridian_store.modules([repo.id])
    await meridian_store.confirm_module(plan.id, None)
    await _finish(meridian_store, repo, [ScannedModule(".", "a", "", {"rest": 1}, "#")])
    [row] = await meridian_store.modules([repo.id])
    assert (row.id, row.name, row.key, row.state, row.kind) == (
        plan.id, "Checkout", ".", "confirmed", "service"
    )  # fmt: skip
    [doc] = await meridian_store.documents([repo.id])
    assert (doc.name, doc.module_id) == ("Checkout", plan.id)
