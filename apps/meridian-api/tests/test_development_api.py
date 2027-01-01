"""The development routes over HTTP: the real development service on the real store, with a fake
tracker, a fake coding engine and real git remotes (development stage spec, "The Plans page")."""

import asyncio
import os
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
from test_tickets_api import Tracker, deps, gate  # noqa: F401
from test_work_queue_api import two_plans

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application.assistants.budget import Limits
from meridian.application.authoring.reads import DocumentReads
from meridian.application.development.ports import (
    DevRunRow,
    NewEvent,
    NewFinding,
    NewRun,
    PullState,
    RunState,
)
from meridian.application.development.readiness import NOT_SET_UP
from meridian.application.development.service import DevelopmentService
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.projects.service import ProjectsService
from meridian.application.projects.system import ProjectSystems
from meridian.application.tickets.ports import TrackerError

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
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AppDeps]:
    """The ticket deps with a development service whose engine holds each run. A fake `srt` makes
    the check command green on the base commit."""
    srt = tmp_path / "bin" / "srt"
    srt.parent.mkdir()
    srt.write_text("#!/bin/sh\nexit 0\n")
    srt.chmod(0o755)
    monkeypatch.setenv("PATH", f"{srt.parent}{os.pathsep}{os.environ['PATH']}")
    assert deps.tickets is not None
    coder = {"small": "haiku", "standard": "sonnet", "complex": "opus"}
    dev = DevelopmentService(
        meridian_store, deps.service, deps.tickets, load_declaration(), HeldEngine(),  # type: ignore[arg-type]
        DevelopmentSettings(tmp_path / "work", coder, 1),  # type: ignore[arg-type]
        {"code": Limits(time_cap_seconds=60.0, tool_calls=400, max_attempts=3)},
        hosts={"github.com": PullHost()},  # type: ignore[dict-item]
        secret_files=(),
    )  # fmt: skip
    table, reads = ProjectTable(meridian_store), DocumentReads(meridian_store)
    systems = ProjectSystems(table, reads, meridian_store)
    projects = ProjectsService(table, reads, meridian_store, systems, dev)
    yield replace(deps, development=dev, projects=projects)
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
        await app.systems.confirm_check(repo.id, "make check", False)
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
        if coding and "check command" not in coding[0]["tag"]["why"]:  # its session is open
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


async def test_again_without_the_check(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    assert dev_deps.development is not None
    store = dev_deps.development._store
    dev_deps.development._job = None  # no slot is filled: the test writes the end of the run
    plan = await dev_deps.service.latest_ratification(UUID(ids["plan1"]))
    assert plan is not None and dev_deps.systems is not None
    found = await dev_deps.systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.url.endswith("api.git"))
    [run] = await store.start_development(
        UUID(tdd_id), 1,
        [NewRun(UUID(ids["plan1"]), plan.revision_id, "api", ids["w1"], "Totals", repo.id,
                "meridian/w1", "main", "small")],
    )  # fmt: skip
    base = f"/documents/{tdd_id}/development"

    async def fails(before: RunState, **detail: object) -> bool:
        """The run fails with this event; the `skip_check` of its row."""
        event = NewEvent("meridian", "failed", detail={"reason": "x"} | detail)
        assert await store.change_run(run.id, before, "failed", event, error="x")
        rows = (await client.get(base)).json()["runs"]
        [row] = [r for r in rows if r["run_id"] == str(run.id)]
        return bool(row["skip_check"])

    again = f"{base}/runs/{run.id}/again"
    assert await fails("waiting") is False
    refused = await client.post(again, json={"skip_check": True})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "The run did not stop on the check command"
    assert await fails("failed", base_check="failed", output="broken") is True
    # the press passes its own check and is then off for the reason of "Start again"
    off = await client.post(again, json={"skip_check": True})
    assert off.status_code == 409 and off.json()["detail"] == NOT_SET_UP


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
    # the started run still changes its state: a write for an older state changes nothing
    report = {"calls": ["a call"]}
    while not await store.change_run(run.id, run.state, run.state, None, report=report):
        run = await store.dev_run(run.id)
    body = (await client.get(f"{base}/work/{ids['w1']}")).json()
    assert [(x["id"], x["history"][0]["kind"]) for x in body["findings"]] == [
        (str(f.id), "finding")
    ]
    assert (body["unchecked"], body["calls"], body["gate"], body["gate_sha"]) == (
        {"spec": ["x"]}, ["a call"], {"steps": []}, "abc",
    )  # fmt: skip


