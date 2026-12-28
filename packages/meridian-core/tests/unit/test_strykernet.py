"""The C# adapter of the planted bugs (MERIDIAN-275): the config and the commands of Stryker.NET, and
the read of its report. `dotnet` is not run, the test plays it (`live/test_planted_bugs_live.py`
runs it)."""

import asyncio
import json
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from meridian.application.development.plantedbugs import NotDone, Target, Tried, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.strykernet import StrykerNet

PRICE = (
    "public static class Price {\n    public static int Off(int total) {\n"
    "        if (total > 100) {\n            return total - 10;\n        }\n        return total;\n"
    "    }\n    public static int Unrun(int n) {\n        return n + 1;\n    }\n}\n"
)
SHOP, PATH = "src/Shop/Shop.csproj", "src/Shop/Price.cs"
SLNX = (
    '<Solution><Project Path="src/Shop/Shop.csproj" /><Project Path="src/Api/Api.csproj" />'
    '<Project Path="tests/Shop.Tests/Shop.Tests.csproj" /></Solution>\n'
)
FILES = {
    "App.slnx": SLNX, SHOP: "", PATH: PRICE, "src/Api/Api.csproj": "", "src/Api/Api.cs": PRICE,
    "tests/Shop.Tests/Shop.Tests.csproj": "",
}  # fmt: skip


def mutant(
    status: str, line: int, columns: tuple[int, int], replacement: str, *,
    static: bool = False, end: int = 0,
) -> dict[str, Any]:  # fmt: skip
    return {
        "id": "1", "mutatorName": "X", "replacement": replacement, "status": status, "static": static,
        "location": {
            "start": {"line": line, "column": columns[0]}, "end": {"line": end or line, "column": columns[1]},
        },
    }  # fmt: skip


#: What Stryker.NET 5.2.0 reported for PRICE, without the fields that the adapter does not read.
MUTANTS = [
    mutant("Ignored", 2, (38, 39), "{}"),
    mutant("Killed", 3, (13, 24), "total < 100"),
    mutant("Survived", 3, (13, 24), "total >= 100"),
    mutant("Killed", 4, (20, 30), "total + 10"),
    mutant("NoCoverage", 9, (16, 21), "n - 1"),
]
BUGS = (
    Bug(PATH, 3, "`total > 100` was changed to `total < 100`", "caught"),
    Bug(PATH, 3, "`total > 100` was changed to `total >= 100`", "not_caught"),
    Bug(PATH, 4, "`total - 10` was changed to `total + 10`", "caught"),
    Bug(PATH, 9, "`n + 1` was changed to `n - 1`", "no_test"),
)
START = "Version: 5.2.0\n\n[16:46:34 INF] Analysis starting.\n"
FAILED = f"{START}Stryker.NET failed to mutate your project. For more information see the logs \nbelow:\n"


@dataclass
class FakeBench:
    """`tool` has an answer for each first run of Stryker.NET: its exit code, its output and the files
    of its report, or an error. `again`: the answer of the second run of a project, or None when it
    says the same. `mtp`: what MSBuild says about the test projects."""

    repo: Path
    out: Path
    tool: list[tuple[int, str, dict[str, object] | str | None] | Exception]
    mtp: bool = False
    again: tuple[int, str, dict[str, object] | str | None] | Exception | None = None
    last: tuple[int, str, dict[str, object] | str | None] | Exception | None = None
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = ""
    max_bugs: int = 1  # not for Stryker.NET
    deadline: float = 1e9
    asked: list[tuple[str, float, bool]] = field(default_factory=list)
    configs: list[dict[str, Any]] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        self.asked.append((command, until, local_ports))
        if "dotnet-stryker" not in command:
            return (0 if self.mtp else 1), ""
        words = shlex.split(command)
        config = json.loads(Path(words[words.index("-f") + 1]).read_text())
        self.configs.append(config["stryker-config"])
        # as the tool: it keeps the DLL of the build, and does not take the copy away
        for dll in self.repo.rglob("bin/Shop.dll"):
            dll.rename(f"{dll}.stryker-unchanged")
            dll.write_text("with bugs")
        if config["stryker-config"]["coverage-analysis"] == "off":
            answer = self.again or self.last
        else:
            answer = self.last = self.tool.pop(0)
        assert answer
        if isinstance(answer, Exception):
            raise answer
        code, output, files = answer
        Path(words[words.index(">") + 1]).write_text(output)
        if files is not None:
            report = Path(words[words.index("-O") + 1], "reports/mutation-report.json")
            report.parent.mkdir(parents=True)
            text = files if isinstance(files, str) else json.dumps({"files": files})
            report.write_text(text)
        return code, "the end of the output"

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]


