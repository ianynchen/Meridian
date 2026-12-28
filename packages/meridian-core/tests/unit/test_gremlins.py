"""The Go adapter of the planted bugs (MERIDIAN-266): the modules, the commands and the read of the
report of Gremlins. `go` is not run, the test plays it (`live/test_planted_bugs_live.py` runs it)."""

import json
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from meridian.application.development.gremlins import Gremlins, read_report
from meridian.application.development.plantedbugs import NotDone, Target, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS

CHANGE = "`if total > 100 {` was changed to `if total >= 100 {`"


def mutation(status: str = "LIVED", line: object = 4, **more: object) -> dict[str, object]:
    """The tool gives the texts only for a bug that ran."""
    ran = {"original": "\tif total > 100 {", "mutated": "\tif total >= 100 {"}
    return {
        "type": "CONDITIONALS_BOUNDARY", "status": status, "line": line, "column": 11,
        **({} if status == "NOT COVERED" else ran), **more,
    }  # fmt: skip


def report(name: str = "calc/b.go", *mutations: object, exit_code: int = 0) -> str:
    """What Gremlins v0.10.2 writes, without the totals."""
    return json.dumps(
        {
            "files": [{"file_name": name, "mutations": list(mutations or [mutation()])}],
            "verdict": {"pass": not exit_code} | ({"exit_code": exit_code} if exit_code else {}),
        }
    )


@dataclass
class FakeBench:
    """Each run of the tool has an answer: its exit code, its output and its report, or an error."""

    repo: Path
    out: Path
    tool: list[tuple[int, str, str] | Exception]
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = "abc123"
    max_bugs: int = 1  # not for Gremlins
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)
    install: int = 0  # the exit code
    installs: list[str] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        assert (until, local_ports) == (self.deadline, False)
        if "go install" in command:
            self.installs.append(command)
            return self.install, ""
        self.asked.append(command)
        answer = self.tool.pop(0)
        if isinstance(answer, Exception):
            raise answer
        code, output, text = answer
        if text:
            words = shlex.split(command)
            Path(words[words.index("--output") + 1]).write_text(text)
        return code, output

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        raise AssertionError("no file is needed")


CODE = "package calc\n\nfunc Off(total int) int {\n\tif total > 100 {\n\t\treturn 1\n\t}\n}\n"
ONE = {"svc/go.mod": "module x\n", "svc/calc/b.go": CODE}


def bench_of(
    tmp_path: Path, files: dict[str, str], *tool: tuple[int, str, str] | Exception
) -> FakeBench:
    repo, out = tmp_path / "repo", tmp_path / "out"
    out.mkdir()
    repo.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    return FakeBench(repo, out, list(tool))


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("svc/calc/b.go", True),
        ("svc/calc/b_test.go", False),
        ("vendor/x/a.go", False),
        ("svc/vendor/x/a.go", False),
        ("vendor.go", True),
        ("go.mod", False),
    ],
)
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert Gremlins().takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes("svc/a.go")] == ["go"]


# -- the commands


async def test_the_tool_runs_in_the_module_on_the_change(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE, (0, "", report()))
    tried = await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])

    assert tried.bugs == (Bug("svc/calc/b.go", 4, CHANGE, "not_caught"),)
    assert (tried.complete, tried.note, tried.stopped, tried.not_tried) == (True, "", "", {})
    # a `.gremlins.yaml` of the repo has no effect
    [install], [command] = bench.installs, bench.asked
    assert install == (
        f"GOBIN={bench.out} go install github.com/go-gremlins/gremlins/cmd/gremlins@v0.10.2"
    )
    assert re.sub(r"sleep \d+", "sleep N", command) == (
        f"export TMPDIR={bench.out} && cd {bench.repo / 'svc'} || exit;"
        f" {bench.out}/gremlins unleash --config /dev/null"
        " --diff abc123 --coverpkg ./... -i --workers 2"
        f" --output {bench.out}/report-0.json & tool=$!;"
        " (sleep N; kill $tool) >/dev/null 2>&1 & wait $tool"
    )


async def test_a_module_with_an_odd_name_is_quoted(tmp_path: Path) -> None:
    files = {"it's a; id/go.mod": "module x\n", "it's a; id/a \"b.go": CODE}
    bench = bench_of(tmp_path, files, (0, "", report('a "b.go')))
    tried = await Gremlins().run(bench, [Target("it's a; id/a \"b.go", (4,))])
    folder = str(bench.repo / "it's a; id")
    assert shlex.split(bench.asked[0])[4] == folder
    assert [b.path for b in tried.bugs] == ["it's a; id/a \"b.go"]


