"""The Go adapter of the planted bugs (MERIDIAN-266): the modules, the commands and the read of the
report of Gremlins. `go` is not run, the test plays it (`live/test_planted_bugs_live.py` runs it)."""

import json
import os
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

BOUNDARY = "The limit of the comparison at column 7 was changed (for example `<` to `<=`)"


def mutation(
    status: str = "LIVED", line: object = 4, kind: str = "CONDITIONALS_BOUNDARY", column: object = 7
) -> dict[str, object]:
    return {"type": kind, "status": status, "line": line, "column": column}


def report(name: str = "calc/b.go", *mutations: object) -> str:
    """What Gremlins v0.6.0 writes, without the totals."""
    return json.dumps(
        {"files": [{"file_name": name, "mutations": list(mutations or [mutation()])}]}
    )


@dataclass
class FakeBench:
    """Each run of the tool has an answer: its exit code, its output and its report, or an error.
    `copies`: the exit code of the tests in the copy of each module; `left_out`: the files that are
    no part of the build."""

    repo: Path
    out: Path
    tool: list[tuple[int, str, str] | Exception]
    copies: list[int] = field(default_factory=list)
    left_out: Sequence[str] = ()
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = "abc123"
    max_bugs: int = 1  # not for Gremlins
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        assert (until, local_ports) == (self.deadline, False)
        self.asked.append(command)
        if "gremlins" not in command:
            files = re.search(r"files-\d+\.txt", command)
            assert files
            module = Path(shlex.split(command)[5])  # after `export`, its value, `&&` and `cp -R`
            (self.out / files[0]).write_text(
                "".join(
                    f"{module}\t{path}\n" for path in module.rglob("*.go")
                    if str(path.relative_to(self.repo)) not in self.left_out
                )
            )  # fmt: skip
            return (self.copies.pop(0) if self.copies else 0), ""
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

    assert tried.bugs == (Bug("svc/calc/b.go", 4, BOUNDARY, "not_caught"),)
    assert (tried.complete, tried.note, tried.stopped, tried.not_tried) == (True, "", "", {})
    module, copy = bench.repo / "svc", bench.out / "copy-0"
    in_copy, tool = bench.asked
    # the tool runs the tests in such a copy, where each failure would count as a caught bug; its
    # temporary folder is that of the step, which removes it also after the time limit
    assert in_copy.startswith(
        f"export TMPDIR={bench.out} && cp -R {module} {copy} && cd {copy} && "
    )
    # with the name of the module on its first line, which is the only place where the tool looks
    assert in_copy.endswith(f" && go test ./... && cp {bench.out}/go-0.mod {module}/go.mod")
    # the time limit of a bug follows from the time of the tests: not from cached ones. The sandbox
    # has settings of its own in GIT_CONFIG_PARAMETERS: git reads both
    assert tool == (
        f"export TMPDIR={bench.out} && cd {module} && go clean -testcache &&"
        " GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.relative GIT_CONFIG_VALUE_0=true"
        " go run github.com/go-gremlins/gremlins/cmd/gremlins@v0.6.0 unleash --diff abc123"
        f" --coverpkg ./... -i --timeout-coefficient 10 --workers 4"
        f" --output {bench.out / 'report-0.json'}"
    )


async def test_a_module_with_an_odd_name_is_quoted(tmp_path: Path) -> None:
    files = {"it's a; id/go.mod": "module x\n", "it's a; id/a \"b.go": CODE}
    bench = bench_of(tmp_path, files, (0, "", report('a "b.go')))
    tried = await Gremlins().run(bench, [Target("it's a; id/a \"b.go", (4,))])
    folder = str(bench.repo / "it's a; id")
    assert shlex.split(bench.asked[0])[5] == folder
    assert shlex.split(bench.asked[1])[4] == folder
    assert [b.path for b in tried.bugs] == ["it's a; id/a \"b.go"]


