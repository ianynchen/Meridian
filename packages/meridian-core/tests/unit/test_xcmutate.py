"""The Swift adapter of the planted bugs (MERIDIAN-279): the packages, the commands and the read of
the report of xcmutate. The tool is not run, the test plays it (`live/test_planted_bugs_live.py`
runs it)."""

import json
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from meridian.application.development.plantedbugs import NotDone, Target, Tried, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.xcmutate import Xcmutate, read_report

#: What the tool wrote for a real package, when the time limit came after nine bugs.
RECORDED = (Path(__file__).parent / "data/xcmutate-0.22.0.json").read_text()
MIX, PRICE, GEN = (f"Sources/Shop/{name}.swift" for name in ("Mix", "Price", "Gen"))
TIME = "the time limit"
FILE = "Sources/Shop/Price.swift"
CHANGE = "`n > 100` was changed to `n >= 100`"
ONE = {"Package.swift": "", FILE: "x"}


def result(
    status: object = "Survived", first: object = 2, last: object = 2, original: object = ">",
    replacement: object = ">=", file: object = FILE, decl: str = "off(_:)",
    expressions: tuple[object, object] = ("n > 100", "n >= 100"),
) -> dict[str, Any]:  # fmt: skip
    return {"status": status, "mutant": {
        "file": file, "enclosingDecl": decl, "regionLines": {"start": first, "end": last},
        "original": original, "replacement": replacement,
        "originalExpression": expressions[0], "mutatedExpression": expressions[1],
    }}  # fmt: skip


def ignored(reason: object, line: object, file: object = FILE) -> dict[str, Any]:
    return {"file": file, "reason": reason, "start": {"line": line, "column": 1}}


def report(*results: object, **more: object) -> str:
    return json.dumps(
        {
            "interrupted": False, "pendingKeys": [], "ignored": [], "skippedFiles": {},
            "excluded": {"counts": {}, "files": []}, "results": list(results or [result()]),
        } | more
    )  # fmt: skip


def read(text: str, *lines: int) -> Tried:
    return read_report(text, {FILE: set(lines or range(1, 10))})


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
    max_bugs: int = 1  # not for xcmutate
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)
    download: int = 0  # the exit code
    downloads: list[str] = field(default_factory=list)
    #: The targets of each package that is asked, as (path, sources, type); None: Swift gives no answer.
    targets: Sequence[tuple[str, Sequence[str], str]] | str | None = None
    described: list[str] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        assert (until, local_ports, sockets) == (self.deadline, False, None)
        if "curl" in command:
            self.downloads.append(command)
            return self.download, ""
        if " describe " in command:
            self.described.append(command)
            words, targets = shlex.split(command), self.targets
            if targets is None:
                return 1, ""
            if not isinstance(targets, str):
                keys = ("path", "sources", "type")
                targets = json.dumps(
                    {"targets": [dict(zip(keys, t, strict=True)) for t in targets]}
                )
            Path(words[words.index(">") + 1]).write_text(targets)
            return 0, ""
        self.asked.append(command)
        answer = self.tool.pop(0)
        if isinstance(answer, Exception):
            raise answer
        code, output, text = answer
        words = shlex.split(command)
        Path(words[words.index(">") + 1]).write_text(output)
        if text:
            Path(words[words.index("--report") + 1].removeprefix("json:")).write_text(text)
        return code, ""

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]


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


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.platform", "darwin")


async def why_not(bench: FakeBench, path: str = FILE) -> tuple[str, str]:
    with pytest.raises(NotDone) as why:
        await Xcmutate().run(bench, [Target(path, (2,))])
    return why.value.reason, why.value.text


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (FILE, True), ("a.swift", True), ("Pods.swift", True), ("MyPackage.swift", True),
        ("Package.swift", False), ("lib/Package.swift", False),
        ("lib/Package@swift-5.9.swift", False), ("Pods/X/a.swift", False),
        ("ios/Carthage/Checkouts/a.swift", False), ("a.m", False),
    ],
)  # fmt: skip
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert Xcmutate().takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes(FILE)] == ["swift"]


# -- the commands


