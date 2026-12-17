"""The systems routes (MERIDIAN-139): a real `SystemsService` on the test database, local
bare repos, and the core tests' `fake_sextant.py` as the Sextant command (run by its path,
not imported)."""

import dataclasses
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from conftest import PORTAL

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.systems.model import SextantSettings
from meridian.application.systems.service import SystemsService
from meridian.application.trackers import TrackerSettings

FAKE = (
    Path(__file__).parents[3]
    / "packages"
    / "meridian-core"
    / "tests"
    / "integration"
    / "fake_sextant.py"
)
SEXTANT = SextantSettings(command=(sys.executable, str(FAKE)), auth=None, model=None)
NO_ID = "00000000-0000-0000-0000-000000000000"


def bare_repo(tmp_path: Path) -> str:
    """The `file://` URL of a bare repository with one commit on `main`."""
    bare, work = tmp_path / "remote.git", tmp_path / "work"
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run([*git, "init", "-q", "-b", "main", str(work)], check=True)
    (work / "a.txt").write_text("a")
    subprocess.run([*git, "-C", str(work), "add", "-A"], check=True)
    subprocess.run([*git, "-C", str(work), "commit", "-qm", "first"], check=True)
    subprocess.run([*git, "-C", str(work), "push", "-q", str(bare), "main"], check=True)
    return bare.as_uri()


@pytest.fixture
async def systems(meridian_store: MeridianStore, tmp_path: Path) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, SEXTANT, tmp_path / "scratch", 60)
    await made.refresh_version()
    yield made
    await made.aclose()


@pytest.fixture
async def http(deps: AppDeps, systems: SystemsService) -> AsyncIterator[httpx.AsyncClient]:
    app = make_app(dataclasses.replace(deps, systems=systems))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def new_system(http: httpx.AsyncClient, name: str = "core") -> str:
    response = await http.post("/systems", json={"name": name, "issues_url": None})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def test_systems_and_repos_round_trip(http: httpx.AsyncClient) -> None:
    created = await http.post(
        "/systems", json={"name": " core ", "issues_url": "https://github.com/o/r/issues"}
    )
    assert created.status_code == 201, created.text
    system = created.json()
    assert (system["name"], system["issues_url"]) == ("core", "https://github.com/o/r/issues")

    repo = await http.post(
        f"/systems/{system['id']}/repos", json={"url": "git@h:o/r.git", "branch": ""}
    )
    assert repo.status_code == 201, repo.text
    assert (repo.json()["url"], repo.json()["branch"], repo.json()["issues_url"]) == (
        "git@h:o/r.git",
        "main",
        None,
    )
    moved = await http.put(
        f"/systems/{system['id']}/repos/{repo.json()['id']}",
        json={"url": "git@h:o/r.git", "branch": "dev", "issues_url": None},
    )
    assert moved.status_code == 200 and moved.json()["branch"] == "dev"
    assert (repo.json()["name"], moved.json()["name"]) == ("r", "r")  # the URL's last part
    named = await http.put(
        f"/systems/{system['id']}/repos/{repo.json()['id']}",
        json={"url": "git@h:o/r.git", "name": "orders"},
    )
    assert named.status_code == 200 and named.json()["name"] == "orders"
    taken = await http.post(
        f"/systems/{system['id']}/repos", json={"url": "git@h:o/q.git", "name": "orders"}
    )
    assert taken.status_code == 400, taken.text

    listed = (await http.get("/systems")).json()
    assert [(s["name"], [r["url"] for r in s["repos"]]) for s in listed] == [
        ("core", ["git@h:o/r.git"])
    ]
    assert listed[0]["tags"] == [{"kind": "none", "text": "1 never scanned", "why": None}]
    assert listed[0]["repos"][0]["last_scan"] is None
    assert listed[0]["repos"][0]["name"] == "orders"

    renamed = await http.put(f"/systems/{system['id']}", json={"name": "edge", "issues_url": None})
    assert renamed.status_code == 200 and renamed.json()["name"] == "edge"

    gone = await http.delete(f"/systems/{system['id']}/repos/{repo.json()['id']}")
    assert gone.status_code == 204
    assert (await http.delete(f"/systems/{system['id']}")).status_code == 204
    assert (await http.get("/systems")).json() == []


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (
            {"url": "https://user:tok@github.com/o/r.git"},
            "Put no user or password in the URL: use an SSH URL for a private repo",
        ),
        ({"url": "file:///tmp/r.git"}, "A repo URL must start with https://, ssh:// or git@"),
        (
            {"url": "git@h:o/r.git", "branch": "--upload-pack=x"},
            "A branch name cannot start with - or hold : or a space",
        ),
        (
            {"url": "git@h:o/r.git", "issues_url": "http://x/issues"},
            "An issues link must start with https://",
        ),
    ],
)
async def test_a_bad_repo_is_400_with_its_text(
    http: httpx.AsyncClient, body: dict[str, str], detail: str
) -> None:
    system = await new_system(http)
    response = await http.post(f"/systems/{system}/repos", json=body)
    assert (response.status_code, response.json()) == (400, {"detail": detail})