def bench_of(
    tmp_path: Path,
    files: dict[str, str],
    *tool: tuple[int, str, dict[str, object] | str | None] | Exception,
    mtp: bool = False,
    again: tuple[int, str, dict[str, object] | str | None] | Exception | None = None,
) -> FakeBench:
    repo, out = tmp_path / "repo", tmp_path / "out"
    repo.mkdir()
    out.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(text.encode())
    return FakeBench(repo.resolve(), out, list(tool), mtp, again)


def file(mutants: Sequence[object] = MUTANTS, source: str = PRICE) -> dict[str, object]:
    return {"language": "cs", "source": source, "mutants": mutants}


def good(tmp_path: Path, path: str = PATH) -> tuple[int, str, dict[str, object]]:
    repo = (tmp_path / "repo").resolve()
    return (
        0,
        f"{START}[16:54:50 INF] The final mutation score is 60.00 %\n",
        {f"{repo}/{path}": file()},
    )


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/Shop/Price.cs", True),
        ("Program.cs", True),
        ("src/Shop/Designer.cs", True),
        ("src/Shop/Form1.Designer.cs", False),
        ("src/Shop/Api.g.cs", False),
        ("src/Shop/Migrations/20260101_Init.cs", False),
        ("src/Shop/obj/Debug/A.cs", False),
        ("src/Shop/Index.cshtml", False),
        ("src/Shop/Shop.csproj", False),
        ("a.js", False),
    ],
)
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert StrykerNet().takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes(PATH)] == ["csharp"]


# -- the run


@pytest.mark.parametrize("mtp", [False, True])
async def test_the_run_of_a_project_in_a_solution(tmp_path: Path, mtp: bool) -> None:
    """The settings are only those of the step: a config of the repo has no effect."""
    bench = bench_of(tmp_path, FILES, good(tmp_path), mtp=mtp)
    tried = await StrykerNet().run(bench, [Target(PATH, (9,)), Target(PATH, (3, 4))])

    assert tried == Tried(BUGS)
    (ask, *_), (command, until, local_ports) = bench.asked[:2]
    assert "dotnet restore" in ask and "App.slnx" in ask
    assert "-getProperty:IsTestingPlatformApplication" in ask
    assert "tests/Shop.Tests/Shop.Tests.csproj" in ask
    assert command.startswith(
        f"cd {bench.repo} && dotnet tool exec dotnet-stryker@5.2.0 --yes -- -f {bench.out}/"
    )
    assert (until, local_ports) == (bench.deadline, True)
    assert bench.configs[0] == (
        {
            "solution": f"{bench.repo}/App.slnx",
            "project": f"{bench.repo}/{SHOP}",
            # characters: the lines 3 and 4, and the line 9
            "mutate": [f"{bench.repo}/{PATH}{{67..125}}{{200..222}}"],
            "test-runner": "mtp" if mtp else "vstest",
            "coverage-analysis": "perTestInIsolation" if mtp else "perTest",
            "disable-mix-mutants": True,
            "reporters": ["json"],
            "concurrency": 1,
            "break-on-initial-test-failure": True,
            "ignore-mutations": ["string"],
            "ignore-methods": ["*logger.*", "_log.*", "log.*", "Console.Write*"],
        }
    )


