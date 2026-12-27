"""The Python adapter of the planted bugs (MERIDIAN-240): which tests run, how pytest starts, which
bug is taken for each line, and the read of the tool's report. pytest and git are real; the
commands of `uvx` are not run, the test plays them (`live/test_planted_bugs_live.py` runs them)."""

import asyncio
import json
import os
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest

from meridian.application.development.cosmic_ray_pick import is_log, pick
from meridian.application.development.cosmicray import CosmicRay, read_dump
from meridian.application.development.plantedbugs import NotDone, Target, Tried, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.pyteststart import pytest_start
from meridian.application.development.pythontests import PythonTests, green_tests, imports

PYTEST = f"{sys.executable} -m pytest"
#: A line that `cosmic-ray dump` 8.9.0 printed.
DUMP = (
    r'[{"job_id": "1d522d6d007d4e1997787e9a2bc0431d", "mutations": [{"module_path":'
    r' "src/refund.py", "operator_name": "core/ReplaceComparisonOperator_LtE_Lt", "occurrence": 0,'
    r' "start_pos": [2, 14], "end_pos": [2, 16], "operator_args": {}, "definition_name":'
    r' "allowed"}]}, {"worker_outcome": "normal", "output": "", "test_outcome": "survived", "diff":'
    r' "--- mutation diff ---\n--- a/src/refund.py\n+++ b/src/refund.py\n@@ -1,5 +1,5 @@\n def'
    r" allowed(amount, paid):\n-    if amount <= paid:\n+    if amount < paid:\n         return"
    r' True\n     return False\n "}]'
)
SURVIVED = Bug(
    "src/refund.py", 2, "`if amount <= paid:` was changed to `if amount < paid:`", "not_caught"
)


@dataclass
class FakeBench:
    """Runs each command with a real `sh`, but those of `uvx`: `uvx` has an answer for each one, in
    order: its exit code and the reports that it writes, or an error."""

    repo: Path
    out: Path
    proof_commands: Sequence[str] = (PYTEST,)
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = ""
    max_bugs: int = 100
    deadline: float = field(default_factory=lambda: asyncio.get_running_loop().time() + 60)
    uvx: list[tuple[int, dict[str, str]] | Exception] = field(default_factory=list)
    asked: list[tuple[str, float]] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False
    ) -> tuple[int, str]:
        assert not local_ports
        if "uvx" in command:
            self.asked.append((command, until))
            answer = self.uvx.pop(0)
            if isinstance(answer, Exception):
                raise answer
            for name, text in answer[1].items():
                (self.out / name).write_text(text)
            return answer[0], ""
        done = await asyncio.to_thread(
            subprocess.run, ["sh", "-c", command], cwd=self.repo, capture_output=True, text=True
        )
        return done.returncode, done.stdout

    def read(self, name: str) -> str:
        path = self.out / name
        if not path.exists():
            raise NotDone("report", "the tool gave no report")
        return path.read_text()

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]  # the real one: it needs `out`


def bench_of(
    tmp_path: Path, files: dict[str, str], *, link: tuple[str, Path] | None = None, **more: object
) -> FakeBench:
    repo, out = tmp_path / "repo", tmp_path / "out"
    out.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    if link:
        (repo / link[0]).symlink_to(link[1])
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    return FakeBench(repo, out, **more)  # type: ignore[arg-type]


OK = "def test_ok():\n    pass\n"
RED = "def test_red():\n    assert False\n"


# -- which tests run


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ("import shop.refund", "src/shop/refund.py", True),
        ("import shop.refund as r", "packages/a/src/shop/refund.py", True),
        ("from shop.refund import allowed", "src/shop/refund.py", True),
        ("from shop import refund", "src/shop/refund.py", True),
        ("def test_a():\n    from shop import refund", "src/shop/refund.py", True),
        ("from shop import allowed", "src/shop/__init__.py", True),
        ("import shop", "src/shop/__init__.py", True),
        ("import shop", "src/shop/refund.py", False),
        ("from shop import other", "src/shop/refund.py", False),
        ("import fund", "src/shop/refund.py", False),  # a name, not the end of a text
        ("from . import refund", "tests/refund.py", False),
        ("from .refund import allowed", "tests/refund.py", False),
        ("import shop.refund\ndef (", "src/shop/refund.py", False),
        ("import shop.refund\n\0", "src/shop/refund.py", False),
    ],
)
def test_a_test_file_imports_a_changed_module(text: str, path: str, expected: bool) -> None:
    assert imports(text, [path]) is expected


