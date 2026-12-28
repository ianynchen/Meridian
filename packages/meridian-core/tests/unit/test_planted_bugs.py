"""The rules of the planted bugs (MERIDIAN-240), with a fake tool: the choice of the lines, the
findings and their limit, the note, and which open findings the step did not try."""

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.development import processes
from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Planted,
    Stats,
    Target,
    Tried,
    planted_bugs,
)
from meridian.application.development.plantedfindings import Bug, Result
from meridian.application.development.ports import (
    PLANTED_BUG,
    FindingRow,
    FindingState,
    NewFinding,
)
from meridian.application.development.redproof import ProofTest
from meridian.application.development.settings import PlantedBugsSettings
from meridian.application.development.workspace import Workspaces

RUN: Any = SimpleNamespace(id=uuid4())
ASK = (
    "Add or correct a test that fails with this change. If the change makes no difference that"
    " matters, dispute this and say why."
)


def diff(files: Mapping[str, Mapping[int, str]], deleted: Sequence[str] = ()) -> str:
    """`git diff -U0`, with one hunk for each added line."""
    out = []
    for path, lines in files.items():
        out += [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}"]
        for n, text in lines.items():
            out += [f"@@ -{n - 1},0 +{n} @@", f"+{text}"]
    for path in deleted:
        out += [f"diff --git a/{path} b/{path}", "deleted file mode 100644", f"--- a/{path}"]
        out += ["+++ /dev/null", "@@ -1 +0,0 @@", "-x = 1"]
    return "\n".join(out) + "\n"


class Tool:
    """The fake tool: gives `result` for its files, and keeps what it was asked."""

    def __init__(
        self, result: Tried | Exception | Sequence[Bug] = (), suffix: str = ".py",
        language: str = "python",
    ) -> None:  # fmt: skip
        self.result, self.suffix, self.language = result, suffix, language
        self.targets: list[Target] = []
        self.bench: Bench | None = None

    def takes(self, path: str) -> bool:
        return path.endswith(self.suffix)

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        self.bench, self.targets = bench, list(targets)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result if isinstance(self.result, Tried) else Tried(tuple(self.result))


def bug(path: str, line: int, result: Result = "caught", after: str = "b") -> Bug:
    return Bug(path, line, f"`a` was changed to `{after}`", result)


def row(
    path: str, quote: str | None, state: FindingState = "open", line: int = 1,
    scenario: str = "`a` was changed to `b`, and no test failed.",
) -> FindingRow:  # fmt: skip
    return FindingRow(
        uuid4(), RUN.id, "pre_pr", 0, PLANTED_BUG, "important", path, line, quote, scenario, "",
        {}, state, "h1", None, None, None,
    )  # fmt: skip


@pytest.fixture
def plant(tmp_path: Path) -> Any:
    class Clone(Workspaces):
        text = ""

        async def diff0(self, run: object, since: str, head: str) -> str:
            return self.text

        @contextlib.asynccontextmanager
        async def lent(self, run: object, head: str) -> AsyncIterator[None]:
            yield

    clone = Clone(tmp_path)
    clone.folder(RUN.id).repo.mkdir(parents=True)

    async def shell(
        command: str, until: float, local_ports: bool, sockets: Path | None
    ) -> tuple[int, str]:
        return 0, ""

    async def go(
        text: str, *tools: Tool, known: Sequence[FindingRow] = (), checks_pass: bool = True,
        tests: Sequence[ProofTest] = (), seconds: float = 7200, **settings: Any,
    ) -> Planted:  # fmt: skip
        clone.text = text
        return await planted_bugs(
            RUN, clone, tools, PlantedBugsSettings(**settings), base="b", head="h", tests=tests,
            known=known, checks_pass=checks_pass, shell=shell,
            deadline=asyncio.get_running_loop().time() + seconds,
        )  # fmt: skip

    return go


def note(planted: Planted) -> str:
    [text] = planted.notes
    return text


# -- what is tried


async def test_the_targets_are_the_added_lines_of_code_files(plant: Any) -> None:
    tool = Tool()
    text = diff(
        {
            "src/a.py": {3: "x = 1", 4: "   ", 9: "    y = 2"},
            "tests/test_a.py": {1: "assert x"},
            "src/blank.py": {1: ""},
        },
        deleted=["src/gone.py"],
    )
    await plant(text, tool)
    assert tool.targets == [Target("src/a.py", (3, 9))]
    assert tool.bench is not None
    assert list(tool.bench.changed_tests) == ["tests/test_a.py"]