async def test_a_repo_with_no_solution(tmp_path: Path) -> None:
    """Stryker.NET finds in all projects the test projects that refer to the one of the file."""
    files = {k: v for k, v in FILES.items() if k != "App.slnx"}
    bench = bench_of(tmp_path, files, good(tmp_path))
    assert (await StrykerNet().run(bench, [Target(PATH, (3,))])).bugs == BUGS
    config = bench.configs[0]
    assert "solution" not in config
    assert config["test-projects"] == [
        f"{bench.repo}/{x}"
        for x in ("src/Api/Api.csproj", SHOP, "tests/Shop.Tests/Shop.Tests.csproj")
    ]
    assert bench.asked[1][0].startswith(f"cd {bench.repo}/src/Shop && ")


async def test_each_project_has_its_run_and_the_solution_is_asked_once(tmp_path: Path) -> None:
    api = "src/Api/Api.cs"
    red = (1, f"{FAILED}Initial testrun has failing tests.\nPriceTests.Bad\n", None)
    bench = bench_of(tmp_path, FILES, red, good(tmp_path, api))
    tried = await StrykerNet().run(bench, [Target(PATH, (3,)), Target(api, (3,))])
    assert {b.path for b in tried.bugs} == {api}
    assert tried.not_tried == {PATH: "the tests fail before a bug is planted"}
    assert tried.note == (
        f"Stryker.NET gave no result for {SHOP} (the tests fail before a bug is planted)."
    )
    assert ["stryker" in x[0] for x in bench.asked] == [False, True, True, True]
    assert [c["project"] for c in bench.configs[:2]] == [
        f"{bench.repo}/{x}" for x in (SHOP, "src/Api/Api.csproj")
    ]


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("\ufeffa;\r\nb;\r\nc;\r\n", "{4..8}"),  # the mark at the start is no character
        ('"\U0001f600é";\nb;\nc;', "{7..10}"),  # UTF-16, as .NET counts
        ("a;\nb;", "{3..6}"),
    ],
)
async def test_a_range_is_in_the_characters_of_dotnet(tmp_path: Path, text: str, span: str) -> None:
    bench = bench_of(tmp_path, FILES | {PATH: text}, rates(tmp_path))
    await StrykerNet().run(bench, [Target(PATH, (2,))])
    assert bench.configs[0]["mutate"] == [f"{bench.repo}/{PATH}{span}"]


async def test_the_dll_of_the_build_comes_back(tmp_path: Path) -> None:
    """Stryker.NET leaves its copy, and after the time limit also the DLL with the bugs."""
    dll = "tests/Shop.Tests/bin/Shop.dll"
    bench = bench_of(tmp_path, FILES | {dll: "good"}, good(tmp_path), TimeoutError())
    for limit in (False, True):
        if limit:
            with pytest.raises(NotDone):
                await StrykerNet().run(bench, [Target(PATH, (3,))])
        else:
            await StrykerNet().run(bench, [Target(PATH, (3,))])
        assert (bench.repo / dll).read_text() == "good"
        assert not list(bench.repo.rglob("*.stryker-unchanged"))
        bench.out = tmp_path / "out2"
        bench.out.mkdir(exist_ok=True)


# -- the tests of a bug

#: As in the review: code that runs once, and calls with `ConfigureAwait`.
RATES = """public static class Price {
    private static readonly Lazy<Dictionary<int, int>> Table = new(() => Load());
    private static Dictionary<int, int> Load() {
        var t = new Dictionary<int, int>();
        t[1] = 3 * 4;
        return t;
    }
    public static async Task<int> Slow(int n) {
        await Task.Delay(1)
            .ConfigureAwait(false);
        var a = await Add(n + 1).ConfigureAwait(continueOnCapturedContext: false);
        await Fill(false).ConfigureAwait(false);
        return a;
    }
}
"""