async def test_the_changed_the_proof_and_the_importing_test_files_run(tmp_path: Path) -> None:
    module = "from shop.refund import allowed\n"
    files = {
        "shop/refund.py": "allowed = 1\n",
        "shop/use.py": module,  # not a test
        "tests/test_changed.py": OK,
        "tests/test_proof.py": OK,
        "tests/sub/test_imports.py": module + OK,
        "tests/test_other.py": OK,
        "tests/conftest.py": module,  # pytest loads it by itself
    }
    bench = bench_of(
        tmp_path, files,
        changed_tests=["tests/test_changed.py", "tests/conftest.py", "tests/a.test.ts"],
        proof_paths=["tests/test_proof.py", "tests/test_changed.py", "tests/test_gone.py"],
    )  # fmt: skip
    (bench.repo / "tests/test_new.py").write_text(module + RED)  # a file that git does not have
    tests = await green_tests(bench, ["shop/refund.py"])
    assert tests.files == (
        "tests/test_changed.py", "tests/test_proof.py", "tests/sub/test_imports.py"
    )  # fmt: skip
    assert (tests.start, tests.note) == (PYTEST, "")
    # with `-x`, the tests that know the change best stop a bug first
    given = [shlex.quote(str(bench.repo / f)) for f in tests.files]
    assert tests.command(bench.repo, "-x").endswith(" " + " ".join(given))
    assert 0 < tests.seconds < 60


async def test_a_link_to_a_file_outside_is_not_read(tmp_path: Path) -> None:
    (tmp_path / "own.py").write_text("import shop\n" + OK)
    link = ("test_link.py", tmp_path / "own.py")
    bench = bench_of(tmp_path, {"shop.py": "x = 1\n"}, link=link)
    with pytest.raises(NotDone) as why:
        await green_tests(bench, ["shop.py"])
    assert why.value.reason == "no_tests"


@pytest.mark.parametrize("changed", [[], ["tests/factory.py"]])
async def test_no_test_file_is_not_done(tmp_path: Path, changed: list[str]) -> None:
    """A changed helper in the tests folder holds no test: pytest finds none."""
    bench = bench_of(
        tmp_path, {"shop.py": "x = 1\n", "tests/factory.py": "y = 1\n"}, changed_tests=changed
    )
    with pytest.raises(NotDone) as why:
        await green_tests(bench, ["shop.py"])
    assert (why.value.reason, why.value.text) == ("no_tests", "no test file for the changed code")


# -- how pytest starts


@pytest.mark.parametrize(
    ("commands", "start"),
    [
        (["uv run pytest tests/test_a.py"], "uv run pytest"),
        (["cd packages/x && uv run pytest tests/test_a.py"], "cd packages/x && uv run pytest"),
        (["npm test", "python -m pytest -q a.py", "pytest b.py"], "python -m pytest"),
        ([".venv/bin/pytest a.py::test_a"], ".venv/bin/pytest"),
        (["uv run --with pytest pytest a.py"], "uv run --with pytest pytest"),
        (["uv run --with pytest-cov pytest a.py"], "uv run --with pytest-cov pytest"),
        (["npm test"], "python -m pytest"),
        (["cat pytest.ini"], "python -m pytest"),
        # only the options that a repo can need to run its tests stay
        (["pytest --no-cov tests/test_a.py::test_a"], "pytest --no-cov"),
        (["pytest tests/test_a.py::test_a[x-1] --no-cov"], "pytest --no-cov"),
        (["pytest --no-cov tests/unit"], "pytest --no-cov"),
        (["pytest -xq --no-cov tests/unit"], "pytest --no-cov"),
        (
            ["pytest --reuse-db --nomigrations --no-migrations a.py"],
            "pytest --reuse-db --nomigrations --no-migrations",
        ),
        (["pytest -W error::DeprecationWarning a.py"], "pytest -W error::DeprecationWarning"),
        (["pytest -c tests/conf.ini -p no:x a.py"], "pytest -c tests/conf.ini -p no:x"),
        (["pytest -cconf.ini -pno:x a.py"], "pytest -cconf.ini -pno:x"),
        (["pytest --ds x --rootdir tests a.py"], "pytest --ds x --rootdir tests"),
        (["pytest --ds=x --import-mode=importlib a.py"], "pytest --ds=x --import-mode=importlib"),
        (["pytest -o 'addopts=-m \"a b\"' a.py"], "pytest -o 'addopts=-m \"a b\"'"),
        (["pytest --env=test --db 'x' a.py"], "pytest --env=test"),
        (["pytest --cov=src --cov-fail-under=80 --cov a.py"], "pytest"),
        (["pytest --maxfail=1 --deselect=a.py::b --ignore=c.py --ignore-glob=d a.py"], "pytest"),
        (["pytest --junitxml=a --junit-xml=a --color=yes --tb=no --durations=5 a.py"], "pytest"),
        (["pytest --durations-min=1 --verbosity=2 --show-capture=no a.py"], "pytest"),
        (["pytest -m slow -k 'a or b' -s -n auto -xvs -rA --lf --unknown -- a.py"], "pytest"),
        (["pytest -c"], "pytest"),
        (["pytest --no-cov 2>&1 | tail -c 5"], "pytest --no-cov"),
        (["pytest --no-cov a.py && cd x && npm test --no-cov"], "pytest --no-cov"),
        (["pytest --no-cov; echo --no-cov"], "pytest --no-cov"),
        # a text that cannot be cut there
        (["(cd x && pytest a.py)", "uv run pytest b.py"], "uv run pytest"),
        (["sh -c 'cd x && pytest a.py'", "uv run pytest b.py"], "uv run pytest"),
        (["pytest 'a.py", "uv run pytest b.py"], "uv run pytest"),
        (["{ cd x; pytest a.py; }"], "python -m pytest"),
        (["(cd x && make) && pytest a.py"], "(cd x && make) && pytest"),
        ([], "python -m pytest"),
    ],
)
def test_pytest_starts_as_in_the_proof(tmp_path: Path, commands: list[str], start: str) -> None:
    assert pytest_start(commands, tmp_path) == start


