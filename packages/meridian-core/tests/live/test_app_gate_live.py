"""The real gate checks an iPhone and a Mac app (MERIDIAN-280): the real `srt` builds it, the real Xcode
runs its tests outside the sandbox, and the real `gitleaks` and `semgrep` scan it. No model.
`MERIDIAN_RUN_SANDBOX_LIVE=1`; it needs a Mac with Xcode and an iOS simulator."""

import asyncio
import contextlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from test_app_tests_live import left
from test_development_gate import commit, origin, owner_config, start, ws  # noqa: F401
from test_languages_live import xcode
from xcode_app import BOXED, HOSTLESS, IOS, MAC, PLANS, SMALL

from meridian.application.development.appserve import app_tests_open
from meridian.application.development.apptests import AppTests
from meridian.application.development.gate import run_gate
from meridian.application.development.ports import DevRunRow, NewEvent
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import Workspaces

# ruff: noqa: F811 (a fixture as a parameter)

OWN_GATE = True
pytestmark = [
    pytest.mark.skipif(
        os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1",
        reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1",
    ),
    xcode,
]
TIME_CAP_SECONDS = 900
CHECKS = {
    "ios": f"{IOS} && meridian-app-test --platform ios",
    "mac": f"{MAC} && meridian-app-test --platform mac",
}
BAD = """import XCTest
@testable import Demo

final class BadTests: XCTestCase {
    func testTheGreetingIsWrong() { XCTAssertEqual(greeting("x"), "Bye, x") }
}
"""


class Gates:
    """The gates of the runs of one Meridian; `events` are the starts outside the sandbox."""

    def __init__(self, ws: Workspaces) -> None:
        self.ws, self.apps = ws, AppTests(ws.app_results)
        self.apps.on = True
        self.settings = DevelopmentSettings(work_dir=ws._work_dir, coder={})
        self.events: list[tuple[UUID, object, object, object]] = []

    async def add_event(self, run_id: UUID, event: NewEvent) -> None:
        d = event.detail
        assert event.kind == "app_tests"
        self.events.append((run_id, d["platform"], d["exit"], d["ran"]))

    async def check(self, run: DevRunRow, command: str, *plan: str) -> str:
        """What the agent gets from the gate; no finding: an empty text."""
        store = SimpleNamespace(add_event=self.add_event)
        result = await run_gate(
            run=run, folder=self.ws.folder(run.id), workspaces=self.ws, settings=self.settings,
            check_command=command, plan_checks=plan, head=await self.ws.head(run),
            deadline=asyncio.get_running_loop().time() + TIME_CAP_SECONDS,
            app_tests=app_tests_open(self.apps, self.ws, store, run),  # type: ignore[arg-type]
        )  # fmt: skip
        assert not await left(str(run.id))  # no simulator, `xcodebuild` or app of the run
        assert not (self.ws.app_results / str(run.id)).exists()
        assert {f.source for f in result.findings} <= {"gate:check"}, result.findings
        return "\n".join(f.scenario for f in result.findings)


@pytest.fixture
def app(origin: Path) -> Path:
    commit(origin, SMALL)
    return origin


@pytest.mark.parametrize("platform", ["ios", "mac"])
async def test_the_gate_runs_the_tests_of_an_app(ws: Workspaces, app: Path, platform: str) -> None:
    gates, run = Gates(ws), await start(ws, app)
    check, plan = CHECKS[platform], MAC if platform == "ios" else IOS
    async with asyncio.timeout(TIME_CAP_SECONDS):
        # a check of the plan builds another product, and no test follows it
        assert await gates.check(run, check, plan) == ""
        assert gates.events == [(run.id, platform, 0, 1)]
        commit(ws.folder(run.id).repo, {"DemoTests/BadTests.swift": BAD})
        found = await gates.check(run, check)
        assert "failed (exit 65)" in found and "testTheGreetingIsWrong" in found, found
        assert gates.events[1:] == [(run.id, platform, 65, 2)]
        gates.apps.on = False
        found = await gates.check(run, check)
        assert "failed (exit 1)" in found and "the switch for app tests is off" in found, found
        assert len(gates.events) == 2


