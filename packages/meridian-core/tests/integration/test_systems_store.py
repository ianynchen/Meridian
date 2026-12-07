"""Systems, repos, scans and scanned documents (migration 0034)."""

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.ports import NameTaken, RepoRow, ScanActive, SystemRow


async def _repo(store: MeridianStore, name: str = "core", url: str = "git@h:o/a.git") -> RepoRow:
    system = await store.create_system(name, None)
    return await store.add_repo(system.id, url, "main", None)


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
    first = await meridian_store.add_repo(a.id, "git@h:o/r.git", "main", None)
    second = await meridian_store.add_repo(a.id, "git@h:o/s.git", "dev", None)
    assert (first.position, second.position) == (0, 1)
    with pytest.raises(NameTaken):
        await meridian_store.add_repo(a.id, "git@h:o/r.git", "main", None)
    with pytest.raises(NameTaken):
        await meridian_store.update_repo(second.id, "git@h:o/r.git", "dev", None)
    await meridian_store.add_repo(b.id, "git@h:o/r.git", "main", None)
    moved = await meridian_store.update_repo(second.id, "git@h:o/t.git", "main", "https://i.test")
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
