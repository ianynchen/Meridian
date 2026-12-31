"""The old test of an earlier scenario on the new code, in a real clone with real commands. The
fake `srt` of the gate's tests runs each command with a real `sh`."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
import time
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import pytest
from test_development_gate import (  # noqa: F401 (fixtures)
    bin_dir,
    commit,
    origin,
    owner_config,
    sh,
    start,
    ws,
)

from meridian.application.development import oldtests
from meridian.application.development.earlierlinks import Link
from meridian.application.development.gate import run_sandbox
from meridian.application.development.oldtests import OldTest, old_tests
from meridian.application.development.ports import DevRunRow
from meridian.application.development.redproof import Call
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import Workspaces

CAP = "def refused(amount):\n    return amount > 500\n"
PATH = "tests/test_cap.py"
HEAD = "import sys\nsys.path.insert(0, '.')\nfrom shop.cap import refused\n"
TESTS = f"{HEAD}\n\ndef test_cap():\n    assert refused(600)\n"
RUN = "python3 -m pytest -q -p no:cacheprovider tests/test_cap.py::test_cap"
RENAMED = {
    "shop/cap.py": CAP.replace("refused", "over_cap"),
    PATH: TESTS.replace("import refused", "import over_cap").replace("refused(", "over_cap("),
}
NOT_AT_HEAD = "The test file is not at the head."
NOT_IN_FILE = "The test is not in its file at the head."
PRODUCT = "The file also holds product code, so the old test did not run."


def link(path: str = PATH, name: str = "test_cap", command: str = RUN) -> Link:
    return Link(uuid4(), "TDD", "IS-PAY-03", {}, path, name, command)


async def changed(
    ws: Workspaces,
    origin: Path,
    change: Mapping[str, str],
    delete: tuple[str, ...] = (),
    base: Mapping[str, str] = {},
) -> DevRunRow:
    """A run whose one commit changes the files of a base with the test of a $500 cap."""
    commit(origin, {"shop/cap.py": CAP, PATH: TESTS, **base})
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    for path in delete:
        (clone / path).unlink()
    commit(clone, {"new.txt": "x\n", **change})
    return run


async def step(
    ws: Workspaces, run: DevRunRow, *links: Link, call: Call | None = None, seconds: float = 120
) -> list[OldTest]:
    deadline = asyncio.get_running_loop().time() + seconds
    settings = DevelopmentSettings(work_dir=ws._work_dir, coder={}, allowed_domains=())
    real = await run_sandbox(run, ws, settings, deadline)
    assert run.base_sha is not None
    return await old_tests(
        run, ws, links, base=run.base_sha, head=await ws.head(run), call=call or real,
        deadline=deadline,
    )  # fmt: skip


async def no_command(command: str, until: float) -> tuple[int, str]:
    raise AssertionError(f"no command must run: {command}")


def at_head(ws: Workspaces, run: DevRunRow) -> bool:
    folder = ws.folder(run.id)
    return (
        not sh(folder.repo, "status", "--porcelain")
        and not (folder.root / ".meridian-old-code").exists()
    )


async def test_a_new_test_in_the_same_file_is_held(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await changed(ws, origin, {PATH: f"{TESTS}\n\ndef test_small():\n    assert 1\n"})
    one = link()
    assert await step(ws, run, one) == [OldTest(one, True, "")]
    assert at_head(ws, run)


async def test_a_changed_limit_is_not_held_and_gives_the_output(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    change = {
        "shop/cap.py": CAP.replace("500", "1000"),
        PATH: TESTS.replace("600", "1100"),
    }
    run = await changed(ws, origin, change)
    [result] = await step(ws, run, link())
    assert not result.held
    assert result.output.startswith("exit 1\n") and "refused(600)" in result.output
    assert at_head(ws, run)
    assert "refused(1100)" in (ws.folder(run.id).repo / PATH).read_text()


async def test_a_renamed_function_is_not_held(ws: Workspaces, origin: Path, bin_dir: Path) -> None:
    run = await changed(ws, origin, RENAMED)
    [result] = await step(ws, run, link())
    assert not result.held and "ImportError" in result.output


@pytest.mark.parametrize(
    ("change", "delete", "line"),
    [
        ({}, (PATH,), NOT_AT_HEAD),
        ({PATH: f"{HEAD}\n\ndef test_other():\n    pass\n"}, (), NOT_IN_FILE),
        ({"tests/test_moved.py": TESTS}, (PATH,), NOT_AT_HEAD),
        # a longer name and a comment are not the test
        ({PATH: f"{HEAD}\n# def test_cap\n\ndef test_cap_large():\n    pass\n"}, (), NOT_IN_FILE),
    ],
)
async def test_a_test_that_is_gone_starts_no_command(
    ws: Workspaces,
    origin: Path,
    bin_dir: Path,
    change: dict[str, str],
    delete: tuple[str, ...],
    line: str,
) -> None:
    run = await changed(ws, origin, change, delete)
    one = link()
    assert await step(ws, run, one, call=no_command) == [OldTest(one, False, line)]


async def test_links_that_go_to_the_judge_without_a_command(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    rust = "#[test]\nfn test_cap() {}\n"
    change = {PATH: f"{TESTS}\n\ndef test_added():\n    pass\n", "src/lib.rs": rust + "\n"}
    run = await changed(ws, origin, change, base={"src/lib.rs": rust})
    links = (
        link("src/lib.rs", command="cargo test"),
        link(command=" "),
        link(name="test_added"),  # the old command would run no such test
    )
    results = await step(ws, run, *links, call=no_command)
    assert [(r.held, r.output) for r in results] == [
        (False, PRODUCT),
        (False, "The report has no command for this test."),
        (False, "The test is not in its old file."),
    ]


@pytest.mark.parametrize(
    ("path", "text", "name"),
    [
        (PATH, "def test_cap(x):\n    pass\n", "test_cap[500]"),
        (PATH, "class TestRefund:\n    def test_cap(self):\n", "tests/test_cap.py::TestRefund::test_cap"),
        ("web/refunds.test.ts", "  it('refuses above $1.5', () => {\n", "refunds > refuses above $1.5"),
        ("web/refunds.test.ts", "test('refuses (premium)', () => {\n", "refunds › refuses (premium)"),
        ("refund_test.go", "func TestRefund(t *testing.T) {\n  t.Run(\"over_cap\", f)\n", "TestRefund/over_cap"),
        ("src/test/java/RefundTest.java", "  @Test\n  void refusesAboveCap() {\n", "RefundTest.refusesAboveCap"),
        ("AppTests/RefundTests.swift", "  @Test func refusesAboveCap() {\n", "RefundTests/refusesAboveCap()"),
    ],
)  # fmt: skip
async def test_the_name_in_each_form(
    ws: Workspaces, origin: Path, bin_dir: Path, path: str, text: str, name: str
) -> None:
    run = await changed(ws, origin, {path: f"{text}\n"}, base={path: text})

    async def green(command: str, until: float) -> tuple[int, str]:
        return 0, ""

    one = link(path, name, "run it")
    assert await step(ws, run, one, call=green) == [OldTest(one, True, "")]


async def test_a_command_that_two_links_share_runs_once(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await changed(ws, origin, {PATH: f"{TESTS}\n"})
    command = f"echo ran >> ../log; {RUN}"
    results = await step(ws, run, link(command=command), link(command=command))
    assert [r.held for r in results] == [True, True]
    assert (ws.folder(run.id).root / "log").read_text() == "ran\n"


async def test_a_command_that_hangs_reaches_its_limit(
    ws: Workspaces, origin: Path, bin_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oldtests, "OLD_TEST_SECONDS", 0.5)
    run = await changed(ws, origin, {PATH: f"{TESTS}\n"})
    began = time.monotonic()
    [result] = await step(ws, run, link(command="sleep 60"))
    assert time.monotonic() - began < 30
    assert (result.held, result.output) == (False, "The old test did not end in 10 minutes.")
    with pytest.raises(TimeoutError):  # the limit of the step is not the limit of the test
        await step(ws, run, link(command="sleep 60"), seconds=0.2)
    assert at_head(ws, run)


async def test_the_clone_is_at_head_after_a_cancel(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await changed(ws, origin, RENAMED)
    repo = ws.folder(run.id).repo
    inside = asyncio.Event()

    async def hangs(command: str, until: float) -> tuple[int, str]:
        assert (repo / PATH).read_text() == TESTS  # the old test, on the new code
        assert "over_cap" in (repo / "shop/cap.py").read_text()
        inside.set()
        await asyncio.sleep(60)
        return 0, ""

    task = asyncio.ensure_future(step(ws, run, link(), call=hangs))
    await inside.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert at_head(ws, run)
    assert (repo / PATH).read_text() == RENAMED[PATH]
