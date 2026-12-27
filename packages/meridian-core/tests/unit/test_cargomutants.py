"""The Rust adapter of the planted bugs (MERIDIAN-267): the workspaces, the commands, the read of the
report of cargo-mutants, and the check that a function is in the build. `cargo` is not run, the test
plays it (`live/test_planted_bugs_live.py` runs it)."""

import json
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from meridian.application.development.cargomutants import CargoMutants
from meridian.application.development.plantedbugs import NotDone, Target, Tried, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS

CODE = """pub fn off(total: i64) -> i64 {
    if total > 100 {
        return 1;
    }
    match total { 3 => 4, _ => !total } // why
}
"""
CHANGE = "`if total > 100 {` was changed to `if total >= 100 {`"
ONE = {"svc/Cargo.toml": "[package]\n", "svc/src/b.rs": CODE}
FILE = "svc/src/b.rs"
#: What cargo-mutants 27.1.0 writes for the function `off`.
OFF = {"function_name": "off", "return_type": "-> i64", "span": {
    "start": {"line": 1, "column": 1}, "end": {"line": 6, "column": 2},
}}  # fmt: skip
BASELINE = {
    "scenario": "Baseline", "summary": "Success", "phase_results": [{"phase": "Test"}],
}  # fmt: skip


def outcome(
    summary: object = "MissedMutant", span: Sequence[object] = (2, 14, 2, 15), new: object = ">=",
    genre: str = "BinaryOperator", file: object = "src/b.rs", function: object = OFF,
) -> dict[str, object]:  # fmt: skip
    a, b, c, d = span
    where = {"start": {"line": a, "column": b}, "end": {"line": c, "column": d}}
    mutant = {
        "name": "x", "file": file, "function": function, "span": where, "replacement": new,
        "genre": genre,
    }  # fmt: skip
    return {"scenario": {"Mutant": mutant}, "summary": summary, "phase_results": []}


def report(*outcomes: object, baseline: object = BASELINE) -> str:
    return json.dumps({"outcomes": [baseline, *(outcomes or [outcome()])], "end_time": None})


def failed(phase: str) -> str:
    phases = [{"phase": p} for p in ("Build", "Test")][: 1 + (phase == "Test")]
    return report(baseline=BASELINE | {"summary": "Failure", "phase_results": phases})


@dataclass
class FakeBench:
    """Each run of the tool has an answer: its exit code, its output and its report, or an error.
    `builds`: the exit code of each build with the marks, and the marks that it names. `planned`:
    the list that the tool writes before the first bug."""

    repo: Path
    out: Path
    tool: list[tuple[int, str, str] | Exception]
    builds: list[tuple[int, Sequence[int]] | Exception] = field(
        default_factory=lambda: [(101, range(9))]
    )
    roots: dict[str, str] = field(default_factory=dict)  # the workspace of a package
    features: dict[str, list[str]] | None = None  # of each package, for `cargo metadata`
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = "abc123"
    max_bugs: int = 1  # not for cargo-mutants
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)
    install: int = 0  # the exit code
    planned: str = "[]"
    others: list[str] = field(default_factory=list)
    marked: list[dict[str, str]] = field(default_factory=list)  # the files of each build

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        assert (until, local_ports) == (self.deadline, False)
        if "locate-project" in command:
            self.others.append(command)
            folders = [shlex.split(x)[0] for x in re.findall(r"\(cd (.+?) && cargo", command)]
            names = [str(Path(x).relative_to(self.repo)) for x in folders]
            found = [self.roots.get(x, x) for x in names]
            lines = [str((self.repo / x).resolve() / "Cargo.toml") if x else "" for x in found]
            Path(shlex.split(command)[-1]).write_text("\n".join([*lines, ""]))
            return 0, ""
        if "cargo metadata" in command:
            self.others.append(command)
            if self.features is None:
                return 101, ""
            packages = [
                {"name": p, "features": {x: [] for x in names}}
                for p, names in self.features.items()
            ]
            Path(shlex.split(command)[-1]).write_text(json.dumps({"packages": packages}))
            return 0, ""
        if "cargo install" in command:
            self.others.append(command)
            return self.install, ""
        if "cargo build" in command:
            return self._build(command)
        self.asked.append(command)
        answer = self.tool.pop(0)
        if isinstance(answer, Exception):
            raise answer
        code, output, text = answer
        if text:
            words = shlex.split(command)
            folder = Path(words[words.index("--output") + 1], "mutants.out")
            folder.mkdir(parents=True)
            (folder / "outcomes.json").write_text(text)
            (folder / "mutants.json").write_text(self.planned)
        return code, output

    def _build(self, command: str) -> tuple[int, str]:
        copies = re.findall(r"cp (.+?) (.+?) &&", command)
        files = [[shlex.split(x)[0] for x in pair] for pair in copies]
        self.marked.append(
            {str(Path(b).relative_to(self.repo)): Path(a).read_bytes().decode() for a, b in files}
        )
        answer = self.builds.pop(0)
        if isinstance(answer, Exception):
            raise answer
        code, marks = answer
        [target] = re.findall(r"> (\S+);", command)
        Path(target).write_text(
            "\n".join(f'{{"message":{{"message":"planted-bugs-{n}"}}}}' for n in marks)
        )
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
        (repo / name).write_bytes(text.encode())
    return FakeBench(repo, out, list(tool))