def test_pytest_starts_from_the_repo_when_no_proof_calls_it(tmp_path: Path) -> None:
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").touch()
    assert pytest_start([], tmp_path) == ".venv/bin/python -m pytest"
    (tmp_path / "uv.lock").touch()
    assert pytest_start([], tmp_path) == "uv run pytest"


async def test_a_package_in_a_folder_of_a_larger_repo(tmp_path: Path) -> None:
    """The start is in `packages/x y`, and the files have their paths from the root of the clone."""
    files = {
        "packages/x y/shop.py": "x = 1\n",
        "packages/x y/tests/test_a.py": "import shop\n" + OK,
        "packages/x y/tests/test_b.py": "import shop\n" + RED,
        "tests/test_c.py": "import shop\n" + RED,
    }
    bench = bench_of(
        tmp_path, files, proof_paths=["packages/x y/tests/test_a.py"],
        proof_commands=[f"cd 'packages/x y' && {PYTEST} tests/test_a.py"],
    )  # fmt: skip
    tests = await green_tests(bench, ["packages/x y/shop.py"])
    assert tests.files == ("packages/x y/tests/test_a.py",)
    assert tests.note == "2 test files that fail without a planted bug were left out."


# -- the baseline


async def test_a_red_file_that_only_imports_the_module_is_left_out(tmp_path: Path) -> None:
    """Also one that pytest cannot load, which would hide the others."""
    files = {
        "shop.py": "x = 1\n",
        "test_a.py": OK,
        "test_b.py": "import shop\n" + RED,
        "test_c.py": "import shop, no_such_module\n" + OK,
        "test_d.py": "import shop\n" + OK,
    }
    tests = await green_tests(bench_of(tmp_path, files, changed_tests=["test_a.py"]), ["shop.py"])
    assert tests.files == ("test_a.py", "test_d.py")
    assert tests.note == "2 test files that fail without a planted bug were left out."


async def test_the_options_of_the_proof_command_are_in_the_baseline(tmp_path: Path) -> None:
    """Without its own option, the tests of this repo are red."""
    files = {
        "shop.py": "x = 1\n",
        "conftest.py": "def pytest_addoption(parser):\n    parser.addoption('--db')\n",
        "test_a.py": "def test_a(request):\n    assert request.config.getoption('--db') == 'x y'\n",
    }
    bench = bench_of(
        tmp_path, files, changed_tests=["test_a.py"],
        proof_commands=[f"{PYTEST} test_a.py::test_a --db='x y' -k test_a"],
    )  # fmt: skip
    assert (await green_tests(bench, ["shop.py"])).start == f"{PYTEST} '--db=x y'"


