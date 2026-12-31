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
from meridian.application.development.workspace import Clone, Workspaces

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
NOT_IN_FILE = "The test is not in its file at the head, or it is there fewer times than before."
NOT_IN_OLD = "Meridian does not find the name of the test in its old file."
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
    assert await step(ws, run, one) == [OldTest(one, True, "", True)]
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
    assert result.ran and result.output.startswith("exit 1\n") and "refused(600)" in result.output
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
    assert await step(ws, run, one, call=no_command) == [OldTest(one, False, line, False)]


async def test_links_that_go_to_the_judge_without_a_command(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    rust = "#[test]\nfn test_cap() {}\n"
    other = TESTS.replace("600", "700")
    change = {PATH: f"{other}\n\ndef test_added():\n    pass\n", "src/lib.rs": rust + "\n"}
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
        (False, NOT_IN_OLD),
    ]


async def green(command: str, until: float) -> tuple[int, str]:
    return 0, ""


GO = "func TestR(t *testing.T) {\n"
TS, KT, JAVA, SWIFT = (
    "web/a.test.ts",
    "src/test/kotlin/ATest.kt",
    "src/test/java/ATest.java",
    "ATests.swift",
)
#: (path, the old text, the name in the report, if Meridian reads this name in the file)
FORMS = [
    (PATH, "def test_cap(x):\n", "test_cap[500]", True),
    (PATH, "def test_cap(self):\n", "tests/test_cap.py::TestR::test_cap", True),
    (PATH, "def test_cap(self):\n", "test_cap (tests.test_a.TestR.test_cap)", True),
    (PATH, "def testCap(self):\n", "testCap", True),
    (KT, "fun `refuses above cap`() {\n", "`refuses above cap`", True),
    ("a_test.go", GO + 't.Run("over cap", f)\n', "TestR/over_cap", True),
    ("a_test.go", GO + '{name: "over cap"},\nt.Run(tc.name, f)\n', "TestR/over_cap", True),
    (TS, "it.each([1])('refuses above cap', f)\n", "refunds > refuses above cap", True),
    (TS, "it.each([600])('refuses %i', f)\n", "refunds > refuses 600", False),
    (TS, "it.concurrent('refuses above cap', f)\n", "refunds > refuses above cap", True),
    (TS, "it(`refuses above cap`, f)\n", "refunds > refuses above cap", True),
    (TS, "it(\n  'refuses above cap',\n  f)\n", "refunds › refuses above cap", True),
    (TS, "it('refuses above $1.5', f)\n", "refunds > refuses above $1.5", True),
    (TS, "test('refuses (premium)', f)\n", "refunds › refuses (premium)", True),
    (TS, "it('refuses above cap', f)\n", "refunds refuses above cap", False),
    (JAVA, "@ParameterizedTest\nvoid refuses(int a) {\n", "ATest.refuses(int)[1]", True),
    (JAVA, '@DisplayName("Refuses above cap")\nvoid a() {\n', "Refuses above cap", True),
    (SWIFT, '@Test("Refuses above cap") func a() {\n', "Refuses above cap", True),
    (SWIFT, "func testRefuses() {\n", "-[ATests testRefuses]", False),
    (SWIFT, "@Test func refuses() {\n", "ATests/refuses()", True),
    (TS, "it('refuses POST /refunds', f)\n", "api > refuses POST /refunds", True),
    (TS, "it('refuses a refund.', f)\n", "refunds > refuses a refund.", True),
    (TS, "it.each([1.5])('refuses $%s', f)\n", "refunds > refuses $1.5", False),
    (TS, "it.each(['/refunds'])('refuses %s', f)\n", "refunds > refuses /refunds", False),
    (PATH, "def test_cap(x):\n", "test_cap[1.5]", True),
    (PATH, "def test_cap(x):\n", "tests/test_cap.py::test_cap[/refunds-a.b]", True),
    (JAVA, "@DisplayName(\"refuses above 300\")\nvoid a() {\n", "ATest.refuses above 300", True),
    ("a_test.go", "func Test_refund(t) {\nt.Run(\"over cap\", f)\n", "Test_refund/over_cap", True),
    ("a_test.go", GO + 't.Run("refuses POST /refunds", f)\n', "TestR/refuses_POST_/refunds", True),
]  # fmt: skip