async def test_the_tool_runs_in_the_package_on_the_change(tmp_path: Path) -> None:
    path = "my libs/shop/Sources/Shop/Price.swift"
    bench = bench_of(
        tmp_path, {"Package.swift": "", "my libs/shop/Package.swift": "", path: "x"},
        (0, "", report(result(file=path))),
    )  # fmt: skip
    found = await Xcmutate().run(bench, [Target(path, (2,)), Target(path, (3,))])

    assert found == Tried((Bug(path, 2, CHANGE, "not_caught"),))
    name, out = "xcmutate-0.22.0-macos-universal", bench.out
    [download] = bench.downloads
    assert download == (
        f"cd {out} && curl -fsSL -o {name}.tar.gz"
        f" https://github.com/RyoHirota68/xcmutate/releases/download/v0.22.0/{name}.tar.gz"
        " && echo 'c74855f375dd5ea0be1098f40f919f2bde87f55b61255927dae363d49d80154a "
        f" {name}.tar.gz' | shasum -a 256 -c && tar xzf {name}.tar.gz"
    )
    [command] = bench.asked
    assert re.sub(r"--time-limit \d+s", "--time-limit Ns", command) == (
        f"cd '{bench.repo}/my libs/shop' && env -u SWIFTPM_BUILD_DIR NSUnbufferedIO=YES {out}/{name}/xcmutate run"
        f" --runner swiftpm --package . --since abc123 --config {out}/config-0.yml"
        f" --accepted {out}/accepted-0.json --work-dir {out}/work-0"
        f" --enable-operator arithmetic --time-limit Ns --report json:{out}/report-0.json"
        " --build-arg=--disable-sandbox --test-arg=--disable-sandbox"
        f" > {out}/log-0.txt 2>&1"
    )
    assert (out / "config-0.yml").read_text() == "aridCalls: [logger, Logger]\n"


async def test_a_package_leaves_the_packages_below_it_to_their_own_run(tmp_path: Path) -> None:
    files = {"Package.swift": "", "a.swift": "", "libs/m/Package.swift": "", "libs/m/b.swift": ""}
    bench = bench_of(
        tmp_path, files,
        (0, "", report(result(file="a.swift"), result(file="libs/m/b.swift"))),
        (0, "", report(result(file="libs/m/b.swift"))),
    )  # fmt: skip
    found = await Xcmutate().run(bench, [Target("a.swift", (2,)), Target("libs/m/b.swift", (2,))])
    assert [b.path for b in found.bugs] == ["a.swift", "libs/m/b.swift"]
    assert ["--exclude 'libs/m/**'" in c for c in bench.asked] == [True, False]


async def test_a_package_that_fails_does_not_hide_the_other(tmp_path: Path) -> None:
    files = {"a/Package.swift": "", "a/x.swift": "", "b/Package.swift": "", "b/x.swift": ""}
    bench = bench_of(
        tmp_path, files, (2, "xcmutate: stopped: [build] no", ""),
        (0, "", report(result(file="b/x.swift"))),
    )  # fmt: skip
    targets = [Target(p, (2,)) for p in ("a/x.swift", "b/x.swift", "App/x.swift")]
    found = await Xcmutate().run(bench, targets)
    build, none = (
        "Swift cannot build the package with `swift build`",
        "no Swift package for the file",
    )
    assert found == Tried(
        (Bug("b/x.swift", 2, CHANGE, "not_caught"),),
        note=f"xcmutate gave no result for a ({build}) and the root package ({none}).",
        not_tried={"a/x.swift": build, "App/x.swift": none},
    )


# -- the targets of the package


OUTSIDE = "the file is in no target of the package"
PLUGIN, SNIPPET = (f"no test can run a {kind} of the package" for kind in ("plugin", "snippet"))


async def test_a_file_in_no_target_gets_no_bugs(tmp_path: Path) -> None:
    """The tool would say "no test runs it" about code that is not in the build."""
    names = ("My Libs/B b/x y/In.swift", "Sources/A/Out.swift", "Plugins/P/p.swift", "Snippets/s.swift",
             "Mac/m.swift")  # fmt: skip
    inside, outside, plugin, snippet, macro = (f"my libs/{name}" for name in names)
    files = {
        "my libs/Package.swift": "",
        **dict.fromkeys((inside, outside, plugin, snippet, macro), "x"),
    }
    results = [result("NotReached", file=f) for f in (inside, outside, plugin, snippet, macro)]
    bench = bench_of(tmp_path, files, (0, "", report(*results)))
    bench.targets = [
        ("My Libs/B b", ["One.swift", "x y/In.swift"], "library"), ("Sources/A", [], "library"),
        ("Plugins/P", ["p.swift"], "plugin"), ("Snippets", ["s.swift"], "snippet"),
        ("Mac", ["m.swift"], "macro"),
    ]  # fmt: skip
    found = await Xcmutate().run(
        bench, [Target(f, (2,)) for f in (inside, outside, plugin, snippet, macro)]
    )

    assert [b.path for b in found.bugs] == [inside, macro]
    assert found.not_tried == {outside: OUTSIDE, plugin: PLUGIN, snippet: SNIPPET}
    assert found.note == (
        f"xcmutate planted no bug in {outside}: {OUTSIDE}."
        f" xcmutate planted no bug in {plugin}: {PLUGIN}."
        f" xcmutate planted no bug in {snippet}: {SNIPPET}."
    )
    out = bench.out
    [command] = bench.described
    assert command == (
        f"cd '{bench.repo}/my libs' && env -u SWIFTPM_BUILD_DIR swift package --disable-sandbox"
        f" --scratch-path {out}/describe-0 describe --type json > {out}/package-0.json 2> /dev/null"
    )