async def tried(tmp_path: Path, *outcomes: object, lines: Sequence[int] = range(1, 7)) -> Tried:
    bench = bench_of(tmp_path, ONE, (2, "", report(*outcomes)))
    return await CargoMutants().run(bench, [Target(FILE, tuple(lines))])


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("svc/src/b.rs", True), ("vendor.rs", True), ("Cargo.toml", False),
        ("vendor/x/src/lib.rs", False), ("svc/vendor/x/src/lib.rs", False),
    ],
)  # fmt: skip
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert CargoMutants().takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes("svc/src/a.rs")] == ["rust"]


# -- the commands


async def test_the_tool_runs_in_the_workspace_on_the_change(tmp_path: Path) -> None:
    files = {"svc/Cargo.toml": "[workspace]\n", "svc/a/Cargo.toml": "", "svc/a/src/b.rs": CODE}
    bench = bench_of(tmp_path, files, (2, "", report(outcome(file="a/src/b.rs"))))
    bench.roots = {"svc/a": "svc"}
    result = await CargoMutants().run(bench, [Target("svc/a/src/b.rs", (2,))])

    assert result == Tried((Bug("svc/a/src/b.rs", 2, CHANGE, "not_caught"),))
    # the lines that the step gave, so a moved file has only those that changed
    assert (bench.out / "0.diff").read_text() == (
        "--- a/a/src/b.rs\t\n+++ b/a/src/b.rs\t\n@@ -1,0 +2,1 @@\n+    if total > 100 {\n"
    )
    # not in the clone, where a `rust-toolchain.toml` can name an older Rust
    assert bench.others[1] == (
        f"cd {bench.out} && cargo install --locked --version 27.1.0 cargo-mutants"
    )
    # `--workspace` for cargo too: a red test of another package stops the run before a bug
    [command] = bench.asked
    assert re.sub(r"sleep \d+", "sleep N", command) == (
        f"cd {bench.repo / 'svc'} || exit;"
        ' "$CARGO_HOME"/bin/cargo-mutants mutants --no-config --in-place'
        f" --in-diff {bench.out}/0.diff --workspace --cargo-arg=--workspace"
        f" --output {bench.out}/0 & tool=$!; (sleep N; kill $tool) >/dev/null 2>&1 & wait $tool"
    )


async def test_odd_names_are_quoted(tmp_path: Path) -> None:
    name = "it's a; id/src/a \"b.rs"
    files = {"it's a; id/Cargo.toml": "", name: CODE}
    bench = bench_of(tmp_path, files, (2, "", report(outcome(file='src/a "b.rs'))))
    result = await CargoMutants().run(bench, [Target(name, (2,))])
    # with no tab, the tool does not find a name with a space
    assert '\n+++ b/src/a "b.rs\t\n' in (bench.out / "0.diff").read_text()
    assert [b.path for b in result.bugs] == [name]
    assert list(bench.marked[0]) == [name]