def rates(tmp_path: Path, *mutants: object) -> tuple[int, str, dict[str, object]]:
    return 0, START, {f"{(tmp_path / 'repo').resolve()}/{PATH}": file(mutants, RATES)}


async def test_all_tests_run_for_a_bug_that_the_first_run_did_not_catch(tmp_path: Path) -> None:
    """The first run ties code that runs once only to the first test that starts it, and to no test
    when that one is skipped (line 6)."""
    table, killed = (5, (16, 21), "3 / 4"), mutant("Killed", 11, (27, 32), "n - 1")
    fixture = 6, (9, 18), "return null;"
    delay, unrun = (9, (9, 36), ";"), (13, (9, 18), "return 0;")
    first = rates(
        tmp_path, mutant("Survived", *table), killed, mutant("Survived", *delay, end=10),
        mutant("NoCoverage", *unrun), mutant("NoCoverage", *fixture),
    )  # fmt: skip
    again = rates(
        tmp_path, mutant("Killed", *table), mutant("Survived", *delay, end=10),
        mutant("Survived", *unrun), mutant("Killed", *fixture),
    )  # fmt: skip
    bench = bench_of(tmp_path, FILES | {PATH: RATES}, first, again=again)
    tried = await StrykerNet().run(bench, [Target(PATH, tuple(range(1, 15)))])
    assert [(b.line, b.result) for b in tried.bugs] == [
        (5, "caught"), (11, "caught"), (9, "not_caught"), (13, "no_test"), (6, "caught"),
    ]  # fmt: skip
    one, two = bench.configs
    starts = [0, *(i + 1 for i, c in enumerate(RATES) if c == "\n")]
    spans = "".join(f"{{{starts[a - 1]}..{starts[b]}}}" for a, b in ((5, 6), (9, 10), (13, 13)))
    assert two == one | {
        "coverage-analysis": "off", "mutate": [f"{bench.repo}/{PATH}{spans}"],
    }  # fmt: skip


@pytest.mark.parametrize("mtp", [False, True])
async def test_there_is_no_second_run_without_need(tmp_path: Path, mtp: bool) -> None:
    status = "Survived" if mtp else "Killed"
    one = rates(tmp_path, mutant(status, 5, (16, 21), "3 / 4"))
    bench = bench_of(tmp_path, FILES | {PATH: RATES}, one, mtp=mtp)
    assert len((await StrykerNet().run(bench, [Target(PATH, (5,))])).bugs) == 1
    assert len(bench.configs) == 1


@pytest.mark.parametrize(
    ("again", "reason"),
    [
        (TimeoutError(), "time"),
        ((1, f"{FAILED}Initial testrun has failing tests.\n", None), "baseline"),
        ((0, START, {}), "report"),  # it does not have the bug
    ],
)
async def test_no_finding_is_left_without_the_second_run(
    tmp_path: Path, again: tuple[int, str, dict[str, object] | None] | Exception, reason: str
) -> None:
    bench = bench_of(tmp_path, FILES, good(tmp_path), again=again)
    with pytest.raises(NotDone) as why:
        await StrykerNet().run(bench, [Target(PATH, (3,))])
    assert why.value.reason == reason