async def test_a_red_file_is_found_in_a_report_with_colours(tmp_path: Path) -> None:
    files = {
        "shop.py": "x = 1\n",
        "pytest.ini": "[pytest]\naddopts = --color=yes\n",
        "test_a.py": OK,
        "test_b.py": "import shop\n" + RED,
    }
    tests = await green_tests(bench_of(tmp_path, files, changed_tests=["test_a.py"]), ["shop.py"])
    assert tests.files == ("test_a.py",)


@pytest.mark.parametrize(
    "files",
    [
        {"test_a.py": RED},
        {"test_a.py": RED, "test_b.py": "import shop\n" + RED},
        {"test_a.py": "x = 1\n", "test_b.py": "import shop\n" + RED, "conftest.py": "x ="},
    ],
    ids=["changed test", "both", "pytest does not start"],
)
async def test_a_red_baseline_is_not_done(
    tmp_path: Path, files: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    bench = bench_of(tmp_path, {"shop.py": "x = 1\n", **files}, changed_tests=["test_a.py"])
    with pytest.raises(NotDone) as why:
        await green_tests(bench, ["shop.py"])
    assert why.value.reason == "baseline"
    assert why.value.text == "the tests fail before a bug is planted"
    assert "exit" in caplog.text and "test_a" not in caplog.text


async def test_only_red_optional_files_is_a_red_baseline(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"shop.py": "x = 1\n", "test_b.py": "import shop\n" + RED})
    with pytest.raises(NotDone) as why:
        await green_tests(bench, ["shop.py"])
    assert why.value.reason == "baseline"


async def test_the_baseline_leaves_no_file_in_the_clone(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"shop.py": "x = 1\n", "test_a.py": "import shop\n" + OK})
    await green_tests(bench, ["shop.py"])
    assert sorted(p.name for p in bench.repo.iterdir()) == [".git", "shop.py", "test_a.py"]


# -- the pick


C, B = "core/ReplaceComparisonOperator_", "core/ReplaceBinaryOperator_"


@pytest.mark.parametrize(
    ("operators", "taken"),
    [
        # the edge of a comparison: the bug that a test misses most easily
        (["core/AddNot", C + "LtE_Eq", C + "LtE_Lt", C + "LtE_NotEq"], C + "LtE_Lt"),
        ([C + "Lt_Gt", C + "Lt_LtE"], C + "Lt_LtE"),
        ([C + "Gt_Eq", C + "Gt_GtE"], C + "Gt_GtE"),
        ([C + "GtE_Eq", C + "GtE_Gt"], C + "GtE_Gt"),
        ([C + "Eq_NotEq", C + "Eq_Lt"], C + "Eq_Lt"),  # else by name
        (["core/AddNot", "core/ReplaceOrWithAnd"], "core/ReplaceOrWithAnd"),
        (["core/AddNot", "core/ReplaceUnaryOperator_Delete_Not"],
         "core/ReplaceUnaryOperator_Delete_Not"),
        (["core/NumberReplacer", "core/AddNot"], "core/AddNot"),
        # `-1` to `not 1` is no change of a condition
        (["core/ReplaceUnaryOperator_USub_Not", "core/NumberReplacer"], "core/NumberReplacer"),
        ([B + "Add_Sub", "core/NumberReplacer"], "core/NumberReplacer"),
        ([B + "Add_Sub", "core/ReplaceTrueWithFalse"], "core/ReplaceTrueWithFalse"),
        ([B + "Add_Sub", B + "Add_Div"], B + "Add_Div"),
        # left out
        ([B + "BitOr_Add"], None),
        ([B + "Add_BitOr", B + "Add_Sub"], B + "Add_Sub"),
        (["core/RemoveDecorator"], None),
        ([C + "Eq_Is", C + "Eq_IsNot", C + "Is_Eq", C + "IsNot_Is"], None),
    ],
)  # fmt: skip
def test_the_bug_of_a_line(operators: list[str], taken: str | None) -> None:
    for order in (operators, operators[::-1]):
        groups, cut = pick([(o, "a.py", 3) for o in order], [("a.py", [3])], 10)
        assert [[order[n] for n in group] for group in groups] == ([[taken]] if taken else [])
        assert not cut