async def test_a_package_with_no_changed_file_in_a_target_starts_no_tool(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE)
    bench.targets = [("Sources/Shop", ["Other.swift"], "library")]
    found = await Xcmutate().run(bench, [Target(FILE, (2,))])
    note = f"xcmutate planted no bug in {FILE}: {OUTSIDE}."
    assert found == Tried((), note=note, not_tried={FILE: OUTSIDE})
    assert (bench.downloads, bench.asked) == ([], [])


async def test_a_target_whose_folder_is_a_link(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"Package.swift": "", "Shared/a.swift": "x"},
                     (0, "", report(result(file="Shared/a.swift"))))  # fmt: skip
    (bench.repo / "Sources").mkdir()
    (bench.repo / "Sources/A").symlink_to("../Shared")
    bench.targets = [("Sources/A", ["a.swift"], "library")]
    assert len((await Xcmutate().run(bench, [Target("Shared/a.swift", (2,))])).bugs) == 1


@pytest.mark.parametrize("order", [("library", "plugin"), ("plugin", "library")])
async def test_a_file_that_a_library_and_a_plugin_share(
    tmp_path: Path, order: tuple[str, str]
) -> None:
    """The tests run it through the library, in whatever order Swift gives the targets."""
    bench = bench_of(tmp_path, {"Package.swift": "", "Shared/s.swift": "x"},
                     (0, "", report(result(file="Shared/s.swift"))))  # fmt: skip
    for kind in order:
        (bench.repo / kind).symlink_to("Shared")
    bench.targets = [(kind, ["s.swift"], kind) for kind in order]
    assert len((await Xcmutate().run(bench, [Target("Shared/s.swift", (2,))])).bugs) == 1


async def test_a_target_whose_path_has_other_letter_cases(tmp_path: Path) -> None:
    """macOS builds `path: "sources/shop"` from the folder `Sources/Shop`."""
    bench = bench_of(tmp_path, ONE, (0, "", report(result())))
    folder = Path(FILE).parent
    if not (bench.repo / str(folder).lower()).exists():
        pytest.skip("this disk does not take other letter cases")
    bench.targets = [(str(folder).lower(), [Path(FILE).name], "library")]
    assert len((await Xcmutate().run(bench, [Target(FILE, (2,))])).bugs) == 1


@pytest.mark.parametrize("targets", [None, "", "[]", "{}", '{"targets": [1]}', '{"targets": 1}'])
async def test_a_package_that_swift_cannot_describe_runs_as_before(
    tmp_path: Path, targets: str | None
) -> None:
    bench = bench_of(tmp_path, ONE, (0, "", report()))
    bench.targets = targets
    found = await Xcmutate().run(bench, [Target(FILE, (2,))])
    assert found == Tried((Bug(FILE, 2, CHANGE, "not_caught"),))


# -- no result


async def test_a_file_in_no_package(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {FILE: "x"})
    assert await why_not(bench) == ("runner", "no Swift package for the file")
    assert bench.downloads == []


async def test_only_on_macos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    bench = bench_of(tmp_path, ONE)
    assert await why_not(bench) == ("runner", "the tool for Swift runs only on macOS")
    assert bench.downloads == []


async def test_a_download_that_fails(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE)
    bench.download = 1
    assert await why_not(bench) == ("tool", "xcmutate cannot be downloaded")


async def test_no_time_left_for_the_tool(tmp_path: Path) -> None:
    """A limit below 0 is a wrong option for it."""
    bench = bench_of(tmp_path, ONE)
    bench.deadline = 0
    assert await why_not(bench) == ("time", TIME)
    assert bench.asked == []