async def test_a_bug_in_a_static_value_makes_the_result_of_mtp_false(tmp_path: Path) -> None:
    """One test process stays for all bugs: after `5 - 5`, the tests of the later bugs fail."""
    source = "public static class Price {\n    public static readonly int Max = 5 + 5;\n}\n"
    path = f"{(tmp_path / 'repo').resolve()}/{PATH}"

    def answer(status: str) -> tuple[int, str, dict[str, object]]:
        return 0, START, {path: file([mutant(status, 2, (38, 43), "5 - 5", static=True)], source)}

    for status, mtp, done in (
        ("Killed", True, False), ("Survived", True, False), ("Ignored", True, True),
        ("Killed", False, True),
    ):  # fmt: skip
        folder = tmp_path / f"{status}{mtp}"
        folder.mkdir()
        bench = bench_of(folder, FILES | {PATH: source}, answer(status), mtp=mtp)
        if done:
            await StrykerNet().run(bench, [Target(PATH, (2,))])
            continue
        with pytest.raises(NotDone) as why:
            await StrykerNet().run(bench, [Target(PATH, (2,))])
        assert (why.value.reason, why.value.text) == (
            "runner",
            "a bug in a static value makes the results of Microsoft.Testing.Platform false",
        )


async def test_the_boolean_of_configure_await_gets_no_bug(tmp_path: Path) -> None:
    """No usual test can see it. The other bugs in the call stay."""
    one = rates(
        tmp_path, mutant("Survived", 10, (29, 34), "true"), mutant("Killed", 11, (27, 32), "n - 1"),
        mutant("Survived", 11, (76, 81), "true"), mutant("Killed", 12, (20, 25), "true"),
        mutant("Survived", 12, (42, 47), "true"),
    )  # fmt: skip
    bench = bench_of(tmp_path, FILES | {PATH: RATES}, one)
    tried = await StrykerNet().run(bench, [Target(PATH, (10, 11, 12))])
    assert [(b.line, b.change) for b in tried.bugs] == [
        (11, "`n + 1` was changed to `n - 1`"), (12, "`false` was changed to `true`"),
    ]  # fmt: skip
    assert len(bench.configs) == 1


# -- files with no bugs


@pytest.mark.parametrize(
    "head",
    [
        "// <auto-generated/>\n",
        "\ufeff//------\r\n// <auto-generated>\r\n//  by a tool\r\n// </auto-generated>\r\n",
        "#nullable enable\n/* <autogenerated /> */\n",
    ],
)
async def test_a_generated_file_gets_no_bugs_and_a_note(tmp_path: Path, head: str) -> None:
    bench = bench_of(tmp_path, FILES | {PATH: head + PRICE}, good(tmp_path, "src/Api/Api.cs"))
    targets = [Target(PATH, (3,)), Target("src/Api/Api.cs", (3,))]
    why = "the file says that it is generated"
    note = f"Stryker.NET planted no bug in {PATH}: {why}."
    tried = await StrykerNet().run(bench, targets)
    assert {b.path for b in tried.bugs} == {"src/Api/Api.cs"}
    assert (tried.note, tried.not_tried) == (note, {PATH: why})
    # with no other file, nothing runs
    assert await StrykerNet().run(bench, targets[:1]) == Tried((), note=note, not_tried={PATH: why})
    assert len(bench.configs) == 2


async def test_the_mark_of_a_generated_file_counts_only_before_the_code(tmp_path: Path) -> None:
    bench = bench_of(
        tmp_path, FILES | {PATH: PRICE + "// writes <auto-generated>\n"}, good(tmp_path)
    )
    assert (await StrykerNet().run(bench, [Target(PATH, (3,))])).bugs == BUGS


async def test_a_file_of_two_projects_has_a_plain_path(tmp_path: Path) -> None:
    """The report has `src/Shop/../../shared/Money.cs` for a linked file."""
    repo = (tmp_path / "repo").resolve()
    code, text, _ = good(tmp_path)
    linked = {f"{repo}/src/Shop/../../src/Shop/Price.cs": file()}
    bench = bench_of(tmp_path, FILES, (code, text, linked))
    assert (await StrykerNet().run(bench, [Target(PATH, (3,))])).bugs == BUGS


# -- no result