async def test_a_generated_file_and_a_link_get_no_bugs(tmp_path: Path) -> None:
    """The mark of `rustfmt`, in the first five lines. The tool stops on a link."""
    files = ONE | {
        "svc/src/pb.rs": f"// x\n// @generated by prost-build\n{CODE}",
        "svc/src/gen.rs": f"\n\n\n\n\n// writes @generated\n{CODE}",
    }
    bench = bench_of(tmp_path, files, (0, "", ""))
    (bench.repo / "svc/src/link.rs").symlink_to("b.rs")
    names = ("b", "pb", "gen", "link")
    await CargoMutants().run(bench, [Target(f"svc/src/{n}.rs", (1,)) for n in names])
    asked = re.findall(r"^\+\+\+ b/src/(\w+)", (bench.out / "0.diff").read_text(), re.MULTILINE)
    assert asked == ["b", "gen"]


async def test_only_generated_files_run_nothing(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"Cargo.toml": "", "a.rs": f"// @generated\n{CODE}"})
    assert await CargoMutants().run(bench, [Target("a.rs", (2,))]) == Tried(())
    assert bench.asked == []


async def test_a_member_outside_the_folder_of_its_workspace_gets_no_bugs(tmp_path: Path) -> None:
    """The tool does not look there."""
    files = {"ws/Cargo.toml": "", "lib/Cargo.toml": "", "lib/src/b.rs": CODE}
    bench = bench_of(tmp_path, files)
    bench.roots = {"lib": "ws"}
    assert await CargoMutants().run(bench, [Target("lib/src/b.rs", (2,))]) == Tried(())
    assert bench.asked == []


# -- the features of the proof commands


KNOWN = {"a": ["full", "it", "default"], "b": ["full"]}


@pytest.mark.parametrize(
    ("commands", "options"),
    [
        (["cargo test"], ""),
        (["cargo test --all-features -- --features=full"], "--all-features"),
        (["cd svc && X=1 cargo +nightly test --features full"], "--features=a/full,b/full"),
        (["cargo nextest run -F it", "cargo t --features=a/full"], "--features=a/full,a/it"),
        (['~/.cargo/bin/cargo test --features "it b/full"; true'], "--features=a/it,b/full"),
        # a feature that no package of this workspace has; not the syntax of a feature
        (["cargo test --features none,b/it,it"], "--features=a/it"),
        (["cargo test --features '$(id),--config=x,it;id'"], ""),
        (["cargo test -Fit", "cargo test -F=full"], "--features=a/full,a/it,b/full"),
        (["cargo test --no-default-features"], "--no-default-features"),
        # the default features are in the union
        (["cargo test --no-default-features -F it", "cargo test"], "--features=a/it"),
        (["echo --features it", "cargo run --features it", "cargo test 'x", "cargo test -F"], ""),
        (["cargo test -p a | grep --all-features"], ""),
    ],
)
async def test_the_features_of_the_proof_commands(
    tmp_path: Path, commands: list[str], options: str
) -> None:
    """For the tests of the bugs and for the check of the build."""
    bench = bench_of(tmp_path, ONE, (2, "", report()))
    bench.proof_commands, bench.features = commands, KNOWN
    asked: list[str] = []
    real = bench._build
    bench._build = lambda c: (asked.append(c), real(c))[1]  # type: ignore[method-assign]
    await CargoMutants().run(bench, [Target(FILE, (2,))])
    more = f" {options}" if options else ""
    assert f" --workspace --cargo-arg=--workspace{more} --output " in bench.asked[0]
    assert f"--message-format=json{more} >" in asked[0]


async def test_a_workspace_with_no_list_of_features_runs_without_them(tmp_path: Path) -> None:
    """`cargo metadata` fails, and the tool gives the reason."""
    bench = bench_of(tmp_path, ONE, (1, "Error: x", ""))
    bench.proof_commands = ["cargo test --features it"]
    with pytest.raises(NotDone, match="cargo-mutants stopped on an error"):
        await CargoMutants().run(bench, [Target(FILE, (2,))])
    assert "--features" not in bench.asked[0]


# -- the report