async def test_a_name_or_url_in_use_is_400(http: httpx.AsyncClient) -> None:
    system = await new_system(http)
    taken = await http.post("/systems", json={"name": "core"})
    assert (taken.status_code, taken.json()) == (400, {"detail": "A system named core exists"})
    await http.post(f"/systems/{system}/repos", json={"url": "git@h:o/r.git"})
    again = await http.post(f"/systems/{system}/repos", json={"url": "git@h:o/r.git"})
    assert (again.status_code, again.json()) == (
        400,
        {"detail": "The repo git@h:o/r.git is already in this system"},
    )


async def test_unknown_ids_are_404(http: httpx.AsyncClient) -> None:
    no_system = {"detail": f"No system {NO_ID}"}
    for method, path, body in (
        ("GET", f"/systems/{NO_ID}", None),
        ("PUT", f"/systems/{NO_ID}", {"name": "x"}),
        ("DELETE", f"/systems/{NO_ID}", None),
        ("POST", f"/systems/{NO_ID}/repos", {"url": "git@h:o/r.git"}),
        ("POST", f"/systems/{NO_ID}/scan", None),
    ):
        response = await http.request(method, path, json=body)
        assert (response.status_code, response.json()) == (404, no_system)
    system = await new_system(http)
    for method, body in (("PUT", {"url": "git@h:o/r.git"}), ("DELETE", None)):
        response = await http.request(method, f"/systems/{system}/repos/{NO_ID}", json=body)
        assert (response.status_code, response.json()) == (404, {"detail": f"No repo {NO_ID}"})
    repo = (await http.post(f"/systems/{system}/repos", json={"url": "git@h:o/r.git"})).json()
    document = await http.get(f"/systems/{system}/repos/{repo['id']}/documents/{NO_ID}")
    assert (document.status_code, document.json()) == (404, {"detail": f"No document {NO_ID}"})