CAPTURE = (
    "[16:55:14 ERR] It looks like the test coverage capture failed. Disable coverage based"
    " optimisation.\n"
)
ALONE = "[16:47:57 INF] Project Shop.csproj overall analysis failed hence can't be mutated.\n"
NO_ANALYSIS = "Failed to analyze project builds. Stryker cannot continue.\n"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        (
            (
                1,
                f"{FAILED}Initial testrun has failing tests.\nPriceTests.Bad\n" + "at x\n" * 99,
                None,
            ),
            "baseline",
            "the tests fail before a bug is planted",
        ),
        (
            (1, f"{FAILED}Initial test run could not be completed.\n", None),
            "baseline",
            "the tests fail before a bug is planted",
        ),
        # all bugs of this report are false: no test was tied to a bug
        (
            (0, START + CAPTURE, {"x": file()}),
            "no_tests",
            "Stryker.NET saw no test that runs code of the project",
        ),
        (
            (
                1,
                f"{FAILED}No test result reported. Make sure your test project contains tests\n",
                None,
            ),
            "no_tests",
            "no test file for the changed code",
        ),
        (
            (1, START + ALONE + FAILED + NO_ANALYSIS, None),
            "no_tests",
            "no test project refers to the project",
        ),
        (
            (
                1,
                f"{START}Analysis of project Shop.csproj failed for frameworks net8.0.\n{NO_ANALYSIS}",
                None,
            ),
            "tool",
            "Stryker.NET stopped on an error",
        ),
        (
            (1, f"{FAILED}Test discovery failed for assembly \n'/x/Shop.Tests.dll'.\n", None),
            "runner",
            "Stryker.NET cannot start the tests",
        ),
        (
            (
                1,
                f"{START}[1 ERR] Initial build failed. Command was [dotnet build App.slnx]\n",
                None,
            ),
            "tool",
            "the C# code does not build",
        ),
        (
            (155, "The command could not be loaded, possibly because:\n", None),
            "tool",
            "Stryker.NET did not start, it needs the .NET SDK 10",
        ),
        ((1, START, None), "tool", "Stryker.NET stopped on an error"),
        ((0, START, None), "report", "the tool gave no report"),
        ((0, START, "no JSON"), "report", "the report of Stryker.NET cannot be read"),
        (TimeoutError(), "time", "the time limit"),
    ],
)
async def test_no_result_is_not_done(
    tmp_path: Path,
    answer: tuple[int, str, dict[str, object] | str | None] | Exception,
    reason: str,
    text: str,
) -> None:
    with pytest.raises(NotDone) as why:
        await StrykerNet().run(bench_of(tmp_path, FILES, answer), [Target(PATH, (3,))])
    assert (why.value.reason, why.value.text) == (reason, text)


async def test_a_file_with_no_project_is_not_done(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, FILES | {"shared/Money.cs": PRICE}, good(tmp_path))
    tried = await StrykerNet().run(bench, [Target("shared/Money.cs", (3,)), Target(PATH, (3,))])
    assert tried.bugs == BUGS
    assert tried.not_tried == {"shared/Money.cs": "no C# project for the file"}
    assert tried.note == "Stryker.NET gave no result for shared (no C# project for the file)."


async def test_a_link_is_not_read(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, FILES, good(tmp_path))
    (bench.repo / "src/Shop/Link.cs").symlink_to("Price.cs")
    link = Target("src/Shop/Link.cs", (1,))
    assert (await StrykerNet().run(bench, [link, Target(PATH, (3,))])).bugs == BUGS
    assert len(bench.configs[0]["mutate"]) == 1
    assert (await StrykerNet().run(bench, [link])).bugs == ()


async def test_the_time_limit_stops_the_question_for_the_runner(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, FILES)

    async def late(command: str, until: float, *, local_ports: bool = False) -> tuple[int, str]:
        await asyncio.sleep(0)
        raise TimeoutError

    bench.shell = late  # type: ignore[method-assign]
    with pytest.raises(NotDone) as why:
        await StrykerNet().run(bench, [Target(PATH, (3,))])
    assert why.value.reason == "time"
