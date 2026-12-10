"""Systems, repos, scans and scanned documents (migrations 0034, 0035)."""

import asyncio
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.ports import NameTaken, RepoRow, ScanActive, SystemRow


async def _repo(store: MeridianStore, name: str = "core", url: str = "git@h:o/a.git") -> RepoRow:
    system = await store.create_system(name, None)
    return await store.add_repo(system.id, url, "main", None, "a")


async def _scan(store: MeridianStore, repo: RepoRow):
    (scan,) = await store.queue_scans([repo.id])
    return scan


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


async def test_repo_url_unique_in_its_system(meridian_store: MeridianStore) -> None:
    a = await meridian_store.create_system("a", None)
    b = await meridian_store.create_system("b", None)
    first = await meridian_store.add_repo(a.id, "git@h:o/r.git", "main", None, "r")
    second = await meridian_store.add_repo(a.id, "git@h:o/s.git", "dev", None, "s")
    assert (first.position, second.position) == (0, 1)
    with pytest.raises(NameTaken):
        await meridian_store.add_repo(a.id, "git@h:o/r.git", "main", None, "r3")
    with pytest.raises(NameTaken):
        await meridian_store.update_repo(second.id, "git@h:o/r.git", "dev", None, "s")
    await meridian_store.add_repo(b.id, "git@h:o/r.git", "main", None, "r")
    moved = await meridian_store.update_repo(
        second.id, "git@h:o/t.git", "main", "https://i.test", "s"
    )
    assert (moved.url, moved.branch, moved.issues_url) == (
        "git@h:o/t.git", "main", "https://i.test",
    )  # fmt: skip
    assert [r.id for r in await meridian_store.repos(a.id)] == [first.id, second.id]


async def test_delete_system_cascades_repos_scans_documents(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    scan = await _scan(meridian_store, repo)
    await meridian_store.start_scan(scan.id)
    await meridian_store.finish_scan(scan.id, "abc", "0.1", 1, None, None, [("m", "# m")])
    await meridian_store.delete_system(repo.system_id)
    assert await meridian_store.repos(repo.system_id) == []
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


async def test_delete_system_refused_while_a_scan_runs(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    scan = await _scan(meridian_store, repo)
    await meridian_store.start_scan(scan.id)
    with pytest.raises(ScanActive):
        await meridian_store.delete_system(repo.system_id)
    await meridian_store.fail_scan(scan.id, "boom")
    await meridian_store.remove_repo(repo.id)
    await meridian_store.delete_system(repo.system_id)


async def test_finish_scan_replaces_documents_in_one_transaction(
    meridian_store: MeridianStore,
) -> None:
    repo = await _repo(meridian_store)
    first = await _scan(meridian_store, repo)
    await meridian_store.start_scan(first.id)
    await meridian_store.finish_scan(first.id, "c1", "0.1", 2, None, None, [("old", "x")])
    second = await _scan(meridian_store, repo)
    await meridian_store.start_scan(second.id)
    enrich = {"accepted": 3, "refused": 1}
    await meridian_store.finish_scan(
        second.id, "c2", "0.2", 2, enrich, "no deps", [("b", "# b"), ("a", "# a")]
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
    await meridian_store.finish_scan(first.id, "c1", "0.1", 1, None, None, [("m", "# m")])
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
    await meridian_store.finish_scan(scan.id, "c1", "0.1", 1, None, None, [("m", "é# m")])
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
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0035-repo-names")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await asyncio.to_thread(run, "rollback")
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
    await asyncio.to_thread(run, "apply")
    assert [r.name for r in await meridian_store.repos(a.id)] == ["orders", "orders-2", "orders-3"]
    assert [r.name for r in await meridian_store.repos(b.id)] == ["orders"]


async def test_repo_name_unique_in_its_system_and_changeable(meridian_store: MeridianStore) -> None:
    a = await meridian_store.create_system("a", None)
    b = await meridian_store.create_system("b", None)
    first = await meridian_store.add_repo(a.id, "git@h:o/r.git", "main", None, "r")
    second = await meridian_store.add_repo(a.id, "git@h:o/s.git", "main", None, "s")
    with pytest.raises(NameTaken):
        await meridian_store.add_repo(a.id, "git@h:o/t.git", "main", None, "r")
    with pytest.raises(NameTaken):
        await meridian_store.update_repo(second.id, second.url, "main", None, "r")
    await meridian_store.add_repo(b.id, "git@h:o/r.git", "main", None, "r")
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
    (proposed,) = await meridian_store.repos(repo.system_id)
    assert proposed.check_proposed == first and proposed.check_command is None

    confirmed = await meridian_store.confirm_check(repo.id, "make check", False)
    assert (confirmed.check_command, confirmed.has_ci) == ("make check", False)
    assert confirmed.check_confirmed_at is not None
    assert confirmed.check_proposed == first

    await meridian_store.propose_check(
        repo.id, repo.url, {"command": "make other", "files_hash": "h2"}
    )
    (after,) = await meridian_store.repos(repo.system_id)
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
    (stored,) = await meridian_store.repos(repo.system_id)
    assert stored == moved


async def test_a_proposal_for_an_old_url_is_dropped(meridian_store: MeridianStore) -> None:
    repo = await _repo(meridian_store)
    await meridian_store.update_repo(repo.id, "git@h:o/other.git", "main", None, "a")
    await meridian_store.propose_check(repo.id, repo.url, {"command": "make", "files_hash": "h"})
    (stored,) = await meridian_store.repos(repo.system_id)
    assert stored.check_proposed is None