async def test_a_generated_file_gets_no_bugs(tmp_path: Path) -> None:
    """A generator that has the line in a text of its own is not generated."""
    line = "// Code generated by protoc-gen-go. DO NOT EDIT.\n"
    files = ONE | {
        "svc/pb/a b,(1).pb.go": f"// +build x\n\n{line}{CODE}",
        "svc/gen/main.go": f"package main\n\nconst head = `\n{line}`\n",
    }
    bench = bench_of(tmp_path, files, (0, "", report()))
    names = ("calc/b.go", "pb/a b,(1).pb.go", "gen/main.go")
    await Gremlins().run(bench, [Target(f"svc/{n}", (4,)) for n in names])
    words = shlex.split(bench.asked[0])
    exclude = words[words.index("--exclude-files") + 1]
    assert [n for n in names if re.search(exclude, n)] == ["pb/a b,(1).pb.go"]


async def test_only_generated_files_run_nothing(tmp_path: Path) -> None:
    files = {"go.mod": "module x\n", "a.go": f"// Code generated by x. DO NOT EDIT.\n{CODE}"}
    bench = bench_of(tmp_path, files)
    tried = await Gremlins().run(bench, [Target("a.go", (5,))])
    assert (tried.bugs, tried.complete, bench.asked) == ((), True, [])


# -- the report


@pytest.mark.parametrize(
    ("status", "result"),
    [
        ("KILLED", "caught"),
        ("TIMED OUT", "caught"),
        ("RUN TIMED OUT", "caught"),
        ("LIVED", "not_caught"),
        ("NOT VIABLE", None),
        ("ERRORED", None),
        ("FLAKY", None),
        ("SKIPPED", None),
        ("RUNNABLE", None),
    ],
)
def test_the_result_of_each_status(status: str, result: str | None) -> None:
    bugs = read_report(report("b.go", mutation(status)), Path("svc"))
    assert bugs == ([Bug("svc/b.go", 4, CHANGE, result)] if result else [])  # type: ignore[arg-type]


def test_a_line_that_no_test_runs() -> None:
    """Not the value of a `const` in a package with no test: Go measures no coverage there. The
    tool gives no reason for the code of a function, also of one in a `var`."""
    reason = "outside a function body, and no test of its package ran: add a test to the package"
    text = report(
        "b.go", mutation("NOT COVERED", 3, coverage_reason=reason), mutation("NOT COVERED", 7)
    )
    assert [(b.line, b.result) for b in read_report(text, Path())] == [(7, "no_test")]


def test_the_text_of_a_change_is_short() -> None:
    """The code of the repo is in it."""
    old = "\tx := f(a,\n\t\tb+c)" + " " * 900
    [bug] = read_report(report("b.go", mutation(original=old, mutated="y" * 900)), Path())
    assert bug.change == f"`x := f(a, b+c)` was changed to `{'y' * 300}`"


def test_a_line_that_no_test_runs_next_to_bugs_with_no_verdict() -> None:
    text = report("b.go", mutation("TIMED OUT"), mutation("NOT COVERED", 7), exit_code=19)
    assert [(b.line, b.result) for b in read_report(text, Path())] == [
        (4, "caught"), (7, "no_test"),
    ]  # fmt: skip


def test_a_run_with_no_place_for_a_bug() -> None:
    assert read_report('{"files": null, "verdict": {"pass": true, "tested": 0}}', Path()) == []


@pytest.mark.parametrize(
    "text",
    [
        "", "[]", "{}", '{"files": []}', '{"files": 1, "verdict": {}}',
        '{"files": [1], "verdict": {}}', '{"files": [{"file_name": "a.go"}], "verdict": {}}',
        '{"files": [{"file_name": 1, "mutations": []}], "verdict": {}}', "[" * 200_000,
        report("a.go", 1),
        report("a.go", {"status": "KILLED"}),
        report("a.go", mutation(line=None)),
        report("a.go", mutation(line=float("inf"))),
        report("a.go", mutation(mutated=None)),
        report("a.go", mutation(status=[])),  # type: ignore[arg-type]
    ],
)  # fmt: skip
def test_a_text_of_another_form_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read_report(text, Path())
    assert (why.value.reason, why.value.text) == (
        "report", "the report of Gremlins cannot be read",
    )  # fmt: skip