@pytest.mark.parametrize(("path", "text", "name", "read"), FORMS)
@pytest.mark.parametrize("only_adds", [True, False])
async def test_the_test_is_still_there(
    ws: Workspaces,
    origin: Path,
    bin_dir: Path,
    path: str,
    text: str,
    name: str,
    read: bool,
    only_adds: bool,
) -> None:
    base = f"limit = 500\n{text}"
    new = f"{base}more\n" if only_adds else base.replace("500", "1000")
    run = await changed(ws, origin, {path: new}, base={path: base})
    [result] = await step(ws, run, link(path, name, "run it"), call=green)
    assert (result.held, result.output) == (
        (True, "") if only_adds or read else (False, NOT_IN_OLD)
    )


async def test_a_go_table_test_with_one_more_case_is_held(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    old = GO + '  cases := []c{\n    {"a b", 1},\n  }\n  for _, tc := range cases {\n'
    old += "    t.Run(tc.name, f)\n  }\n}\n"
    new = (
        old.replace('{"a b", 1},\n', '{"a b", 1},\n    {"c", 2},\n')
        + "func TestMore(t *testing.T) {}\n"
    )
    run = await changed(ws, origin, {"a_test.go": new}, base={"a_test.go": old})
    one = link("a_test.go", "TestR/not_readable", "run it")
    assert await step(ws, run, one, call=green) == [OldTest(one, True, "", True)]


async def test_a_deleted_test_with_the_same_title_in_another_group_is_not_held(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    group = "describe('{}', () => {{\n  it('refuses above the limit', f)\n}})\n"
    base = {TS: group.format("refunds") + group.format("payouts")}
    run = await changed(ws, origin, {TS: group.format("payouts")}, base=base)
    one = link(TS, "refunds > refuses above the limit", "run it")
    assert await step(ws, run, one, call=no_command) == [OldTest(one, False, NOT_IN_FILE, False)]


@pytest.mark.parametrize(
    ("path", "line"),
    [(TS, "it('{}', f)"), ("a_test.go", 't.Run("{}", f)')],
)
@pytest.mark.parametrize(
    ("title", "other"),
    [
        ("refuses POST /refunds", "const refunds = 1"),
        ("refuses above $1.5", "const cap = 5"),
        ("refuses (premium)", "it('refuses', f)"),
        ("refuses a refund.", "const refund = 1"),
    ],
)
async def test_a_deleted_test_is_not_held_by_a_short_part_of_its_title(
    ws: Workspaces, origin: Path, bin_dir: Path, path: str, line: str, title: str, other: str
) -> None:
    base = {path: f"{other}\n{line.format(title)}\n"}
    run = await changed(ws, origin, {path: f"{other}\n{other}\n"}, base=base)
    group = "TestR/" if path.endswith(".go") else "refunds > "
    name = group + (title.replace(" ", "_") if path.endswith(".go") else title)
    one = link(path, name, "run it")
    assert await step(ws, run, one, call=no_command) == [OldTest(one, False, NOT_IN_FILE, False)]


async def test_fresh_runs_before_each_command_and_each_path_is_read_once(
    ws: Workspaces, origin: Path, bin_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "tests/test_other.py"
    run = await changed(ws, origin, {PATH: f"{TESTS}\n", other: f"{TESTS}\n"}, base={other: TESTS})
    seen: list[str] = []
    text_at = ws.text_at

    async def read(clone: Clone, ref: str, path: str) -> str | None:
        seen.append(path)
        return await text_at(clone, ref, path)

    async def fresh() -> None:
        seen.append("fresh")

    async def call(command: str, until: float) -> tuple[int, str]:
        seen.append(command.split("; ", 1)[1])
        return 0, ""

    monkeypatch.setattr(ws, "text_at", read)
    links = (link(command="one"), link(command="two"), link(other, command="one"))
    assert run.base_sha is not None
    results = await old_tests(
        run, ws, links, base=run.base_sha, head=await ws.head(run), call=call, fresh=fresh,
        deadline=asyncio.get_running_loop().time() + 60,
    )  # fmt: skip
    assert [r.held for r in results] == [True, True, True]
    assert seen == [PATH, PATH, other, other, "fresh", "one", "fresh", "two"]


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
    said = "The test did not end in 10 minutes."
    assert result == OldTest(result.link, False, said, False)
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
