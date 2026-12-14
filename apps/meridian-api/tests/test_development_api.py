"""The development routes over HTTP: the real development service on the real store, with a fake
tracker, a fake coding engine and real git remotes (development stage spec, "The Plans page")."""

import asyncio
import subprocess
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import FakeEngine
from test_slice2 import detail
from test_tickets_api import TRACKERS, deps, gate  # noqa: F401
from test_work_queue_api import two_plans

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.development.ports import NewEvent, NewFinding
from meridian.application.development.service import DevelopmentService
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.docmodel import load_declaration

ANY_ID = "00000000-0000-0000-0000-000000000001"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@dataclass
class HeldSession:
    """A coding session whose first turn never ends: the run stays `coding` until a stop."""

    tool_limit_reached: bool = False
    turns: list[str] = field(default_factory=list)

    async def turn(self, prompt: str) -> Any:
        await asyncio.Event().wait()

    async def web_calls(self) -> list[str]:
        return []

    async def refusals(self) -> list[str]:
        return []

    async def pages(self) -> dict[str, str]:
        return {}

    async def close(self) -> None:
        pass


class HeldEngine:
    async def open_session(self, **_: object) -> HeldSession:
        return HeldSession()

    def capabilities(self, verb: str) -> object:
        raise NotImplementedError