@pytest.mark.parametrize(
    ("summary", "result"),
    [
        ("CaughtMutant", "caught"), ("Timeout", "caught"), ("MissedMutant", "not_caught"),
        ("Unviable", None), ("Success", None), ("Failure", None),
    ],
)  # fmt: skip
async def test_the_result_of_each_summary(tmp_path: Path, summary: str, result: str | None) -> None:
    bugs = (await tried(tmp_path, outcome(summary))).bugs
    assert bugs == ((Bug(FILE, 2, CHANGE, result),) if result else ())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("found", "change"),
    [
        (outcome(span=(2, 5, 5, 40), new="-1", genre="FnValue"),
         "The body of `off` was changed to `-1`"),
        (outcome(span=(5, 19, 5, 26), new="", genre="MatchArm"), "`3 => 4,` was removed"),
        (outcome(span=(3, 9, 4, 6), new="", genre="StructField"), "`return 1; }` was removed"),
        (outcome(span=(5, 32, 5, 33), new="", genre="UnaryOperator"),
         "`match total { 3 => 4, _ => !total } // why` was changed to `match total { 3 => 4, _ => total } // why`"),
        (outcome(span=(2, 8, 3, 15), new="x" * 900, genre="MatchArmGuard"),
         f"`if total > 100 {{ return 1;` was changed to `if {'x' * 297}`"),
    ],
)  # fmt: skip
async def test_the_text_of_a_change(tmp_path: Path, found: object, change: str) -> None:
    assert [b.change for b in (await tried(tmp_path, found)).bugs] == [change]


async def test_the_line_of_a_bug_is_the_first_changed_line_that_it_replaces(
    tmp_path: Path,
) -> None:
    """The tool also takes a bug next to a deleted line, which is no line of the change."""
    body, next_to = outcome(span=(2, 5, 5, 40), new="0", genre="FnValue"), outcome()
    result = await tried(tmp_path, body, next_to, lines=(3, 5))
    assert [(b.line, b.change[:11], b.last) for b in result.bugs] == [(3, "The body of", 5)]


@pytest.mark.parametrize(
    "text",
    [
        "[]", "{}", '{"outcomes": 1}', '{"outcomes": [1]}', "[" * 200_000, "no JSON",
        report(1), report({"scenario": {}, "summary": "MissedMutant"}),
        report(outcome(summary=[])), report(outcome(file=1)), report(outcome(new=None)),
        report(outcome(span=("2", 1, 2, 2))), report(outcome(span=(2, 1.5, 2, 2))),
        report(outcome(span=(1, 1, 99, 1))),
        report(outcome(function=1)), report(outcome(function=None, genre="FnValue")),
        report(baseline=BASELINE | {"summary": "Failure", "phase_results": []}),
        # its end is no `}`
        report(outcome(function=OFF | {"span": {"end": {"line": 2, "column": 3}}})),
        report(outcome(function=OFF | {"span": {"end": {"line": 99, "column": 3}}})),
    ],
)  # fmt: skip
async def test_a_text_of_another_form_cannot_be_read(tmp_path: Path, text: str) -> None:
    with pytest.raises(NotDone) as why:
        await CargoMutants().run(
            bench_of(tmp_path, ONE, (2, "", text)), [Target(FILE, tuple(range(1, 7)))]
        )
    assert (why.value.reason, why.value.text) == (
        "report", "the report of cargo-mutants cannot be read",
    )  # fmt: skip


async def test_a_change_with_no_place_for_a_bug(tmp_path: Path) -> None:
    """The tool then writes no report."""
    bench = bench_of(tmp_path, ONE, (0, "INFO No mutants to filter", ""))
    assert await CargoMutants().run(bench, [Target(FILE, (2,))]) == Tried(())


# -- the time limit


CUT = "MISSED   src/b.rs:2:14: replace > with >= in off\nERROR interrupted\nError: interrupted"


async def test_the_bugs_before_the_time_limit_count(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE, (1, CUT, report()))
    result = await CargoMutants().run(bench, [Target(FILE, (2,))])
    assert result == Tried((Bug(FILE, 2, CHANGE, "not_caught"),), complete=False)


def planned(name: object, first: object, last: object, file: object = "src/b.rs") -> object:
    """A bug of `mutants.json`, which has more keys than the same bug in the report."""
    span = {"start": {"line": first, "column": 1}, "end": {"line": last, "column": 9}}
    return {"name": name, "file": file, "span": span, "diff": "--- a"}


