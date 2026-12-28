"""`AppTests` and the command `meridian-app-test`, with an `xcodebuild` and an `xcrun` that only
write down what they get. The command is the real one."""

import asyncio
import contextlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development import appletools, apptests
from meridian.application.development.apptests import AppTests, Started
from meridian.application.development.workspace import RunFolder, Workspaces

COMMAND = Path(apptests.__file__).parent / "bin" / "meridian-app-test"
UNIT = {"BlueprintName": "ShopTests", "TestBundlePath": "x"}
UI = {"BlueprintName": "Shop UI Tests", "IsUITestBundle": True}
VERSION_1 = {"__xctestrun_metadata__": {"FormatVersion": 1}, "ShopTests": UNIT, "ShopUI": UI}
VERSION_2 = {
    "__xctestrun_metadata__": {"FormatVersion": 2},
    "TestConfigurations": [{"Name": "a", "TestTargets": [UNIT, UI]}],
}
PASSED = {"passedTests": 2, "failedTests": 0, "expectedFailures": 0, "skippedTests": 1}

XCODEBUILD = r"""
import json, os, signal, subprocess, sys, time
from pathlib import Path
me = Path(__file__).parent
with (me / "starts").open("a") as file:
    file.write(json.dumps({"args": sys.argv[1:], "env": dict(os.environ)}) + "\n")
print((me / "text").read_text())
sys.stdout.flush()
if (me / "hang").exists():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    # macOS starts the app: it is not in the process group
    app = sys.argv[sys.argv.index("-xctestrun") + 1].rpartition("/")[0] + "/Debug/A.app/sleep"
    other = (me / "hang").read_text() + "/sleep"
    pids = [os.getpid()] + [
        subprocess.Popen([x, "300"], executable="/bin/sleep", start_new_session=True).pid
        for x in (app, other)
    ]
    (me / "pids.new").write_text(json.dumps(pids))
    (me / "pids.new").rename(me / "pids")
    time.sleep(300)
time.sleep(float((me / "seconds").read_text()))
with (me / "ends").open("a") as file:
    file.write("end\n")
code = int((me / "exit").read_text())
if code < 0:
    os.kill(os.getpid(), -code)
sys.exit(code)
"""
XCRUN = r"""
import json, sys, time
from pathlib import Path
me = Path(__file__).parent
args = sys.argv[1:]
with (me / "xcrun").open("a") as file:
    file.write(json.dumps(args) + "\n")
if (me / "stub").exists():
    sys.exit(72)
if args[0] == "--find":
    time.sleep(float((me / "find").read_text()))
elif args[0] == "xcresulttool":
    print((me / "summary").read_text())
elif args[:3] == ["simctl", "list", "-j"] and "runtimes" in args:
    print((me / "list").read_text())
elif args[:3] == ["simctl", "list", "-j"]:
    found = [{"name": p.name, "udid": p.read_text()} for p in (me / "devices").iterdir()]
    print(json.dumps({"devices": {"iOS": found}}))
elif args[1] == "create":
    time.sleep(float((me / "create").read_text()))
    (me / "devices" / args[2]).write_text("ID-" + args[2])
    print("ID-" + args[2])
elif args[1] == "delete":
    [p] = [p for p in (me / "devices").iterdir() if p.read_text() == args[2]]
    p.unlink()
"""


def device(name: str, model: str) -> dict[str, str]:
    return {"identifier": f"type-{name}", "name": name, "productFamily": name.split()[0],
            "modelIdentifier": model}  # fmt: skip


def runtime(version: str, *names: str, platform: str = "iOS", ok: bool = True) -> dict[str, object]:
    return {"identifier": f"{platform}-{version}", "version": version, "platform": platform,
            "isAvailable": ok,
            "supportedDeviceTypes": [{"identifier": f"type-{n}"} for n in names]}  # fmt: skip


INSTALLED = {
    "devicetypes": [
        device("iPhone 9", "iPhone12,8"), device("iPhone 17 Pro", "iPhone18,1"),
        device("iPhone 17e", "iPhone18,5"), device("iPhone 99", "iPhone99,1"),
        device("iPad Pro", "iPad99,1"),
    ],
    "runtimes": [
        runtime("9.3", "iPhone 9"),
        runtime("27.3", "iPhone 9", "iPad Pro", "iPhone 17e", "iPhone 17 Pro"),
        runtime("28.0", "iPhone 99", ok=False), runtime("30.0", "iPhone 99", platform="watchOS"),
    ],
}  # fmt: skip