def test_the_bugs_are_in_the_order_of_the_targets() -> None:
    bugs = [("core/NumberReplacer", path, n) for path in ("a.py", "b.py") for n in (1, 2, 3, 4)]
    targets = [("b.py", [4]), ("a.py", [9]), ("a.py", [3, 1]), ("b.py", [1])]

    def lines(most: int) -> tuple[list[list[tuple[str, int]]], bool]:
        groups, cut = pick(bugs, targets, most)
        return [[bugs[n][1:] for n in group] for group in groups], cut

    every = [[("b.py", 4)], [("a.py", 3), ("a.py", 1)], [("b.py", 1)]]
    assert lines(4) == (every, False)  # a line with no bug makes no group
    assert lines(2) == ([[("b.py", 4)], [("a.py", 3)]], True)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("    logger.info('x', 1)", True),
        ("self.log.debug(1)", True),
        ("logging.warning(1 + 2)", True),
        ("_logger.info(1)", True),
        ("self._log.debug(1)", True),
        ("LOG.info(1)", True),
        ("__LOGGER.info(1)", True),
        ("dialog.show(1)", False),
        ("math.log(2)", False),
        ("catalog.add(1)", False),
    ],
)
def test_a_log_call_has_no_bug(line: str, expected: bool) -> None:
    assert is_log(line) is expected


# -- the report


def test_the_read_of_a_dump() -> None:
    item, result = json.loads(DUMP)
    lines = [
        DUMP,
        json.dumps([item, result | {"test_outcome": "killed"}]),
        json.dumps([item, result | {"test_outcome": "killed", "output": "timeout"}]),
        # the tool did not run a test for these
        json.dumps([item, None]),
        json.dumps([item, result | {"test_outcome": "incompetent"}]),
        json.dumps([item, {"worker_outcome": "no-test", "output": None, "test_outcome": None,
                           "diff": None}]),
    ]  # fmt: skip
    survived, *caught = read_dump("\n".join(lines) + "\n")
    assert survived == SURVIVED
    assert [b.result for b in caught] == ["caught", "caught"]


def test_a_change_of_a_long_line_is_short_and_keeps_its_two_parts() -> None:
    item, result = json.loads(DUMP)
    diff = f"--- a\n+++ b\n@@ -1 +1 @@\n-x = 1  {'a' * 400}\n+x = 2  {'a' * 400}\n"
    [bug] = read_dump(json.dumps([item, result | {"diff": diff}]))
    assert bug.change == f"`x = 1 {'a' * 294}` was changed to `x = 2 {'a' * 294}`"


@pytest.mark.parametrize("text", ["x", "[1]", "[{}, {}]", '[{"mutations": []}, null, 3]', "3"])
def test_a_dump_that_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read_dump(text)
    assert why.value.reason == "report"


# -- the run


@pytest.fixture
async def bench(tmp_path: Path) -> FakeBench:
    code = "def allowed(amount, paid):\n    if amount <= paid:\n        return True\n"
    files = {"src/refund.py": code, "test_refund.py": OK}
    bench = bench_of(tmp_path, files, changed_tests=["test_refund.py"])
    bench.uvx = [(0, {"picked.json": '{"sessions": 1, "cut": false}'}), (0, {}), dumped(DUMP)]
    return bench


def dumped(text: str) -> tuple[int, dict[str, str]]:
    return 0, {"dump.jsonl": text}


async def run(bench: FakeBench) -> Tried:
    return await CosmicRay().run(bench, [Target("src/refund.py", (2, 3))])


async def test_a_run_gives_what_the_tool_found(bench: FakeBench) -> None:
    assert await run(bench) == Tried((SURVIVED,))
    commands = [command for command, _ in bench.asked]
    assert all("uvx --from cosmic-ray==8.9.0 " in c for c in commands)
    assert [u == bench.deadline for _, u in bench.asked] == [True, True, False]
    given = json.loads((bench.out / "targets.json").read_text())
    assert given == {"targets": [["src/refund.py", [2, 3]]], "most": 100}


@pytest.mark.parametrize("name", ["config.toml", "targets.json", "pick.py"])
async def test_a_link_that_a_test_made_is_not_followed(
    bench: FakeBench, tmp_path: Path, name: str
) -> None:
    """The tests of the agent run in the baseline, and can write in `out`."""
    outside = tmp_path / "outside"
    (bench.repo / "test_refund.py").write_text(
        "import os\n\n\ndef test_a():\n"
        f"    os.symlink({str(outside)!r}, {str(bench.out / name)!r})\n"
    )
    with pytest.raises(NotDone) as why:
        await run(bench)
    assert why.value.reason == "tool"
    assert not outside.exists()