async def test_a_line_with_a_bug_that_the_time_limit_left_out_was_not_tried(tmp_path: Path) -> None:
    """Also when another bug on it has a result. "x" is in the report."""
    bench = bench_of(tmp_path, ONE, (1, CUT, report()))
    bench.planned = json.dumps(
        [planned("x", 2, 2), planned("y", 3, 3), planned("z", 4, 6), planned("w", 1, 9, "src/c.rs")]
    )
    result = await CargoMutants().run(bench, [Target(FILE, (2, 3, 5, 6))])
    assert result.left_out == {(FILE, n): "the time limit" for n in (3, 5, 6)}


async def test_the_planned_bugs_of_a_full_run_are_not_read(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE, (2, "", report()))
    bench.planned = "x"
    assert (await CargoMutants().run(bench, [Target(FILE, (2,))])).left_out == {}


@pytest.mark.parametrize(
    "text",
    ["", "{", "1", '{"a": 1}', "[1]", "[{}]", json.dumps([planned([], 1, 2)]),
     json.dumps([planned("y", "1", 2)]), json.dumps([planned("y", 1, 2, 3)]), "[" * 100_000],
)  # fmt: skip
async def test_planned_bugs_that_cannot_be_read(tmp_path: Path, text: str) -> None:
    """The tests of the agent can write the file."""
    bench = bench_of(tmp_path, ONE, (1, CUT, report()))
    bench.planned = text
    with pytest.raises(NotDone) as why:
        await CargoMutants().run(bench, [Target(FILE, (2,))])
    assert (why.value.reason, why.value.text) == (
        "report", "the report of cargo-mutants cannot be read",
    )  # fmt: skip


# -- no result


CARGO = "Cargo cannot download or build the workspace"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((4, "", failed("Test")), "baseline", "the tests fail before a bug is planted"),
        ((4, "", failed("Build")), "tool", CARGO),
        ((1, "Error: x", ""), "tool", "cargo-mutants stopped on an error"),
        # not the time limit: a function has this name
        ((70, "MISSED a.rs: replace interrupted with ()", report()),
         "tool", "cargo-mutants stopped on an error"),
        ((1, CUT, ""), "time", "the time limit"),
        ((1, CUT, report(outcome("Unviable"))), "time", "the time limit"),
        ((2, "", ""), "report", "the tool gave no report"),
        (TimeoutError(), "time", "the time limit"),
    ],
)  # fmt: skip
async def test_no_result_is_not_done(
    tmp_path: Path, answer: tuple[int, str, str] | Exception, reason: str, text: str
) -> None:
    with pytest.raises(NotDone) as why:
        await CargoMutants().run(bench_of(tmp_path, ONE, answer), [Target(FILE, (2,))])
    assert (why.value.reason, why.value.text) == (reason, text)


async def test_a_tool_that_cargo_cannot_install(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, ONE)
    bench.install = 101
    with pytest.raises(NotDone) as why:
        await CargoMutants().run(bench, [Target(FILE, (2,))])
    assert (why.value.reason, why.value.text) == (
        "tool", "cargo-mutants did not start, it needs Rust 1.88",
    )  # fmt: skip


async def test_a_file_with_no_package_is_not_done(tmp_path: Path) -> None:
    """A `Cargo.toml` above the clone is not read."""
    bench = bench_of(tmp_path, {"a.rs": CODE})
    (tmp_path / "Cargo.toml").write_text("")
    bench.roots = {".": ".."}
    with pytest.raises(NotDone) as why:
        await CargoMutants().run(bench, [Target("a.rs", (2,))])
    assert (why.value.reason, why.value.text) == ("runner", "no Cargo.toml for the file")
    assert bench.asked == []


async def test_a_workspace_with_no_result_keeps_that_of_the_other(tmp_path: Path) -> None:
    """Also when cargo cannot name the workspace, because the package is in none."""
    files = {"Cargo.toml": "", "src/b.rs": CODE, "tools/Cargo.toml": "", "tools/src/b.rs": CODE}
    bench = bench_of(tmp_path, files, (1, CUT, report()), (1, "Error: x", ""))
    bench.roots = {"tools": ""}
    targets = [Target("src/b.rs", (2,)), Target("tools/src/b.rs", (2,))]
    result = await CargoMutants().run(bench, targets)
    why = "cargo-mutants stopped on an error"
    assert result == Tried(
        (Bug("src/b.rs", 2, CHANGE, "not_caught"),),
        complete=False,
        note=f"cargo-mutants gave no result for tools ({why}).",
        not_tried={"tools/src/b.rs": why},
    )