class Mac:
    """The programs of Xcode, and one run with a finished product."""

    def __init__(self, tmp: Path) -> None:
        self.tools = tmp / "tools"
        (self.tools / "devices").mkdir(parents=True)
        for name, text in (("xcodebuild", XCODEBUILD), ("xcrun-tool", XCRUN)):
            (self.tools / name).write_text(f"#!{sys.executable}\n{text}")
            (self.tools / name).chmod(0o755)
        self.set(text="the output", exit="0", seconds="0", create="0", find="0", summary=json.dumps(PASSED),
                 list=json.dumps(INSTALLED))  # fmt: skip
        self.work = tmp / "work"
        self.results = self.work / "app-tests"
        self.apps = AppTests(self.results)
        self.apps.on = True
        self.records: list[Started] = []

    def set(self, **files: str) -> None:
        for name, text in files.items():
            (self.tools / name).write_text(text)

    def new_run(self) -> RunFolder:
        folder = Workspaces(self.work).folder(uuid4())
        (folder.root / "cache").mkdir(parents=True)
        self.build(folder)
        return folder

    @staticmethod
    def products(folder: RunFolder) -> Path:
        return folder.root / "cache" / "app-build" / "Build" / "Products"

    def build(self, folder: RunFolder, content: object = VERSION_1, name: str = "Shop") -> None:
        self.products(folder).mkdir(parents=True, exist_ok=True)
        (self.products(folder) / f"{name}.xctestrun").write_bytes(plistlib.dumps(content))

    def lines(self, name: str) -> list[str]:
        path = self.tools / name
        return path.read_text().splitlines() if path.exists() else []

    @property
    def starts(self) -> list[list[str]]:
        return [json.loads(x)["args"] for x in self.lines("starts")]

    @property
    def devices(self) -> list[str]:
        return sorted(p.name for p in (self.tools / "devices").iterdir())

    async def record(self, started: Started) -> None:
        self.records.append(started)

    def serve(self, folder: RunFolder) -> contextlib.AbstractAsyncContextManager[None]:
        return self.apps.serve(folder, record=self.record)


@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mac:
    made = Mac(tmp_path)
    monkeypatch.setattr(appletools, "XCODEBUILD", made.tools / "xcodebuild")
    monkeypatch.setattr(appletools, "XCRUN", made.tools / "xcrun-tool")
    return made


async def start(folder: RunFolder, *args: str) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        "sh", str(COMMAND), *args,
        cwd=folder.root, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={"PATH": os.environ["PATH"],
             "MERIDIAN_APP_BUILD": str(folder.root / "cache" / "app-build")},
    )  # fmt: skip


async def ask(folder: RunFolder, *args: str) -> tuple[int, str]:
    process = await start(folder, *args)
    out, _ = await asyncio.wait_for(process.communicate(), 60)
    assert process.returncode is not None
    return process.returncode, out.decode()


def put(folder: RunFolder, text: bytes, name: str = "abcdefghij") -> Path:
    """A request as a run could write it by hand."""
    requests = folder.root / "cache" / "app-tests"
    requests.mkdir(exist_ok=True)
    (requests / f"{name}.alive").touch()
    (requests / f"{name}.request").write_bytes(text)
    return requests


async def answer(mac: Mac, folder: RunFolder, name: str = "abcdefghij") -> tuple[int, str]:
    own = mac.results / folder.root.name
    async with asyncio.timeout(20):
        while not (own / f"{name}.exit").exists():
            await asyncio.sleep(0.05)
    return int((own / f"{name}.exit").read_text()), (own / f"{name}.out").read_text()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def gone(*pids: int) -> bool:
    for _ in range(100):
        if not any(alive(p) for p in pids):
            return True
        await asyncio.sleep(0.1)
    return False


# -- a test that runs