async def test_a_generated_file_gets_no_bugs(tmp_path: Path) -> None:
    """A generator that has the line in a text of its own is not generated."""
    line = "// Code generated by protoc-gen-go. DO NOT EDIT.\n"
    files = ONE | {
        "svc/pb/a b,(1).pb.go": f"// +build x\n\n{line}{CODE}",
        "svc/gen/main.go": f"package main\n\nconst head = `\n{line}`\n",
    }
    mutations = json.loads(report())["files"]
    mutations += json.loads(report("pb/a b,(1).pb.go"))["files"]
    mutations += json.loads(report("gen/main.go"))["files"]
    bench = bench_of(tmp_path, files, (0, "", json.dumps({"files": mutations})))
    names = ("calc/b.go", "pb/a b,(1).pb.go", "gen/main.go")
    tried = await Gremlins().run(bench, [Target(f"svc/{n}", (4,)) for n in names])
    assert {b.path for b in tried.bugs} == {"svc/calc/b.go", "svc/gen/main.go"}
    # a comma would split the pattern
    assert bench.asked[1].endswith(" --exclude-files '^(pb/a.b..1..pb.go)$'")


async def test_only_generated_files_run_nothing(tmp_path: Path) -> None:
    files = {"go.mod": "module x\n", "a.go": f"// Code generated by x. DO NOT EDIT.\n{CODE}"}
    bench = bench_of(tmp_path, files)
    tried = await Gremlins().run(bench, [Target("a.go", (5,))])
    assert (tried.bugs, tried.complete, bench.asked) == ((), True, [])


OUT = "the build leaves the file out on this system"


async def test_a_file_that_is_not_built_was_not_tried(tmp_path: Path) -> None:
    """The tool gives NOT COVERED for `b_linux.go` on macOS, also when a test checks it."""
    files = ONE | {"svc/calc/b_linux.go": CODE}
    both = json.loads(report())["files"]
    both += json.loads(report("calc/b_linux.go", mutation("NOT COVERED")))["files"]
    bench = bench_of(tmp_path, files, (0, "", json.dumps({"files": both})))
    bench.left_out = ["svc/calc/b_linux.go"]
    targets = [Target(p, (4,)) for p in ("svc/calc/b.go", "svc/calc/b_linux.go")]
    tried = await Gremlins().run(bench, targets)
    assert [b.path for b in tried.bugs] == ["svc/calc/b.go"]
    assert (tried.not_tried, tried.note) == ({"svc/calc/b_linux.go": OUT}, "")


async def test_the_tool_does_not_run_when_no_file_is_built(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE)
    bench.left_out = ["svc/calc/b.go"]
    tried = await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])
    assert (tried.bugs, tried.not_tried) == ((), {"svc/calc/b.go": OUT})
    assert len(bench.asked) == 1


async def test_a_pipe_in_place_of_a_file_does_not_block(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"go.mod": "module x\n"}, (0, "", report("a.go")))
    os.mkfifo(bench.repo / "a.go")
    assert len((await Gremlins().run(bench, [Target("a.go", (4,))])).bugs) == 1


# -- the report


@pytest.mark.parametrize(
    ("status", "result"),
    [
        ("KILLED", "caught"),
        ("TIMED OUT", "caught"),
        ("LIVED", "not_caught"),
        ("NOT COVERED", "no_test"),
        ("NOT VIABLE", None),
        ("SKIPPED", None),
        ("RUNNABLE", None),
    ],
)
def test_the_result_of_each_status(status: str, result: str | None) -> None:
    bugs = read_report(report("b.go", mutation(status)), Path("svc"))
    assert bugs == ([Bug("svc/b.go", 4, BOUNDARY, result)] if result else [])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("kind", "change"),
    [
        ("CONDITIONALS_BOUNDARY", BOUNDARY),
        (
            "CONDITIONALS_NEGATION",
            "The comparison at column 7 was changed to its opposite (for example `==` to `!=`)",
        ),
        (
            "ARITHMETIC_BASE",
            "The arithmetic operator at column 7 was changed (for example `+` to `-`)",
        ),
        ("INCREMENT_DECREMENT", "At column 7, `++` was changed to `--`, or `--` to `++`"),
        ("INVERT_NEGATIVES", "The `-` at column 7 was changed to `+`"),
        # a `.gremlins.yaml` of the repo can turn on more types
        ("INVERT_LOGICAL", "The code at column 7 was changed"),
    ],
)
def test_the_words_for_each_change(kind: str, change: str) -> None:
    [bug] = read_report(report("b.go", mutation(kind=kind)), Path())
    assert bug.change == change


