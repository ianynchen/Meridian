"""The sample app is built in the real sandbox and its tests run outside it, with the real Xcode.
`MERIDIAN_RUN_SANDBOX_LIVE=1`; it needs a Mac with Xcode and an iOS simulator."""

import asyncio
import os
import plistlib
import re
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

TESTS = """import Testing
import XCTest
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
struct MathTests {
    @Test(arguments: [1, 2]) func adds(n: Int) { #expect(n + 1 > n) }
    struct Inner { @Test func inside() {} }
}
"""


async def left(*marks: str) -> list[str]:
    """The processes and the simulators of this Mac with one of the texts."""
    # `simctl` can need 5 seconds: in the event loop it would also stop Meridian's sign of life
    return await asyncio.to_thread(_left, marks)


def _left(marks: tuple[str, ...]) -> list[str]:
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
    derived = Path.home() / "Library/Developer/Xcode/DerivedData"
    before = set(derived.glob("Demo-*"))

    async def record(started: Started) -> None:
        records.append(started)

    other = tmp_path / "work" / "app-tests" / "other" / "x.out"  # an answer of another run
    other.parent.mkdir(parents=True)
    other.write_text("secret answer")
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
        content = plistlib.loads(product.read_bytes(), fmt=plistlib.FMT_XML)  # the form we read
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

            # the names of Swift Testing, and only the tests that they name
            for name in ("MathTests/adds(n:)", "MathTests/Inner/inside()"):
                code, out = await ask_for(f"--only 'DemoTests/{name}'")
                assert code == 0 and "testGreeting" not in out, out
                assert records[-1].ran == 1
            code, out = await sandbox(f"cat {other}")
            assert code != 0 and "secret answer" not in out and "not permitted" in out, out
            records.clear()

            # the command is killed while the app runs
            slow = asyncio.create_task(ask_for("--only DemoTests/SlowTests", 60))
            where = str(run.id) if platform == "mac" else "/CoreSimulator/Devices/"
            app = re.compile(rf"(/\S*{where}\S*)/Demo\.app/")  # at the start: the program itself
            async with asyncio.timeout(55):
                while not (found := [m for x in await left("Demo.app/") if (m := app.match(x))]):
                    await asyncio.sleep(0.5)
            place = found[0][1]
            with pytest.raises(TimeoutError):
                pytest.fail(f"the slow test ended: {await slow}")
            async with asyncio.timeout(40):
                while not records:
                    await asyncio.sleep(0.5)
            assert (records[-1].exit, records[-1].ran) == (-9, 0)
            assert not await left(str(run.id), place)
            # and Meridian still serves
            code, out = await ask_for("--only DemoTests/GoodTests")
            assert code == 0, out
    assert not await left(str(run.id))
    assert not (tmp_path / "work" / "app-tests" / str(run.id)).exists()
    assert set(derived.glob("Demo-*")) == before
    await workspaces.remove(run.id)