async def test_the_line_of_an_open_finding_comes_first_where_it_is_now(plant: Any) -> None:
    # the fix added lines above it: line 1 of the finding is line 7 now
    tool = Tool([bug("b.py", 7, "not_caught")])
    text = diff({"a.py": {1: "x"}, "b.py": {2: "new", 7: "    if a <= b:", 8: "z"}})
    known = row("b.py", "if a <= b:")
    planted = await plant(text, tool, known=[known, row("a.py", "x", "disputed")])
    assert tool.targets == [Target("b.py", (7,)), Target("a.py", (1,)), Target("b.py", (2, 8))]
    [f] = planted.findings
    assert (f.path, f.line, f.quote) == ("b.py", 7, "if a <= b:")
    assert known.id not in planted.untried


async def test_the_open_lines_of_each_file_come_before_every_other_line(plant: Any) -> None:
    class Cut(Tool):
        async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
            self.targets = list(targets)
            asked = [bug(t.path, n) for t in targets for n in t.lines]
            return Tried(tuple(asked[: bench.max_bugs]), complete=False)

    tool = Cut()
    text = diff({"a.py": {1: "x", 2: "y", 3: "z"}, "b.py": {1: "w", 5: "v"}})
    known = [row("a.py", "z"), row("b.py", "v")]
    planted = await plant(text, tool, known=known, max_bugs=2)
    assert tool.targets == [
        Target("a.py", (3,)), Target("b.py", (5,)), Target("a.py", (1, 2)), Target("b.py", (1,)),
    ]  # fmt: skip
    assert planted.untried == {}  # both fixes were tried


async def test_a_note_names_a_file_with_an_open_line_once(plant: Any) -> None:
    lines = {1: "x", 2: "y"}
    text = diff({"a.rb": lines, "b.rb": lines, "a.ts": lines, "a.py": lines})
    planted = await plant(
        text, Tool(), Tool(NotDone("runner", "no vitest"), ".ts", "javascript"),
        known=[row("a.rb", "y"), row("a.ts", "y")],
    )  # fmt: skip
    assert planted.notes[1:] == [
        "Planted bugs: not done for a.rb, b.rb (no tool for them)",
        "Planted bugs: not done for a.ts (no vitest)",
    ]


@pytest.mark.parametrize(
    "text",
    [
        diff({"README.md": {1: "x"}, "db/1.sql": {1: "x"}, "tests/test_a.py": {1: "x"}}),
        diff({}, deleted=["src/a.py"]),
        diff({}),
    ],
)
async def test_a_change_with_no_code_gives_no_step_and_no_note(plant: Any, text: str) -> None:
    tool = Tool()
    assert await plant(text, tool) == Planted([], [], {}, [])
    assert tool.bench is None


async def test_off_runs_nothing_and_closes_nothing(plant: Any) -> None:
    tool, known = Tool(), row("a.py", "x")
    planted = await plant(diff({"a.py": {1: "x"}}), tool, known=[known], severity="off")
    assert planted == Planted([], [], {known.id: "the step is off"}, [])
    assert tool.bench is None


async def test_code_files_with_no_tool_are_named(plant: Any) -> None:
    files = {f"{n}.rb": {1: "x"} for n in "abcd"}
    # the adapter of a language leaves `vendor/a.go` out on purpose
    planted = await plant(
        diff({"vendor/a.go": {1: "x"}, "vendor/x/a.rs": {1: "x"}, "a.yaml": {1: "x"}, **files}),
        Tool(),
    )
    assert planted == Planted(
        [], ["Planted bugs: not done for a.rb, b.rb, c.rb (no tool for them)"], {}, []
    )


async def test_with_red_checks_no_tool_runs(plant: Any) -> None:
    tool, known = Tool(), row("a.py", "x")
    planted = await plant(diff({"a.py": {1: "x"}}), tool, known=[known], checks_pass=False)
    assert planted == Planted(
        [], ["Planted bugs: not done (the checks fail)"], {known.id: "the checks fail"},
        [Stats("python", False, "checks", 0, 0, 0, 0.0)],
    )  # fmt: skip
    assert tool.bench is None


