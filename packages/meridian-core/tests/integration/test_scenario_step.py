"""The scenario step of an integration run, in a real clone with a package of two modules. The
fake `srt` of the gate's tests runs each command with a real `sh`."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from test_development_findings_sync import is_gate, rows, run_id  # noqa: F401 (fixtures)
from test_development_gate import (  # noqa: F401 (fixtures)
    NO_LOCK,
    FakeTool,
    bin_dir,
    commit,
    gone,
    origin,
    owner_config,
    sh,
    start,
    ws,
)

from meridian.adapters.store import MeridianStore
from meridian.application.development import redproof
from meridian.application.development.findings import keyed, sync_findings
from meridian.application.development.gate import GateResult, run_gate, run_sandbox
from meridian.application.development.integration import Break
from meridian.application.development.plantedbugs import Bench, Tried
from meridian.application.development.ports import DevRunRow, FindingRow, FindingState
from meridian.application.development.redproof import Call, Fresh
from meridian.application.development.scenariostep import (
    ScenarioResult,
    Scenarios,
    ScenarioTest,
    ServicesMissing,
    scenario_step,
)
from meridian.application.development.services import nothing
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import Permissions, Workspaces

CART = "from shop.fee import fee\n\n\ndef total(price):\n    return price + fee()\n"
FEE = "def fee():\n    return 2\n"
TOTAL, FREE = "tests/test_total.py", "tests/test_free.py"
RUN_TOTAL, RUN_FREE = f"python3 {TOTAL}", f"python3 {FREE}"
#: The file of each scenario logs its runs beside the clone.
HEAD = "import sys\nsys.path.insert(0, '.')\nopen('../log', 'a').write(sys.argv[0] + '\\n')\n"


def scenario(
    name: str = "SYS-1", path: str = TOTAL, command: str = "", services: str = "none"
) -> ScenarioTest:
    return ScenarioTest(name, "test_it", path, command or f"python3 {path}", services)  # type: ignore[arg-type]


FEE_BREAK = Break("SYS-1", "shop/fee.py", "return 2", "return 3", "the fee is wrong")
CART_BREAK = Break("SYS-2", "shop/cart.py", "price + fee()", "price", "the fee is lost")


@pytest.fixture
async def shop(ws: Workspaces, origin: Path, bin_dir: Path) -> DevRunRow:
    """A run whose one commit adds the tests of two scenarios to a package of two modules."""
    commit(origin, {"shop/fee.py": FEE, "shop/cart.py": CART, ".gitignore": "__pycache__/\n"})
    run = await start(ws, origin)
    commit(
        ws.folder(run.id).repo,
        {
            TOTAL: f"{HEAD}from shop.cart import total\nprint('total', total(10))\nassert total(10) == 12\n",
            FREE: f"{HEAD}from shop.cart import total\nassert total(0) > 0\n",
        },
    )
    return run


def settings_of(ws: Workspaces) -> DevelopmentSettings:
    return DevelopmentSettings(work_dir=ws._work_dir, coder={}, allowed_domains=())


async def step(
    ws: Workspaces, run: DevRunRow, tests: list[ScenarioTest], breaks: list[Break],
    *, seconds: float = 120, missing: Callable[[ScenarioTest], str | None] = lambda _: None,
    call: Call | None = None, fresh: Fresh = nothing,
) -> ScenarioResult:  # fmt: skip
    deadline = asyncio.get_running_loop().time() + seconds
    real = await run_sandbox(run, ws, settings_of(ws), deadline)
    return await scenario_step(
        run, ws, tests, breaks, head=await ws.head(run), missing=missing,
        call=call or real, deadline=deadline, fresh=fresh,
    )  # fmt: skip


def runs(ws: Workspaces, run: DevRunRow) -> list[str]:
    log = ws.folder(run.id).root / "log"
    return log.read_text().splitlines() if log.exists() else []


def at_head(ws: Workspaces, run: DevRunRow) -> bool:
    folder = ws.folder(run.id)
    return (
        (folder.repo / "shop/fee.py").read_text() == FEE
        and (folder.repo / "shop/cart.py").read_text() == CART
        and not sh(folder.repo, "status", "--porcelain")
        and not (folder.root / ".meridian-old-code").exists()
    )


async def test_green_tests_that_find_their_breaks_give_no_finding(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    (ws.folder(shop.id).repo / "left.txt").write_text("a session left this\n")
    result = await step(ws, shop, [scenario(), scenario("SYS-2", FREE)], [FEE_BREAK, CART_BREAK])
    assert result.findings == []
    assert result.note == (
        "System scenarios: 2 of 2 tests pass. The tests found 2 of 2 changes that break a scenario."
    )
    assert result.outputs.keys() == {"SYS-1", "SYS-2"}
    assert result.breaks == {"SYS-1": "found", "SYS-2": "found"}
    assert "total 13" in result.outputs["SYS-1"] and "AssertionError" in result.outputs["SYS-1"]
    # each break runs only the test of its scenario
    assert runs(ws, shop) == [TOTAL, FREE, TOTAL, FREE]
    assert at_head(ws, shop)


async def test_a_red_test_is_a_finding_and_no_break_runs(ws: Workspaces, shop: DevRunRow) -> None:
    clone = ws.folder(shop.id).repo
    red = f"touch junk.txt; echo {clone}; {RUN_TOTAL} >/dev/null; echo expected 12; exit 3"
    result = await step(
        ws, shop,
        [scenario(command=red, path=f"{clone}/{TOTAL}"), scenario("SYS-2", FREE)],
        [FEE_BREAK, CART_BREAK],
    )  # fmt: skip
    [f] = result.findings
    shown = red.replace(str(clone), "./repo").replace("/dev/null", "<path>")
    assert (f.source, f.severity, f.path) == ("gate:scenario-test", "important", TOTAL)
    assert f.detail == {"scenario": "SYS-1", "name": "test_it", "command": shown}
    assert f.scenario == (
        f"The test of SYS-1 fails: `{shown}`\nexit 3\n./repo\nexpected 12"
    )  # fmt: skip
    assert result.note == "System scenarios: 1 of 2 tests pass. No break was tried."
    assert result.outputs == {}
    assert result.breaks == {"SYS-1": "not_tried", "SYS-2": "not_tried"}
    assert runs(ws, shop) == [TOTAL, FREE]
    assert at_head(ws, shop)


async def test_a_break_that_stays_green_is_a_finding(ws: Workspaces, shop: DevRunRow) -> None:
    weak = Break("SYS-2", "shop/fee.py", "return 2", "return 1", "the fee is wrong")
    result = await step(ws, shop, [scenario(), scenario("SYS-2", FREE)], [FEE_BREAK, weak])
    [f] = result.findings
    assert (f.source, f.severity, f.path) == ("gate:scenario-break", "important", FREE)
    assert f.scenario == (
        "The test of SYS-2 passes also with this change, so it does not prove the scenario.\n"
        "In shop/fee.py:\nreturn 2\nbecomes:\nreturn 1\nThe output of that run:\n(no output)"
    )
    assert f.detail == {
        "scenario": "SYS-2", "path": "shop/fee.py", "old": "return 2", "new": "return 1",
    }  # fmt: skip
    assert result.note.endswith("The tests found 1 of 2 changes that break a scenario.")
    assert result.breaks == {"SYS-1": "found", "SYS-2": "not_found"}
    assert at_head(ws, shop)


@pytest.mark.parametrize(
    ("path", "old", "why"),
    [
        ("shop/fee.py", "return 9", "`old` is 0 times in shop/fee.py"),
        ("shop/cart.py", "fee", "`old` is 3 times in shop/cart.py"),
        ("shop/gone.py", "return 2", "shop/gone.py is not a file"),
        ("shop", "return 2", "shop is not a file"),
        ("shop/link.py", "return 2", "shop/link.py is not a file"),
        ("out/fee.py", "return 2", "out/fee.py goes through a link"),
        ("../repo/shop/fee.py", "return 2", "../repo/shop/fee.py is not a path inside"),
        (".git/config", "bare", ".git/config is not a path inside the repository"),
    ],
)
async def test_a_break_that_is_not_valid_any_more_is_a_finding(
    ws: Workspaces,
    shop: DevRunRow,
    tmp_path: Path,
    path: str,
    old: str,
    why: str,
) -> None:
    clone, outside = ws.folder(shop.id).repo, tmp_path / "outside"
    outside.mkdir()
    (outside / "fee.py").write_text(FEE)
    (clone / "out").symlink_to(outside)
    (clone / "shop/link.py").symlink_to(outside / "fee.py")
    commit(clone, {}, "links")
    config = (clone / ".git/config").read_text()
    result = await step(ws, shop, [scenario()], [Break("SYS-1", path, old, "x", "w")])
    [f] = result.findings
    assert (f.source, f.severity, f.path) == ("gate:scenario-break", "important", TOTAL)
    assert f.scenario.startswith(f"The break of SYS-1 is not valid any more: {why}")
    assert f.scenario.endswith(". Give a new break.")
    assert (f.detail["scenario"], f.detail["old"], f.detail["new"]) == ("SYS-1", old, "x")
    assert result.outputs == {} and runs(ws, shop) == [TOTAL]
    assert result.breaks == {"SYS-1": "not_tried"}
    assert (outside / "fee.py").read_text() == FEE and (clone / ".git/config").read_text() == config
    assert at_head(ws, shop)


async def test_a_break_finding_shows_the_indentation(ws: Workspaces, shop: DevRunRow) -> None:
    clone = ws.folder(shop.id).repo
    old, new = "    n = 1\n    return n", "    n = 1\n        return n"
    commit(clone, {"shop/n.py": f"def n():\n{old}\n"})
    one = Break("SYS-1", "shop/n.py", old, new + f"  # {clone}", "w")
    [f] = (await step(ws, shop, [scenario()], [one])).findings
    assert (f.detail["old"], f.detail["new"]) == (old, f"{new} # ./repo")
    assert f"\n{old}\nbecomes:\n{new} # ./repo\n" in f.scenario


async def test_a_break_that_makes_the_test_wait_is_found(
    ws: Workspaces,
    shop: DevRunRow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(redproof, "EXTRA_SECONDS", 1)
    pid = ws.folder(shop.id).root / "pid"
    waits = f"grep -q 'return 2' shop/fee.py || {{ sleep 60 & echo $! > {pid}; wait; }}"
    began = time.monotonic()
    result = await step(ws, shop, [scenario(command=waits)], [FEE_BREAK])
    assert time.monotonic() - began < 30
    assert result.findings == []
    assert result.outputs["SYS-1"].startswith("The test did not end in ")
    assert gone(int(pid.read_text())) and at_head(ws, shop)


async def test_the_deadline_of_the_run_is_never_a_found_break(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    waits = "grep -q 'return 2' shop/fee.py || sleep 60"
    with pytest.raises(TimeoutError, match="time limit of the run"):
        await step(ws, shop, [scenario(command=waits)], [FEE_BREAK], seconds=5)
    assert at_head(ws, shop)


async def test_a_missing_service_stops_the_step_before_a_command(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    tests = [scenario(), scenario("SYS-2", FREE, services="docker")]
    with pytest.raises(ServicesMissing, match=r"^SYS-2 needs Docker\.$"):
        await step(
            ws, shop, tests, [FEE_BREAK, CART_BREAK],
            missing=lambda t: f"{t.scenario} needs Docker." if t.services == "docker" else None,
        )  # fmt: skip
    assert runs(ws, shop) == [] and at_head(ws, shop)


@pytest.mark.parametrize("how", ["error", "cancel"])
async def test_the_clone_is_at_the_head_after_an_error_or_a_cancel_in_a_break(
    ws: Workspaces,
    shop: DevRunRow,
    how: str,
) -> None:
    fee, broken = ws.folder(shop.id).repo / "shop/fee.py", asyncio.Event()

    async def call(command: str, until: float) -> tuple[int, str]:
        if fee.read_text() != FEE:
            broken.set()
            if how == "error":
                raise RuntimeError("boom")
            await asyncio.Event().wait()
        return 0, ""

    task = asyncio.create_task(step(ws, shop, [scenario()], [FEE_BREAK], call=call))
    await asyncio.wait_for(broken.wait(), 30)
    if how == "cancel":
        task.cancel()
    with pytest.raises(asyncio.CancelledError if how == "cancel" else RuntimeError):
        await task
    assert at_head(ws, shop)


async def test_one_command_of_two_scenarios_runs_once_and_once_for_each_break(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    tests = [scenario(), scenario("SYS-2", command=RUN_TOTAL)]
    result = await step(ws, shop, tests, [FEE_BREAK, CART_BREAK])
    assert result.findings == [] and runs(ws, shop) == [TOTAL] * 3


async def test_each_command_starts_without_the_services_of_an_earlier_one(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    # a container that has the broken code answers the next test, and the reverse
    async def fresh() -> None:
        with (ws.folder(shop.id).root / "log").open("a") as log:
            log.write("fresh\n")

    tests = [scenario(), scenario("SYS-2", FREE)]
    await step(ws, shop, tests, [FEE_BREAK, CART_BREAK], fresh=fresh)
    assert runs(ws, shop) == ["fresh", TOTAL, "fresh", FREE, "fresh", TOTAL, "fresh", FREE]


async def test_no_code_runs_on_the_compiled_code_of_another_state(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    # Python compares the size and the whole second of the change: the break has the same size, and
    # a program in a container does not get the variable that stops the compiled files
    folder = ws.folder(shop.id)
    times = "import os, time; print(int(time.time()), int(os.stat('shop/fee.py').st_mtime))"
    plain = "env -u PYTHONDONTWRITEBYTECODE python3"
    command = f'python3 -c "{times}" >> ../times; {plain} {TOTAL}; x=$?; '
    command += f'python3 -c "{times}" >> ../times; exit $x'
    result = await step(ws, shop, [scenario(command=command)], [FEE_BREAK])
    assert result.findings == [] and "total 13" in result.outputs["SYS-1"]
    seen = [
        [int(x) for x in line.split()] for line in (folder.root / "times").read_text().splitlines()
    ]
    (_, _), (head_end, _), (_, broken), (broken_end, _) = seen
    assert broken > head_end
    assert int((folder.repo / "shop/fee.py").stat().st_mtime) > broken_end
    again = await step(ws, shop, [scenario(command=f"{plain} {TOTAL}")], [])
    assert again.findings == []


async def test_a_break_keeps_the_mode_and_the_other_bytes_of_the_file(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    clone = ws.folder(shop.id).repo
    (clone / "shop/tool.sh").write_bytes(b"#!/bin/sh\r\necho \xff one\r\n")
    (clone / "shop/tool.sh").chmod(0o755)
    commit(clone, {}, "tool")
    command = "cp -p shop/tool.sh ../tool; ! LC_ALL=C grep -q two shop/tool.sh"
    one = Break("SYS-1", "shop/tool.sh", "one\r\n", "two\r\n", "w")
    assert (await step(ws, shop, [scenario(command=command)], [one])).findings == []
    copy = ws.folder(shop.id).root / "tool"
    assert copy.read_bytes() == b"#!/bin/sh\r\necho \xff two\r\n"
    assert copy.stat().st_mode & 0o100


async def test_the_findings_of_two_scenarios_have_two_keys_that_stay_on_a_later_head(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    async def keys(tests: list[ScenarioTest], breaks: list[Break]) -> list[tuple[object, ...]]:
        found = (await step(ws, shop, tests, breaks)).findings
        return [k for k, _ in keyed(found)]

    def tests(command: str) -> list[ScenarioTest]:
        return [scenario(command=command), scenario("SYS-2", command=command)]

    red = await keys(tests("exit 1"), [])
    assert len(set(red)) == 2
    assert await keys(tests("exit 2")[::-1], []) == red[::-1]
    gone_old = [
        Break(s, "shop/fee.py", "return 9", "return 3", "w") for s in ("SYS-1", "SYS-2")
    ]  # fmt: skip
    breaks = await keys(tests("true"), gone_old)
    assert len(set(breaks)) == 2
    # the same scenario with another break is the same finding
    assert await keys(tests("true"), [CART_BREAK, FEE_BREAK]) == breaks[::-1]


# -- in the gate


async def gate(
    ws: Workspaces, run: DevRunRow, *tools: FakeTool, scenarios: Scenarios | None = None,
    check: str = "", known: list[FindingRow] | None = None,
) -> GateResult:  # fmt: skip
    return await run_gate(
        run=run, folder=ws.folder(run.id), workspaces=ws, settings=settings_of(ws),
        check_command=check, plan_checks=(), head=await ws.head(run), adapters=tools,
        known=known or (),
        deadline=asyncio.get_running_loop().time() + 120, scenarios=scenarios,
        tests=[scenario(command="echo proof >> ../log; true")],
    )  # fmt: skip


async def test_the_gate_runs_the_scenarios_in_place_of_the_red_proof(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    result = await gate(ws, shop, scenarios=Scenarios([scenario()], [FEE_BREAK], lambda _: None))
    note = (
        "System scenarios: 1 of 1 tests pass. The tests found 1 of 1 changes that break a scenario."
    )
    assert result == GateResult([], [note, NO_LOCK])
    assert runs(ws, shop) == [TOTAL, TOTAL]
    assert [f.source for f in (await gate(ws, shop)).findings] == ["gate:red-proof"]


async def test_the_gate_plants_no_bugs_when_a_scenario_is_red(
    ws: Workspaces,
    shop: DevRunRow,
) -> None:
    planted: list[str] = []

    async def plants(bench: Bench) -> Tried:
        planted.append("ran")
        return Tried(())

    clone = ws.folder(shop.id).repo
    commit(clone, {"notes.txt": "a line\n"})
    for command, expected in (("exit 1", []), ("true", ["ran"])):
        scenarios = Scenarios([scenario(command=command)], [], lambda _: None)
        await gate(ws, shop, FakeTool(plants), scenarios=scenarios)
        assert planted == expected


@pytest.mark.parametrize("state", ["open", "disputed", "dispute_rejected", "dispute_accepted"])
async def test_a_break_finding_is_not_closed_by_a_gate_that_tried_no_break(
    ws: Workspaces, shop: DevRunRow, meridian_store: MeridianStore, run_id: UUID,
    state: FindingState,
) -> None:  # fmt: skip
    async def sync(tests: str, fault: Break) -> FindingRow:
        scenarios = Scenarios([scenario(command=tests)], [fault], lambda _: None)
        known = await rows(meridian_store, run_id)
        result = await gate(ws, shop, scenarios=scenarios, known=known)
        await sync_findings(
            meridian_store, run_id, result.findings, is_gate, head="h", round=0, stage="pre_pr",
            settled=True, keep=result.untried,
        )  # fmt: skip
        [row] = [f for f in await rows(meridian_store, run_id) if f.source == "gate:scenario-break"]
        return row

    weak = Break("SYS-1", "shop/fee.py", "return 2", "return  2", "w")
    first = await sync(RUN_TOTAL, weak)
    await meridian_store.set_finding(first.id, state)
    kept = await sync("exit 1", FEE_BREAK)
    assert kept.state == state
    if state != "dispute_accepted":  # the answer already ended that one
        assert kept.scenario.endswith("\nNot tried again: a system test is red")
        assert (await sync(RUN_TOTAL, FEE_BREAK)).state == "fixed"


async def test_the_gate_asks_for_the_services_before_the_check_command(
    ws: Workspaces, shop: DevRunRow
) -> None:
    asked: list[str] = []

    def missing(t: ScenarioTest) -> str | None:
        asked.append(t.scenario)
        return "SYS-1 needs Docker." if t.services == "docker" else None

    check = "echo check >> ../log"
    docker = Scenarios([scenario(services="docker")], [FEE_BREAK], missing)
    with pytest.raises(ServicesMissing, match="SYS-1 needs Docker"):
        await gate(ws, shop, scenarios=docker, check=check)
    assert runs(ws, shop) == []
    asked.clear()
    await gate(ws, shop, scenarios=Scenarios([scenario()], [FEE_BREAK], missing), check=check)
    assert asked == ["SYS-1"] and runs(ws, shop) == ["check", TOTAL, TOTAL]


async def test_the_gate_reads_the_permissions_once(
    ws: Workspaces, shop: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = ws.permissions
    times: list[str] = []

    async def permissions(run: DevRunRow, *, swift_temp: bool) -> Permissions:
        times.append("read")
        return await read(run, swift_temp=swift_temp)

    async def plants(bench: Bench) -> Tried:
        for _ in range(3):
            assert await bench.shell("echo planted >> ../log", bench.deadline) == (0, "")
        return Tried(())

    monkeypatch.setattr(ws, "permissions", permissions)
    commit(ws.folder(shop.id).repo, {"notes.txt": "a line\n"})
    scenarios = Scenarios([scenario()], [], lambda _: None)
    await gate(ws, shop, FakeTool(plants), scenarios=scenarios)
    assert runs(ws, shop).count("planted") == 3 and times == ["read"]