@pytest.mark.parametrize("content", [VERSION_1, VERSION_2], ids=["version-1", "version-2"])
async def test_meridian_makes_the_argument_list(mac: Mac, content: object) -> None:
    folder = mac.new_run()
    mac.build(folder, content)
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac", "--only", "ShopTests/A/b", "--only", "X")

    assert code == 0 and "the output" in out
    assert "Shop UI Tests" in out  # the output says what did not run
    [args] = mac.starts
    bundle = args.pop(args.index("-resultBundlePath") + 1)
    # else each start leaves a folder in the owner's DerivedData
    assert Path(args.pop(args.index("-derivedDataPath") + 1)).parent == Path(bundle).parent
    product = os.path.realpath(mac.products(folder) / "Shop.xctestrun")
    assert args == [
        "test-without-building", "-xctestrun", product, "-destination", "platform=macOS",
        "-resultBundlePath", "-derivedDataPath", "-parallel-testing-enabled", "NO",
        "-skip-testing:Shop UI Tests", "-only-testing:ShopTests/A/b", "-only-testing:X",
    ]  # fmt: skip
    assert not Path(bundle).is_relative_to(folder.root) and not Path(bundle).parent.exists()
    [started] = mac.records
    assert (started.platform, started.exit, started.ran) == ("mac", 0, 2)
    assert started.seconds > 0


