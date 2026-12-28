"""The app tests of a run (MERIDIAN-280) in each place where a run executes commands: the coding
session with the check on the base commit, the gate, the reviewers and the decision check. The
command `meridian-app-test` is the real one, found on the `PATH` that Meridian gives; `xcodebuild`
and `xcrun` are fakes."""

import asyncio
import contextlib
import json
import os
import plistlib
import signal
import sys
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from test_development_apptests import VERSION_1, Mac, ask, mac  # noqa: F401
from test_development_decisions import World, difference, world  # noqa: F401
from test_development_gate import FakeTool, gone
from test_development_prdecisions import poll, rejected, replace_it
from test_development_prfix import NOTE
from test_development_prfix import World as PrWorld
from test_development_prfix import world as pr_world  # noqa: F401
from test_development_service import (  # noqa: F401
    LIMITS,
    RUNS_PROOF,
    Ask,
    FakeEngine,
    Host,
    Make,
    Tools,
    Turn,
    commit,
    engine,
    gate_tools,
    good,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    settings,
    tool,
    tools,
)
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn, Workspace
from meridian.application.development import appletools
from meridian.application.development.plantedbugs import Bench, Tried
from meridian.application.development.ports import NewEvent
from meridian.application.development.report import FIX_SCHEMA
from meridian.application.development.service import DevelopmentLocked, DevelopmentService
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

# ruff: noqa: F811 (a fixture as a parameter)

#: `command-env.sh` gives the command and its folder only there
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="the PATH of a run on a Mac")
PROJECT = "ios/Shop.xcodeproj/project.pbxproj"
OFF = "the switch for app tests is off"
SILENT = "Meridian does not answer"


@pytest.fixture
def app_test(mac: Mac, tools: Tools, tmp_path: Path) -> str:
    """The check command of an app: the build, which the fake `srt` runs for real, and the tests."""
    product = tmp_path / "Shop.xctestrun"
    product.write_bytes(plistlib.dumps(VERSION_1))
    runs = 'case "$5" in *meridian-app-test*) shift 2; exec "$@";; esac\n'
    tool(tools(), "srt", f"{runs}{RUNS_PROOF}exit 0\n")
    place = '"$MERIDIAN_APP_BUILD/Build/Products"'
    return f"mkdir -p {place} && cp {product} {place} && meridian-app-test --platform mac"