RED = "the tests fail before a bug is planted"
NO_TEST = "no test for the code of the package"
CUT = "\nxcmutate: the time limit (--time-limit 18s) is reached; stopping child processes and"
BROKEN = "xcmutate stopped on an error"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((6, "xcmutate: stopped: [baseline] tests fail with all mutants off (status 1)", ""),
         "baseline", RED),
        ((6, "xcmutate: stopped: [baseline] no tests ran (check --only-testing", ""),
         "no_tests", NO_TEST),
        ((2, "xcmutate: stopped: [build] swift build succeeded but wrote no test product (<name>", ""),
         "no_tests", NO_TEST),
        ((2, "xcmutate: build-for-testing...\nxcmutate: stopped: [build] build-for-testing fails",
          ""), "tool", "Swift cannot build the package with `swift build`"),
        ((2, f"{CUT} writing", ""), "time", TIME),
        # the build that the limit stopped
        ((2, f"{CUT} writing\nxcmutate: stopped: [build] build-for-testing fails", ""),
         "time", TIME),
        # the words are in the output of a test
        ((2, "a: xcmutate: stopped: [build] no\nxcmutate: stopped: [work-dir] x", ""),
         "tool", BROKEN),
        ((64, "Error: Unknown option", ""), "tool", BROKEN),
        ((1, "", report()), "tool", BROKEN),
        ((0, "", ""), "report", "the tool gave no report"),
        (TimeoutError(), "time", TIME),
    ],
)  # fmt: skip
async def test_no_result_is_not_done(
    tmp_path: Path, answer: tuple[int, str, str] | Exception, reason: str, text: str
) -> None:
    assert await why_not(bench_of(tmp_path, ONE, answer)) == (reason, text)


async def test_a_run_where_some_bugs_could_not_run_has_a_report(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE, (7, "", report(result(), result("RunnerError", 3, 3))))
    found = await Xcmutate().run(bench, [Target(FILE, (2, 3))])
    assert found == Tried(
        (Bug(FILE, 2, CHANGE, "not_caught"),),
        note="xcmutate could not run 1 bug.",
        left_out={(FILE, 3): "the tool could not run a bug"},
    )


def test_the_note_has_the_number_of_the_bugs_that_could_not_run() -> None:
    generated = {"files": [{"file": "a.swift", "reason": "generated-code"}]}
    text = report(
        result(), result("RunnerError", 3, 3), result("NotActivated", 3, 3),
        result("RunnerError", 9, 9), excluded=generated,
    )  # fmt: skip
    found = read_report(text, {FILE: {2, 3}, "a.swift": {1}})
    assert found.note == (
        "xcmutate planted no bug in a.swift: the file says that it is generated."
        " xcmutate could not run 2 bugs."
    )


# -- the report


def test_a_recorded_report() -> None:
    found = read_report(RECORDED, {MIX: set(range(1, 16)), PRICE: set(range(1, 23)), GEN: {2}})
    big = "`n > 3` was changed to"
    assert found.bugs == (
        Bug(MIX, 5, f"{big} `true`", "caught"),
        Bug(MIX, 5, f"{big} `n >= 3`", "not_caught"),
        Bug(MIX, 5, "`n > 3 && n != 7` was changed to `(n > 3) || (n != 7)`", "caught", 6),
        Bug(MIX, 6, "`n != 7` was changed to `true`", "not_caught"),
        Bug(MIX, 6, "`n != 7` was changed to `n == 7`", "caught"),
        Bug(MIX, 9, "`big` was changed to `!(big)`", "not_caught"),
        Bug(MIX, 9, "`big` was changed to `false`", "not_caught"),
        Bug(MIX, 10, '`note("big")` was removed', "not_caught"),
        Bug(MIX, 12, '`big ? "big" : "small"` was changed to `""`', "caught"),
        Bug(PRICE, 10, "`n > 3 ? n + 1 : n` was changed to `0`", "no_test"),
        Bug(PRICE, 10, "`n > 3` was changed to `n >= 3`", "no_test"),
        Bug(PRICE, 10, "`? n + 1 : n` was changed to `? n : n + 1`", "no_test"),
        Bug(PRICE, 10, "`n + 1` was changed to `n - 1`", "no_test"),
    )
    assert found.complete is False
    # one bug of `label` had no time, and its line is not in the report
    assert found.left_out == {
        **{(MIX, n): TIME for n in (5, 6, 9, 10, 12)},
        (MIX, 8): "a comment turns the bugs off",
        (PRICE, 22): "not in the build of the tests on this system",
    }
    generated = "the file says that it is generated"
    assert found.not_tried == {GEN: generated}
    assert found.note == f"xcmutate planted no bug in {GEN}: {generated}."


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("Killed", "caught"), ("Crash", "caught"), ("Timeout", "caught"),
        ("Survived", "not_caught"), ("NotReached", "no_test"),
        ("CompileError", None), ("Accepted", None),
    ],
)  # fmt: skip
def test_the_result_of_each_status(status: str, expected: Any) -> None:
    bugs = (Bug(FILE, 2, CHANGE, expected),) if expected else ()
    assert read(report(result(status))) == Tried(bugs)