@pytest.fixture
def remotes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real origin for api, store and web, reached by their SSH URLs through `insteadOf`."""
    root = tmp_path / "remotes"
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = Owner\n\temail = owner@example.com\n"
        f'[url "{root}/"]\n\tinsteadOf = git@github.com:acme/\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("api", "store", "web"):
        path = root / f"{name}.git"
        path.mkdir(parents=True)
        git(path, "init", "-q", "-b", "main")
        (path / "README.md").write_text("first\n")
        git(path, "add", "README.md")
        git(path, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
async def dev_deps(
    deps: AppDeps,  # noqa: F811
    meridian_store: MeridianStore,
    tmp_path: Path,
    remotes: Path,
) -> AsyncIterator[AppDeps]:
    """The ticket deps with a development service whose engine holds each run."""
    assert deps.tickets is not None
    coder = {"small": "haiku", "standard": "sonnet", "complex": "opus"}
    dev = DevelopmentService(
        meridian_store, deps.service, deps.tickets, TRACKERS, load_declaration(), HeldEngine(),  # type: ignore[arg-type]
        DevelopmentSettings(tmp_path / "work", coder, 1),  # type: ignore[arg-type]
        {"code": Limits(time_cap_seconds=60.0, tool_calls=400, max_attempts=3)},
    )  # fmt: skip
    yield replace(deps, development=dev)
    await dev.aclose()


@pytest.fixture
async def client(dev_deps: AppDeps) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=make_app(dev_deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def ready(
    client: httpx.AsyncClient, engine: FakeEngine, app: AppDeps
) -> tuple[str, dict[str, Any]]:
    """A TDD with its queue, the tickets of wave 1 and the check commands confirmed."""
    tdd_id, ids = await two_plans(client, engine, app)
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200
    assert app.tickets is not None and app.systems is not None
    await app.tickets.start(tdd_id)  # type: ignore[arg-type]
    await app.tickets.wait_idle()
    found = await app.systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await app.systems.confirm_check(found[0].id, repo.id, "make check", False)
    return tdd_id, ids


async def test_no_queue_yet(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await two_plans(client, engine, dev_deps)
    got = await client.get(f"/documents/{tdd_id}/development")
    assert got.status_code == 404 and got.json()["detail"] == "No work queue yet"
    pressed = await client.post(f"/documents/{tdd_id}/development/start", json={"wave": 1})
    assert pressed.status_code == 409 and pressed.json()["detail"] == "No work queue yet"


async def test_a_prd_is_a_400(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await two_plans(client, engine, dev_deps)
    prd_id = (await detail(client, tdd_id))["parent_id"]
    refused = await client.get(f"/documents/{prd_id}/development")
    assert refused.status_code == 400 and refused.json()["detail"] == "not a TDD"


async def test_a_wave_starts_pauses_and_resumes(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    base = f"/documents/{tdd_id}/development"
    before = (await client.get(base)).json()
    assert (before["start"]["wave"], before["start"]["on"], before["started_from"]) == (
        1,
        True,
        None,
    )

    started = await client.post(f"{base}/start", json={"wave": 1})
    assert started.status_code == 200, started.text
    view = started.json()
    assert view["started_from"] == 1 and view["parallel"] == 1
    assert {r["work_order"] for r in view["runs"] if r["run_id"]} == {ids["w1"], ids["w1b"]}
    # a coding run gives the page its line: the tier and the profile, the start, the commits
    for _ in range(100):
        coding = [r for r in (await client.get(base)).json()["runs"] if r["started_at"]]
        if coding:
            break
        await asyncio.sleep(0.05)
    assert [(r["state"], r["tag"]["why"], r["commits"]) for r in coding] == [
        ("coding", "standard · sonnet", 0)
    ]

    assert dev_deps.development is not None
    paused = await client.post(f"{base}/pause")
    assert paused.status_code == 200 and paused.json()["paused"] is True
    resumed = await client.post(f"{base}/resume")
    assert resumed.status_code == 200 and resumed.json()["paused"] is False

    refused = await client.post(f"{base}/start", json={"wave": 2})
    assert refused.status_code == 409 and refused.json()["detail"] == "Wave 1 is not complete"


async def test_a_press_on_a_queue_that_did_not_start_is_a_409(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await ready(client, engine, dev_deps)
    refused = await client.post(f"/documents/{tdd_id}/development/pause")
    assert refused.status_code == 409 and refused.json()["detail"] == "Development has not started"


async def test_again_needs_a_run_of_this_document(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await ready(client, engine, dev_deps)
    assert (
        await client.post(f"/documents/{tdd_id}/development/start", json={"wave": 1})
    ).status_code == 200
    missing = await client.post(f"/documents/{tdd_id}/development/runs/{uuid4()}/again")
    assert missing.status_code == 404
    view = (await client.get(f"/documents/{tdd_id}/development")).json()
    run = next(r for r in view["runs"] if r["run_id"])
    other = await client.post(f"/documents/{ANY_ID}/development/runs/{run['run_id']}/again")
    assert other.status_code in (400, 404)  # not a TDD of this run
    waiting = await client.post(f"/documents/{tdd_id}/development/runs/{run['run_id']}/again")
    assert waiting.status_code == 409 and waiting.json()["detail"] in (
        "The run is waiting",
        "The run is coding",
    )


async def test_the_tier_is_fixed_once_the_run_started(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    body = {"plan_id": ids["plan1"], "work_order": ids["w1"], "tier": "small"}
    assert (await client.post(f"/documents/{tdd_id}/queue/tier", json=body)).status_code == 200
    assert (
        await client.post(f"/documents/{tdd_id}/development/start", json={"wave": 1})
    ).status_code == 200
    refused = await client.post(f"/documents/{tdd_id}/queue/tier", json=body | {"tier": "complex"})
    assert refused.status_code == 409 and refused.json()["detail"] == "The run has started"
    free = body | {"work_order": ids["w2"], "plan_id": ids["plan2"], "tier": "complex"}
    assert (await client.post(f"/documents/{tdd_id}/queue/tier", json=free)).status_code == 200


async def test_no_development_service_is_a_503(deps: AppDeps) -> None:  # noqa: F811
    transport = httpx.ASGITransport(app=make_app(replace(deps, development=None)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        refused = await http.get(f"/documents/{ANY_ID}/development")
        assert refused.status_code == 503
        assert refused.json()["detail"] == "Development is not set up"


def test_a_pr_open_run_gives_its_pr_url() -> None:
    from meridian.adapters.api.schemas import DevelopmentOut
    from meridian.application.development.service import DevelopmentView, OrderView, StartButton
    from meridian.application.systems.service import Tag

    row = OrderView(
        plan_id=uuid4(), component="api", work_order="w1", title="T", wave=1, run_id=uuid4(),
        state="pr_open", tag=Tag("work", "PR open", "#7"), again=None,
        gap_document_id=None, gap_thread_id=None, pr_url="https://github.com/acme/api/pull/7",
    )  # fmt: skip
    view = DevelopmentView(StartButton(1, True, None), 1, False, 0, 0, 1, (row,))
    out = DevelopmentOut.model_validate(view, from_attributes=True)
    assert out.runs[0].pr_url == "https://github.com/acme/api/pull/7"


def test_the_api_state_holds_every_run_state() -> None:
    from typing import get_args

    from meridian.adapters.api.schemas import DevelopmentRunOut
    from meridian.application.development.ports import RunState

    api = get_args(
        next(
            a
            for a in get_args(DevelopmentRunOut.model_fields["state"].annotation)
            if a is not type(None)
        )
    )
    assert set(api) == set(get_args(RunState))


async def test_get_work_order_answers_the_view(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    base = f"/documents/{tdd_id}/development"
    assert (await client.post(f"{base}/start", json={"wave": 1})).status_code == 200
    got = await client.get(f"{base}/work/{ids['w1']}")
    assert got.status_code == 200, got.text
    body = got.json()
    assert (body["work_order"], body["cap"], body["brief"], body["brief_due"]) == (
        ids["w1"], 5, None, False,
    )  # fmt: skip
    assert body["tag"]["kind"] and body["tier_now"] and body["findings"] == []
    assert body["events"] and body["unchecked"] == {} and body["gate"] is None
    store = dev_deps.development._store  # type: ignore[union-attr]
    [run] = [r for r in await store.dev_runs(UUID(tdd_id)) if r.work_order == ids["w1"]]
    [f] = await store.add_findings(
        run.id, [NewFinding("reviewer", "nit", "meh", path="a.py")], round=1, sha=None,
        actor="agent:x", stage="pr",
    )  # fmt: skip
    await store.add_event(run.id, NewEvent("meridian", "gate", "abc", {"steps": []}))
    await store.add_event(
        run.id, NewEvent("meridian", "review", "abc", {"unchecked": {"spec": ["x"]}})
    )
    await store.change_run(run.id, run.state, run.state, None, report={"calls": ["a call"]})
    body = (await client.get(f"{base}/work/{ids['w1']}")).json()
    assert [(x["id"], x["history"][0]["kind"]) for x in body["findings"]] == [
        (str(f.id), "finding")
    ]
    assert (body["unchecked"], body["calls"], body["gate"], body["gate_sha"]) == (
        {"spec": ["x"]}, ["a call"], {"steps": []}, "abc",
    )  # fmt: skip


async def test_get_work_order_404(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    got = await client.get(f"/documents/{tdd_id}/development/work/{ids['w1']}")
    assert got.status_code == 404 and got.json()["detail"] == f"no run of {ids['w1']}"