@pytest.mark.parametrize(("seconds", "expected"), [(7200, 180), (200, 100)])
async def test_the_time_is_the_limit_or_half_of_what_the_gate_has(
    plant: Any, seconds: float, expected: float
) -> None:
    first, second = Tool(), Tool(suffix=".ts", language="javascript")
    now = asyncio.get_running_loop().time()
    text = diff({"a.py": {1: "x"}, "a.ts": {1: "x"}})
    await plant(text, first, second, seconds=seconds, max_minutes=3, max_bugs=5)
    assert first.bench is not None and second.bench is not None
    assert first.bench.deadline == second.bench.deadline == pytest.approx(now + expected, abs=5)
    assert first.bench.max_bugs == 5
    assert first.bench.base == "b"  # the commit before the change


async def test_the_bench_has_the_proof_tests_of_the_clone(plant: Any) -> None:
    tool = Tool()
    tests = [
        ProofTest("SC-1", "t", "./tests/test_a.py", "pytest a"),
        ProofTest("SC-2", "t", "tests/test_a.py", "pytest a"),
        ProofTest("SC-3", "t", "/etc/test_x.py", " "),
    ]
    await plant(diff({"a.py": {1: "x"}}), tool, tests=tests)
    assert tool.bench is not None
    assert list(tool.bench.proof_commands) == ["pytest a"]
    assert list(tool.bench.proof_paths) == ["tests/test_a.py"]


# -- the findings and the note


async def test_one_finding_for_each_line_that_no_test_checks(plant: Any) -> None:
    bugs = [
        Bug("a.py", 3, "`a <=\n b` was changed to `a < b`", "not_caught"), bug("a.py", 3),
        Bug("a.py", 3, "`a <= b` was changed to `a == b`", "not_caught"), bug("a.py", 4),
        bug("a.py", 99, "not_caught"), bug("../x.py", 3, "not_caught"),  # not lines of the change
    ]  # fmt: skip
    planted = await plant(diff({"a.py": {3: "  if a <= b:", 4: "c", 5: "d"}}), Tool(bugs))
    assert planted.findings == [
        NewFinding(
            "gate:planted-bug", "important",
            "`a <= b` was changed to `a < b`, and no test failed."
            f" `a <= b` was changed to `a == b`, and no test failed. {ASK}",
            path="a.py", line=3, quote="if a <= b:",
        )
    ]  # fmt: skip
    assert note(planted) == "Planted bugs: 2 of 4 caught. 1 finding."
    [stats] = planted.stats
    assert (stats.language, stats.done, stats.reason) == ("python", True, None)
    assert (stats.caught, stats.not_caught, stats.no_test) == (2, 2, 0)


async def test_the_lines_that_no_test_runs_are_one_finding_for_the_file(plant: Any) -> None:
    lines = [12, *range(14, 21), 30]
    bugs = [bug("a.py", n, "no_test") for n in reversed(lines)] + [bug("a.py", 12, "no_test")]
    planted = await plant(diff({"a.py": {n: f"x{n}" for n in lines}}), Tool(bugs), severity="nit")
    assert planted.findings == [
        NewFinding(
            "gate:planted-bug", "nit",
            "No test runs some changed lines of this file.\nLines: 12, 14-20, 30."
            " Add a test that runs these lines and checks what they do, or dispute this and say why.",
            path="a.py",
        )
    ]  # fmt: skip


async def test_a_text_of_the_tool_cannot_break_the_store(plant: Any, tmp_path: Path) -> None:
    root = os.path.realpath(tmp_path / "runs" / str(RUN.id))
    bugs = [Bug("a.py", 1, f"`\0{root}/x` was changed to `\ud800y`", "not_caught")]
    [f] = (await plant(diff({"a.py": {1: "x"}}), Tool(bugs))).findings
    assert f.scenario.startswith("`./x` was changed to `?y`,")


async def test_at_most_seven_findings_for_a_file_in_the_whole_run(plant: Any) -> None:
    lines = {n: f"x{n}" for n in range(1, 11)}
    # a fixed one counts; a dropped one does not; a known one that comes again is always given
    known = [
        row("a.py", "x9"), row("a.py", "old", "fixed"), row("a.py", "x10", "dispute_accepted"),
        row("a.py", "gone", "dropped"), row("b.py", "x1"),
    ]  # fmt: skip
    bugs = [bug("a.py", n, "not_caught") for n in lines]
    planted = await plant(diff({"a.py": lines}), Tool(bugs), known=known)
    assert [f.line for f in planted.findings] == [1, 2, 3, 4, 9, 10]
    # the accepted one is in `findings`, so that it is not raised again, but it does not count
    assert note(planted) == "Planted bugs: 0 of 10 caught. 5 findings. 4 more not shown."


