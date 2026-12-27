"""The JavaScript and TypeScript adapter of the planted bugs (MERIDIAN-240): the packages, their
test runner, the config and the command of StrykerJS, and the read of its report. `npx` is not run,
the test plays it (`live/test_planted_bugs_live.py` runs it)."""

import asyncio
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from meridian.application.development import mutationreport
from meridian.application.development.plantedbugs import NotDone, Target, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.strykerjs import _LOG, StrykerJs

SOURCE = (
    "export const allowed = (amount: number, paid: number) => amount <= paid;\n"
    "export function note(n: number) {\n  console.log(n + 1);\n"
    '  return {\n    text: "n",\n  };\n}\n'
)


def mutant(
    status: str, replacement: str, start: tuple[int, int], end: tuple[int, int]
) -> dict[str, Any]:
    place = [{"line": line, "column": column} for line, column in (start, end)]
    return {
        "id": "1", "mutatorName": "X", "status": status, "replacement": replacement,
        "location": {"start": place[0], "end": place[1]},
    }  # fmt: skip


#: What StrykerJS 10.2.0 reported for SOURCE, without the fields that the adapter does not read.
MUTANTS = [
    mutant("NoCoverage", "{}", (2, 33), (7, 2)),
    mutant("NoCoverage", "n - 1", (3, 15), (3, 20)),
    mutant("NoCoverage", "{}", (4, 10), (6, 4)),
    mutant("Ignored", '""', (5, 11), (5, 14)),
    mutant("Killed", "true", (1, 58), (1, 72)),
    mutant("Survived", "amount < paid", (1, 58), (1, 72)),
]


def report(name: str = "src/a.ts", mutants: Sequence[object] = MUTANTS) -> str:
    file = {"language": "typescript", "source": SOURCE, "mutants": mutants}
    return json.dumps({"schemaVersion": "1.0", "files": {name: file}})


def read_report(text: str, package: Path) -> list[Bug]:
    """As the adapter reads it."""
    mutants = mutationreport.read_report(text, "StrykerJS", lambda name: str(package / name))
    return [m.bug for m in mutants if not _LOG.search(m.text)]


@dataclass
class FakeBench:
    """`npx` has an answer for each call: its exit code, its output and its report, or an error."""

    repo: Path
    out: Path
    npx: list[tuple[int, str, str] | Exception]
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = ""
    max_bugs: int = 1  # not for StrykerJS
    deadline: float = 1e9
    asked: list[tuple[str, float, bool]] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        self.asked.append((command, until, local_ports))
        answer = self.npx.pop(0)
        if isinstance(answer, Exception):
            raise answer
        code, output, text = answer
        if text:
            config = json.loads(Path(command.split()[-1]).read_text())
            Path(config["jsonReporter"]["fileName"]).write_text(text)
        return code, output

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]

    def config(self, n: int = 0) -> dict[str, Any]:
        config: dict[str, Any] = json.loads(Path(self.asked[n][0].split()[-1]).read_text())
        return config


def package(*dev: str) -> str:
    return json.dumps({"devDependencies": dict.fromkeys(dev, "catalog:")})


def installed(version: str) -> str:
    return json.dumps({"version": version})


VITEST = {
    "package.json": package("vitest"),
    "node_modules/vitest/package.json": installed("4.1.12"),
}


def bench_of(
    tmp_path: Path, files: dict[str, str], *npx: tuple[int, str, str] | Exception
) -> FakeBench:
    repo, out = tmp_path / "repo", tmp_path / "out"
    out.mkdir()
    repo.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    return FakeBench(repo, out, list(npx))


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        *((f"src/a.{x}", True) for x in ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")),
        *((f"src/a.d.{x}", False) for x in ("ts", "mts", "cts")),
        (".eslintrc.js", False),
        ("packages/a/.eslintrc.cjs", False),
        ("tsconfig.json", False),
        *((f"web/{x}", False) for x in ("next.config.ts", "eslint.config.mjs", "jest.setup.js")),
        ("src/button.stories.tsx", False),
        ("src/config.ts", True),
        ("src/my.config.d/setup.ts", True),  # only the name of the file counts
        *((f"src/{x}", True) for x in ("app.config.service.ts", "user.setup.component.ts")),
        ("a.py", False),
    ],
)
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert StrykerJs().takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes("src/a.tsx")] == ["javascript"]


