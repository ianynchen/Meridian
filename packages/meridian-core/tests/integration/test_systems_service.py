"""The systems service: CRUD checks, the repo states, the Scan button and the scan queue,
against the real store, local bare repos and `fake_sextant.py` as the Sextant command."""

import asyncio
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from systems_repos import denied_ssh, make_bare_repo

from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.ports import RepoRow
from meridian.application.systems import git
from meridian.application.systems import service as service_module
from meridian.application.systems.check_files import files_hash
from meridian.application.systems.git import GitError
from meridian.application.systems.model import SextantSettings
from meridian.application.systems.service import (
    CheckView,
    RepoView,
    ScanRefused,
    SystemsService,
    Tag,
)
from meridian.application.trackers import TrackerSettings

FAKE = Path(__file__).with_name("fake_sextant.py")
SEXTANT = SextantSettings(command=(sys.executable, str(FAKE)), auth=None, model=None)
OLD = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
async def service(meridian_store: MeridianStore, tmp_path: Path):
    made = SystemsService(meridian_store, SEXTANT, tmp_path / "scratch", 60)
    await made.refresh_version()
    yield made
    await made.aclose()


def bare(tmp_path: Path, name: str) -> tuple[str, str]:
    (tmp_path / name).mkdir()
    return make_bare_repo(tmp_path / name)


async def scanned(store: MeridianStore, repo: RepoRow, commit: str, version: str = "9.9.9") -> None:
    """A successful scan of `repo` with one document."""
    (scan,) = await store.queue_scans([repo.id])
    await store.start_scan(scan.id)
    await store.finish_scan(scan.id, commit, version, 1, {}, None, [("m", "# m\n")])


def by_url(views: tuple[RepoView, ...]) -> dict[str, RepoView]:
    return {view.repo.url: view for view in views}


async def test_url_with_password_is_refused(service: SystemsService) -> None:
    system = await service.create_system("core", None)
    with pytest.raises(ValueError, match="^Put no user or password in the URL: use an SSH URL"):
        await service.add_repo(system.id, "https://user:tok@github.com/o/r.git", "main", None)
    with pytest.raises(ValueError, match="^A repo URL must start with https://, ssh:// or git@$"):
        await service.add_repo(system.id, "file:///tmp/r.git", "main", None)
    with pytest.raises(ValueError, match="^A branch name cannot start with -"):
        await service.add_repo(system.id, "git@h:o/r.git", "--upload-pack=x", None)
    repo = await service.add_repo(system.id, "git@h:o/r.git", "", "")
    assert (repo.branch, repo.issues_url) == ("main", None)
    with pytest.raises(ValueError, match="^The repo git@h:o/r.git is already in this system$"):
        await service.add_repo(system.id, "git@h:o/r.git", "main", None)
    with pytest.raises(ValueError, match="^A system named core exists$"):
        await service.create_system("core", None)
    with pytest.raises(ValueError, match="^A system needs a name$"):
        await service.create_system("  ", None)