# -- code that is not in the build


WINDOWS = "pub fn on() -> i64 { 1 } // }\r\n#[cfg(windows)]\r\npub fn win() -> i64 { fn é() -> i64 { 3 } 2 + é() // }\r\n}"


def in_function(line: int, end: tuple[int, int]) -> dict[str, object]:
    span = {"start": {"line": 1, "column": 1}, "end": {"line": end[0], "column": end[1]}}
    return outcome(
        span=(line, 23, line, 24), new="0", genre="FnValue",
        function={"function_name": f"f{end[0]}{end[1]}", "span": span},
    )  # fmt: skip


async def windows(tmp_path: Path, *builds: tuple[int, Sequence[int]] | Exception) -> FakeBench:
    text = report(in_function(1, (1, 25)), in_function(3, (4, 2)), in_function(3, (3, 42)))
    bench = bench_of(tmp_path, {"Cargo.toml": "", "src/b.rs": WINDOWS}, (2, "", text))
    bench.builds = list(builds)
    return bench


IN_BUILD = Bug("src/b.rs", 1, "The body of `f125` was changed to `0`", "not_caught")


async def test_code_that_is_not_in_the_build_gets_no_bugs(tmp_path: Path) -> None:
    """Each function with a missed bug gets a mark, before its last brace and on a new line. Those
    that the compiler names are in the build: they lose the mark, because an error in one package
    hides the next, until the build names no new one."""
    bench = await windows(tmp_path, (101, [0]), (0, []))
    result = await CargoMutants().run(bench, [Target("src/b.rs", (1, 3))])

    def mark(n: int) -> str:
        return f'\n; compile_error!("planted-bugs-{n}"); }}'

    first, second = (x["src/b.rs"] for x in bench.marked)
    rest = (
        "// }\r\n#[cfg(windows)]\r\npub fn win() -> i64 { fn é() -> i64 { 3 "
        f"{mark(1)} 2 + é() // }}\r\n{mark(2)}"
    )
    assert first == f"pub fn on() -> i64 {{ 1 {mark(0)} {rest}"
    assert second == f"pub fn on() -> i64 {{ 1 }} {rest}"
    why = "not in the build of the tests on this system"
    assert result == Tried(
        (IN_BUILD,),
        note=f"Some code of src/b.rs is {why}, so its bugs do not count.",
        left_out={("src/b.rs", 3): why},
    )


@pytest.mark.parametrize(
    "last", [(101, []), TimeoutError()], ids=["another error", "the time limit"]
)
async def test_a_build_that_gives_no_answer_makes_no_finding(
    tmp_path: Path, last: tuple[int, Sequence[int]] | Exception
) -> None:
    bench = await windows(tmp_path, (101, [0, 77]), last)
    result = await CargoMutants().run(bench, [Target("src/b.rs", (1, 3))])
    assert result.bugs == (IN_BUILD,)
    assert result.note == (
        "Cargo could not show that some code of src/b.rs is in the build of the tests, so its bugs"
        " that no test caught do not count."
    )


async def test_caught_bugs_and_code_with_no_function_need_no_build(tmp_path: Path) -> None:
    bench = bench_of(
        tmp_path, ONE, (2, "", report(outcome("CaughtMutant"), outcome(function=None)))
    )
    result = await CargoMutants().run(bench, [Target(FILE, (2,))])
    assert [b.result for b in result.bugs] == ["caught", "not_caught"]
    assert bench.marked == []


async def test_the_clone_is_as_it_was_before_and_after_the_build(tmp_path: Path) -> None:
    """No planted bug is in the code of the build, and no mark is in that of the next workspace."""
    bench = await windows(tmp_path, (101, range(3)))
    asked: list[str] = []
    real = bench._build
    bench._build = lambda c: (asked.append(c), real(c))[1]  # type: ignore[method-assign]
    await CargoMutants().run(bench, [Target("src/b.rs", (1, 3))])
    [command] = asked
    assert command == (
        f"cd {bench.repo} && git checkout -q HEAD -- . &&"
        f" cp {bench.out}/marked-0-0-0.rs {bench.repo}/src/b.rs &&"
        " cargo build --workspace --tests --keep-going --message-format=json"
        f" > {bench.out}/build-0-0.json; code=$?; git checkout -q HEAD -- .; exit $code"
    )