# -- the package and its runner


@pytest.mark.parametrize(
    ("files", "folder", "runner"),
    [
        (VITEST, "", "vitest@4.1.12"),
        # the nearest package; the runner and its files are in one above it
        (VITEST | {"packages/a/package.json": "{}"}, "packages/a", "vitest@4.1.12"),
        (
            VITEST
            | {
                "packages/a/package.json": package("jest"),
                "packages/a/node_modules/jest/package.json": installed("30.0.0-beta.1"),
            },
            "packages/a",
            "jest@30.0.0-beta.1",
        ),
        (
            {
                "package.json": json.dumps({"dependencies": {"jest": "1", "vitest": "1"}}),
                "node_modules/vitest/package.json": installed("3.0.0"),
                "node_modules/jest/package.json": installed("30.0.0"),
            },
            "",
            "vitest@3.0.0",
        ),
    ],
)
async def test_the_command_runs_in_the_package_with_its_runner(
    tmp_path: Path, files: dict[str, str], folder: str, runner: str
) -> None:
    bench = bench_of(tmp_path, files, (0, "", report()))
    tried = await StrykerJs().run(bench, [Target("packages/a/src/a.ts", (1,))])

    name = runner.split("@")[0]
    [(command, until, local_ports)] = bench.asked
    config = command.split()[-1]
    assert command == (
        f"cd {bench.repo / folder} && npx --yes --package=@stryker-mutator/core@10.2.0"
        f" --package=@stryker-mutator/{name}-runner@10.2.0 --package={runner} stryker run {config}"
    )
    assert (until, local_ports) == (bench.deadline, True)
    assert Path(config).parent == bench.out
    root = f"{folder}/" if folder else ""
    assert {b.path for b in tried.bugs} == {f"{root}src/a.ts"}  # from the root of the clone


async def test_a_linked_runner_is_normal(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"package.json": package("vitest")}, (0, "", report()))
    store = tmp_path / "repo/node_modules/.pnpm/vitest"
    store.mkdir(parents=True)
    (store / "package.json").write_text(installed("4.1.12"))
    (tmp_path / "repo/node_modules/vitest").symlink_to(store)
    await StrykerJs().run(bench, [Target("a.ts", (1,))])
    assert "--package=vitest@4.1.12 " in bench.asked[0][0]


@pytest.mark.parametrize(
    "files",
    [
        {},
        {"package.json": "{"},
        {"package.json": '["vitest"]'},
        {"package.json": '{"devDependencies": ["vitest"]}'},
        {"package.json": package("mocha")},
        {"package.json": package("vitest")},  # not installed
        VITEST | {"package.json": package("mocha")},  # another package brought it
        VITEST | {"node_modules/vitest/package.json": installed("4.1.12; id")},
        VITEST | {"node_modules/vitest/package.json": installed("4.1.12\n")},
        VITEST | {"node_modules/vitest/package.json": '{"version": 4}'},
    ],
)
async def test_no_runner_is_not_done(tmp_path: Path, files: dict[str, str]) -> None:
    bench = bench_of(tmp_path, files)
    with pytest.raises(NotDone) as why:
        await StrykerJs().run(bench, [Target("src/a.ts", (1,))])
    assert (why.value.reason, why.value.text) == ("runner", "no vitest or jest")


async def test_a_pipe_in_place_of_a_file_does_not_block(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"package.json": package("vitest")})
    (tmp_path / "repo/node_modules/vitest").mkdir(parents=True)
    os.mkfifo(tmp_path / "repo/node_modules/vitest/package.json")
    with pytest.raises(NotDone):
        await asyncio.wait_for(StrykerJs().run(bench, [Target("a.ts", (1,))]), 5)


async def test_the_clone_is_the_top(tmp_path: Path) -> None:
    """A package.json above the clone is not read."""
    bench = bench_of(tmp_path, {"a.ts": ""})
    (tmp_path / "package.json").write_text(package("vitest"))
    (tmp_path / "node_modules/vitest").mkdir(parents=True)
    (tmp_path / "node_modules/vitest/package.json").write_text(installed("4.1.12"))
    with pytest.raises(NotDone):
        await StrykerJs().run(bench, [Target("a.ts", (1,))])