async def test_detail_states(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    system = await service.create_system("core", None)
    urls = {name: bare(tmp_path, name) for name in ("never", "current", "moved", "version")}
    repos = {
        name: await meridian_store.add_repo(system.id, url, "main", None, name)
        for name, (url, _) in urls.items()
    }
    await scanned(meridian_store, repos["current"], urls["current"][1])
    await scanned(meridian_store, repos["moved"], OLD)
    await scanned(meridian_store, repos["version"], urls["version"][1], version="0.2.0")
    failed_url, _ = bare(tmp_path, "failed")
    failed = await meridian_store.add_repo(system.id, failed_url, "main", None, "failed")
    (scan,) = await meridian_store.queue_scans([failed.id])
    await meridian_store.fail_scan(scan.id, "Error: mvn is not on the PATH")
    missing = (tmp_path / "missing.git").as_uri()
    await meridian_store.add_repo(system.id, missing, "main", None, "missing")

    detail = await service.system_detail(system.id)

    views = by_url(detail.repos)
    tags = {url: (v.state, v.tag.kind, v.tag.text, v.tag.why) for url, v in views.items()}
    assert tags == {
        urls["never"][0]: ("never scanned", "none", "never scanned", None),
        urls["current"][0]: ("current", "ok", "current", None),
        urls["moved"][0]: (
            "needs a scan", "you", "needs a scan",
            f"main moved from 0123456 to {urls['moved'][1][:7]}",
        ),
        urls["version"][0]: ("needs a scan", "you", "needs a scan", "Sextant 0.2.0 → 9.9.9"),
        failed_url: (
            "failed", "you", "needs a scan", "the last scan failed: Error: mvn is not on the PATH",
        ),
        missing: ("cannot read main", "you", "cannot read main", views[missing].read_error),
    }  # fmt: skip
    assert views[missing].read_error and views[missing].main_now is None
    assert views[missing].need is None  # a repo whose main cannot be read does not count
    assert views[urls["current"][0]].main_now == urls["current"][1]
    assert views[urls["moved"][0]].documents_from == "0123456"
    assert views[urls["current"][0]].documents_from is None
    assert [d.name for d in views[urls["current"][0]].documents] == ["m"]
    assert detail.sextant_version == "9.9.9"
    assert (detail.scan_button.on, detail.scan_button.why) == (True, None)


async def test_ssh_key_hint_on_permission_denied(
    service: SystemsService, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(git.GIT_ENV, "GIT_SSH_COMMAND", denied_ssh(tmp_path))
    system = await service.create_system("core", None)
    await service.add_repo(system.id, "git@github.com:o/r.git", "main", None)
    (view,) = (await service.system_detail(system.id)).repos
    assert view.tag.why == (
        "git@github.com: Permission denied (publickey). Add the key to the SSH agent."
    )
    assert (await service.system_detail(system.id)).scan_button.why == (
        "Main cannot be read for 1 repo"
    )  # it is not current; a never-scanned repo whose main cannot be read is not counted


async def test_start_scan_runs_repos_one_after_the_other_and_saves_documents(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    system = await service.create_system("core", None)
    a, b = bare(tmp_path, "a"), bare(tmp_path, "b")
    for name, (url, _) in (("a", a), ("b", b)):
        await meridian_store.add_repo(system.id, url, "main", None, name)

    queued = await service.start_scan(system.id)
    assert [repo.url for repo in queued] == [a[0], b[0]]
    await service.wait_idle()

    detail = await service.system_detail(system.id)
    scans = await meridian_store.last_scans([view.repo.id for view in detail.repos])
    rows = [scans[view.repo.id][1] for view in detail.repos]
    assert [(row.state, row.commit, row.sextant_version) for row in rows if row] == [
        ("succeeded", a[1], "9.9.9"),
        ("succeeded", b[1], "9.9.9"),
    ]
    assert rows[0] and rows[1] and rows[0].finished_at <= rows[1].started_at  # type: ignore[operator]
    assert [[d.name for d in view.documents] for view in detail.repos] == [
        ["remote", "lib"],
        ["remote", "lib"],
    ]
    assert {view.state for view in detail.repos} == {"current"}
    assert (detail.scan_button.on, detail.scan_button.why) == (False, "Every repo is current")
    repo, doc = detail.repos[0].repo, detail.repos[0].documents[1]
    _, _, text = await service.document(system.id, repo.id, doc.id)
    assert (text.markdown, text.commit) == ("# lib\n", a[1])
    with pytest.raises(ScanRefused, match="^Every repo is current$"):
        await service.start_scan(system.id)


async def test_second_start_while_running_is_refused(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "sleep")
    first = await service.create_system("core", None)
    second = await service.create_system("edge", None)
    await meridian_store.add_repo(first.id, bare(tmp_path, "a")[0], "main", None, "a")
    await meridian_store.add_repo(first.id, bare(tmp_path, "b")[0], "main", None, "b")
    await meridian_store.add_repo(second.id, bare(tmp_path, "c")[0], "main", None, "c")

    await service.start_scan(first.id)
    with pytest.raises(ScanRefused, match="^A scan of core is running$"):
        await service.start_scan(second.id)
    with pytest.raises(ScanRefused, match="^A scan of core is running$"):
        await service.start_scan(first.id)
    detail = await service.system_detail(first.id)
    assert detail.scan_button.why == "A scan of core is running"
    assert {(v.state, v.tag.kind) for v in detail.repos} <= {
        ("queued", "work"),
        ("scanning", "work"),
    }
    assert len(service._tasks) == 1


async def test_scan_failure_keeps_old_documents_and_shows_failed(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "analyze-fails")
    system = await service.create_system("core", None)
    url, commit = bare(tmp_path, "a")
    repo = await meridian_store.add_repo(system.id, url, "main", None, "a")
    await scanned(meridian_store, repo, OLD)

    await service.start_scan(system.id)
    await service.wait_idle()

    (view,) = (await service.system_detail(system.id)).repos
    assert (view.state, view.tag.text, view.tag.why) == (
        "failed",
        "needs a scan",
        "the last scan failed: lib (com.x:lib) failed to analyze: mvn is not on the PATH",
    )
    assert view.last and (view.last.commit, view.last.sextant_version) == (commit, "9.9.9")
    assert [d.name for d in view.documents] == ["m"]
    assert view.documents_from == "0123456"

    async def unreadable(url: str, branch: str, *, timeout: float = 10) -> str:
        raise GitError("fatal: no route")

    monkeypatch.setattr(service_module, "remote_head", unreadable)
    (view,) = (await service.system_detail(system.id)).repos
    assert (view.state, view.documents_from) == ("cannot read main", "0123456")


async def test_unexpected_error_fails_the_scan_and_the_queue_goes_on(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = service_module.scan_repo
    calls: list[str] = []

    async def first_breaks(url: str, *args: object):
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("boom at https://u:p@h.test/x\nsecond line")
        return await real(url, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(service_module, "scan_repo", first_breaks)
    system = await service.create_system("core", None)
    await meridian_store.add_repo(system.id, bare(tmp_path, "a")[0], "main", None, "a")
    await meridian_store.add_repo(system.id, bare(tmp_path, "b")[0], "main", None, "b")

    await service.start_scan(system.id)
    await service.wait_idle()

    views = (await service.system_detail(system.id)).repos
    assert [v.state for v in views] == ["failed", "current"]
    assert views[0].tag.why == "the last scan failed: RuntimeError: boom at https://h.test/x"


async def test_no_sextant_settings_turns_the_button_off(
    meridian_store: MeridianStore, tmp_path: Path
) -> None:
    service = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    await service.refresh_version()
    system = await service.create_system("core", None)
    await meridian_store.add_repo(system.id, bare(tmp_path, "a")[0], "main", None, "a")
    detail = await service.system_detail(system.id)
    text = "Sextant is not set up in meridian.toml"
    assert (detail.sextant_version, detail.scan_button.on, detail.scan_button.why) == (
        None, False, text,
    )  # fmt: skip
    with pytest.raises(ScanRefused, match=f"^{text}$"):
        await service.start_scan(system.id)


async def test_unreadable_version_turns_the_button_off(
    meridian_store: MeridianStore, tmp_path: Path
) -> None:
    broken = SextantSettings(command=("no-such-sextant-command",), auth=None, model=None)
    service = SystemsService(meridian_store, broken, tmp_path / "scratch", 60)
    await service.refresh_version()
    system = await service.create_system("core", None)
    button = (await service.system_detail(system.id)).scan_button
    assert button.why == "Cannot read the Sextant version: no-such-sextant-command not found"


async def test_overview_does_not_call_git(
    service: SystemsService,
    meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_git(*args: object, **kwargs: object) -> str:
        raise AssertionError("the overview must not call git")

    monkeypatch.setattr(service_module, "remote_head", no_git)
    core = await service.create_system("core", None)
    edge = await service.create_system("edge", None)
    await service.create_system("empty", None)
    new = await service.add_repo(core.id, "git@h:o/new.git", "main", None)
    old = await service.add_repo(core.id, "git@h:o/old.git", "main", None)
    await scanned(meridian_store, old, OLD, version="0.2.0")  # 9.9.9 now
    current = await service.add_repo(edge.id, "git@h:o/cur.git", "main", None)
    await scanned(meridian_store, current, OLD)
    busy = await service.create_system("busy", None)
    first = await service.add_repo(busy.id, "git@h:o/first.git", "main", None)
    await meridian_store.queue_scans([first.id])  # its first scan: not "current"

    overview = {o.system.name: o for o in await service.systems_overview()}

    assert [(t.kind, t.text) for t in overview["core"].tags] == [
        ("you", "1 repo needs a scan"),
        ("none", "1 never scanned"),
    ]
    assert [(t.kind, t.text) for t in overview["edge"].tags] == [("ok", "current")]
    assert [(t.kind, t.text) for t in overview["empty"].tags] == [("none", "no repos")]
    assert [(t.kind, t.text) for t in overview["busy"].tags] == [("work", "scanning")]
    assert [r.repo.id for r in overview["core"].repos] == [new.id, old.id]
    assert overview["core"].repos[1].last_ok is not None
    assert overview["core"].last_scan_at is not None
    assert overview["empty"].last_scan_at is None


async def test_remove_or_edit_repo_while_its_scan_is_queued_is_refused(
    service: SystemsService, meridian_store: MeridianStore
) -> None:
    system = await service.create_system("core", None)
    repo = await service.add_repo(system.id, "git@h:o/r.git", "main", None)
    await meridian_store.queue_scans([repo.id])
    with pytest.raises(ValueError, match="^Wait for the scan of this repo to end$"):
        await service.remove_repo(system.id, repo.id)
    with pytest.raises(ValueError, match="^Wait for the scan of this repo to end$"):
        await service.update_repo(system.id, repo.id, "git@h:o/other.git", "main", None)
    with pytest.raises(ValueError, match="^Wait for the scan of this system to end$"):
        await service.delete_system(system.id)


async def test_two_presses_at_the_same_moment_start_one_queue(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "sleep")
    system = await service.create_system("core", None)
    await meridian_store.add_repo(system.id, bare(tmp_path, "a")[0], "main", None, "a")
    results = await asyncio.gather(
        service.start_scan(system.id), service.start_scan(system.id), return_exceptions=True
    )
    refused = [r for r in results if isinstance(r, ScanRefused)]
    assert [str(r) for r in refused] == ["A scan of core is running"]
    assert len(service._tasks) == 1


async def test_repo_texts_and_overview_plural(
    service: SystemsService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def head(url: str, branch: str, *, timeout: float = 10) -> str:
        return OLD

    monkeypatch.setattr(service_module, "remote_head", head)
    system = await service.create_system("core", None)
    urls = ("git@h:o/a.git", "git@h:o/b.git", "git@h:o/c.git", "git@h:o/d.git")
    a, b, c, d = [await service.add_repo(system.id, url, "main", None) for url in urls]
    for repo, modules, enrich, install in (
        (a, 1, {"error": "max turns reached", "refused": 2}, "error: No solution found"),
        (b, 1, None, None),
        (c, 0, None, None),
    ):
        (scan,) = await meridian_store.queue_scans([repo.id])
        await meridian_store.start_scan(scan.id)
        docs = [("m", "# m\n")] * modules
        await meridian_store.finish_scan(scan.id, OLD, "9.9.9", modules, enrich, install, docs)
    other = await service.create_system("edge", None)
    failing = [await service.add_repo(other.id, url, "main", None) for url in urls[:2]]
    for scan in await meridian_store.queue_scans([repo.id for repo in failing]):
        await meridian_store.fail_scan(scan.id, "Error: x")
    (scan,) = await meridian_store.queue_scans([d.id])
    await meridian_store.start_scan(scan.id)

    views = (await service.system_detail(system.id)).repos

    texts = [(v.install_error, v.enrich, v.nothing_read) for v in views]
    assert texts == [
        ("Dependencies not installed: error: No solution found",
         "AI descriptions: max turns reached", None),
        (None, "AI descriptions: off (no [sextant] profile)", None),
        (None, None, "Sextant found nothing it reads here (it reads Java, Kotlin and Python)"),
        (None, None, None),
    ]  # fmt: skip
    started = (await meridian_store.last_scans([d.id]))[d.id][1]
    assert started is not None and started.started_at is not None
    assert (views[3].state, views[3].tag.why) == (
        "scanning",
        f"started {started.started_at.astimezone():%H:%M}",
    )
    overview = {o.system.name: o for o in await service.systems_overview()}
    assert [t.text for t in overview["edge"].tags] == ["2 repos need a scan"]


async def test_set_sextant_then_refresh_changes_the_button(
    meridian_store: MeridianStore, tmp_path: Path
) -> None:
    service = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    system = await service.create_system("core", None)
    await meridian_store.add_repo(system.id, bare(tmp_path, "a")[0], "main", None, "a")
    service.set_sextant(SEXTANT)
    await service.refresh_version()
    detail = await service.system_detail(system.id)
    assert (detail.sextant_version, detail.scan_button.on) == ("9.9.9", True)
    service.set_sextant(None)
    await service.refresh_version()
    detail = await service.system_detail(system.id)
    assert (detail.sextant_version, detail.scan_button.why) == (
        None, "Sextant is not set up in meridian.toml",
    )  # fmt: skip


async def test_git_that_cannot_run_is_a_read_error(
    service: SystemsService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_git(url: str, branch: str, *, timeout: float = 10) -> str:
        raise FileNotFoundError(2, "No such file or directory", "git")

    monkeypatch.setattr(service_module, "remote_head", no_git)
    system = await service.create_system("core", None)
    await service.add_repo(system.id, "git@h:o/r.git", "main", None)
    (view,) = (await service.system_detail(system.id)).repos
    assert (view.state, view.read_error) == (
        "cannot read main",
        "FileNotFoundError: [Errno 2] No such file or directory: 'git'",
    )


async def test_repo_names_default_check_change_and_list(service: SystemsService) -> None:
    system = await service.create_system("Acme orders", None)
    repo = await service.add_repo(system.id, "git@github.com:acme/orders.git", "main", None)
    assert repo.name == "orders"
    other = await service.add_repo(system.id, "git@h:o/web.git", "main", None, "front")
    assert other.name == "front"
    with pytest.raises(ValueError, match="^A repo name is lower-case letters, digits and -,"):
        await service.add_repo(system.id, "git@h:o/x.git", "main", None, "Bad Name")
    with pytest.raises(ValueError, match="^A repo named orders is already in Acme orders$"):
        await service.add_repo(system.id, "git@h:o/y.git", "main", None, "orders")
    with pytest.raises(ValueError, match="^A repo named orders is already in Acme orders$"):
        await service.update_repo(system.id, other.id, other.url, "main", None, "orders")
    kept = await service.update_repo(system.id, other.id, other.url, "main", None)
    assert kept.name == "front"
    renamed = await service.update_repo(system.id, other.id, other.url, "main", None, "web")
    assert renamed.name == "web"
    assert await service.repo_names("Acme orders") == ["orders", "web"]
    assert await service.repo_names("nope") is None


async def test_a_known_host_issues_link_that_does_not_parse_is_refused(
    meridian_store: MeridianStore, tmp_path: Path
) -> None:
    trackers = {
        "github.com": TrackerSettings(
            "github.com", TICKET_SYSTEMS["github"], "https://api.github.com", "t"
        ),
        "app.plane.so": TrackerSettings(
            "app.plane.so", TICKET_SYSTEMS["plane"], "https://api.plane.so", "t"
        ),
    }
    service = SystemsService(meridian_store, None, tmp_path / "scratch", 60, trackers)
    with pytest.raises(ValueError, match="^A GitHub issues link looks like https://github.com/"):
        await service.create_system("core", "https://github.com/acme")
    system = await service.create_system("core", "https://github.com/acme/orders/issues")
    with pytest.raises(ValueError, match="^A Plane issues link looks like https://app.plane.so/"):
        await service.update_system(system.id, "core", "https://app.plane.so/acme/issues")
    with pytest.raises(ValueError, match="^A GitHub issues link looks like"):
        await service.add_repo(system.id, "git@h:o/r.git", "main", "https://github.com/a/b/pulls")
    repo = await service.add_repo(system.id, "git@h:o/r.git", "main", "https://other.example/x")
    assert repo.issues_url == "https://other.example/x"


# -- the check command (MERIDIAN-151)

PROPOSAL: dict[str, object] = {
    "command": "make test",
    "has_ci": True,
    "why": "the Makefile",
    "unsure": [],
}


async def repo_with_files(
    service: SystemsService, store: MeridianStore, tmp_path: Path, files: dict[str, str]
) -> RepoRow:
    system = await service.create_system("core", None)
    url, _ = make_bare_repo(tmp_path, files)
    return await store.add_repo(system.id, url, "main", None, "r")


async def stored(store: MeridianStore, repo: RepoRow) -> RepoRow:
    (row,) = [r for r in await store.repos(repo.system_id) if r.id == repo.id]
    return row


async def test_a_scan_stores_the_proposal_with_the_hash_of_the_files(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "test:\n\ttrue\n"})
    seen: list[tuple[str, list[tuple[str, str]]]] = []

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        seen.append((row.name, list(files)))
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    files = [("Makefile", "test:\n\ttrue\n")]
    assert seen == [("r", files)]
    row = await stored(meridian_store, repo)
    assert row.check_proposed == {**PROPOSAL, "files_hash": files_hash(files)}
    assert row.check_command is None
    (view,) = (await service.system_detail(repo.system_id)).repos
    assert view.state == "current"


async def test_a_proposer_that_raises_stores_one_line_and_the_scan_succeeds(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    scratch = tmp_path / "scratch"

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        raise RuntimeError(f"cannot read {scratch}/scan-1/r\nsecond line")

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    row = await stored(meridian_store, repo)
    assert row.check_proposed is not None
    error = str(row.check_proposed["error"])
    assert row.check_proposed == {"error": error, "files_hash": files_hash([("Makefile", "x")])}
    assert "\n" not in error and str(scratch) not in error and "cannot read" in error
    (view,) = (await service.system_detail(repo.system_id)).repos
    assert view.last is not None and view.last.state == "succeeded"
    assert view.check.state == "not set" and view.check.tag.why == error


class AgentStopped(Exception):
    """An exception whose class name does not end in Error or Exception."""


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (TimeoutError("no answer in 300 s"), "no answer in 300 s"),
        (TimeoutError(), "the agent gave no answer in time"),  # as asyncio.timeout raises it
        (AgentStopped("the session ended"), "the session ended"),
        (RuntimeError("\nthe cause"), "the cause"),
        (RuntimeError(), "failed with no message"),
    ],
)
async def test_the_error_of_a_proposer_shows_no_class_name(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    error: Exception,
    shown: str,
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        raise error

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()
    (view,) = (await service.system_detail(repo.system_id)).repos
    assert view.check.tag.why == shown


async def test_no_proposer_and_no_files_store_nothing(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    await service.start_scan(repo.system_id)  # no proposer set
    await service.wait_idle()
    assert (await stored(meridian_store, repo)).check_proposed is None

    calls: list[str] = []

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        calls.append(row.name)
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    system = await service.create_system("empty", None)
    url, _ = bare(tmp_path, "e")  # a.txt only: no file the proposal reads
    empty = await meridian_store.add_repo(system.id, url, "main", None, "e")
    await service.start_scan(system.id)
    await service.wait_idle()
    assert calls == [] and (await stored(meridian_store, empty)).check_proposed is None


async def test_a_rescan_with_the_same_files_does_not_propose_again_until_an_error(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    calls: list[str] = []

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        calls.append(row.name)
        return dict(PROPOSAL)

    versions = iter(range(100, 200))

    async def rescan() -> None:
        service._version = f"9.9.{next(versions)}"  # a new Sextant version needs a scan
        await service.start_scan(repo.system_id)
        await service.wait_idle()

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()
    await rescan()
    assert calls == ["r"]  # the same files, and a proposal with no error

    files = [("Makefile", "x")]
    await meridian_store.propose_check(
        repo.id, repo.url, {"error": "no answer", "files_hash": files_hash(files)}
    )
    await rescan()
    assert calls == ["r", "r"]


async def test_a_proposal_is_stored_with_no_password_of_a_url_and_no_local_path(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    scratch = tmp_path / "scratch"
    dsn = "postgresql://postgres:hunter2@localhost:5432/db"

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        return {
            "command": f"PG={dsn} make test",
            "has_ci": True,
            "why": [f"CI sets {dsn} for the tests"],
            "unsure": [f"The DSN {dsn}, read in {scratch}/scan-1/r, needs a database."],
        }

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    proposed = (await stored(meridian_store, repo)).check_proposed
    assert proposed is not None
    assert "hunter2" not in str(proposed) and str(scratch) not in str(proposed)
    assert proposed["command"] == "PG=postgresql://localhost:5432/db make test"
    assert proposed["unsure"] == [
        "The DSN postgresql://localhost:5432/db, read in ./scan-1/r, needs a database."
    ]
    assert proposed["has_ci"] is True


def push_new_makefile(tmp_path: Path, text: str) -> None:
    work = tmp_path / "work"  # the clone that `make_bare_repo` pushed from
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(work)]
    (work / "Makefile").write_text(text)
    subprocess.run([*git, "commit", "-qam", "change"], check=True)
    subprocess.run([*git, "push", "-q", str(tmp_path / "remote.git"), "main"], check=True)


async def test_a_rescan_with_changed_files_proposes_again_with_the_new_hash(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    seen: list[list[tuple[str, str]]] = []

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        seen.append(list(files))
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    push_new_makefile(tmp_path, "y")
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    assert seen == [[("Makefile", "x")], [("Makefile", "y")]]
    row = await stored(meridian_store, repo)
    assert row.check_proposed is not None
    assert row.check_proposed["files_hash"] == files_hash([("Makefile", "y")])


async def _check_during_a_proposal(
    service: SystemsService, repo: RepoRow, fail: bool
) -> tuple[RepoView, RepoView]:
    """The repo's view while its proposer waits, and after the scan ended."""
    started, release = asyncio.Event(), asyncio.Event()

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        started.set()
        await release.wait()
        if fail:
            raise RuntimeError("no answer")
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await started.wait()
    (during,) = (await service.system_detail(repo.system_id)).repos
    release.set()
    await service.wait_idle()
    (after,) = (await service.system_detail(repo.system_id)).repos
    return during, after


@pytest.mark.parametrize("fail", [False, True])
async def test_a_repo_shows_proposing_from_the_saved_scan_until_the_turn_ends(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path, fail: bool
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    during, after = await _check_during_a_proposal(service, repo, fail)

    # the scan is saved, so the repo is "current": only `proposing` keeps the page reading
    assert during.state == "current" and during.last is not None
    assert during.last.state == "succeeded"
    assert during.check.proposing and during.check.state == "proposing"
    assert during.check.tag == Tag("work", "proposing the check command")
    assert not after.check.proposing and after.check.state != "proposing"


async def test_a_confirmed_repo_stays_confirmed_while_a_new_proposal_runs(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    await service.confirm_check(repo.system_id, repo.id, "make mine", True)
    during, after = await _check_during_a_proposal(service, repo, False)
    assert during.check.state == "confirmed" and during.check.proposing
    assert during.check.tag == Tag("ok", "check command confirmed")
    assert not after.check.proposing and after.check.other


async def test_a_read_that_overlaps_the_end_of_the_turn_gives_proposing_or_the_proposal(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    started, release = asyncio.Event(), asyncio.Event()

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        started.set()
        await release.wait()
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await started.wait()
    real = service_module.remote_head

    async def slow_head(url: str, branch: str, *, timeout: float = 10) -> str:
        release.set()  # the turn ends while this read waits for Git
        await service.wait_idle()
        return await real(url, branch, timeout=timeout)

    monkeypatch.setattr(service_module, "remote_head", slow_head)
    (view,) = (await service.system_detail(repo.system_id)).repos
    assert view.check.proposing or view.check.state == "to confirm"


@pytest.mark.parametrize("turn", [True, False])
async def test_the_save_of_a_scan_already_shows_whether_a_turn_follows(
    service: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    turn: bool,
) -> None:
    files = {"Makefile": "x"}
    repo = await repo_with_files(service, meridian_store, tmp_path, files)

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    if not turn:  # a proposal for the same files is stored: no new turn
        stored = {**PROPOSAL, "files_hash": files_hash(list(files.items()))}
        await meridian_store.propose_check(repo.id, repo.url, stored)
    seen: list[bool] = []
    finish = meridian_store.finish_scan

    async def finish_and_read(*args: object, **kwargs: object) -> None:
        await finish(*args, **kwargs)  # type: ignore[arg-type]
        (view,) = (await service.system_detail(repo.system_id)).repos
        seen.append(view.check.proposing)

    monkeypatch.setattr(meridian_store, "finish_scan", finish_and_read)
    await service.start_scan(repo.system_id)
    await service.wait_idle()
    assert seen == [turn]


async def test_confirm_check_takes_one_line_and_keeps_the_owner_command(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {})
    for bad in ("", "  ", "make a\nmake b", "make a\rmake b"):
        with pytest.raises(ValueError, match="^Give the check command in one line$"):
            await service.confirm_check(repo.system_id, repo.id, bad, True)
    other = await service.create_system("other", None)
    with pytest.raises(LookupError):
        await service.confirm_check(other.id, repo.id, "make test", True)

    row = await service.confirm_check(repo.system_id, repo.id, " make test ", False)
    assert (row.check_command, row.has_ci) == ("make test", False)
    assert row.check_confirmed_at is not None


async def test_check_view_for_each_state(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {})

    async def view() -> CheckView:
        (found,) = (await service.system_detail(repo.system_id)).repos
        return found.check

    assert await view() == CheckView("not set", Tag("you", "set the check command"), False)
    await meridian_store.propose_check(
        repo.id, repo.url, {"error": "The agent failed", "files_hash": "h"}
    )
    assert (await view()).tag == Tag("you", "set the check command", "The agent failed")
    await meridian_store.propose_check(
        repo.id, repo.url, {"unsure": ["which tests?", "x"], "files_hash": "h"}
    )
    assert (await view()).tag.why == "which tests?"
    await meridian_store.propose_check(repo.id, repo.url, {**PROPOSAL, "files_hash": "h"})
    assert await view() == CheckView("to confirm", Tag("you", "confirm the check command"), False)
    await service.confirm_check(repo.system_id, repo.id, "make test", True)
    assert await view() == CheckView("confirmed", Tag("ok", "check command confirmed"), False)
    await service.confirm_check(repo.system_id, repo.id, "make check", True)
    assert (await view()).other is True
    # the last scan found no check: an empty command is not another command
    await meridian_store.propose_check(
        repo.id, repo.url, {**PROPOSAL, "command": "", "files_hash": "h"}
    )
    assert (await view()).state == "confirmed" and (await view()).other is False
    await meridian_store.propose_check(
        repo.id, repo.url, {"error": "later failure", "files_hash": "h"}
    )
    assert (await view()).state == "confirmed" and (await view()).other is False


async def test_a_url_edit_during_the_proposer_turn_drops_the_proposal(
    service: SystemsService, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    repo = await repo_with_files(service, meridian_store, tmp_path, {"Makefile": "x"})
    new_url = "git@h:o/other.git"

    async def proposer(row: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        await meridian_store.update_repo(row.id, new_url, row.branch, None, row.name)
        return dict(PROPOSAL)

    service.set_proposer(proposer)
    await service.start_scan(repo.system_id)
    await service.wait_idle()

    row = await stored(meridian_store, repo)
    assert (row.url, row.check_proposed) == (new_url, None)