# -- no result


NO_COVERAGE = "ERROR: failed to gather coverage: impossible to "
RED = (
    "ok  \texample.com/x/a\t0.111s\tcoverage: 50.0% of statements in ./...\n--- FAIL: TestB (0.00s)\n"
    f"FAIL\nFAIL\texample.com/x\t0.111s\nFAIL\n{NO_COVERAGE}executeCoverage coverage: exit status 1\n"
)
NOT_BUILT = f"FAIL\texample.com/x [setup failed]\nFAIL\n{NO_COVERAGE}executeCoverage coverage: exit status 1"
NO_GO = "Go cannot download, build or test the module"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((1, RED, ""), "baseline", "the tests fail before a bug is planted"),
        ((1, NOT_BUILT, ""), "baseline", NO_GO),
        ((1, f"{NO_COVERAGE}download modules: exit status 1", ""), "baseline", NO_GO),
        ((1, "ERROR: x", ""), "tool", "Gremlins stopped on an error"),
        ((130, "", ""), "time", "the time limit"),
        ((143, "", ""), "time", "the time limit"),  # stopped before it could catch the signal
        (
            (1, "", report("b.go", mutation("TIMED OUT"), exit_code=19)),
            "tool",
            "the tests judged no planted bug",
        ),
        (
            (1, "", report("b.go", mutation("SKIPPED"), exit_code=20)),
            "tool",
            "the build leaves the changed files out",
        ),
        ((0, "", "no JSON"), "report", "the report of Gremlins cannot be read"),
        (TimeoutError(), "time", "the time limit"),
    ],
)
async def test_no_result_is_not_done(
    tmp_path: Path, answer: tuple[int, str, str] | Exception, reason: str, text: str
) -> None:
    with pytest.raises(NotDone) as why:
        await Gremlins().run(bench_of(tmp_path, ONE, answer), [Target("svc/calc/b.go", (4,))])
    assert (why.value.reason, why.value.text) == (reason, text)


async def test_a_tool_that_go_cannot_install(tmp_path: Path) -> None:
    """The sandbox does not reach the place where an older Go gets a new one."""
    bench = bench_of(tmp_path, ONE)
    bench.install = 1
    with pytest.raises(NotDone) as why:
        await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])
    assert (why.value.reason, why.value.text) == (
        "tool", "Gremlins did not start, it needs Go 1.27",
    )  # fmt: skip


async def test_a_file_with_no_module_is_not_done(tmp_path: Path) -> None:
    """A `go.mod` above the clone is not read."""
    bench = bench_of(tmp_path, {"a.go": CODE})
    (tmp_path / "go.mod").write_text("module x\n")
    with pytest.raises(NotDone) as why:
        await Gremlins().run(bench, [Target("a.go", (4,))])
    assert (why.value.reason, why.value.text) == ("runner", "no Go module for the file")
    assert bench.asked == []


TWO = {"go.mod": "module x\n", "a.go": CODE, "tools/go.mod": "module y\n", "tools/b.go": CODE}
TARGETS = [Target("a.go", (4,)), Target("tools/b.go", (4,))]


async def test_each_file_is_tried_in_its_own_module(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, TWO, (0, "", report("a.go")), (0, "", report("b.go")))
    tried = await Gremlins().run(bench, TARGETS)
    assert [(b.path, b.result) for b in tried.bugs] == [
        ("a.go", "not_caught"), ("tools/b.go", "not_caught"),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("answers", "path", "note"),
    [
        (
            [(1, RED, ""), (0, "", report("b.go"))],
            "a.go",
            "the root module (the tests fail before a bug is planted)",
        ),
        ([(0, "", report("a.go")), TimeoutError()], "tools/b.go", "tools (the time limit)"),
    ],
)
async def test_a_module_with_no_result_keeps_that_of_the_other(
    tmp_path: Path, answers: list[tuple[int, str, str] | Exception], path: str, note: str
) -> None:
    tried = await Gremlins().run(bench_of(tmp_path, TWO, *answers), TARGETS)
    assert len(tried.bugs) == 1
    assert list(tried.not_tried) == [path]
    assert tried.note == f"Gremlins gave no result for {note}."