# -- the config


async def test_the_config(tmp_path: Path) -> None:
    """The lines of one path are joined, also when it comes twice; a path is no pattern."""
    bench = bench_of(tmp_path, VITEST | {"p/package.json": "{}"}, (0, "", report()))
    bench.deadline = asyncio.get_running_loop().time() + 400
    await StrykerJs().run(
        bench,
        [
            Target("p/src/app/[id]/page.tsx", (4, 12)),
            Target("p/src/(auth)/[...all]/a*?.ts", (7,)),
            Target("p/src/app/[id]/page.tsx", (2, 3, 5, 9)),
        ],
    )
    config = bench.config()
    assert config.pop("mutate") == [
        "src/app/[[]id[]]/page.tsx:2-5",
        "src/app/[[]id[]]/page.tsx:9-9",
        "src/app/[[]id[]]/page.tsx:12-12",
        "src/[(]auth[)]/[[]...all[]]/a[*][?].ts:7-7",
    ]
    report_file, temp = config.pop("jsonReporter")["fileName"], config.pop("tempDirName")
    assert Path(report_file).parent == Path(temp).parent == bench.out
    assert config == {
        "testRunner": "vitest",
        "plugins": ["@stryker-mutator/vitest-runner"],
        "reporters": ["json"],
        "inPlace": True,
        "disableTypeChecks": "**/*.{ts,tsx,mts,cts}",
        "coverageAnalysis": "perTest",
        "concurrency": 4,
        "dryRunTimeoutMinutes": 7,  # rounded up: the limit of the step comes first
        "allowConsoleColors": False,
        "mutator": {"excludedMutations": ["StringLiteral"]},
    }


# -- the report


def test_the_bugs_of_a_report() -> None:
    assert read_report(report("src/[id]/a.ts"), Path("p")) == [
        Bug(
            "p/src/[id]/a.ts",
            2,
            '`{ console.log(n + 1); return { text: "n", }; }` was changed to `{}`',
            "no_test",
        ),  # and no bug on the line of the log call
        Bug("p/src/[id]/a.ts", 4, '`{ text: "n", }` was changed to `{}`', "no_test"),
        Bug("p/src/[id]/a.ts", 1, "`amount <= paid` was changed to `true`", "caught"),
        Bug("p/src/[id]/a.ts", 1, "`amount <= paid` was changed to `amount < paid`", "not_caught"),
    ]


@pytest.mark.parametrize(
    ("status", "result"),
    [
        ("Killed", "caught"),
        ("Timeout", "caught"),
        ("Survived", "not_caught"),
        ("NoCoverage", "no_test"),
        ("CompileError", None),
        ("RuntimeError", None),
        ("Ignored", None),
        ("Pending", None),
    ],
)
def test_the_result_of_each_status(status: str, result: str | None) -> None:
    text = report(mutants=[mutant(status, "true", (1, 58), (1, 72))])
    assert [b.result for b in read_report(text, Path())] == ([result] if result else [])


def test_a_change_is_one_short_line() -> None:
    text = report(mutants=[mutant("Survived", "a\n  " + "b" * 200, (1, 1), (7, 2))])
    [bug] = read_report(text, Path())
    before, after = bug.change.split(" was changed to ")
    assert after == "`a " + "b" * 118 + "`"
    assert len(before) == 122
    assert "\n" not in before


@pytest.mark.parametrize(
    "text",
    [
        "", "[]", "{}", '{"files": []}', '{"files": {"a.ts": 1}}',
        report(mutants=[1]),
        report(mutants=[{"status": "Killed"}]),
        report(mutants=[{**MUTANTS[4], "replacement": 1}]),
        report(mutants=[mutant("Killed", "x", (99, 1), (99, 2))]),
    ],
)  # fmt: skip
def test_a_text_of_another_form_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read_report(text, Path())
    assert why.value.reason == "report"
    assert why.value.text == "the report of StrykerJS cannot be read"


# -- no result