async def in_session(workspace: Workspace, command: str) -> str:
    """A command as the agent's shell runs it."""
    process = await asyncio.create_subprocess_exec(
        "sh", "-c", f'. "$CLAUDE_ENV_FILE"; {command}; echo "exit $?"',
        cwd=workspace.cwd, env={"PATH": os.environ["PATH"], **workspace.env},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    out, _ = await asyncio.wait_for(process.communicate(), 60)
    return out.decode()


class Places:
    """Each session of W1 runs the command once in its first turn; `seen`: (kind, output)."""

    def __init__(self, engine: FakeEngine, command: str) -> None:
        self.engine, self.command = engine, command
        self.seen: list[tuple[str, str]] = []
        self.coder, self.reviews = good, engine.reviews.get(W1)
        engine.scripts[W1], engine.reviews[W1] = self.code, self.review

    async def code(self, t: Turn) -> EngineTurn:
        kind = "fix" if t.session.schema is FIX_SCHEMA else "code"
        self.seen.append((kind, await in_session(t.session.workspace, self.command)))
        return await self.coder(t)

    async def review(self, ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.run is not None:
            self.seen.append((ask.kind, await ask.run(command=self.command, files=[])))
        return None if self.reviews is None else await self.reviews(ask)

    @property
    def kinds(self) -> set[str]:
        return {kind for kind, _ in self.seen}

    def all_say(self, text: str, code: int) -> bool:
        return all(text in out and f"exit {code}" in out for _, out in self.seen)


async def confirm(systems: SystemsService, command: str) -> None:
    """The check command of `api`, the repo of W1."""
    found = await systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.name == "api")
    await systems.confirm_check(repo.id, command, False)


def starts_of(mac: Mac, run_id: object) -> list[list[str]]:
    """Another work order has the same repo, so the same check command."""
    return [args for args in mac.starts if str(run_id) in " ".join(args)]


async def app_events(store: MeridianStore, run_id: object) -> list[dict[str, object]]:
    events = await store.dev_events(run_id)  # type: ignore[arg-type]
    assert {e.actor for e in events if e.kind == "app_tests"} <= {"meridian"}
    return [dict(e.detail) for e in events if e.kind == "app_tests"]


@on_a_mac
@pytest.mark.unreviewed
async def test_each_place_before_and_after_the_pr_gets_its_answer(
    world: World, mac: Mac, app_test: str, systems: SystemsService, remotes: Path
) -> None:
    commit(remotes / "api.git", PROJECT, "the app")
    await confirm(systems, app_test)
    rule = await world.decide("Retry 3 times")
    world.script(
        lambda ask: {str(rule): [difference(ask)]}, answer={"decision": "accept", "reason": "ok"}
    )

    places = Places(world.engine, app_test)
    world.parts["app_tests"] = True
    dev = await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("pr_open", None)
    assert {"code", "fix", "review", "re_review", "check", "lens"} <= places.kinds
    assert places.all_say("the output", 0), places.seen
    # one more for the check on the base commit, and one for each gate
    gates = await world.events("gate")
    assert gates and all(e.detail["findings"] == 0 for e in gates)
    events = await app_events(world.store, run.id)
    assert len(events) == len(places.seen) + 1 + len(gates) == len(starts_of(mac, run.id))
    for event in events:
        seconds = event.pop("seconds")
        assert isinstance(seconds, float) and seconds >= 0
        assert event == {"platform": "mac", "ran": 2, "exit": 0}
    assert list(mac.results.iterdir()) == []  # nothing is open after the steps
    await dev.aclose()


@on_a_mac
async def test_a_check_of_the_decisions_after_the_pr_gets_its_answer(
    world: World, mac: Mac, app_test: str, host: Host, remotes: Path
) -> None:
    commit(remotes / "api.git", PROJECT, "the app")
    rule = await world.decide("Retry 3 times")
    world.parts["app_tests"] = True
    dev = await rejected(world, host, rule)
    places = Places(world.engine, app_test)
    await replace_it(world, rule)
    await poll(world, host, dev)
    assert places.kinds == {"check"} and places.all_say("the output", 0), places.seen


@pytest.fixture
def project(remotes: Path) -> None:
    """The base commit of each run on `api` has an Xcode project."""
    commit(remotes / "api.git", PROJECT, "the app")


@on_a_mac
async def test_a_round_after_the_pr_gets_its_answers(
    project: None, pr_world: PrWorld, mac: Mac, app_test: str
) -> None:
    app_test = app_test.replace("--platform mac", "--platform ios")
    pr_world.job = replace(pr_world.job, app_tests=mac.apps)
    places = Places(pr_world.engine, app_test)
    after = await pr_world.drive(
        await pr_world.due(NOTE), replace(pr_world.repo, has_ci=False, check_command=app_test)
    )
    assert after.state == "pr_open" and await pr_world.events("failed") == []
    [gate] = await pr_world.events("gate")
    assert gate["findings"] == 0
    assert places.kinds == {"fix", "re_review"} and places.all_say("the output", 0), places.seen
    assert [e["platform"] for e in await pr_world.events("app_tests")] == ["ios"] * 3
    # each of the three steps had its own simulator, and none stays
    assert sum('"create"' in x for x in mac.lines("xcrun")) == 3 and mac.devices == []


@on_a_mac
async def test_with_the_switch_off_each_place_is_refused(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str,
    systems: SystemsService, remotes: Path, meridian_store: MeridianStore,
) -> None:  # fmt: skip
    commit(remotes / "api.git", PROJECT, "the app")
    places = Places(engine, app_test)
    await run_wave(make, ready)
    assert places.kinds == {"code", "review"} and places.all_say(OFF, 1), places.seen
    # the check on the base commit stops a run, with the reason
    await confirm(systems, app_test)
    again = await run_of(meridian_store, ready.tdd, W1)
    assert await meridian_store.change_run(
        again.id, "pr_open", "failed", NewEvent("meridian", "failed"), pr_number=None, base_sha=None
    )
    dev = make()
    await dev.start_again(again.id, operator())
    await dev.wait_idle()
    [*_, failed] = [
        e for e in await meridian_store.dev_events(again.id) if e.detail.get("base_check")
    ]
    assert failed.kind == "failed" and OFF in str(failed.detail["output"])
    assert not mac.starts and not await app_events(meridian_store, again.id)


@on_a_mac
async def test_a_repo_without_a_project_has_no_service(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str
) -> None:
    places = Places(engine, app_test)
    begin: list[float] = []

    async def coder(t: Turn) -> EngineTurn:
        begin.append(time.monotonic())
        # a project that the agent adds does not count
        commit(t.cwd, PROJECT, "the app")
        assert SILENT in await in_session(t.session.workspace, app_test)
        assert time.monotonic() - begin[0] < 10
        assert not mac.results.exists()
        return await good(t)

    places.coder = coder
    await run_wave(make, ready, app_tests=True)
    assert places.kinds == {"code", "review"} and places.all_say(SILENT, 1), places.seen
    assert not mac.results.exists() and not mac.starts


@on_a_mac
async def test_a_save_changes_the_answer_to_the_next_request_of_a_run(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str, remotes: Path,
    tmp_path: Path,
) -> None:  # fmt: skip
    commit(remotes / "api.git", PROJECT, "the app")
    dev = make(app_tests=True)
    on = replace(settings(tmp_path), app_tests_outside_sandbox=True)
    moved = replace(on, work_dir=tmp_path / "other")
    saves = [
        (on, True), (settings(tmp_path), False), (on, True),
        (None, False),  # development is off now
        (moved, True),  # a run that goes stays in the old folder
        (replace(moved, app_tests_outside_sandbox=False), False), (on, True),
    ]  # fmt: skip
    seen: list[str] = []

    async def script(t: Turn) -> EngineTurn:
        for save, _ in saves:
            dev.use_engine(engine, save, LIMITS, secret_files=())  # type: ignore[arg-type]
            seen.append(await in_session(t.session.workspace, app_test))
        return await good(t)

    engine.scripts[W1] = script
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    assert ["the output" in out for out in seen] == [on for _, on in saves], seen
    assert [OFF in out for out in seen] == [not on for _, on in saves]


async def test_app_tests_go_on_only_when_no_run_works(
    make: Make, ready: Integration, engine: FakeEngine, tmp_path: Path
) -> None:
    """An agent with local ports reaches the settings API, but only while its run works."""
    dev = make()
    off, on = settings(tmp_path), replace(settings(tmp_path), app_tests_outside_sandbox=True)
    seen: list[object] = []

    async def script(t: Turn) -> EngineTurn:
        seen.extend([dev.refusal(on), dev.refusal(off), dev.refusal(None)])
        dev.use_engine(engine, on, LIMITS, secret_files=())  # type: ignore[arg-type]
        seen.append(dev.refusal(on))  # already on: another setting can be saved
        return await good(t)

    engine.scripts[W1] = script
    assert dev.refusal(on) is None
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    assert "only when no run works" in str(seen[0]) and seen[1:] == [None, None, None]
    dev.use_engine(engine, off, LIMITS, secret_files=())  # type: ignore[arg-type]
    assert dev.refusal(on) is None  # the run ended


async def test_two_work_folders_have_one_mac_test_at_a_time(
    make: Make, engine: FakeEngine, mac: Mac, tmp_path: Path
) -> None:
    mac.set(seconds="1.5")
    dev = make()
    on = replace(settings(tmp_path), app_tests_outside_sandbox=True)
    for work in (tmp_path / "other", on.work_dir):  # a save of another folder, and back
        dev.use_engine(engine, replace(on, work_dir=work), LIMITS, secret_files=())  # type: ignore[arg-type]
    async with contextlib.AsyncExitStack() as stack:
        folders = []
        for work, apps in dev._app_tests.items():
            folders.append(folder := Workspaces(work).folder(uuid4()))
            mac.build(folder)
            await stack.enter_async_context(apps.serve(folder, record=mac.record))
        assert len(folders) == 2
        both = asyncio.gather(*(ask(f, "--platform", "mac") for f in folders))
        most = 0
        while not both.done():
            most = max(most, len(mac.lines("starts")) - len(mac.lines("ends")))
            await asyncio.sleep(0.05)
        assert [code for code, _ in await both] == [0, 0]
    assert most == 1


@on_a_mac
async def test_a_record_that_fails_does_not_lose_the_answer(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str, remotes: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    commit(remotes / "api.git", PROJECT, "the app")
    add_event = MeridianStore.add_event

    async def broken(self: MeridianStore, run_id: object, event: NewEvent) -> None:
        if event.kind == "app_tests":
            raise LookupError("the run is gone")
        await add_event(self, run_id, event)  # type: ignore[arg-type]

    monkeypatch.setattr(MeridianStore, "add_event", broken)
    places = Places(engine, app_test)
    await run_wave(make, ready, app_tests=True)
    assert places.kinds == {"code", "review"} and places.all_say("the output", 0), places.seen


@on_a_mac
async def test_a_stop_of_meridian_leaves_no_app(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str, project: None,
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    mac.set(hang=str(mac.tools / "A.app"))  # the test hangs and does not hear the first signal
    Places(engine, app_test)
    dev = make(app_tests=True)
    await dev.start_wave(ready.tdd, 1, operator())
    async with asyncio.timeout(30):
        while not (mac.tools / "pids").exists():
            await asyncio.sleep(0.05)
    xcodebuild, app, other = json.loads((mac.tools / "pids").read_text())
    try:
        await dev.aclose()
        assert gone(xcodebuild) and gone(app)
    finally:
        os.kill(other, signal.SIGKILL)  # the owner's copy of the app
    run = await run_of(meridian_store, ready.tdd, W1)
    [event] = await app_events(meridian_store, run.id)
    assert (run.state, event["exit"]) == ("interrupted", -9)
    assert list(mac.results.iterdir()) == []


@on_a_mac
async def test_a_planted_bug_never_runs_an_app_test(
    make: Make, ready: Integration, engine: FakeEngine, mac: Mac, app_test: str, remotes: Path,
    systems: SystemsService, meridian_store: MeridianStore,
) -> None:  # fmt: skip
    commit(remotes / "api.git", PROJECT, "the app")
    await confirm(systems, app_test)
    outs: list[tuple[int, str]] = []

    async def plants(bench: Bench) -> Tried:
        outs.append(await bench.shell(app_test, bench.deadline))
        return Tried(())

    async def code(t: Turn) -> EngineTurn:
        commit(t.cwd, "src/a.txt", "a changed file for the tool")
        return await good(t)

    engine.scripts[W1] = code
    await run_wave(make, ready, app_tests=True, adapters=(FakeTool(plants),))
    [(exit_code, out)] = outs
    assert exit_code == 1 and SILENT in out
    run = await run_of(meridian_store, ready.tdd, W1)
    assert len(starts_of(mac, run.id)) == 2  # the base commit and the check of the gate


# -- the start of Meridian


def left_by_a_crash(mac: Mac) -> str:
    left = str(uuid4())
    (mac.results / left).mkdir(parents=True)
    (mac.tools / "devices" / f"meridian-{left}-1").write_text("ID")
    return left


async def until_gone(mac: Mac) -> None:
    async with asyncio.timeout(20):
        while mac.devices or list(mac.results.iterdir()):
            await asyncio.sleep(0.05)


async def test_the_start_removes_the_simulators_of_a_crash_only_with_the_lock(
    make: Make, mac: Mac
) -> None:
    first = make()
    await first.start()
    await first.wait_idle()  # else its own clean-up can see what comes next
    assert not mac.lines("xcrun")  # nothing was left
    left_by_a_crash(mac)
    second: DevelopmentService = make()
    with pytest.raises(DevelopmentLocked):
        await second.start()
    await second.aclose()
    assert len(mac.devices) == 1 and not mac.lines("xcrun")
    await first.aclose()
    await make().start()
    await until_gone(mac)


@pytest.mark.parametrize("fails", [True, False])
async def test_a_bad_simctl_does_not_hold_the_start(
    make: Make, mac: Mac, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    left_by_a_crash(mac)
    called = asyncio.Event()

    async def bad(run: str) -> None:
        called.set()
        if fails:
            raise appletools.ToolFailed("simctl list failed")
        await asyncio.Event().wait()

    monkeypatch.setattr(appletools, "delete_simulators", bad)
    dev = make()
    async with asyncio.timeout(10):
        await dev.start()
        await called.wait()
        await dev.poll_once()
        await dev.aclose()
    assert len(list(mac.results.iterdir())) == 1  # the next start tries again