@pytest.mark.parametrize(
    "text",
    [
        "", "[]", "{}", '{"files": null}', '{"files": [1]}', '{"files": [{"file_name": "a.go"}]}',
        '{"files": [{"file_name": 1, "mutations": []}]}', "[" * 200_000,
        report("a.go", 1),
        report("a.go", {"status": "KILLED"}),
        report("a.go", mutation(line=None)),
        report("a.go", mutation(column=float("inf"))),
        report("a.go", mutation(status=[])),  # type: ignore[arg-type]
    ],
)  # fmt: skip
def test_a_text_of_another_form_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read_report(text, Path())
    assert (why.value.reason, why.value.text) == (
        "report", "the report of Gremlins cannot be read",
    )  # fmt: skip


async def test_a_value_outside_a_function_is_not_a_line_without_a_test(tmp_path: Path) -> None:
    """Go measures no coverage there, so the tool gives NOT COVERED also when a test checks it."""
    code = (
        "package calc\n\nconst wait = 5 * 60\n\nvar (\n\tsize = 4 * 1024\n)\n\n"
        "func F(n int) int {\n\treturn n + size\n}\n"
    )
    lines = (3, 6, 10)
    text = report("a.go", *(mutation("NOT COVERED", n) for n in lines))
    bench = bench_of(tmp_path, {"go.mod": "module x\n", "a.go": code}, (0, "", text))
    tried = await Gremlins().run(bench, [Target("a.go", lines)])
    assert [(b.line, b.result) for b in tried.bugs] == [(10, "no_test")]


@pytest.mark.parametrize("code", [0, 1])
async def test_the_report_counts_with_any_exit_code(tmp_path: Path, code: int) -> None:
    """A threshold in the `.gremlins.yaml` of the repo makes the exit code not 0."""
    bench = bench_of(tmp_path, ONE, (code, "", report()))
    assert len((await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])).bugs) == 1


async def test_a_module_with_no_place_for_a_bug_is_done(tmp_path: Path) -> None:
    """The tool writes no report then."""
    output = "Gathering coverage... done in 1s\n\nNo results to report."
    bench = bench_of(tmp_path, ONE, (0, output, ""))
    tried = await Gremlins().run(bench, [Target("svc/calc/b.go", (1,))])
    assert (tried.bugs, tried.not_tried) == ((), {})


# -- no result


RED = "ERROR: failed to gather coverage: impossible to executeCoverage coverage: exit status 1\n"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((1, RED, ""), "baseline", "the tests fail before a bug is planted"),
        ((1, "dial tcp: no such host", ""), "tool", "Gremlins did not start"),
        ((0, "", ""), "tool", "Gremlins did not start"),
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


async def test_tests_that_fail_in_a_copy_are_not_done(tmp_path: Path) -> None:
    """For example with `replace x => ../lib` or a `go.work`: the tool would say that the tests
    caught each bug."""
    bench = bench_of(tmp_path, ONE)
    bench.copies = [1]
    with pytest.raises(NotDone) as why:
        await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])
    assert (why.value.reason, why.value.text) == (
        "baseline", "the tests fail in a copy of the module",
    )  # fmt: skip


async def test_a_list_of_files_of_another_form_is_not_done(tmp_path: Path) -> None:
    """The tests of the agent can write it."""

    class Changed(FakeBench):
        def read(self, name: str) -> str:
            return "/a\t/b/x.go\n"

    bench = Changed(bench_of(tmp_path, ONE).repo, tmp_path / "out", [])
    with pytest.raises(NotDone) as why:
        await Gremlins().run(bench, [Target("svc/calc/b.go", (4,))])
    assert why.value.reason == "report"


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
    """The run of a module also walks through a module inside it, whose tests it does not run."""
    outer = {
        "files": [
            *json.loads(report("a.go"))["files"],
            *json.loads(report("tools/b.go", mutation("NOT COVERED")))["files"],
        ]
    }
    bench = bench_of(tmp_path, TWO, (0, "", json.dumps(outer)), (0, "", report("b.go")))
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