RED = "ConfigError: There were failed tests in the initial test run.\n    at x\n"
UNCLEAR = "Error: Something went wrong in the initial test run\n"
JEST = {
    "package.json": package("jest"),
    "node_modules/jest/package.json": installed("30.5.2"),
}


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((1, RED, ""), "baseline", "the tests fail before a bug is planted"),
        ((1, UNCLEAR, ""), "baseline", "the tests fail before a bug is planted"),
        (
            (1, "ConfigError: No tests were executed. Stryker will exit prematurely.", ""),
            "no_tests",
            "no test file for the changed code",
        ),
        ((1, "npm error network", ""), "tool", "StrykerJS did not start"),
        ((1, "", report()), "tool", "StrykerJS did not start"),  # a report of the agent's test
        ((0, "", ""), "tool", "StrykerJS did not start"),
        ((0, "", "no JSON"), "report", "the report of StrykerJS cannot be read"),
        (TimeoutError(), "time", "the time limit"),
    ],
)
async def test_no_result_is_not_done(
    tmp_path: Path, answer: tuple[int, str, str] | Exception, reason: str, text: str
) -> None:
    with pytest.raises(NotDone) as why:
        await StrykerJs().run(bench_of(tmp_path, VITEST, answer), [Target("a.ts", (1,))])
    assert (why.value.reason, why.value.text) == (reason, text)


async def test_jest_runs_again_without_coverage(tmp_path: Path) -> None:
    """A test file with an environment of its own gives no coverage, and jest's runner then fails
    although the tests pass."""
    bench = bench_of(tmp_path, JEST, (1, UNCLEAR, ""), (0, "", report()))
    tried = await StrykerJs().run(bench, [Target("src/a.ts", (1,))])
    assert len(tried.bugs) == 4
    first, second = bench.config(0), bench.config(1)
    assert (first["coverageAnalysis"], second["coverageAnalysis"]) == ("perTest", "off")
    assert first["mutate"] == second["mutate"]
    assert [(until, ports) for _, until, ports in bench.asked] == [(bench.deadline, True)] * 2


@pytest.mark.parametrize(
    ("answers", "reason"),
    [
        ([(1, RED, "")], "baseline"),  # the tests are red: no second run
        ([(1, UNCLEAR, ""), (1, UNCLEAR, "")], "baseline"),
        ([(1, UNCLEAR, ""), (1, "npm error network", "")], "baseline"),
        ([(1, UNCLEAR, ""), TimeoutError()], "time"),
    ],
)
async def test_jest_with_no_result_is_not_done(
    tmp_path: Path, answers: list[tuple[int, str, str] | Exception], reason: str
) -> None:
    bench = bench_of(tmp_path, JEST, *answers)
    with pytest.raises(NotDone) as why:
        await StrykerJs().run(bench, [Target("a.ts", (1,))])
    assert (why.value.reason, bench.npx) == (reason, [])


TWO = VITEST | {"a/package.json": "{}", "b/package.json": "{}"}
TARGETS = [Target("a/src/a.ts", (1,)), Target("b/src/a.ts", (1,))]


async def test_each_package_has_its_run(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, TWO, (0, "", report()), (0, "", report()))
    tried = await StrykerJs().run(bench, TARGETS)
    assert {b.path for b in tried.bugs} == {"a/src/a.ts", "b/src/a.ts"}
    assert (tried.complete, tried.not_tried, tried.note) == (True, {}, "")


async def test_a_package_with_no_result_keeps_those_of_the_others(tmp_path: Path) -> None:
    """The note names it, and only its own files were not tried."""
    bench = bench_of(tmp_path, TWO, (1, RED, ""), (0, "", report()), TimeoutError())
    tried = await StrykerJs().run(bench, [*TARGETS, Target("a.ts", (1,))])
    assert {b.path for b in tried.bugs} == {"b/src/a.ts"}
    assert tried.not_tried == {
        "a/src/a.ts": "the tests fail before a bug is planted",
        "a.ts": "the time limit",
    }
    assert tried.note == (
        "StrykerJS gave no result for a (the tests fail before a bug is planted)"
        " and the root package (the time limit)."
    )
    assert (tried.complete, tried.stopped) == (True, "")


async def test_no_package_with_a_result_is_not_done(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, TWO, (1, RED, ""), TimeoutError())
    with pytest.raises(NotDone) as why:
        await StrykerJs().run(bench, TARGETS)
    assert why.value.reason == "baseline"  # the first
