"""The sample app is built in the real sandbox and its tests run outside it, with the real Xcode.
`MERIDIAN_RUN_SANDBOX_LIVE=1`; it needs a Mac with Xcode and an iOS simulator."""

import asyncio
import os
import plistlib
import subprocess
import tempfile
from pathlib import Path

import pytest
from test_languages_live import PERMISSIONS, make_run, xcode
from xcode_app import APP, IOS, MAC

from meridian.application.development.apptests import AppTests, Started
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Workspaces

OWN_GATE = True
pytestmark = [
    pytest.mark.skipif(
        os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1",
        reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1",
    ),
    xcode,
]

TESTS = """import XCTest
@testable import Demo

final class GoodTests: XCTestCase {
    func testGreeting() throws {
        XCTAssertEqual(greeting("x"), "Hello, x")
        XCTAssertNil(ProcessInfo.processInfo.environment["MERIDIAN_KEY"])
    }
}
final class BadTests: XCTestCase { func testBad() { XCTAssertEqual(greeting("x"), "no") } }
final class SkippedTests: XCTestCase { func testSkip() throws { throw XCTSkip("no") } }
final class SlowTests: XCTestCase { func testSlow() { sleep(300) } }
"""


def left(*marks: str) -> list[str]:
    """The processes and the simulators of this Mac with one of the texts."""
    commands = ["ps", "-axww", "-o", "command="], ["xcrun", "simctl", "list", "devices"]
    lines = [
        line
        for command in commands
        for line in subprocess.run(
            command, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    ]
    return [x for x in lines if any(m in x for m in marks)]


@pytest.mark.parametrize(("platform", "build"), [("ios", IOS), ("mac", MAC)], ids=["ios", "mac"])
async def test_the_tests_of_an_app_run_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str, build: str
) -> None:
    monkeypatch.setenv("MERIDIAN_KEY", "x")
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    for name, text in (APP | {"DemoTests/DemoTests.swift": TESTS}).items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())
    records: list[Started] = []

    async def record(started: Started) -> None:
        records.append(started)

    with tempfile.TemporaryDirectory() as own:
        settings = workspaces.srt_settings(
            run, Path(own), allowed_domains=DEFAULT_DOMAINS, permissions=PERMISSIONS["xcode"]
        )

        async def sandbox(command: str, seconds: float = 540) -> tuple[int, str]:
            return await shell(
                command, srt=exe("srt"), settings=settings, folder=folder, hide=(),
                deadline=asyncio.get_running_loop().time() + seconds, lines=400,
            )  # fmt: skip

        code, out = await sandbox(build)
        assert code == 0, out
        products = folder.root / "cache" / "app-build" / "Build" / "Products"
        [product] = products.glob("*.xctestrun")
        content = plistlib.loads(product.read_bytes())
        # the same tests as a UI test target: they would run twice if Meridian did not skip it
        ui = content["DemoTests"] | {"BlueprintName": "DemoUITests", "IsUITestBundle": True}
        content["DemoUITests"] = ui
        ask = f"meridian-app-test --platform {platform}"

        async def ask_for(options: str, seconds: float = 540) -> tuple[int, str]:
            product.write_bytes(plistlib.dumps(content))  # as a new build
            return await sandbox(f"{ask} {options}", seconds)

        apps = AppTests(workspaces.folder(run.id).root.parent.parent / "app-tests")
        async with apps.serve(folder, project=True, record=record):
            code, out = await ask_for("--only DemoTests/GoodTests")
            assert code == 1 and "switch" in out  # off
            assert not records
            apps.on = True

            code, out = await ask_for("--only DemoTests/GoodTests")
            assert code == 0 and "testGreeting" in out and "DemoUITests" in out, out
            assert not product.exists()
            code, out = await sandbox(ask)
            assert code == 1 and "build for testing again" in out, out

            code, out = await ask_for(
                "--only DemoTests/GoodTests --only DemoTests/BadTests --only DemoTests/SkippedTests"
            )
            assert code == 65 and "Hello, x" in out, out
            for none in ("NoTests", "SkippedTests"):
                code, out = await ask_for(f"--only DemoTests/{none}")
                assert code == 1 and "No test ran." in out, out
            assert [(x.exit, x.ran) for x in records] == [(0, 1), (65, 2), (1, 0), (1, 0)]

            # the command is killed while the app runs
            slow = asyncio.create_task(ask_for("--only DemoTests/SlowTests", 60))
            async with asyncio.timeout(55):
                while not (app := [x for x in left("/Demo.app/") if x.startswith("/")]):
                    await asyncio.sleep(0.5)
            place = app[0].partition("/Demo.app/")[0]  # in the run folder or in the simulator
            with pytest.raises(TimeoutError):
                await slow
            async with asyncio.timeout(40):
                while len(records) < 5:
                    await asyncio.sleep(0.5)
            assert (records[-1].exit, records[-1].ran) == (-9, 0)
            assert not left(str(run.id), place)
            # and Meridian still serves
            code, out = await ask_for("--only DemoTests/GoodTests")
            assert code == 0, out
    assert not left(str(run.id))
    assert not (tmp_path / "work" / "app-tests" / str(run.id)).exists()
    await workspaces.remove(run.id)