async def test_two_runs_at_the_same_time_get_their_own_answers(ws: Workspaces, app: Path) -> None:
    gates, good, bad = Gates(ws), await start(ws, app), await start(ws, app)
    commit(ws.folder(bad.id).repo, {"DemoTests/BadTests.swift": BAD})
    async with asyncio.timeout(TIME_CAP_SECONDS):
        green, red = await asyncio.gather(
            gates.check(good, CHECKS["ios"]), gates.check(bad, CHECKS["ios"])
        )
    assert green == ""
    assert "failed (exit 65)" in red and "testTheGreetingIsWrong" in red, red
    assert sorted(gates.events, key=lambda e: str(e[2])) == [
        (good.id, "ios", 0, 1), (bad.id, "ios", 65, 2)
    ]  # fmt: skip


async def test_a_mac_app_with_app_sandbox_is_tested(ws: Workspaces, origin: Path) -> None:
    commit(origin, BOXED)
    gates, run = Gates(ws), await start(ws, origin)
    async with asyncio.timeout(TIME_CAP_SECONDS):
        assert await gates.check(run, CHECKS["mac"]) == ""
        commit(ws.folder(run.id).repo, {"DemoTests/BadTests.swift": BAD})
        found = await gates.check(run, CHECKS["mac"])
    assert "failed (exit 65)" in found and "testTheGreetingIsWrong" in found, found
    assert gates.events == [(run.id, "mac", 0, 1), (run.id, "mac", 65, 2)]


async def test_a_scheme_with_two_test_plans_needs_the_name_of_one(
    ws: Workspaces, origin: Path
) -> None:
    commit(origin, PLANS)
    gates, run = Gates(ws), await start(ws, origin)
    async with asyncio.timeout(TIME_CAP_SECONDS):
        found = await gates.check(run, CHECKS["ios"])
        assert "failed (exit 1)" in found and "add `-testPlan NAME` to the build" in found, found
        assert not gates.events
        assert await gates.check(run, CHECKS["ios"].replace(IOS, f"{IOS} -testPlan Unit")) == ""
    assert gates.events == [(run.id, "ios", 0, 1)]


async def test_a_cancel_stops_the_xctest_of_a_bundle_without_an_app_and_no_other(
    ws: Workspaces, origin: Path
) -> None:
    commit(origin, HOSTLESS)
    gates, run = Gates(ws), await start(ws, origin)
    before = await xctests()
    step = asyncio.create_task(gates.check(run, CHECKS["mac"]))
    async with asyncio.timeout(300):
        while not (own := await xctests() - before):
            assert not step.done(), await step
            await asyncio.sleep(0.5)
    products = ws.folder(run.id).root / "cache" / "app-build" / "Build" / "Products"
    # as the owner starts it by hand, with the same tests
    owners = await asyncio.create_subprocess_exec(
        "/usr/bin/xcrun", "xctest", str(products / "Debug" / "DemoTests.xctest")
    )
    try:
        await asyncio.sleep(2)
        step.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await step
        await asyncio.sleep(1)
        assert not own & await xctests() and owners.returncode is None
        assert gates.events == [(run.id, "mac", -9, 0)]
        assert not await left(f"{run.id}/cache/app-build/Build/Products/Demo_")  # `xcodebuild`
    finally:
        owners.kill()
        await owners.wait()


async def xctests() -> set[str]:
    """The processes of the program that `xcodebuild` starts for tests without an app."""
    found = await asyncio.create_subprocess_exec(
        "/usr/bin/pgrep", "-f", "/Agents/xctest", stdout=asyncio.subprocess.PIPE
    )
    out, _ = await found.communicate()
    return set(out.decode().split())
