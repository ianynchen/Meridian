"""The Python tests for the planted bugs (MERIDIAN-240): which test files run, how pytest starts
in this repo, and the baseline: the tests are green before a bug is planted."""

import ast
import asyncio
import logging
import re
import shlex
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from meridian.application.development.findings import is_test
from meridian.application.development.plantedbugs import Bench, NotDone

logger = logging.getLogger(__name__)

#: The word that starts pytest: not `pytest-cov`, not `pytest.ini`, not the package of `--with`.
_PYTEST = re.compile(r"(?<!--with )(?<![\w.=-])pytest(?![\w./=-])")
_RED = re.compile(r"^(?:FAILED|ERROR) (?:\.\./)*(.+?\.py)(?=::| - |$)", re.MULTILINE)
_NO_TESTS = 5  # pytest's exit code when it finds no test


@dataclass(frozen=True)
class PythonTests:
    """`start`: the shell text that starts pytest; `files`: from the root of the clone;
    `seconds`: the time of a green run; `note`: about files that were left out, or ""."""

    start: str
    files: tuple[str, ...]
    seconds: float
    note: str

    def command(self, repo: Path, options: str) -> str:
        """Absolute paths: the start can go to another folder first."""
        files = " ".join(shlex.quote(str(repo / f)) for f in self.files)
        return (
            f"export PYTHONDONTWRITEBYTECODE=1; {self.start} -q {options} -p no:cacheprovider"
            f" {files}"
        )


async def green_tests(bench: Bench, changed: Sequence[str]) -> PythonTests:
    """The tests for the `changed` files, after a green run. A test file that is here only because
    it imports a changed module is left out when it is red. `NotDone` when there is none, or when
    another one is red."""
    required = {p for p in (*bench.changed_tests, *bench.proof_paths) if _runs(bench.repo, p)}
    listed = shlex.quote(str(bench.out / "files.txt"))
    code, _ = await bench.shell(f"git ls-files -z -- '*.py' > {listed}", bench.deadline)
    if code:
        raise NotDone("tool", "git did not list the test files")
    others = [
        p
        for p in bench.read("files.txt").split("\0")
        if p not in required and is_test(p) and _runs(bench.repo, p)
    ]
    # in a thread: a large repo has hundreds of test files
    optional = await asyncio.to_thread(_importing, bench.repo, others, changed)
    order = [*dict.fromkeys((*bench.changed_tests, *bench.proof_paths))]
    files = [*(p for p in order if p in required), *optional]
    start = pytest_start(bench.proof_commands, bench.repo)

    red: set[str] = set()
    time = asyncio.get_running_loop().time
    while files:
        tests = PythonTests(start, tuple(files), 0.0, _note(red))
        began = time()
        # to a file: `shell` gives only the last lines, and a list of red tests can be long
        report = shlex.quote(str(bench.out / "baseline.txt"))
        command = tests.command(bench.repo, "-rfE --continue-on-collection-errors")
        code, _ = await bench.shell(f"{{ {command}; }} > {report} 2>&1", bench.deadline)
        if code == 0:
            return PythonTests(start, tests.files, time() - began, tests.note)
        if code == _NO_TESTS:
            break
        logger.warning("planted bugs (python): the baseline ended with exit %d", code)
        now_red = _red_files(bench.read("baseline.txt"), files)
        if red or not now_red or now_red & required or len(now_red) == len(files):
            raise NotDone("baseline", "the tests fail before a bug is planted")
        red = now_red
        files = [f for f in files if f not in red]
    raise NotDone("no_tests", "no test file for the changed code")


def pytest_start(commands: Sequence[str], repo: Path) -> str:
    """As in the first proof command that calls pytest: it just ran in this clone."""
    for command in commands:
        if m := _PYTEST.search(command):
            return command[: m.end()]
    if (repo / "uv.lock").is_file():
        return "uv run pytest"
    if (repo / ".venv/bin/python").exists():
        return ".venv/bin/python -m pytest"
    return "python -m pytest"


def imports(text: str, changed: Collection[str]) -> bool:
    """Whether the test file `text` imports the module of a `changed` file. The root of a package
    is not known, so the end of the path is enough: `src/shop/refund.py` is `shop.refund`."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return False
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    modules = [
        "." + ".".join(PurePosixPath(p).with_suffix("").parts).removesuffix(".__init__")
        for p in changed
    ]
    return any(module.endswith(f".{name}") for module in modules for name in names)


def _runs(repo: Path, path: str) -> bool:
    """A test file for pytest's command line. The agent made the clone: a link is not followed."""
    file = repo / path
    return (
        file.suffix == ".py"
        and file.name not in ("conftest.py", "__init__.py")
        and file.is_file()
        and not file.is_symlink()
    )


def _importing(repo: Path, paths: Sequence[str], changed: Sequence[str]) -> list[str]:
    return [p for p in paths if imports((repo / p).read_text("utf-8", "replace"), changed)]


def _red_files(report: str, files: Sequence[str]) -> set[str]:
    """pytest names a file from the folder where it started, so the end of the path is enough."""
    red = {f"/{m[1]}" for m in _RED.finditer(report)}
    return {f for f in files if any(f"/{f}".endswith(x) for x in red)}


def _note(red: Collection[str]) -> str:
    if not red:
        return ""
    text = "test file that fails" if len(red) == 1 else "test files that fail"
    was = "was" if len(red) == 1 else "were"
    return f"{len(red)} {text} without a planted bug {was} left out."