async def test_a_cut_step_says_so(plant: Any) -> None:
    tried = Tried((bug("a.py", 1),), complete=False, note="1 test file was left out.")
    assert note(await plant(diff({"a.py": {1: "x"}}), Tool(tried))) == (
        "Planted bugs: 1 of 1 caught. 0 findings. The time limit or the limit of bugs stopped it."
        " 1 test file was left out."
    )


@pytest.mark.parametrize(
    ("error", "reason", "text"),
    [
        (NotDone("baseline", "the tests\nfail"), "baseline", "the tests fail"),
        (TimeoutError("x"), "time", "the time limit"),
        (ValueError("a.py is bad"), "tool", "the tool stopped on an error"),
    ],
)
async def test_a_tool_that_fails_gives_a_note(
    plant: Any, error: Exception, reason: str, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    known = [row("a.py", "x"), row("a.py", "y", "dispute_rejected"), row("a.py", "z", "fixed")]
    planted = await plant(diff({"a.py": {1: "x"}}), Tool(error), known=known)
    assert (planted.findings, planted.notes) == ([], [f"Planted bugs: not done ({text})"])
    assert planted.untried == {known[0].id: text, known[1].id: text}
    [stats] = planted.stats
    assert (stats.done, stats.reason) == (False, reason)
    assert "a.py" not in caplog.text


async def test_one_tool_that_fails_leaves_the_result_of_the_other(plant: Any) -> None:
    text = diff({"a.py": {1: "x"}, "a.ts": {1: "x"}})
    known = [row("a.py", "x"), row("a.ts", "x")]
    planted = await plant(
        text, Tool([bug("a.py", 1)]), Tool(NotDone("runner", "no vitest"), ".ts", "javascript"),
        known=known,
    )  # fmt: skip
    assert planted.notes == [
        "Planted bugs: 1 of 1 caught. 0 findings.",
        "Planted bugs: not done for a.ts (no vitest)",
    ]
    assert planted.untried == {known[1].id: "no vitest"}
    assert [(s.language, s.done) for s in planted.stats] == [
        ("python", True),
        ("javascript", False),
    ]


# -- which open findings were tried


@pytest.mark.parametrize("state", ["open", "disputed", "dispute_rejected"])
@pytest.mark.parametrize(
    ("bugs", "complete", "reason"),
    [
        ([bug("a.py", 1), bug("a.py", 1)], True, None),
        ([bug("a.py", 1), bug("a.py", 1, "no_test")], True, "no test runs this line"),
        ([], True, "the tool planted no bug on this line"),
        ([bug("a.py", 2)], False, "the time limit or the limit of bugs"),
    ],
)
async def test_a_finding_is_tried_only_when_each_bug_on_its_line_was_caught(
    plant: Any, state: FindingState, bugs: list[Bug], complete: bool, reason: str | None
) -> None:
    known = row("a.py", "x", state)
    text = diff({"a.py": {1: "x", 2: "y"}})
    planted = await plant(text, Tool(Tried(tuple(bugs), complete)), known=[known])
    assert planted.untried == ({known.id: reason} if reason else {})


BODY = "The body of `f` was changed to `0`"


def body(line: int, last: int, result: Result = "caught") -> Bug:
    return Bug("a.py", line, BODY, result, last)


@pytest.mark.parametrize(
    ("bugs", "reason"),
    [
        ([body(2, 4)], None),
        ([body(3, 3)], "the tool planted no bug on this line"),
        ([body(2, 4), bug("a.py", 3, "not_caught")], None),  # `again`: see the findings
        ([body(2, 4, "not_caught")], None),  # it has a finding of its own
    ],
)
async def test_a_finding_whose_bug_moved_to_an_earlier_line_was_tried(
    plant: Any, bugs: list[Bug], reason: str | None
) -> None:
    """A bug on a full body is on the first changed line of the body: the agent changed one more."""
    known = row("a.py", "y", scenario=f"{BODY}, and no test failed.")
    texts = {2: "x", 3: "y", 4: "z"} if len(bugs) != 1 or bugs[0].line == 2 else {3: "q", 4: "y"}
    planted = await plant(diff({"a.py": texts}), Tool(bugs), known=[known])
    assert planted.untried == ({known.id: reason} if reason else {})


async def test_an_equal_line_inside_the_body_of_a_bug_was_tried(plant: Any) -> None:
    """In one function the text is on the first changed line, in the other it is not."""
    known = row("a.py", "same", scenario=f"{BODY}, and no test failed.")
    text = diff({"a.py": {1: "same", 2: "x", 5: "y", 6: "same"}})
    planted = await plant(text, Tool([body(1, 2), body(5, 6)]), known=[known])
    assert (planted.findings, planted.untried) == ([], {})


@pytest.mark.parametrize(
    ("tried", "reason"),
    [
        # no language but Rust has a bug on more than one line
        (Tried((bug("a.py", 1),)), None),
        (Tried((bug("a.py", 6),)), None),
        (Tried((body(1, 2),)), None),
        (Tried((bug("a.py", 2),)), "the tool planted no bug on this line"),
        (Tried((bug("a.py", 1), bug("a.py", 6, "no_test"))), "no test runs this line"),
        (Tried((bug("a.py", 1),), complete=False), "the time limit or the limit of bugs"),
        (Tried((bug("a.py", 1),), left_out={("a.py", 6): "not in the build"}), "not in the build"),
    ],
)
async def test_an_equal_line_with_no_bug_does_not_keep_a_finding(
    plant: Any, tried: Tried, reason: str | None
) -> None:
    """The text is also on a line where the tool plants nothing, for example in a test."""
    known = row("a.py", "same")
    text = diff({"a.py": {1: "same", 2: "x", 5: "y", 6: "same"}})
    planted = await plant(text, Tool(tried), known=[known])
    assert planted.untried == ({known.id: reason} if reason else {})


async def test_a_line_that_the_tool_left_out_was_not_tried(plant: Any) -> None:
    """Another bug on it was caught, but the time limit came before the last one."""
    known = row("a.py", "y")
    tried = Tried((body(1, 2),), complete=False, left_out={("a.py", 2): "the time limit"})
    planted = await plant(diff({"a.py": {1: "x", 2: "y"}}), Tool(tried), known=[known])
    assert planted.untried == {known.id: "the time limit"}


async def test_only_the_lines_that_the_tool_left_out_get_its_reason(plant: Any) -> None:
    known = [row("a.py", "x"), row("a.py", "y")]
    tried = Tried((), left_out={("a.py", 1): "not in the build"})
    planted = await plant(diff({"a.py": {1: "x", 2: "y"}}), Tool(tried), known=known)
    assert planted.untried == {
        known[0].id: "not in the build", known[1].id: "the tool planted no bug on this line",
    }  # fmt: skip


async def test_a_line_that_the_tool_left_out_keeps_the_finding_of_its_file(plant: Any) -> None:
    known = row("a.py", None, scenario="No test runs some changed lines of this file.\nLines: 2.")
    tried = Tried((bug("a.py", 1),), left_out={("a.py", 2): "not all modules tried it"})
    planted = await plant(diff({"a.py": {1: "x", 2: "y"}}), Tool(tried), known=[known])
    assert planted.untried == {known.id: "not all modules tried it"}


async def test_a_tool_that_stops_early_blames_no_limit(plant: Any) -> None:
    known = row("a.py", "x")
    tried = Tried((bug("a.py", 2),), stopped="The tool stopped early")
    planted = await plant(diff({"a.py": {1: "x", 2: "y"}}), Tool(tried), known=[known])
    assert note(planted) == "Planted bugs: 1 of 1 caught. 0 findings. The tool stopped early."
    assert planted.untried == {known.id: "The tool stopped early"}


async def test_a_tool_can_leave_out_some_of_its_files(plant: Any) -> None:
    """Their findings stay, also those of a whole file; those of the other files close."""
    known = [row(p, q, line=1) for p in ("a.py", "b.py") for q in ("x", None)]
    tried = Tried((bug("a.py", 1),), note="No b.", not_tried={"b.py": "b is red"})
    planted = await plant(diff({"a.py": {1: "x"}, "b.py": {1: "x"}}), Tool(tried), known=known)
    assert planted.untried == {known[2].id: "b is red", known[3].id: "b is red"}
    assert note(planted) == "Planted bugs: 1 of 1 caught. 0 findings. No b."


async def test_a_line_that_is_gone_counts_as_tried(plant: Any) -> None:
    known = [row("a.py", "gone"), row("b.py", "x"), row("a.py", "y", "dispute_accepted")]
    planted = await plant(
        diff({"a.py": {1: "x", 2: "y"}}, deleted=["b.py"]),
        Tool(Tried((bug("a.py", 1),), complete=False)), known=known,
    )  # fmt: skip
    assert planted.untried == {}


async def test_one_of_two_equal_lines_that_was_not_tried_keeps_its_finding(plant: Any) -> None:
    known = [row("a.py", "x"), row("a.py", "x")]
    text = diff({"a.py": {1: "x", 5: "x"}})
    one = [bug("a.py", 5, "not_caught")]
    planted = await plant(text, Tool(Tried(tuple(one), complete=False)), known=known)
    assert [f.line for f in planted.findings] == [5]
    assert list(planted.untried) == [known[1].id]
    planted = await plant(text, Tool([*one, bug("a.py", 1)]), known=known)
    assert planted.untried == {}


@pytest.mark.parametrize("complete", [True, False])
async def test_the_finding_of_a_file_needs_a_complete_step(plant: Any, complete: bool) -> None:
    known = row("a.py", None, scenario="No test runs some changed lines of this file.\nLines: 1.")
    tried = Tried((bug("a.py", 1),), complete)
    planted = await plant(diff({"a.py": {1: "x", 2: "y"}}), Tool(tried), known=[known])
    assert list(planted.untried) == ([] if complete else [known.id])


# -- the processes of a tool


class Leaves(Tool):
    """Leaves a process in a group of its own, as `swift test` does with a test that never ends."""

    def __init__(self, end: BaseException | None, plain: bool) -> None:
        super().__init__()
        self.end, self.plain = end, plain
        self.left: list[subprocess.Popen[bytes]] = []

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        out = os.path.realpath(bench.out) if self.plain else str(bench.out)
        # some programs of macOS write a path without this
        out = out.removeprefix("/private") if self.plain else out
        for argument in (f"{out}/work-0/x", str(bench.repo)):
            self.left.append(
                subprocess.Popen(  # noqa: ASYNC220
                    [sys.executable, "-c", "import time; time.sleep(300)", argument],
                    start_new_session=True,
                )
            )
        if self.end:
            raise self.end
        return Tried(())


@pytest.mark.parametrize("plain", [False, True])
@pytest.mark.parametrize(
    "end", [None, NotDone("tool", "x"), TimeoutError(), OSError(), asyncio.CancelledError()]
)
async def test_no_process_of_a_tool_stays(
    plant: Any, end: BaseException | None, plain: bool
) -> None:
    tool = Leaves(end, plain)
    try:
        with contextlib.suppress(asyncio.CancelledError):
            await plant(diff({"a.py": {1: "x"}}), tool)
        own, other = tool.left
        assert own.wait(2) == -signal.SIGKILL
        assert other.poll() is None  # it does not name the folder of the tool
    finally:
        for process in tool.left:
            process.kill()
            process.wait()


async def test_a_stop_during_the_search_does_not_leave_a_process(
    plant: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool, real, began = Leaves(None, False), processes.kill_processes, asyncio.Event()

    async def slow(*args: Any, **more: Any) -> None:
        began.set()
        await asyncio.sleep(0.2)
        await real(*args, **more)

    monkeypatch.setattr(processes, "kill_processes", slow)
    step = asyncio.create_task(plant(diff({"a.py": {1: "x"}}), tool))
    try:
        await asyncio.wait_for(began.wait(), 10)
        step.cancel()
        with pytest.raises(asyncio.CancelledError):
            await step
        assert tool.left[0].wait(5) == -signal.SIGKILL
    finally:
        for process in tool.left:
            process.kill()
            process.wait()


@pytest.mark.parametrize("ps", ["/no/ps", "/usr/bin/false"])
async def test_a_system_with_no_ps_does_not_fail_the_step(
    plant: Any, monkeypatch: pytest.MonkeyPatch, ps: str
) -> None:
    monkeypatch.setattr(processes, "PS", ps)
    planted = await plant(diff({"a.py": {1: "x"}}), Tool([bug("a.py", 1)]))
    assert note(planted) == "Planted bugs: 1 of 1 caught. 0 findings."