async def test_a_child_that_a_test_leaves_does_not_hold_the_tool(bench: FakeBench) -> None:
    """The command of the tests, as the tool starts it: a child with the command's own output."""
    (bench.repo / "pytest.ini").write_text("[pytest]\naddopts = -s\n")
    (bench.repo / "test_refund.py").write_text(
        "import os, subprocess\n\n\ndef test_a():\n"
        "    if 'MERIDIAN_PATH' in os.environ:\n        subprocess.Popen(['sleep', '20'])\n"
    )
    await run(bench)
    config = tomllib.loads((bench.out / "config.toml").read_text())["cosmic-ray"]
    done = await asyncio.to_thread(
        subprocess.run, shlex.split(config["test-command"]), cwd=bench.repo, capture_output=True,
        env={**os.environ, "MERIDIAN_PATH": os.environ["PATH"]}, start_new_session=True, timeout=10,
    )  # fmt: skip
    assert done.returncode == 0


async def test_the_tool_that_stops_early_says_so(bench: FakeBench) -> None:
    bench.uvx[1] = (3, {})
    assert await run(bench) == Tried((SURVIVED,), stopped="Cosmic Ray stopped early")


async def test_all_sessions_are_read_by_one_process(bench: FakeBench) -> None:
    bench.uvx[0] = (0, {"picked.json": '{"sessions": 2, "cut": false}'})
    targets = [Target("src/refund.py", (2,)), Target("src/refund.py", (3,))]
    await CosmicRay().run(bench, targets)
    [_, _, (command, _)] = bench.asked
    assert command.count("uvx") == 1 and " for " not in f" {command} "
    assert "pick-0.sqlite" in command and "pick-1.sqlite" in command


async def test_the_limit_of_bugs_is_not_complete(bench: FakeBench) -> None:
    bench.uvx[0] = (0, {"picked.json": '{"sessions": 1, "cut": true}'})
    assert await run(bench) == Tried((SURVIVED,), complete=False)


async def test_no_bug_on_the_lines_runs_no_test(bench: FakeBench) -> None:
    bench.uvx[0] = (0, {"picked.json": '{"sessions": 0, "cut": false}'})
    assert await run(bench) == Tried(())
    assert len(bench.asked) == 1


async def test_the_time_limit_keeps_what_was_tried(bench: FakeBench) -> None:
    bench.uvx[1] = TimeoutError()
    bench.deadline = asyncio.get_running_loop().time() + 30
    assert await run(bench) == Tried((SURVIVED,), complete=False)
    left = bench.asked[2][1] - asyncio.get_running_loop().time()
    assert 50 < left <= 60  # the read of the results has its own time


@pytest.mark.parametrize(
    ("at", "answer", "reason", "text"),
    [
        (0, (1, {}), "tool", "Cosmic Ray did not start"),
        (0, (0, {"picked.json": "{}"}), "report", "the report cannot be read"),
        (0, (0, {"picked.json": '{"sessions": 9, "cut": false}'}), "report",
         "the report cannot be read"),
        (1, TimeoutError(), "time", "the time limit"),
        (1, (3, {}), "tool", "Cosmic Ray gave no result"),
        (2, (1, {}), "report", "the report cannot be read"),
    ],
)  # fmt: skip
async def test_a_problem_of_the_tool_is_not_done(
    bench: FakeBench, caplog: pytest.LogCaptureFixture, at: int, answer: object,
    reason: str, text: str,
) -> None:  # fmt: skip
    if at == 1:
        bench.uvx[2] = dumped("")
    bench.uvx[at] = cast("tuple[int, dict[str, str]]", answer)
    with pytest.raises(NotDone) as why:
        await run(bench)
    assert (why.value.reason, why.value.text) == (reason, text)
    assert "refund" not in caplog.text


async def test_the_note_of_the_tests_is_in_the_result(
    bench: FakeBench, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def tests(*_: object) -> PythonTests:
        return PythonTests("pytest", ("test_refund.py",), 1.0, "One was left out.")

    monkeypatch.setattr("meridian.application.development.cosmicray.green_tests", tests)
    assert (await run(bench)).note == "One was left out."


def test_python_has_an_adapter() -> None:
    [adapter] = [a for a in ADAPTERS if a.takes("src/a.py")]
    assert adapter.language == "python"
    assert not adapter.takes("src/a.pyi") and not adapter.takes("src/a.ts")


def test_it_takes_no_file_of_a_migrations_folder() -> None:
    assert not CosmicRay().takes("migrations/env.py")
    assert not CosmicRay().takes("shop/migrations/versions/0002_paid.py")
    assert CosmicRay().takes("shop/migrations.py")
