"""The programs of Xcode that Meridian starts outside the sandbox: the tests of a finished product,
the count of the tests that ran, and the simulators. Each has a small environment without a key of
Meridian, its own process group, and never a shell."""

import asyncio
import contextlib
import json
import os
import re
import signal
from collections.abc import Sequence
from pathlib import Path

from meridian.application.development.sandbox import NO_CAP, call

XCODEBUILD = Path("/usr/bin/xcodebuild")
XCRUN = Path("/usr/bin/xcrun")
_ENV = ("PATH", "HOME", "TMPDIR", "USER", "LANG", "DEVELOPER_DIR")
#: The end of the output of a test that comes back.
OUTPUT_BYTES = 1_000_000
_TOOL_SECONDS = 120.0


class ToolFailed(Exception):
    """A tool of Xcode gave no result. The message is one line."""


async def _outside(argv: Sequence[str], seconds: float, **more: str) -> tuple[int, str, str]:
    return await call(
        argv,
        cwd=Path("/"),
        env={k: os.environ[k] for k in _ENV if k in os.environ} | more,
        deadline=asyncio.get_running_loop().time() + seconds,
        merge=argv[0] == str(XCODEBUILD),
        last=OUTPUT_BYTES if argv[0] == str(XCODEBUILD) else None,
    )


async def run_tests(options: Sequence[str]) -> tuple[int, str]:
    """The exit code and the end of the output. The caller has the time limit."""
    code, out, _ = await _outside([str(XCODEBUILD), "test-without-building", *options], NO_CAP)
    return code, out


async def _xcrun(*args: str) -> str:
    try:
        code, out, err = await _outside([str(XCRUN), *args], _TOOL_SECONDS)
    except TimeoutError:
        raise ToolFailed(f"{args[0]} {args[1]} did not end") from None
    if code != 0:
        raise ToolFailed(f"{args[0]} {args[1]} failed: {' '.join(err.split())[-300:]}")
    return out


async def has_xcode() -> bool:
    """The Command Line Tools alone also have an `xcodebuild` and an `xcrun`, but no simulators."""
    if not XCRUN.exists():
        return False
    try:
        code, _, _ = await _outside([str(XCRUN), "--find", "simctl"], _TOOL_SECONDS)
    except TimeoutError:
        raise ToolFailed("xcrun --find simctl did not end") from None
    return code == 0


async def tests_that_ran(bundle: Path) -> int:
    """Without the skipped ones, which `totalTestCount` has too. 0 when the result has no summary."""
    try:
        summary = json.loads(
            await _xcrun("xcresulttool", "get", "test-results", "summary", "--path", str(bundle),
                         "--compact")
        )  # fmt: skip
        return sum(int(summary[k]) for k in ("passedTests", "failedTests", "expectedFailures"))
    except (ToolFailed, ValueError, KeyError, TypeError):
        return 0


async def kill_programs(folder: Path) -> None:
    """Kill each process whose program is below `folder`, by its full path: macOS starts a Mac app,
    so it is not in the process group of `xcodebuild`. An own copy of the app of the owner is in
    another folder."""
    # in another locale `ps` changes each letter that is not ASCII
    ps = ["/bin/ps", "-axww", "-o", "pid=,command="]
    _, out, _ = await _outside(ps, _TOOL_SECONDS, LC_ALL="C.UTF-8")
    for line in out.splitlines():
        pid, _, command = line.strip().partition(" ")
        if command.lstrip().startswith(f"{folder}/"):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(int(pid), signal.SIGKILL)


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", text))


async def create_simulator(name: str) -> str:
    """The id of a new simulator: the newest iPhone with the newest iOS that are installed."""
    found = json.loads(await _xcrun("simctl", "list", "-j", "devicetypes", "runtimes"))
    systems = [r for r in found["runtimes"] if r["isAvailable"] and r.get("platform") == "iOS"]
    if not systems:
        raise ToolFailed(
            "No iOS simulator is installed on this Mac: install one in Xcode, Settings, Components"
        )
    system = max(systems, key=lambda r: _numbers(r["version"]))
    fits = {t["identifier"] for t in system["supportedDeviceTypes"]}
    phones = {
        t["identifier"]: _numbers(t["modelIdentifier"])  # `iPhone19,2`
        for t in found["devicetypes"]
        if t["identifier"] in fits and t["productFamily"] == "iPhone"
    }
    if not phones:
        raise ToolFailed("the iOS simulator on this Mac has no iPhone")
    # the newest year, and in it the first model
    phone = max(phones, key=lambda x: (phones[x][0], -phones[x][1]))
    making = asyncio.create_task(_xcrun("simctl", "create", name, phone, system["identifier"]))
    try:
        return (await asyncio.shield(making)).strip()
    except asyncio.CancelledError:
        # a killed `simctl` can leave a simulator that comes a moment later, after the delete
        await asyncio.wait({making})
        raise


async def delete_simulators(run: str) -> None:
    """The simulators of the run, also those that are on: `meridian-<run>-<number>`."""
    found = json.loads(await _xcrun("simctl", "list", "-j", "devices"))
    for device in [d for devices in found["devices"].values() for d in devices]:
        if re.fullmatch(rf"meridian-{re.escape(run)}-\d+", device["name"]):
            await _xcrun("simctl", "delete", device["udid"])
