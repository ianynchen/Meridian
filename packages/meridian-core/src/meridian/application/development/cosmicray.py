"""Planted bugs for Python with Cosmic Ray (MERIDIAN-240), an `Adapter` of `plantedbugs.py`:
starts the tool and reads its report. `pythontests.py` has the tests that it runs for each bug, and
`cosmic_ray_pick.py` the choice of the bugs."""

import asyncio
import json
import logging
import shlex
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Target,
    Tried,
)
from meridian.application.development.plantedfindings import Bug, Result
from meridian.application.development.pythontests import PythonTests, green_tests

logger = logging.getLogger(__name__)

_UVX = "uvx --from cosmic-ray==8.9.0"
#: With `-I`, no file of the clone or of `out` can hide a module of the tool, such as `json.py`.
_PYTHON = f"{_UVX} python -I"
_PICK = Path(__file__).with_name("cosmic_ray_pick.py")
#: For the read of the results, after the limit of the step.
_DUMP_SECONDS = 60.0
#: `cosmic-ray dump` for each session, in one process: each start of the tool takes 0.4 s.
_DUMP = """
import sys
from cosmic_ray.cli import cli
for session in sys.argv[1:]:
    try:
        cli(["dump", session])
    except SystemExit as end:
        if end.code:
            raise
"""
_TEXT = 300
_RESULTS: dict[str, Result] = {"killed": "caught", "survived": "not_caught"}
#: The tool starts each test command in a session of its own, so a stop of the tool at the time
#: limit does not reach it, and a bug that never ends would run for ever. This ends the command's
#: process group when the tool ($PPID) is gone, or when the command ($$) is.
_WATCH = (
    "(while kill -0 $PPID && kill -0 $$; do sleep 1; done; kill -9 0) </dev/null >/dev/null 2>&1 &"
)


class CosmicRay:
    language = "python"

    def takes(self, path: str) -> bool:
        # no test asserts on a migration (Django, Alembic)
        return path.endswith(".py") and "migrations" not in PurePosixPath(path).parts

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        paths = list(dict.fromkeys(t.path for t in targets))
        tests = await green_tests(bench, paths)

        def out(name: str) -> str:
            return shlex.quote(str(bench.out / name))

        bench.write("config.toml", _config(tests, bench.repo, paths))
        given = {"targets": [(t.path, t.lines) for t in targets], "most": bench.max_bugs}
        bench.write("targets.json", json.dumps(given))
        bench.write("pick.py", _PICK.read_text())
        code, _ = await bench.shell(
            f"{_UVX} cosmic-ray init {out('config.toml')} {out('all.sqlite')} &&"
            f" {_PYTHON} {out('pick.py')} {out('all.sqlite')} {out('targets.json')}",
            bench.deadline,
        )
        if code:
            logger.warning("planted bugs (python): Cosmic Ray did not start, exit %d", code)
            raise NotDone("tool", "Cosmic Ray did not start")
        count, cut = _picked(bench.read("picked.json"), len(targets))
        if not count:
            return Tried((), note=tests.note)
        sessions = " ".join(out(f"pick-{i}.sqlite") for i in range(count))
        late = False
        try:
            # `uvx` puts its own Python first on PATH: the tests need the PATH from before it
            code, _ = await bench.shell(
                f'export MERIDIAN_PATH="$PATH"; for s in {sessions}; do'
                f' {_UVX} cosmic-ray exec {out("config.toml")} "$s" || exit; done',
                bench.deadline,
            )
        except TimeoutError:
            late = True
        if code:
            logger.warning("planted bugs (python): Cosmic Ray stopped, exit %d", code)
        until = asyncio.get_running_loop().time() + _DUMP_SECONDS
        dumped, _ = await bench.shell(
            f"{_PYTHON} -c {shlex.quote(_DUMP)} {sessions} > {out('dump.jsonl')}", until
        )
        if dumped:
            raise _unreadable()
        bugs = read_dump(bench.read("dump.jsonl"))
        if not bugs:
            raise (
                NotDone("time", "the time limit")
                if late
                else NotDone("tool", "Cosmic Ray gave no result")
            )
        return Tried(
            tuple(bugs),
            complete=not (cut or late),
            note=tests.note,
            stopped="Cosmic Ray stopped early" if code else "",
        )


def _config(tests: PythonTests, repo: Path, paths: Sequence[str]) -> str:
    # no output: a child that a test leaves would hold the tool's pipe until the timeout
    command = (
        f'export PATH="$MERIDIAN_PATH"; {_WATCH} {{ {tests.command(repo, "-x")}; }} >/dev/null 2>&1'
    )
    # a JSON text or list of texts is also a TOML one
    return (
        "[cosmic-ray]\n"
        f"module-path = {json.dumps(paths, ensure_ascii=False)}\n"
        f"timeout = {3 * tests.seconds + 10:.1f}\n"
        "excluded-modules = []\n"
        f"test-command = {json.dumps(f'sh -c {shlex.quote(command)}', ensure_ascii=False)}\n"
        '[cosmic-ray.distributor]\nname = "local"\n'
    )


def _unreadable() -> NotDone:
    return NotDone("report", "the report cannot be read")


def _picked(text: str, most: int) -> tuple[int, bool]:
    """The number of sessions and whether the limit of bugs cut the end. The agent's tests can
    write the file."""
    try:
        picked = json.loads(text)
        count, cut = int(picked["sessions"]), bool(picked["cut"])
    except (ValueError, KeyError, TypeError):
        raise _unreadable() from None
    if not 0 <= count <= most:
        raise _unreadable()
    return count, cut


def read_dump(text: str) -> list[Bug]:
    """The bugs whose tests ran: the tool gives a line `[item, result]` for each one, with no
    result for one that it did not reach."""
    bugs = []
    try:
        for line in filter(None, text.split("\n")):
            item, result = json.loads(line)
            if result is None or (outcome := _RESULTS.get(result["test_outcome"])) is None:
                continue
            [bug] = item["mutations"]
            path, at = str(bug["module_path"]), int(bug["start_pos"][0])
            bugs.append(Bug(path, at, _change(result["diff"]), outcome))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise _unreadable() from None
    return bugs


def _change(diff: str) -> str:
    """From the changed lines of a unified diff."""
    lines = diff[diff.index("\n@@") + 1 :].split("\n")
    before, after = (
        " ".join(w for x in lines if x.startswith(sign) for w in x[1:].split())[:_TEXT]
        for sign in ("-", "+")
    )
    return f"`{before}` was changed to `{after}`"