def test_the_line_is_the_first_changed_one_of_the_expression() -> None:
    found = read(report(result(first=2, last=5), result(first=6, last=7)), 3, 5)
    assert [(b.line, b.last) for b in found.bugs] == [(3, 5)]


def test_a_long_text_is_cut() -> None:
    [bug] = read(report(result(original="a\n  b", replacement="x" * 900))).bugs
    assert bug.change == f"`a b` was changed to `{'x' * 300}`"


def test_only_the_files_that_were_asked_count() -> None:
    other = "Sources/Other/a.swift"
    text = report(
        result(file=other), ignored=[ignored("disabled-by-comment", 2, other)],
        excluded={"files": [{"file": other, "reason": "generated-code"}]},
        skippedFiles={other: "x"},
    )  # fmt: skip
    assert read(text) == Tried(())


def test_the_lines_that_the_tool_left_out() -> None:
    """The other reasons are rules of the tool: it plants nothing there, in each run."""
    reasons = ("inactive-if-config", "disabled-by-comment", "arid-call", "disabled-by-comment")
    text = report(ignored=[ignored(r, n) for n, r in enumerate(reasons, 3)])
    assert read(text, 2, 3, 4, 5).left_out == {
        (FILE, 3): "not in the build of the tests on this system",
        (FILE, 4): "a comment turns the bugs off",
    }


def test_the_lines_of_a_declaration_with_a_bug_that_had_no_time() -> None:
    """Such a bug has no line in the report, only its declaration."""
    text = report(
        result(first=2, last=3), result(first=5, last=5, decl="tax(_:)"), interrupted=True,
        pendingKeys=[f"{FILE}::off(_:)::boundary::0123456789abcdef#2"],
    )  # fmt: skip
    found = read(text)
    assert (found.complete, found.left_out) == (False, {(FILE, 2): TIME, (FILE, 3): TIME})


def test_files_that_the_tool_left_out_are_in_the_note() -> None:
    names = [f"Sources/{n}.swift" for n in "abcde"]
    text = report(
        skippedFiles={"Sources/e.swift": "parse error"},
        excluded={"files": [
            {"file": f"Sources/{n}.swift", "reason": r}
            for n, r in zip("abcd", ["generated-code"] * 4, strict=True)
        ] + [{"file": "f.swift", "reason": "fixtures-directory"}]},
    )  # fmt: skip
    found = read_report(text, {n: {1} for n in [*names, "f.swift"]})
    generated, unread = "the file says that it is generated", "the tool cannot read the file"
    other = "a rule of the tool leaves the file out"
    assert found.not_tried == {
        **dict.fromkeys(names[:4], generated), "Sources/e.swift": unread, "f.swift": other,
    }  # fmt: skip
    assert found.note == (
        f"xcmutate planted no bug in {', '.join(names[:3])} and 1 more: {generated}."
        f" xcmutate planted no bug in f.swift: {other}."
        f" xcmutate planted no bug in Sources/e.swift: {unread}."
    )


def test_a_run_where_no_bug_could_run_is_not_done() -> None:
    with pytest.raises(NotDone) as why:
        read(report(result("RunnerError"), result("NotActivated")))
    assert (why.value.reason, why.value.text) == ("tool", "xcmutate could not run a bug")


@pytest.mark.parametrize(
    "text",
    [
        "", "[]", "{}", "1", "[" * 200_000, report(1), report(result(status=[])),
        report(result(file=[])), report(result(first="2")), report(result(original=1)),
        report(result(original="a", replacement=None)), report(result(expressions=(1, 2))),
        report(ignored=[1]), report(ignored=[ignored([], 2)]), report(ignored=[ignored("disabled-by-comment", [])]),
        report(excluded=1), report(excluded={"files": [{"file": FILE}]}), report(skippedFiles=[[]]),
        report(pendingKeys=1), report(pendingKeys=[1]), report(results=1),
    ],
)  # fmt: skip
def test_a_text_of_another_form_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read(text)
    assert (why.value.reason, why.value.text) == (
        "report", "the report of xcmutate cannot be read",
    )  # fmt: skip
