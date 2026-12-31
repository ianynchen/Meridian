"""The systems routes (MERIDIAN-139): a real `SystemsService` on the test database, local
bare repos, and the core tests' `fake_sextant.py` as the Sextant command (run by its path,
not imported)."""

import dataclasses
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import PORTAL

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.ports import PlannedModule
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


def second_commit(tmp_path: Path) -> None:
    """Move `main` of the repo that `bare_repo` made."""
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(tmp_path / "work")]
    (tmp_path / "work" / "b.txt").write_text("b")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "second"], check=True)
    subprocess.run([*git, "push", "-q", str(tmp_path / "remote.git"), "main"], check=True)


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


async def scanned(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> tuple[str, str]:
    """The URL and the id of a repo that a scan has read (file:// skips the API check)."""
    url = bare_repo(tmp_path)
    repo = await meridian_store.add_repo(url, "main", None, "r")
    started = await http.post("/repos/scan")
    assert (started.status_code, started.json()) == (202, {"queued": [url]}), started.text
    await systems.wait_idle()
    return url, str(repo.id)


async def modules_of(http: httpx.AsyncClient) -> list[dict[str, Any]]:
    (shown,) = (await http.get("/modules")).json()
    return shown["modules"]


async def test_systems_round_trip(http: httpx.AsyncClient) -> None:
    created = await http.post(
        "/systems", json={"name": " core ", "issues_url": "https://github.com/o/r/issues"}
    )
    assert created.status_code == 201, created.text
    system = created.json()
    assert (system["name"], system["issues_url"]) == ("core", "https://github.com/o/r/issues")

    listed = (await http.get("/systems")).json()
    assert [(s["system"]["name"], s["members"], s["tags"][0]["text"]) for s in listed] == [
        ("core", [], "no modules")
    ]
    assert (await http.get(f"/systems/{system['id']}")).json()["members"] == []

    renamed = await http.put(f"/systems/{system['id']}", json={"name": "edge", "issues_url": None})
    assert renamed.status_code == 200 and renamed.json()["name"] == "edge"
    assert (await http.delete(f"/systems/{system['id']}")).status_code == 204
    assert (await http.get("/systems")).json() == []


async def test_repos_round_trip(http: httpx.AsyncClient) -> None:
    repo = await http.post("/repos", json={"url": "git@h:o/r.git", "branch": ""})
    assert repo.status_code == 201, repo.text
    assert (repo.json()["url"], repo.json()["branch"], repo.json()["issues_url"]) == (
        "git@h:o/r.git",
        "main",
        None,
    )
    moved = await http.put(
        f"/repos/{repo.json()['id']}",
        json={"url": "git@h:o/r.git", "branch": "dev", "issues_url": None},
    )
    assert moved.status_code == 200 and moved.json()["branch"] == "dev"
    assert (repo.json()["name"], moved.json()["name"]) == ("r", "r")  # the URL's last part
    named = await http.put(
        f"/repos/{repo.json()['id']}", json={"url": "git@h:o/r.git", "name": "orders"}
    )
    assert named.status_code == 200 and named.json()["name"] == "orders"

    listed = (await http.get("/repos")).json()
    assert [r["url"] for r in listed["repos"]] == ["git@h:o/r.git"]
    assert listed["repos"][0]["name"] == "orders"
    assert set(listed["repos"][0]["tag"]) == {"kind", "text", "why"}  # an unreachable host
    assert listed["repos"][0]["last_ok"] is None and "system" not in listed["repos"][0]
    assert (listed["sextant_version"], set(listed["scan_button"])) == ("9.9.9", {"on", "why"})

    assert (await http.delete(f"/repos/{repo.json()['id']}")).status_code == 204
    assert (await http.get("/repos")).json()["repos"] == []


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
    response = await http.post("/repos", json=body)
    assert (response.status_code, response.json()) == (400, {"detail": detail})


async def test_a_name_or_url_in_use_is_400(http: httpx.AsyncClient) -> None:
    await new_system(http)
    taken = await http.post("/systems", json={"name": "core"})
    assert (taken.status_code, taken.json()) == (400, {"detail": "A system named core exists"})
    await http.post("/repos", json={"url": "git@h:o/r.git"})
    again = await http.post("/repos", json={"url": "git@h:o/r.git"})
    assert (again.status_code, again.json()) == (
        400,
        {"detail": "The repo git@h:o/r.git is already in Systems"},
    )


async def test_unknown_ids_are_404(http: httpx.AsyncClient) -> None:
    for method, path, body in (
        ("GET", f"/systems/{NO_ID}", None),
        ("PUT", f"/systems/{NO_ID}", {"name": "x"}),
        ("DELETE", f"/systems/{NO_ID}", None),
        ("POST", f"/systems/{NO_ID}/modules", {"module_ids": []}),
        ("DELETE", f"/systems/{NO_ID}/modules/{NO_ID}", None),
        ("PUT", f"/repos/{NO_ID}", {"url": "git@h:o/r.git"}),
        ("DELETE", f"/repos/{NO_ID}", None),
        ("PUT", f"/repos/{NO_ID}/check", {"command": "make", "has_ci": False}),
        ("GET", f"/repos/{NO_ID}/documents/{NO_ID}", None),
        ("PUT", f"/modules/{NO_ID}", {"name": "x", "kind": None}),
        ("POST", f"/modules/{NO_ID}/confirm", {}),
        ("POST", f"/modules/{NO_ID}/ignore", None),
        ("POST", f"/modules/{NO_ID}/retire", None),
        ("POST", f"/modules/{NO_ID}/link", {"to": NO_ID}),
        ("POST", "/modules", {"repo_id": NO_ID, "name": "x", "path": "", "kind": "service"}),
    ):
        response = await http.request(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
        kind = "repo" if path == "/modules" else path.split("/")[1].removesuffix("s")
        assert response.json() == {"detail": f"No {kind} {NO_ID}"}, (method, path)


async def test_the_old_repo_routes_under_a_system_are_gone(http: httpx.AsyncClient) -> None:
    system = await new_system(http)
    repo = (await http.post("/repos", json={"url": "git@h:o/r.git"})).json()["id"]
    for method, path in (
        ("POST", f"/systems/{system}/repos"),
        ("PUT", f"/systems/{system}/repos/{repo}"),
        ("PUT", f"/systems/{system}/repos/{repo}/check"),
        ("DELETE", f"/systems/{system}/repos/{repo}"),
        ("POST", f"/systems/{system}/scan"),
        ("GET", f"/systems/{system}/repos/{repo}/documents/{NO_ID}"),
    ):
        response = await http.request(method, path, json={"url": "git@h:o/r.git"})
        assert response.status_code == 404, (method, path)


async def test_scan_then_read_the_documents(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    url, repo_id = await scanned(http, systems, meridian_store, tmp_path)

    listed = (await http.get("/repos")).json()
    assert listed["sextant_version"] == "9.9.9"
    assert listed["scan_button"] == {"on": False, "why": "Every repo is current"}
    (shown,) = listed["repos"]
    assert (shown["url"], shown["state"], shown["tag"]["kind"]) == (url, "current", "ok")
    assert shown["main_now"] == shown["last_ok"]["commit"]
    assert [(d["name"], d["size"]) for d in shown["documents"]] == [("r", 9), ("lib", 6)]
    assert "markdown" not in shown["documents"][0]

    doc_id = shown["documents"][1]["id"]
    document = await http.get(f"/repos/{repo_id}/documents/{doc_id}")
    assert document.status_code == 200, document.text
    body = document.json()
    assert set(body) == {
        "name", "markdown", "commit", "sextant_version", "scanned_at", "repo_url", "repo_name", "branch",
    }  # fmt: skip
    assert (body["name"], body["markdown"], body["sextant_version"]) == ("lib", "# lib\n", "9.9.9")
    assert (body["repo_url"], body["branch"], body["commit"]) == (url, "main", shown["main_now"])
    assert body["repo_name"] == shown["name"]

    again = await http.post("/repos/scan")
    assert (again.status_code, again.json()) == (409, {"detail": "Every repo is current"})

    other = await meridian_store.add_repo("git@h:o/other.git", "main", None, "other")
    elsewhere = await http.get(f"/repos/{other.id}/documents/{doc_id}")
    assert (elsewhere.status_code, elsewhere.json()) == (404, {"detail": f"No document {doc_id}"})


async def test_a_second_scan_and_a_remove_while_scanning_are_409(
    http: httpx.AsyncClient,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "sleep")
    repo = await meridian_store.add_repo(bare_repo(tmp_path), "main", None, "r")
    assert (await http.post("/repos/scan")).status_code == 202

    again = await http.post("/repos/scan")
    assert again.status_code == 409, again.text
    remove = await http.delete(f"/repos/{repo.id}")
    assert (remove.status_code, remove.json()) == (
        409,
        {"detail": "Wait for the scan of this repo to end"},
    )


async def test_without_the_service_every_route_is_503(client: httpx.AsyncClient) -> None:
    for method, path, body in (
        ("GET", "/systems", None),
        ("POST", "/systems", {"name": "x"}),
        ("GET", "/repos", None),
        ("GET", "/modules", None),
        ("GET", f"/repos/{NO_ID}/documents/{NO_ID}", None),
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
        response = await client.post(
            "/repos",
            json={"url": "git@h:o/r.git", "issues_url": "https://github.com/acme/x/pulls"},
        )
        assert (response.status_code, response.json()) == (400, {"detail": text})
    await service.aclose()


async def test_confirm_the_check_command(http: httpx.AsyncClient) -> None:
    repo = (await http.post("/repos", json={"url": "git@h:o/r.git", "branch": "main"})).json()
    assert repo["check_command"] is None and repo["has_ci"] is None

    done = await http.put(
        f"/repos/{repo['id']}/check", json={"command": "make test", "has_ci": True}
    )
    assert done.status_code == 200, done.text
    assert (done.json()["check_command"], done.json()["has_ci"]) == ("make test", True)
    assert done.json()["check_confirmed_at"] is not None

    shown = (await http.get("/repos")).json()["repos"][0]
    assert shown["check_command"] == "make test"
    assert shown["check"] == {
        "state": "confirmed",
        "tag": {"kind": "ok", "text": "check command confirmed", "why": None},
        "other": False,
        "proposing": False,
        "start_other": False,
    }
    empty = await http.put(f"/repos/{repo['id']}/check", json={"command": "", "has_ci": False})
    assert empty.status_code == 400
    assert empty.json()["detail"] == "Give the check command in one line"


async def test_confirm_the_start_command(http: httpx.AsyncClient) -> None:
    repo = (await http.post("/repos", json={"url": "git@h:o/r.git", "branch": "main"})).json()
    assert repo["start_command"] is None
    press = f"/repos/{repo['id']}/check"
    body = {"command": "make test", "has_ci": True}

    done = await http.put(press, json=body | {"start_command": " make start "})
    assert done.status_code == 200, done.text
    [shown] = (await http.get("/repos")).json()["repos"]
    assert done.json()["start_command"] == shown["start_command"] == "make start"

    two = await http.put(press, json=body | {"start_command": "make\nstart"})
    assert (two.status_code, two.json()["detail"]) == (400, "Give the start command in one line")
    cleared = await http.put(press, json=body)  # no start command: the repo has none now
    assert cleared.json()["start_command"] is None


async def test_the_modules_of_a_scan_are_read_and_acted_on(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    url, repo_id = await scanned(http, systems, meridian_store, tmp_path)
    (shown,) = (await http.get("/modules")).json()
    assert shown["repo"] == {"id": repo_id, "name": "r", "url": url}
    assert shown["commit"] and shown["scanned_at"]
    first, second = shown["modules"]
    assert first["module"]["state"] == "proposed" and first["acts"] == ["edit", "confirm", "ignore"]
    assert {"scan_kind", "inbound", "kind_source", "key", "path", "repo_id"} <= set(first["module"])
    assert set(first["tag"]) == {"kind", "text", "why"} and first["systems"] == []
    assert first["proposed_system"] is None

    confirmed = await http.post(f"/modules/{first['module']['id']}/confirm", json={"name": "web"})
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["name"], confirmed.json()["state"]) == ("web", "confirmed")
    edited = await http.put(
        f"/modules/{first['module']['id']}", json={"name": "web", "kind": "library"}
    )
    assert (edited.status_code, edited.json()["kind"]) == (200, "library")
    assert (edited.json()["kind_source"]) == "person"
    bad_kind = await http.put(f"/modules/{first['module']['id']}", json={"name": "w", "kind": "x"})
    assert bad_kind.status_code == 422

    ignored = await http.post(f"/modules/{second['module']['id']}/ignore")
    assert ignored.status_code == 204
    assert [m["module"]["id"] for m in await modules_of(http)] == [first["module"]["id"]]

    added = await http.post(
        "/modules", json={"repo_id": repo_id, "name": "tool", "path": "tools", "kind": "library"}
    )
    assert (added.status_code, added.json()["path"]) == (201, "tools")
    dup = await http.post(
        "/modules", json={"repo_id": repo_id, "name": "t2", "path": "tools", "kind": "library"}
    )
    assert dup.status_code == 400
    retired = await http.post(f"/modules/{added.json()['id']}/retire")
    assert retired.status_code == 204


async def test_a_migrated_module_names_its_noted_system(
    http: httpx.AsyncClient, meridian_store: MeridianStore
) -> None:
    system = (await http.post("/systems", json={"name": "Shop"})).json()
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    async with meridian_store._tx() as conn:  # a proposed module as migration 0048 makes it
        await conn.execute(
            meridian_store._q(
                "INSERT INTO {s}.module (id, repo_id, name, key, path, state, proposed_system_id)"
                " VALUES (gen_random_uuid(), %s, 'core', 'core', 'core', 'proposed', %s)"
            ),
            (repo.id, system["id"]),
        )
    [view] = await modules_of(http)
    assert view["proposed_system"] == {
        "id": system["id"],
        "name": "Shop",
        "state": "confirmed",
    }


async def test_only_a_module_not_found_can_be_linked(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    _, repo_id = await scanned(http, systems, meridian_store, tmp_path)
    first, _ = await modules_of(http)
    by_hand = await http.post(
        "/modules", json={"repo_id": repo_id, "name": "old", "path": "old", "kind": "service"}
    )
    assert by_hand.status_code == 201
    linked = await http.post(
        f"/modules/{by_hand.json()['id']}/link", json={"to": first["module"]["id"]}
    )
    assert (linked.status_code, linked.json()) == (
        400,
        {"detail": "Only a module not found in the last scan can be linked"},
    )


async def test_a_system_holds_modules(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    _, repo_id = await scanned(http, systems, meridian_store, tmp_path)
    first, _ = await modules_of(http)
    module_id = first["module"]["id"]
    confirmed = await http.post(f"/modules/{module_id}/confirm", json={})
    assert confirmed.status_code == 200, confirmed.text
    core, edge = await new_system(http), await new_system(http, "edge")

    detail = (await http.get(f"/systems/{core}")).json()
    assert detail["members"] == []
    assert [(a["module"]["id"], a["repo"]) for a in detail["addable"]] == [
        (module_id, {"id": repo_id, "name": "r"})
    ]
    assert detail["add_why"] is None

    for system in (core, edge):
        added = await http.post(f"/systems/{system}/modules", json={"module_ids": [module_id]})
        assert added.status_code == 204, added.text
    detail = (await http.get(f"/systems/{core}")).json()
    (member,) = detail["members"]
    assert member["module"]["id"] == module_id and member["repo"]["id"] == repo_id
    assert [s["name"] for s in member["also_in"]] == ["edge"] and detail["addable"] == []
    assert detail["add_why"] == "Every confirmed module is in core."
    overview = {s["system"]["name"]: s for s in (await http.get("/systems")).json()}
    assert len(overview["core"]["members"]) == 1 and overview["core"]["tags"]
    held = (await http.get("/modules")).json()[0]["modules"][0]["systems"]
    assert {sys["name"] for sys in held} == {"core", "edge"}

    gone = await http.delete(f"/systems/{core}/modules/{module_id}")
    assert gone.status_code == 204
    assert (await http.get(f"/systems/{core}")).json()["members"] == []


async def test_a_module_not_found_is_linked_to_a_proposed_one(
    http: httpx.AsyncClient,
    systems: SystemsService,
    meridian_store: MeridianStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, repo_id = await scanned(http, systems, meridian_store, tmp_path)
    old = (await modules_of(http))[0]["module"]["id"]
    assert (await http.post(f"/modules/{old}/confirm", json={})).status_code == 200

    # main moves and the repo now holds other modules: the confirmed one is not found
    second_commit(tmp_path)
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "monorepo")
    assert (await http.post("/repos/scan")).status_code == 202
    await systems.wait_idle()

    shown = {m["module"]["id"]: m for m in await modules_of(http)}
    assert shown[old]["module"]["state"] == "not_found" and "link" in shown[old]["acts"]
    new = next(m["module"] for m in shown.values() if m["module"]["state"] == "proposed")
    assert new["repo_id"] == repo_id

    linked = await http.post(f"/modules/{old}/link", json={"to": new["id"]})
    assert linked.status_code == 200, linked.text
    assert (linked.json()["id"], linked.json()["key"], linked.json()["state"]) == (
        old,
        new["key"],
        "confirmed",
    )


NEW_DOC = {
    "title": "Shop design",
    "prefix": "ACME",
    "brief_problem": "Customers cannot find late orders.",
    "brief_proposal": "Show every order's state.",
}


async def planned(deps: AppDeps, store: MeridianStore) -> tuple[UUID, str, str]:
    """A document, the planned system Shop and the plan row Checkout it made: the document id,
    the system id and the module id."""
    doc = await deps.service.create_document(doc_type="prd", actor=deps.operator, **NEW_DOC)
    plan = [PlannedModule("Checkout", None, "shop")]
    await store.record_plan(uuid4(), doc.id, "Shop", "Shop", plan)
    [system] = await store.systems()
    [row] = await store.plan_rows()
    return doc.id, str(system.id), str(row.id)


async def test_a_planned_system_and_its_confirm(
    http: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    doc_id, system_id, _ = await planned(deps, meridian_store)
    (overview,) = (await http.get("/systems")).json()
    assert (overview["system"]["state"], overview["planned_modules"]) == ("planned", ["Checkout"])
    assert overview["system"]["planned_by"] == {"id": str(doc_id), "title": "Shop design"}
    confirmed = await http.post(f"/systems/{system_id}/confirm")
    assert (confirmed.status_code, confirmed.json()["state"]) == (200, "confirmed"), confirmed.text
    assert confirmed.json()["planned_by"]["title"] == "Shop design"
    assert (await http.post(f"/systems/{NO_ID}/confirm")).status_code == 404


async def test_confirm_of_a_confirmed_system_is_400(http: httpx.AsyncClient) -> None:
    system_id = await new_system(http)
    refused = await http.post(f"/systems/{system_id}/confirm")
    assert (refused.status_code, refused.json()) == (
        400,
        {"detail": "Only a planned system can be confirmed"},
    )


async def test_modules_has_a_group_with_no_repo(
    http: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    await planned(deps, meridian_store)
    (group,) = (await http.get("/modules")).json()
    assert group["repo"] is None
    (view,) = group["modules"]
    assert view["module"]["repo_id"] is None and view["module"]["state"] == "proposed"
    assert view["module"]["planned_by"]["title"] == "Shop design"
    assert view["module"]["planned_repo"] == "shop"
    assert "give_repo" in view["acts"]


async def test_a_system_reference_has_the_state_of_the_system(
    http: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    _, system_id, _ = await planned(deps, meridian_store)
    (group,) = (await http.get("/modules")).json()
    (view,) = group["modules"]
    assert view["proposed_system"] == {"id": system_id, "name": "Shop", "state": "planned"}
    assert group["repo"] is None


async def test_a_planned_by_with_no_document_is_null(
    http: httpx.AsyncClient, meridian_store: MeridianStore
) -> None:
    plan = [PlannedModule("C", None, "s")]
    await meridian_store.record_plan(uuid4(), uuid4(), "Shop", "Shop", plan)
    (overview,) = (await http.get("/systems")).json()
    assert overview["system"]["planned_by"] is None


async def test_give_the_repo_of_a_planned_module(
    http: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    _, _, module_id = await planned(deps, meridian_store)
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    body = {"repo_id": str(repo.id)}
    given = await http.put(f"/modules/{module_id}/repo", json=body)
    assert (given.status_code, given.json()["repo_id"]) == (200, str(repo.id)), given.text
    assert given.json()["planned_by"]["title"] == "Shop design"
    again = await http.put(f"/modules/{module_id}/repo", json=body)
    assert (again.status_code, again.json()) == (
        400,
        {"detail": "Only a planned module with no repo can get a repo"},
    )
    assert (await http.put(f"/modules/{NO_ID}/repo", json=body)).status_code == 404


async def test_link_a_planned_module(
    http: httpx.AsyncClient,
    systems: SystemsService,
    deps: AppDeps,
    meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:
    _, _, module_id = await planned(deps, meridian_store)
    confirmed = await http.post(f"/modules/{module_id}/confirm", json={})
    assert confirmed.json()["state"] == "planned", confirmed.text
    _, repo_id = await scanned(http, systems, meridian_store, tmp_path)
    await http.put(f"/modules/{module_id}/repo", json={"repo_id": repo_id})
    found = next(m for m in await modules_of(http) if m["module"]["key"] == "lib")
    linked = await http.post(f"/modules/{module_id}/link", json={"to": found["module"]["id"]})
    assert (linked.status_code, linked.json()["state"], linked.json()["key"]) == (
        200,
        "confirmed",
        "lib",
    ), linked.text