async def test_the_programs_outside_get_no_key_of_meridian(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MERIDIAN_KEY", "x")
    monkeypatch.setenv("DEVELOPER_DIR", "/Xcode")
    folder = mac.new_run()
    async with mac.serve(folder):
        await ask(folder, "--platform", "mac")
    env = json.loads(mac.lines("starts")[0])["env"]
    env.pop("__CF_USER_TEXT_ENCODING", None)  # macOS adds it to each process
    env.pop("LC_CTYPE", None)  # Python adds it to itself
    assert set(env) <= {"PATH", "HOME", "TMPDIR", "USER", "LANG", "DEVELOPER_DIR"}
    assert env["DEVELOPER_DIR"] == "/Xcode"


async def test_a_test_that_fails_gives_its_exit_code(mac: Mac) -> None:
    mac.set(exit="65", summary=json.dumps(PASSED | {"passedTests": 0, "failedTests": 1}))
    folder = mac.new_run()
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac")
    assert code == 65 and "the output" in out and "No test ran" not in out
    assert [(x.exit, x.ran) for x in mac.records] == [(65, 1)]


@pytest.mark.parametrize(
    "summary",
    [
        '{"passedTests": 0, "failedTests": 0, "skippedTests": 0, "totalTestCount": 0}',
        '{"passedTests": 0, "failedTests": 0, "skippedTests": 3, "totalTestCount": 3}',
        "no JSON", "[]",
    ],
    ids=["zero", "all-skipped", "broken", "other"],
)  # fmt: skip
async def test_no_test_that_ran_is_a_failure(mac: Mac, summary: str) -> None:
    mac.set(summary=summary)
    folder = mac.new_run()
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac")
    assert code == 1 and "No test ran." in out
    assert [(x.exit, x.ran) for x in mac.records] == [(1, 0)]


async def test_a_product_with_only_ui_tests_starts_nothing(mac: Mac) -> None:
    folder = mac.new_run()
    mac.build(folder, {"ShopUI": UI})
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac")
    assert code == 1 and "No test ran" in out and "UI tests" in out and not mac.starts


async def test_a_second_request_needs_a_new_build(mac: Mac) -> None:
    folder = mac.new_run()
    async with mac.serve(folder):
        assert (await ask(folder, "--platform", "mac"))[0] == 0
        code, out = await ask(folder, "--platform", "mac")
        assert code == 1 and "build" in out and len(mac.starts) == 1
        mac.build(folder)
        assert (await ask(folder, "--platform", "mac"))[0] == 0
    assert not list((folder.root / "cache" / "app-tests").iterdir())  # the command cleans up


async def test_only_the_end_of_a_huge_output_comes_back(mac: Mac) -> None:
    mac.set(text="first " + "x" * 3_000_000 + " last")
    folder = mac.new_run()
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac")
    assert code == 0 and " last" in out and "first" not in out
    assert len(out) < 1_100_000


async def test_the_build_folder_can_be_given_with_a_link_inside_the_run(mac: Mac) -> None:
    folder = mac.new_run()
    (folder.root / "link").symlink_to(folder.root / "cache" / "app-build")
    async with mac.serve(folder):
        assert (await ask(folder, "--platform", "mac", "link"))[0] == 0


# -- a request that is refused


async def refused(mac: Mac, folder: RunFolder, *args: str) -> str:
    async with mac.serve(folder):
        code, out = await ask(folder, *args)
    assert code == 1 and len(out.splitlines()) == 1, out
    assert not mac.starts and not mac.records
    assert set(mac.lines("xcrun")) <= {'["--find", "simctl"]'}
    return out


@pytest.mark.parametrize("platform", ["watch", "", "ios -x"])
async def test_an_unknown_platform_is_refused(mac: Mac, platform: str) -> None:
    assert "ios or mac" in await refused(mac, mac.new_run(), "--platform", platform)


@pytest.mark.parametrize("only", ["-x", " A", "A;b", "A\n-x", "A\tb", "A/b\x7f", "$(x)", "", "A,b"])
async def test_a_strange_name_of_a_test_is_refused(mac: Mac, only: str) -> None:
    out = await refused(mac, mac.new_run(), "--platform", "mac", "--only", only)
    assert "--only" in out


@pytest.mark.parametrize("only", ["Shop Tests/Prices", "Café-Tests/Größe/adds two numbers()"])
async def test_a_name_with_a_space_or_another_letter_selects_tests(mac: Mac, only: str) -> None:
    folder = mac.new_run()
    async with mac.serve(folder):
        assert (await ask(folder, "--platform", "mac", "--only", only))[0] == 0
    assert mac.starts[0][-1] == f"-only-testing:{only}"


async def test_the_switch_decides_each_request(mac: Mac) -> None:
    folder = mac.new_run()
    mac.apps.on = False
    assert "switch" in await refused(mac, folder, "--platform", "mac")
    assert not mac.lines("xcrun")  # no program at all outside the sandbox
    mac.apps.on = True
    async with mac.serve(folder):
        assert (await ask(folder, "--platform", "mac"))[0] == 0
        mac.build(folder)
        mac.apps.on = False
        assert (await ask(folder, "--platform", "mac"))[0] == 1
    assert len(mac.starts) == 1


async def test_another_system_starts_nothing(mac: Mac, monkeypatch: pytest.MonkeyPatch) -> None:
    without_xcode(mac, monkeypatch, "none")
    assert "Mac" in await refused(mac, mac.new_run(), "--platform", "mac")


async def test_a_build_folder_outside_the_run_is_refused(mac: Mac, tmp_path: Path) -> None:
    folder, other = mac.new_run(), mac.new_run()
    outside = other.root / "cache" / "app-build"
    assert "run folder" in await refused(mac, folder, "--platform", "mac", str(outside))
    (folder.root / "link").symlink_to(outside)
    assert "run folder" in await refused(mac, folder, "--platform", "mac", "link")
    assert "no folder" in await refused(mac, folder, "--platform", "mac", "none")


@pytest.mark.parametrize("place", ["app-build", "app-build/Build", "app-build/Build/Products"])
async def test_a_link_in_a_request_by_hand_is_not_followed(mac: Mac, place: str) -> None:
    folder, other = mac.new_run(), mac.new_run()
    path = folder.root / "cache" / place
    path.rename(folder.root / "old")
    path.symlink_to(other.root / "cache" / place)
    async with mac.serve(folder):
        put(folder, f"mac\n{folder.root}/cache/app-build\n".encode())
        code, _ = await answer(mac, folder)
        put(folder, f"mac\n{folder.root}/x/../../{other.root.name}\n".encode(), "b" * 10)
        assert (await answer(mac, folder, "b" * 10))[0] == 1
    assert code == 1 and not mac.starts
    assert (mac.products(other) / "Shop.xctestrun").exists()


@pytest.mark.parametrize("kind", ["none", "two", "link", "pipe", "large", "broken"])
async def test_the_product_must_be_one_plain_file(mac: Mac, kind: str, tmp_path: Path) -> None:
    folder = mac.new_run()
    product = mac.products(folder) / "Shop.xctestrun"
    if kind == "two":
        mac.build(folder, name="Other")
    else:
        product.unlink()
    if kind == "link":
        (tmp_path / "x").write_bytes(plistlib.dumps(VERSION_1))
        product.symlink_to(tmp_path / "x")
    if kind == "pipe":
        os.mkfifo(product)
    if kind == "large":
        product.write_bytes(plistlib.dumps({"a": "x" * 5_000_000}))
    if kind == "broken":
        product.write_text("no plist")
    out = await refused(mac, folder, "--platform", "mac")
    if kind == "two":  # another build gives the same two
        assert "more than one test plan: add `-testPlan NAME` to the build" in out
        assert "old products are there: give the build no `-derivedDataPath`" in out
    if kind == "none":
        assert "build for testing again" in out


@pytest.mark.parametrize(
    "text",
    [b"", b"mac", b"mac\n/x\n" + b"A\n" * 2100, b"\xff\n/x\n", b"mac\n/\0\n", b"mac\nrelative\n"],
    ids=["empty", "short", "large", "bytes", "nul", "relative"],
)
async def test_a_broken_request_is_refused(mac: Mac, text: bytes) -> None:
    folder = mac.new_run()
    async with mac.serve(folder):
        put(folder, text)
        code, out = await answer(mac, folder)
        assert code == 1 and len(out.splitlines()) == 1
        # and the next request gets its answer
        assert (await ask(folder, "--platform", "mac"))[0] == 0


async def test_a_request_that_is_a_link_or_a_pipe_is_not_read(mac: Mac, tmp_path: Path) -> None:
    folder = mac.new_run()
    good = f"mac\n{folder.root}/cache/app-build\n"
    (tmp_path / "outside").write_text(good)
    requests = put(folder, b"")
    (requests / "abcdefghij.request").unlink()
    async with mac.serve(folder):
        (requests / "abcdefghij.request").symlink_to(tmp_path / "outside")
        assert (await answer(mac, folder))[0] == 1
        (requests / "aaaaaaaaaa.alive").touch()
        os.mkfifo(requests / "aaaaaaaaaa.request")
        assert (await answer(mac, folder, "a" * 10))[0] == 1
    assert not mac.starts


async def test_a_link_in_place_of_the_request_folder_is_not_followed(mac: Mac) -> None:
    folder, other = mac.new_run(), mac.new_run()
    requests = put(other, f"mac\n{folder.root}/cache/app-build\n".encode())
    (folder.root / "cache" / "app-tests").symlink_to(requests)
    async with mac.serve(folder):
        await asyncio.sleep(1.5)
        assert not list((mac.results / folder.root.name).glob("*.exit"))
    assert not mac.starts


async def test_nobody_serves(mac: Mac) -> None:
    folder = mac.new_run()
    begin = time.monotonic()
    code, out = await ask(folder, "--platform", "mac")
    assert code == 1 and "does not answer" in out and time.monotonic() - begin < 10
    assert "base branch has an Xcode project" in out  # the probable reason
    # what a crash left does not look like a Meridian that works
    own = mac.results / folder.root.name
    own.mkdir(parents=True)
    (own / "alive").write_text("5")
    begin = time.monotonic()
    code, out = await ask(folder, "--platform", "mac")
    assert code == 1 and "does not answer" in out and time.monotonic() - begin < 10


# -- the simulator


async def test_a_step_makes_one_simulator_and_deletes_it(mac: Mac) -> None:
    folder = mac.new_run()
    (mac.tools / "devices" / "iPhone 17").write_text("the owner's")
    name = f"meridian-{folder.root.name}-1"
    async with mac.serve(folder):
        assert not mac.lines("xcrun")
        for _ in range(2):
            assert (await ask(folder, "--platform", "ios"))[0] == 0
            mac.build(folder)
        assert mac.devices == ["iPhone 17", name]
    assert mac.devices == ["iPhone 17"]
    made = [json.loads(x) for x in mac.lines("xcrun") if '"create"' in x]
    assert made == [["simctl", "create", name, "type-iPhone 17 Pro", "iOS-27.3"]]
    for args in mac.starts:
        assert args[args.index("-destination") + 1] == f"platform=iOS Simulator,id=ID-{name}"


async def test_no_simulator_is_installed(mac: Mac) -> None:
    mac.set(list=json.dumps(INSTALLED | {"runtimes": [runtime("30.0", platform="watchOS")]}))
    folder = mac.new_run()
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "ios")
    assert code == 1 and "No iOS simulator" in out and not mac.starts