async def test_scan_then_read_the_documents(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    system = await new_system(http)
    url = bare_repo(tmp_path)
    repo = await meridian_store.add_repo(
        system, url, "main", None, "r"
    )  # file:// skips the API check

    started = await http.post(f"/systems/{system}/scan")
    assert (started.status_code, started.json()) == (202, {"queued": [url]})
    await systems.wait_idle()

    detail = (await http.get(f"/systems/{system}")).json()
    assert detail["sextant_version"] == "9.9.9"
    assert detail["scan_button"] == {"on": False, "why": "Every repo is current"}
    (shown,) = detail["repos"]
    assert (shown["url"], shown["state"], shown["tag"]["kind"]) == (url, "current", "ok")
    assert shown["main_now"] == shown["last_ok"]["commit"]
    assert [(d["name"], d["size"]) for d in shown["documents"]] == [("remote", 9), ("lib", 6)]
    assert "markdown" not in shown["documents"][0]

    doc_id = shown["documents"][1]["id"]
    document = await http.get(f"/systems/{system}/repos/{repo.id}/documents/{doc_id}")
    assert document.status_code == 200, document.text
    body = document.json()
    assert set(body) == {
        "name", "markdown", "commit", "sextant_version", "scanned_at",
        "system_name", "repo_url", "branch",
    }  # fmt: skip
    assert (body["name"], body["markdown"], body["sextant_version"]) == ("lib", "# lib\n", "9.9.9")
    # the page's crumb and scan line need no second read of the system (no ls-remote)
    assert (body["system_name"], body["repo_url"], body["branch"]) == ("core", url, "main")
    assert body["commit"] == shown["main_now"]
    no_system = await http.get(f"/systems/{NO_ID}/repos/{repo.id}/documents/{doc_id}")
    assert (no_system.status_code, no_system.json()) == (404, {"detail": f"No system {NO_ID}"})
    no_repo = await http.get(f"/systems/{system}/repos/{NO_ID}/documents/{doc_id}")
    assert (no_repo.status_code, no_repo.json()) == (404, {"detail": f"No repo {NO_ID}"})

    again = await http.post(f"/systems/{system}/scan")
    assert (again.status_code, again.json()) == (409, {"detail": "Every repo is current"})

    other = await meridian_store.add_repo(system, "git@h:o/other.git", "main", None, "other")
    elsewhere = await http.get(f"/systems/{system}/repos/{other.id}/documents/{doc_id}")
    assert (elsewhere.status_code, elsewhere.json()) == (404, {"detail": f"No document {doc_id}"})


async def test_a_second_scan_and_a_remove_while_scanning_are_409(
    http: httpx.AsyncClient,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "sleep")
    system = await new_system(http)
    repo = await meridian_store.add_repo(system, bare_repo(tmp_path), "main", None, "r")
    assert (await http.post(f"/systems/{system}/scan")).status_code == 202

    again = await http.post(f"/systems/{system}/scan")
    assert (again.status_code, again.json()) == (409, {"detail": "A scan of core is running"})
    remove = await http.delete(f"/systems/{system}/repos/{repo.id}")
    assert (remove.status_code, remove.json()) == (
        409,
        {"detail": "Wait for the scan of this repo to end"},
    )
    delete = await http.delete(f"/systems/{system}")
    assert (delete.status_code, delete.json()) == (
        409,
        {"detail": "Wait for the scan of this system to end"},
    )


async def test_without_the_service_every_route_is_503(client: httpx.AsyncClient) -> None:
    for method, path, body in (
        ("GET", "/systems", None),
        ("POST", "/systems", {"name": "x"}),
        ("GET", f"/systems/{NO_ID}/repos/{NO_ID}/documents/{NO_ID}", None),
    ):
        response = await client.request(method, path, json=body)
        assert (response.status_code, response.json()) == (
            503,
            {"detail": "Systems are not set up"},
        )


async def test_cors_allows_delete(http: httpx.AsyncClient) -> None:
    response = await http.options(
        f"/systems/{NO_ID}",
        headers={"Origin": PORTAL, "Access-Control-Request-Method": "DELETE"},
    )
    assert response.status_code == 200
    assert "DELETE" in response.headers["access-control-allow-methods"]


async def test_a_known_host_issues_link_that_does_not_parse_is_400(
    deps: AppDeps, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    trackers = {
        "github.com": TrackerSettings("github.com", TICKET_SYSTEMS["github"], "https://x", "t")
    }
    service = SystemsService(meridian_store, None, tmp_path / "scratch", 60, trackers)
    app = make_app(dataclasses.replace(deps, systems=service))
    text = "A GitHub issues link looks like https://github.com/<owner>/<repo>/issues"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        bad = {"name": "core", "issues_url": "https://github.com/acme"}
        response = await client.post("/systems", json=bad)
        assert (response.status_code, response.json()) == (400, {"detail": text})
        system = await new_system(client)
        response = await client.post(
            f"/systems/{system}/repos",
            json={"url": "git@h:o/r.git", "issues_url": "https://github.com/acme/x/pulls"},
        )
        assert (response.status_code, response.json()) == (400, {"detail": text})
    await service.aclose()


async def test_confirm_the_check_command(http: httpx.AsyncClient) -> None:
    system = await new_system(http)
    repo = (
        await http.post(f"/systems/{system}/repos", json={"url": "git@h:o/r.git", "branch": "main"})
    ).json()
    assert repo["check_command"] is None and repo["has_ci"] is None

    done = await http.put(
        f"/systems/{system}/repos/{repo['id']}/check",
        json={"command": "make test", "has_ci": True},
    )
    assert done.status_code == 200, done.text
    assert (done.json()["check_command"], done.json()["has_ci"]) == ("make test", True)
    assert done.json()["check_confirmed_at"] is not None

    detail = (await http.get(f"/systems/{system}")).json()["repos"][0]
    assert detail["check_command"] == "make test"
    assert detail["check"] == {
        "state": "confirmed",
        "tag": {"kind": "ok", "text": "check command confirmed", "why": None},
        "other": False,
        "proposing": False,
    }


async def test_a_bad_check_command_is_400_and_a_repo_of_another_system_is_404(
    http: httpx.AsyncClient,
) -> None:
    system, other = await new_system(http), await new_system(http, "edge")
    repo = (
        await http.post(f"/systems/{system}/repos", json={"url": "git@h:o/r.git", "branch": "main"})
    ).json()
    body = {"command": "", "has_ci": False}
    empty = await http.put(f"/systems/{system}/repos/{repo['id']}/check", json=body)
    assert empty.status_code == 400
    assert empty.json()["detail"] == "Give the check command in one line"
    elsewhere = await http.put(
        f"/systems/{other}/repos/{repo['id']}/check", json={"command": "make", "has_ci": False}
    )
    assert elsewhere.status_code == 404