async def test_the_page_shows_the_proof_of_a_finding(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    base = f"/documents/{tdd_id}/development"
    assert (await client.post(f"{base}/start", json={"wave": 1})).status_code == 200
    store = dev_deps.development._store  # type: ignore[union-attr]
    [run] = [r for r in await store.dev_runs(UUID(tdd_id)) if r.work_order == ids["w1"]]
    proof = {
        "command": "cd api &&\n  python cap.py",
        "files": [{"path": "api/cap.py", "text": "if True:\n    print('refund')\n"}],
        "line": "refund  10000",
        "expected": "at most 5000",
        "exit": None,
        "output": "run 1: stopped after 600 s\nrefund  10000",
    }
    refused = "run 3 does not have this line"
    await store.add_findings(
        run.id,
        [
            NewFinding("reviewer", "important", "proven", detail={"proof": proof}),
            NewFinding("reviewer", "important", "refused", detail={"proof_refused": refused}),
            NewFinding("reviewer", "important", "old", detail={"handed_over": "It is the test."}),
        ],
        round=1, sha=None, actor="agent:x", stage="pr",
    )  # fmt: skip
    body = (await client.get(f"{base}/work/{ids['w1']}")).json()
    assert {f["scenario"]: (f["proof"], f["proof_refused"]) for f in body["findings"]} == {
        "proven": (proof, None),
        "refused": (None, refused),
        "old": (None, None),
    }
    assert {f["scenario"]: f["handed_over"] for f in body["findings"]} == {
        "proven": None, "refused": None, "old": "It is the test.",
    }  # fmt: skip
    assert body["breaks"] is None  # a component run


async def test_get_work_order_404(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    got = await client.get(f"/documents/{tdd_id}/development/work/{ids['w1']}")
    assert got.status_code == 404 and got.json()["detail"] == f"no run of {ids['w1']}"


# -- the start checks (MERIDIAN-293)


async def red_start(client: httpx.AsyncClient, app: AppDeps, tdd_id: str) -> tuple[str, str]:
    """Wave 1 goes, and the start check of `api` is red: the id of the check and of the repo."""
    assert (
        await client.post(f"/documents/{tdd_id}/development/start", json={"wave": 1})
    ).status_code == 200
    assert app.systems is not None and app.development is not None
    found = await app.systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.url.endswith("api.git"))
    await app.systems.confirm_check(repo.id, "make check", False, "make start")
    store, job = app.development._store, app.development._job
    app.development._job = None  # the service takes no check: the test writes its end
    await store.add_start_check(UUID(tdd_id), repo.id, "meridian")
    check = await store.take_start_check()
    assert check is not None
    await store.end_start_check(
        check.id, "red", sha="abc1234" + "0" * 33, reason="exit 1", output="port 8080 is in use"
    )
    app.development._job = job
    return str(check.id), str(repo.id)


async def test_a_red_start_check_shows_and_runs_again(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await ready(client, engine, dev_deps)
    base = f"/documents/{tdd_id}/development"
    assert (await client.get(base)).json()["starts"] == []
    check_id, repo_id = await red_start(client, dev_deps, tdd_id)
    [shown] = (await client.get(base)).json()["starts"]
    name = shown["repo"]
    assert shown.pop("ended_at") is not None
    assert shown == {
        "repo_id": repo_id,
        "repo": name,
        "state": "red",
        "text": f"{name} does not start on main (abc1234): exit 1",
        "check_id": check_id,
        "output": "port 8080 is in use",
        "branch": "main",
    }

    press = f"{base}/start-checks/{check_id}/again"
    assert (await client.post(f"{base}/pause")).status_code == 200
    paused = await client.post(press)
    assert (paused.status_code, paused.json()["detail"]) == (409, "Development is paused")
    assert (await client.post(f"{base}/resume")).status_code == 200

    pressed = await client.post(press)
    assert pressed.status_code == 200, pressed.text
    [again] = pressed.json()["starts"]
    assert again["check_id"] != check_id and again["state"] in ("waiting", "running", "passed")
    old = await client.post(press)  # no longer the last check of the repo
    assert old.status_code == 409 and old.json()["detail"].startswith("The start check is ")
    for _ in range(200):  # the fake `srt` is green
        [again] = (await client.get(base)).json()["starts"]
        if again["state"] == "passed":
            break
        await asyncio.sleep(0.05)
    assert again["state"] == "passed"


async def test_the_owner_continues_without_the_start_check(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await ready(client, engine, dev_deps)
    check_id, _ = await red_start(client, dev_deps, tdd_id)
    press = f"/documents/{tdd_id}/development/start-checks/{check_id}/skip"
    pressed = await client.post(press)
    assert pressed.status_code == 200, pressed.text
    [skipped] = pressed.json()["starts"]
    assert skipped["state"] == "skipped"
    assert skipped["text"] == f"{skipped['repo']}: continued without the start check"
    twice = await client.post(press)
    assert (twice.status_code, twice.json()["detail"]) == (409, "The start check is skipped")


@pytest.mark.parametrize("act", ["again", "skip"])
async def test_a_press_on_an_unknown_start_check_is_a_404(
    act: str, client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps
) -> None:
    tdd_id, _ = await ready(client, engine, dev_deps)
    check_id, _ = await red_start(client, dev_deps, tdd_id)
    base = f"/documents/{tdd_id}/development/start-checks"
    unknown = uuid4()
    missing = await client.post(f"{base}/{unknown}/{act}")
    assert (missing.status_code, missing.json()["detail"]) == (404, f"no start check {unknown}")
    # a check of another document is not found
    other = await client.post(f"/documents/{ANY_ID}/development/start-checks/{check_id}/{act}")
    assert (other.status_code, other.json()["detail"]) == (404, f"no start check {check_id}")


# -- the presses on the PR of a work order

HEAD = "9c2e41b" + "0" * 33
PR = "https://github.com/acme/api/pull/57"


@dataclass
class PullHost:
    """GitHub with one open PR, 57 at `HEAD`; a press changes it. `down`: a close is refused."""

    state: PullState = field(
        default_factory=lambda: PullState("open", False, None, None, HEAD, True, "clean")
    )
    down: bool = False
    calls: list[tuple[Any, ...]] = field(default_factory=list)

    async def pull(self, owner: str, repo: str, number: int) -> PullState:
        return self.state

    async def set_status(self, *args: object, **kw: object) -> None:
        pass

    async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int:
        self.calls.append(("comment", number, body))
        return 1

    async def edit_comment(self, *args: object) -> bool:
        return True

    async def merge_pull(self, owner: str, repo: str, number: int, *, sha: str) -> None:
        self.calls.append(("merge", number, sha))
        self.state = replace(self.state, state="closed", merged=True, merged_by="github:me")

    async def close_pull(self, owner: str, repo: str, number: int) -> None:
        if self.down:
            raise TrackerError("GitHub said 403: Resource not accessible")
        self.calls.append(("close", number))
        self.state = replace(self.state, state="closed")


@pytest.fixture
def pulls(dev_deps: AppDeps) -> PullHost:
    host = PullHost()
    dev_deps.development._hosts = {"github.com": host}  # type: ignore[union-attr, dict-item]
    return host


async def open_pr(
    client: httpx.AsyncClient, engine: FakeEngine, app: AppDeps
) -> tuple[str, DevRunRow]:
    """`ready` with the run of w1 at its open PR: reviewed, its gate passed, its verdict red. The
    queue is paused, so no agent takes the run after a press."""
    tdd_id, ids = await ready(client, engine, app)
    assert app.systems is not None and app.development is not None
    found = await app.systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.url.endswith("api.git"))
    store = app.development._store
    plan = await app.service.latest_ratification(UUID(ids["plan1"]))
    assert plan is not None
    [run] = await store.start_development(
        UUID(tdd_id), 1,
        [NewRun(UUID(ids["plan1"]), plan.revision_id, "api", ids["w1"], "Totals", repo.id,
                "meridian/w1", "main", "small")],
    )  # fmt: skip
    await store.set_paused(UUID(tdd_id), True)
    assert await store.change_run(
        run.id, "waiting", "pr_open", NewEvent("meridian", "gate", HEAD), pr_number=57, pr_url=PR,
        head_sha=HEAD, pr_review_sha=HEAD, rounds_post=5, verdict="has_issues", verdict_sha=HEAD,
        verdict_reasons=[{"kind": "ci", "text": "The gate has not passed on the head"}],
    )  # fmt: skip
    return f"/documents/{tdd_id}/development/work/{ids['w1']}", run


async def owner_events(app: AppDeps, run: DevRunRow) -> list[tuple[str, str]]:
    """The kind and the actor of each event that is not Meridian's own."""
    events = await app.development._store.dev_events(run.id)  # type: ignore[union-attr]
    return [(e.kind, e.actor) for e in events if e.actor != "meridian"]


async def test_the_read_holds_the_buttons_and_the_ticket(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, _ = await open_pr(client, engine, dev_deps)
    body = (await client.get(base)).json()
    on = {"on": True, "why": None}
    assert body["actions"] == {
        "merge": {"on": False, "why": "The agent did not fix the checks. Fix them first."},
        "note": on, "close": on, "retry": "Fix the checks",
    }  # fmt: skip
    assert body["ticket_number"].startswith("#")
    assert body["ticket_url"].startswith("https://github.com/acme/api/issues/")
    assert (body["ticket_error"], body["changed"]) == (None, None)


async def test_merge_answers_the_merged_run(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    async def down(*_: object) -> None:
        raise TrackerError("GitHub refused the token (401)")

    monkeypatch.setattr(Tracker, "complete", down)
    base, run = await open_pr(client, engine, dev_deps)
    moved = await client.post(f"{base}/merge", json={"sha": "4f10a2e", "overrule": True})
    assert moved.status_code == 409
    assert moved.json()["detail"] == (
        "The PR changed after you opened this page. Read it again."
    )  # fmt: skip
    # the fresh read finds no test of the order's scenarios: `overrule` is off when it is not sent
    asked = await client.post(f"{base}/merge", json={"sha": HEAD})
    assert asked.status_code == 409
    assert asked.json()["detail"] == "The PR has issues now. Read the page again."
    merged = await client.post(f"{base}/merge", json={"sha": HEAD, "overrule": True})
    assert merged.status_code == 200, merged.text
    body = merged.json()
    assert (body["state"], body["actions"]["merge"]) == ("merged", None)
    assert body["ticket_error"] == "TrackerError: GitHub refused the token (401)"
    assert pulls.calls[-1] == ("merge", 57, HEAD)
    assert await owner_events(dev_deps, run) == [("merge", operator().as_str())]


async def test_note_answers_the_note_as_a_finding(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    blank = await client.post(f"{base}/note", json={"text": "  \n"})
    assert blank.status_code == 400 and blank.json()["detail"] == "Write a text first"
    noted = await client.post(f"{base}/note", json={"text": " Use a set. "})
    assert noted.status_code == 200, noted.text
    [f] = noted.json()["findings"]
    assert (f["source"], f["severity"], f["scenario"], f["open"]) == (
        "owner", "important", "Use a set.", True,
    )  # fmt: skip
    assert await owner_events(dev_deps, run) == [("finding", operator().as_str())]


async def test_retry_asks_for_a_round(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    asked = await client.post(f"{base}/retry")
    assert asked.status_code == 200, asked.text
    assert asked.json()["actions"]["retry"] is None  # the round is due
    assert asked.json()["actions"]["merge"]["why"] == "The agent fixes the checks first."
    assert await owner_events(dev_deps, run) == [("again", operator().as_str())]
    again = await client.post(f"{base}/retry")
    assert again.status_code == 409
    assert again.json()["detail"] == "The agent fixes the checks first."


async def test_close_answers_the_closed_run(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    blank = await client.post(f"{base}/close", json={"reason": ""})
    assert blank.status_code == 400 and blank.json()["detail"] == "Write a text first"
    pulls.down = True
    refused = await client.post(f"{base}/close", json={"reason": "PR 9 does it"})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "GitHub said 403: Resource not accessible"
    pulls.down = False
    closed = await client.post(f"{base}/close", json={"reason": "PR 9 does it"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["state"] == "closed"
    assert pulls.calls[-2:] == [("comment", 57, "Closed in Meridian: PR 9 does it"), ("close", 57)]
    assert await owner_events(dev_deps, run) == [("close", operator().as_str())]


# -- the decisions (MERIDIAN-223)


async def missed(app: AppDeps, run: DevRunRow) -> tuple[str, str]:
    """An unsettled finding of a decision, with its check: their ids."""
    store, decision = app.development._store, str(uuid4())  # type: ignore[union-attr]
    [f] = await store.add_findings(
        run.id,
        [NewFinding("decision", "important", "no retry", path="store.py", line=88, quote="call()",
                    detail={"decision_id": decision, "decision": "- x", "seen": [decision],
                            "handed_over": "It is a rule for the test."})],
        round=0, sha=HEAD, actor="agent:opus", stage="pr",
    )  # fmt: skip
    await store.set_finding(f.id, "dispute_rejected", dispute="one-off", answer="kept")
    results = [
        {"decision_id": i, "result": r, "path": None, "line": None, "note": "n"}
        for i, r in ((decision, "not_obeyed"), (str(uuid4()), "not_touched"))
    ]
    detail = {"full": True, "results": results, "unanswered": {}}
    await store.add_event(run.id, NewEvent("agent:opus", "decision_check", HEAD, detail))
    return str(f.id), decision


async def test_the_read_holds_the_decisions(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    assert (await client.get(base)).json()["decisions"] is None
    finding, decision = await missed(dev_deps, run)
    body = (await client.get(base)).json()
    assert body["findings"] == []
    named = {"decision_id": decision, "outcome": decision, "applies": []}  # no Binnacle here
    assert body["decisions"] == {
        "checked": 2, "others": 1, "failed": None, "acts": {"on": True, "why": None},
        "check_again": {"on": True, "why": None},
        "results": [named | {"result": "not_obeyed"}],
        "findings": [
            named | {
                "id": finding, "path": "store.py", "line": 88, "scenario": "no retry",
                "dispute": "one-off", "answer": "kept", "waits": True,
                "handed_over": "It is a rule for the test.",
            }
        ],
    }  # fmt: skip


async def test_send_back_asks_for_a_round(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    finding, _ = await missed(dev_deps, run)
    url = f"{base}/decisions/{finding}/send-back"
    sent = await client.post(url)
    assert sent.status_code == 200, sent.text
    shown = sent.json()["decisions"]
    why = "The agent works on the findings first."
    assert (shown["findings"][0]["waits"], shown["acts"]) == (False, {"on": False, "why": why})
    assert await owner_events(dev_deps, run) == [
        ("finding", "agent:opus"), ("decision_check", "agent:opus"),
        ("again", operator().as_str()),
    ]  # fmt: skip
    again = await client.post(url)
    assert again.status_code == 409 and again.json()["detail"] == why


async def test_defer_settles_the_finding(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    finding, _ = await missed(dev_deps, run)
    url = f"{base}/decisions/{finding}/defer"
    blank = await client.post(url, json={"reason": " "})
    assert blank.status_code == 400 and blank.json()["detail"] == "Write a text first"
    assert (await client.post(url, json={})).status_code == 422
    assert (await client.post(f"{base}/decisions/x/defer", json={"reason": "r"})).status_code == 422
    done = await client.post(url, json={"reason": "A one-off import."})
    assert done.status_code == 200, done.text
    shown = done.json()["decisions"]
    assert (shown["findings"], shown["results"][0]["result"]) == ([], "deferred")
    settled = await client.post(url, json={"reason": "A one-off import."})
    assert settled.status_code == 409
    assert settled.json()["detail"] == "This finding does not wait now. Read the page again."


async def test_check_again_asks_for_a_check(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    await missed(dev_deps, run)
    refused = await client.post(f"{base}/decisions/check")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "No check failed on this head."
    event = NewEvent("meridian", "failed", HEAD, {"decisions": True, "reason": "overloaded"})
    await dev_deps.development._store.add_event(run.id, event)  # type: ignore[union-attr]
    assert (await client.get(base)).json()["decisions"]["failed"] == "overloaded"
    asked = await client.post(f"{base}/decisions/check")
    assert asked.status_code == 200, asked.text
    assert asked.json()["decisions"]["acts"] == {
        "on": False, "why": "Meridian checks the decisions first.",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("press", "body"),
    [
        ("merge", {"sha": HEAD}),
        ("note", {"text": "Use a set."}),
        ("retry", None),
        ("close", {"reason": "Not now."}),
        ("decisions/check", None),
        (f"decisions/{ANY_ID}/send-back", None),
        (f"decisions/{ANY_ID}/defer", {"reason": "Not now."}),
    ],
)
async def test_a_press_on_an_unknown_work_order_is_a_404(
    client: httpx.AsyncClient, dev_deps: AppDeps, press: str, body: dict[str, str] | None
) -> None:
    base = f"/documents/{ANY_ID}/development/work/WO-NONE-01"
    missing = await client.post(f"{base}/{press}", json=body)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "no run of WO-NONE-01"


async def test_a_system_lists_its_projects_and_a_wave_warns(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps,
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    tdd, _ = await ready(client, engine, dev_deps)
    [project] = (await client.get("/projects")).json()["projects"]
    [system] = (await client.get("/systems")).json()
    shown = (await client.get(f"/systems/{system['system']['id']}")).json()["projects"]
    assert shown == [{"id": project["id"], "title": project["title"], "state": "in_progress"}]
    development = f"/documents/{tdd}/development"
    assert (await client.get(development)).json()["needs"] == []
    new = {"title": "Payment API", "prefix": "PAY", "brief_problem": "p", "brief_proposal": "q"}
    payment = await client.post("/documents", json={**new, "skip_research": "No need."})
    await dev_deps.coordinator.wait_idle()
    needs = {"project_id": payment.json()["document_id"]}
    assert (await client.post(f"/projects/{project['id']}/needs", json=needs)).status_code == 204
    warning = [
        {
            "id": payment.json()["document_id"],
            "title": "Payment API",
            "text": "is not complete: the PRD is not ratified.",
        }
    ]
    assert (await client.get(development)).json()["needs"] == warning
    assert dev_deps.projects is not None
    asked = 0

    async def broken(document_id: UUID) -> list[str]:
        nonlocal asked
        asked += 1
        raise RuntimeError("down")

    monkeypatch.setattr(dev_deps.projects.overview, "warnings", broken)
    shown = await client.get(development)  # the page does without them
    assert (shown.status_code, shown.json()["needs"], asked) == (200, [], 1)
    assert "the needs of" in caplog.text
    started = await client.post(f"{development}/start", json={"wave": 1})  # it does not block
    # with "Start wave" off nothing asks for them
    assert (started.status_code, started.json()["needs"], asked) == (200, [], 1)


# -- the problems outside the task (MERIDIAN-296)


@pytest.mark.parametrize("act, state", [("ticket", "ticket"), ("drop", "dropped")])
async def test_a_press_on_a_problem_answers_the_page(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost,
    act: str, state: str,
) -> None:  # fmt: skip
    base, run = await open_pr(client, engine, dev_deps)
    store = dev_deps.development._store  # type: ignore[union-attr]
    [outside, important] = await store.add_findings(
        run.id,
        [
            NewFinding("coder", "pre_existing", "Tax is wrong.", path="a.py", line=1, quote="x"),
            NewFinding("reviewer", "important", "S1 fails"),
        ],
        round=0, sha=HEAD, actor="agent:x", stage="pr",
    )  # fmt: skip
    body = (await client.get(base)).json()
    assert [f["id"] for f in body["findings"]] == [str(important.id)]
    [problem] = body["problems"]
    assert (problem["id"], problem["state"], problem["sources"], body["ticket_off"]) == (
        str(outside.id), "open", ["coder"], None,
    )  # fmt: skip
    pressed = await client.post(f"{base}/problems/{outside.id}/{act}")
    assert pressed.status_code == 200, pressed.text
    [problem] = pressed.json()["problems"]
    assert problem["state"] == state
    assert bool(problem["ticket_url"]) is (act == "ticket")
    missing = await client.post(f"{base}/problems/{important.id}/{act}")
    assert missing.status_code == 404


async def test_a_press_without_an_issues_link_is_a_409(
    client: httpx.AsyncClient, engine: FakeEngine, dev_deps: AppDeps, pulls: PullHost
) -> None:
    base, run = await open_pr(client, engine, dev_deps)
    store = dev_deps.development._store  # type: ignore[union-attr]
    [outside] = await store.add_findings(
        run.id, [NewFinding("coder", "pre_existing", "Tax is wrong.")], round=0, sha=HEAD,
        actor="agent:x", stage="pr",
    )  # fmt: skip
    assert dev_deps.systems is not None
    found = await dev_deps.systems.system_named("Shop")
    assert found is not None
    system, repos = found
    repo = next(r for r in repos if r.id == run.repo_id)
    await dev_deps.systems.update_repo(repo.id, repo.url, repo.branch, None)
    await dev_deps.systems.update_system(system.id, "Shop", None)
    off = (await client.get(base)).json()["ticket_off"]
    assert off == "no issues link for api"
    refused = await client.post(f"{base}/problems/{outside.id}/ticket")
    assert (refused.status_code, refused.json()["detail"]) == (409, off)