async def test_a_simulator_in_the_making_is_deleted(mac: Mac) -> None:
    mac.set(create="1.5")
    folder = mac.new_run()
    async with mac.serve(folder):
        process = await start(folder, "--platform", "ios")
        while not any('"create"' in x for x in mac.lines("xcrun")):
            await asyncio.sleep(0.05)
    assert any('"delete"' in x for x in mac.lines("xcrun")) and not mac.devices
    process.kill()
    await process.communicate()


async def test_the_simulators_of_a_crash_are_deleted(mac: Mac) -> None:
    await mac.apps.remove_left_simulators()  # no folder yet
    assert not mac.lines("xcrun")
    left, other = str(uuid4()), str(uuid4())
    (mac.results / left).mkdir(parents=True)
    # the last two are the owner's, and of another Meridian on this Mac
    for name in (f"meridian-{left}-1", f"meridian-{left}-2", "meridian-1", f"meridian-{other}-1"):
        (mac.tools / "devices" / name).write_text(f"ID-{name}")
    await mac.apps.remove_left_simulators()
    assert mac.devices == sorted(["meridian-1", f"meridian-{other}-1"])
    assert not (mac.results / left).exists()


async def test_a_step_waits_while_the_simulators_of_its_run_are_deleted(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run can go on in the first second after the start of Meridian."""
    folder = mac.new_run()
    (mac.results / folder.root.name).mkdir(parents=True)
    deleting, go = asyncio.Event(), asyncio.Event()

    async def slow(run: str) -> None:
        deleting.set()
        await go.wait()

    monkeypatch.setattr(appletools, "delete_simulators", slow)
    cleaning = asyncio.create_task(mac.apps.remove_left_simulators())
    await deleting.wait()
    asyncio.get_running_loop().call_later(0.5, go.set)
    async with mac.serve(folder):
        assert cleaning.done()  # else it deletes the folder and the simulator of this step
        assert (await ask(folder, "--platform", "mac"))[0] == 0


def without_xcode(mac: Mac, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """`stub`: a Mac with only the Command Line Tools has both programs, and no simulators."""
    if kind == "stub":
        mac.set(stub="")
    else:
        monkeypatch.setattr(appletools, "XCODEBUILD", mac.tools / "gone")
        monkeypatch.setattr(appletools, "XCRUN", mac.tools / "gone")


@pytest.mark.parametrize("kind", ["stub", "none"])
async def test_without_xcode_only_the_folder_goes_and_the_command_says_why(
    mac: Mac, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    without_xcode(mac, monkeypatch, kind)
    folder = mac.new_run()
    own = mac.results / folder.root.name
    own.mkdir(parents=True)
    await mac.apps.remove_left_simulators()
    assert not own.exists()
    own.mkdir()  # an earlier step left it
    async with mac.serve(folder):
        for platform in ("ios", "mac"):
            code, out = await ask(folder, "--platform", platform)
            assert code == 1 and "only on a Mac with Xcode" in out
    assert not own.exists() and not mac.starts and not caplog.records
    asked = [json.loads(x) for x in mac.lines("xcrun")]
    # each time again: the owner can correct `xcode-select` while Meridian runs
    assert asked == ([["--find", "simctl"]] * 4 if kind == "stub" else [])


async def test_an_xcode_that_comes_later_needs_no_restart(mac: Mac) -> None:
    mac.set(stub="")
    folder = mac.new_run()
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac")
        assert code == 1 and "only on a Mac with Xcode" in out
        (mac.tools / "stub").unlink()  # `xcode-select` is right now
        for _ in range(2):
            mac.build(folder)
            assert (await ask(folder, "--platform", "mac"))[0] == 0
    assert mac.lines("xcrun").count('["--find", "simctl"]') == 2  # a yes is kept


async def test_an_xcrun_that_hangs_is_not_a_mac_without_xcode(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = mac.results / str(uuid4())
    left.mkdir(parents=True)
    mac.set(find="5")
    monkeypatch.setattr(appletools, "_TOOL_SECONDS", 0.5)
    await mac.apps.remove_left_simulators()
    assert left.exists()  # its simulators can be there: the next try needs the folder
    monkeypatch.setattr(appletools, "_TOOL_SECONDS", 20.0)
    mac.set(find="0")
    await mac.apps.remove_left_simulators()
    assert not left.exists()


# -- two at a time


async def test_only_one_mac_test_runs_in_all_runs(mac: Mac) -> None:
    mac.set(seconds="1.5")
    one, two = mac.new_run(), mac.new_run()
    async with mac.serve(one), mac.serve(two):
        both = asyncio.gather(ask(one, "--platform", "mac"), ask(two, "--platform", "mac"))
        most = 0
        while not both.done():
            most = max(most, len(mac.lines("starts")) - len(mac.lines("ends")))
            await asyncio.sleep(0.05)
        assert [code for code, _ in await both] == [0, 0]
    assert most == 1


async def test_one_run_is_served_once(mac: Mac) -> None:
    folder = mac.new_run()
    async with mac.serve(folder):
        with pytest.raises(RuntimeError):
            async with mac.serve(folder):
                pass
        assert (await ask(folder, "--platform", "mac"))[0] == 0
    async with mac.serve(folder):
        pass


# -- the end


@contextlib.asynccontextmanager
async def hanging(mac: Mac, folder: RunFolder, platform: str) -> AsyncIterator[list[int]]:
    """A command whose test hangs and does not hear the first signal; gives the pids of
    `xcodebuild`, of the app and of another copy of the app."""
    mac.set(hang=str(mac.tools / "A.app"))
    process = await start(folder, "--platform", platform)
    async with asyncio.timeout(20):
        while not (mac.tools / "pids").exists():
            await asyncio.sleep(0.05)
    pids = json.loads((mac.tools / "pids").read_text())
    try:
        yield [process.pid, *pids]
    finally:
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, 9)
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.communicate()


async def test_a_command_that_is_killed_stops_the_test_and_the_app(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apptests, "SILENT", 2.0)
    folder = mac.new_run()
    async with (
        mac.serve(folder),
        hanging(mac, folder, "mac") as (command, xcodebuild, app, other),
    ):
        await asyncio.sleep(3)
        assert alive(xcodebuild)  # the command still gives its sign of life
        os.kill(command, 9)
        assert await gone(xcodebuild, app)
        assert alive(other)  # a copy that the owner started
        while not mac.records:
            await asyncio.sleep(0.05)
        assert not list(mac.products(folder).glob("*.xctestrun"))
        # and Meridian still serves
        (mac.tools / "hang").unlink()
        mac.build(folder)
        assert (await ask(folder, "--platform", "mac"))[0] == 0
    assert [(x.exit, x.ran) for x in mac.records] == [(-9, 0), (0, 2)]


async def test_a_stopped_iphone_test_loses_its_simulator(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the app in it can live on
    monkeypatch.setattr(apptests, "SILENT", 2.0)
    folder = mac.new_run()
    name = f"meridian-{folder.root.name}"
    async with mac.serve(folder), hanging(mac, folder, "ios") as (command, *_):
        os.kill(command, 9)
        async with asyncio.timeout(20):
            while mac.devices:
                await asyncio.sleep(0.05)
        (mac.tools / "hang").unlink()
        mac.build(folder)
        assert (await ask(folder, "--platform", "ios"))[0] == 0
        assert mac.devices == [f"{name}-2"]
    assert not mac.devices


@pytest.mark.parametrize("cancels", [0, 1, 3])
async def test_nothing_stays_after_the_end_or_a_cancel(mac: Mac, cancels: int) -> None:
    folder = mac.new_run()
    ready = asyncio.Event()

    async def step() -> None:
        async with mac.serve(folder):
            await ready.wait()
            if cancels:
                await asyncio.sleep(60)

    task = asyncio.create_task(step())
    async with hanging(mac, folder, "ios") as (_, xcodebuild, _, _):
        ready.set()
        await asyncio.sleep(0.1)
        for _ in range(cancels):
            task.cancel()
            await asyncio.sleep(0.1)
        await asyncio.wait({task}, timeout=20)
        assert task.done() and task.cancelled() == bool(cancels)
        assert not alive(xcodebuild) and not mac.devices
    assert [x.exit for x in mac.records] == [-9]
    assert not (mac.results / folder.root.name).exists()


async def test_the_switch_goes_off_while_a_test_runs(mac: Mac) -> None:
    mac.set(seconds="2")
    one, two = mac.new_run(), mac.new_run()
    async with mac.serve(one), mac.serve(two):
        first = asyncio.create_task(ask(one, "--platform", "mac"))
        while not mac.starts:
            await asyncio.sleep(0.05)
        second = asyncio.create_task(ask(two, "--platform", "mac"))  # waits for its turn
        await asyncio.sleep(1)
        mac.apps.on = False
        assert (await first)[0] == 0
        assert (await second)[0] == 1
    assert len(mac.starts) == 1


async def test_a_record_that_fails_does_not_end_the_service(mac: Mac) -> None:
    folder = mac.new_run()

    async def broken(_: Started) -> None:
        raise OSError("no database")

    async with mac.apps.serve(folder, record=broken):
        for _ in range(2):
            mac.build(folder)
            code, out = await ask(folder, "--platform", "mac")
            assert code == 1 and "could not" in out


# -- review round 1


async def test_the_switch_goes_off_while_a_simulator_is_made(mac: Mac) -> None:
    mac.set(create="1.5")
    folder = mac.new_run()
    async with mac.serve(folder):
        asked = asyncio.create_task(ask(folder, "--platform", "ios"))
        while not any('"create"' in x for x in mac.lines("xcrun")):
            await asyncio.sleep(0.05)
        mac.apps.on = False
        code, out = await asked
    assert code == 1 and "switch" in out and not mac.starts and not mac.devices


@pytest.mark.parametrize("on", [True, False])
async def test_a_folder_as_a_file_leaves_no_open_descriptor(mac: Mac, on: bool) -> None:
    folder = mac.new_run()
    product = mac.products(folder) / "Shop.xctestrun"
    product.unlink()
    product.mkdir()
    good = f"mac\n{folder.root}/cache/app-build\n".encode()
    mac.apps.on = on
    async with mac.serve(folder):
        put(folder, good)
        await answer(mac, folder)
        before = len(os.listdir("/dev/fd"))
        for i in range(10):
            requests = put(folder, good, f"product{i:03}")
            (requests / f"request{i:03}.alive").touch()
            (requests / f"request{i:03}.request").mkdir()
        for i in range(10):
            for name in ("product", "request"):
                assert (await answer(mac, folder, f"{name}{i:03}"))[0] == 1
        assert len(os.listdir("/dev/fd")) < before + 5
    assert not mac.starts


async def test_the_name_of_a_swift_testing_method_is_permitted(mac: Mac) -> None:
    folder = mac.new_run()
    names = ["ShopTests/Prices/adds(n:to:)", "ShopTests/Prices/Inner/empty()"]
    async with mac.serve(folder):
        code, out = await ask(folder, "--platform", "mac", "--only", names[0], "--only", names[1])
    assert code == 0, out
    assert mac.starts[0][-2:] == [f"-only-testing:{x}" for x in names]


@pytest.mark.parametrize("kind", ["array", "number", "no-name", "binary"])
async def test_a_strange_name_of_a_target_is_refused(mac: Mac, kind: str) -> None:
    folder = mac.new_run()
    name = {"array": ["a", ["b"]], "number": 5}.get(kind)
    target = {"IsUITestBundle": True} | ({"BlueprintName": name} if name else {})
    content = {"TestConfigurations": [{"TestTargets": [UNIT, target]}]}
    mac.build(folder, VERSION_1 if kind == "binary" else content)
    if kind == "binary":  # its shared values can grow without limit; Xcode writes XML
        product = mac.products(folder) / "Shop.xctestrun"
        product.write_bytes(plistlib.dumps(VERSION_1, fmt=plistlib.FMT_BINARY))
    assert "cannot be read" in await refused(mac, folder, "--platform", "mac")


async def test_a_simulator_that_an_earlier_step_left_is_deleted(mac: Mac) -> None:
    folder = mac.new_run()
    (mac.results / folder.root.name).mkdir(parents=True)
    name = f"meridian-{folder.root.name}-1"
    (mac.tools / "devices" / name).write_text("ID")
    async with mac.serve(folder):
        pass
    assert not mac.devices and not (mac.results / folder.root.name).exists()


@pytest.mark.parametrize("stopped", [False, True])
async def test_the_temp_folder_is_deleted_in_a_thread(
    mac: Mac, monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    real, deleted = shutil.rmtree, []

    def rmtree(path: Path | str, *args: object, **more: object) -> None:
        real(path, *args, **more)  # type: ignore[arg-type]
        if Path(path).name.startswith("meridian-app-"):
            deleted.append((threading.current_thread() is threading.main_thread(), Path(path)))

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    folder = mac.new_run()
    if stopped:
        async with contextlib.AsyncExitStack() as stack, mac.serve(folder):
            await stack.enter_async_context(hanging(mac, folder, "mac"))
    else:
        async with mac.serve(folder):
            assert (await ask(folder, "--platform", "mac"))[0] == 0
    [(on_loop, path)] = deleted
    assert not on_loop and not path.exists()


def test_an_app_in_a_folder_with_an_accent_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANG", "C")
    folder = tmp_path / "Größe"
    app = subprocess.Popen([f"{folder}/A.app/sleep", "300"], executable="/bin/sleep")
    try:
        asyncio.run(appletools.kill_programs(folder))
        assert app.wait(5) == -9
    finally:
        app.kill()
        app.wait()


async def test_an_xcodebuild_that_dies_loses_its_simulator(mac: Mac) -> None:
    mac.set(exit="-9")
    folder = mac.new_run()
    async with mac.serve(folder):
        code, _ = await ask(folder, "--platform", "ios")
        assert code == 1 and not mac.devices
        mac.set(exit="0")
        mac.build(folder)
        assert (await ask(folder, "--platform", "ios"))[0] == 0
        assert mac.devices == [f"meridian-{folder.root.name}-2"]
