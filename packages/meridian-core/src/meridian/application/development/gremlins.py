"""Planted bugs for Go with Gremlins (MERIDIAN-266), an `Adapter` of `plantedbugs.py`: starts the
tool and reads its report."""

import asyncio
import json
import logging
import re
import shlex
from collections.abc import Collection, Sequence
from functools import partial
from pathlib import Path, PurePath, PurePosixPath

from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Target,
    Tried,
    run_each,
)
from meridian.application.development.plantedfindings import Bug, Result

logger = logging.getLogger(__name__)

_TOOL = "github.com/go-gremlins/gremlins/cmd/gremlins@v0.10.2"
_RESULTS: dict[str, Result] = {
    "KILLED": "caught",
    "TIMED OUT": "caught",
    "RUN TIMED OUT": "caught",
    "LIVED": "not_caught",
    "NOT COVERED": "no_test",
}
#: The `coverage_reason` of a `const`, a `var` or a `type` in a package with no test: Go measures no
#: coverage there, and a test of another package can check it.
_NO_CODE = "outside a function body"
#: The seconds that the tool has to stop its tests, and its exit code then.
_STOP = 10
_STOPPED = (130, 143)  # the tool caught the signal, or had not started to listen
#: The exit codes of a run with a report but no result.
_NOTHING = {
    19: "the tests judged no planted bug",
    20: "the build leaves the changed files out",
}
#: `go test` after a red test. A package that it cannot build has "[build failed]" for the time.
_RED = re.compile(r"^FAIL\s+\S+\s+[\d.]+s$", re.MULTILINE)
_GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$", re.MULTILINE)
_PACKAGE = re.compile(r"^package\s", re.MULTILINE)
_TEXT = 300


class Gremlins:
    language = "go"

    def takes(self, path: str) -> bool:
        return (
            path.endswith(".go")
            and not path.endswith("_test.go")
            and "vendor" not in PurePosixPath(path).parts[:-1]
        )

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        return await run_each(
            "Gremlins", "module", targets, partial(_module_of, bench.repo), partial(_run, bench)
        )


def _module_of(repo: Path, path: str) -> PurePosixPath:
    above = PurePosixPath(path).parents
    return next((f for f in above if (repo / f / "go.mod").is_file()), above[-1])


async def _run(bench: Bench, n: int, module: PurePosixPath, files: Collection[str]) -> Tried:
    if not (bench.repo / module / "go.mod").is_file():
        raise NotDone("runner", "no Go module for the file")
    generated = [p for p in files if _is_generated(bench.repo / p)]
    if len(generated) == len(files):
        return Tried(())
    names = "|".join(re.escape(str(PurePosixPath(p).relative_to(module))) for p in generated)
    exclude = f" --exclude-files {shlex.quote(f'^({names})$')}" if names else ""
    report = f"report-{n}.json"
    out = shlex.quote(str(bench.out))
    code, _ = await bench.shell(f"GOBIN={out} go install {_TOOL}", bench.deadline)
    if code:
        logger.warning("planted bugs (go): go install failed, exit %d", code)
        raise NotDone("tool", "Gremlins did not start, it needs Go 1.27")
    # The tests of a bug are in a process group of their own, so the end of the command does not
    # stop them: the tool does, on a signal. TMPDIR: the first run of the tests has no such stop, and
    # leaves files. `/dev/null`: the `.gremlins.yaml` of the repo could turn the run off. `-i` and
    # `--coverpkg`: also the tests of the other packages of the module. The tool halves `--workers`:
    # one bug at a time, because the tests of two share the files with a fixed name in TMPDIR.
    left = bench.deadline - asyncio.get_running_loop().time() - _STOP
    code, output = await bench.shell(
        f"export TMPDIR={out} && cd {shlex.quote(str(bench.repo / module))} || exit;"
        f" {out}/gremlins unleash --config /dev/null --diff {shlex.quote(bench.base)}"
        f" --coverpkg ./... -i --workers 2 --output {out}/{report}{exclude} & tool=$!;"
        f" (sleep {max(left, 0):.0f}; kill $tool) >/dev/null 2>&1 & wait $tool",
        bench.deadline,
    )
    if code in _STOPPED:
        raise TimeoutError
    if not (bench.out / report).exists():
        logger.warning("planted bugs (go): Gremlins gave no report, exit %d", code)
        if _RED.search(output):
            raise NotDone("baseline", "the tests fail before a bug is planted")
        if "failed to gather coverage" in output:
            raise NotDone("baseline", "Go cannot download, build or test the module")
        raise NotDone("tool", "Gremlins stopped on an error")
    return Tried(tuple(read_report(bench.read(report), module)))


def _is_generated(path: Path) -> bool:
    above = _PACKAGE.split(path.read_text("utf-8", "replace"), maxsplit=1)[0]
    return bool(_GENERATED.search(above))


def read_report(text: str, module: PurePath) -> list[Bug]:
    """The bugs of a report, whose paths start at the module. A bug that did not run is left out,
    but not one that no test reaches."""
    bugs = []
    try:
        data = json.loads(text)
        nothing = _NOTHING.get(data["verdict"].get("exit_code"))
        for file in data["files"] or ():  # null with no bug
            path = str(module / file["file_name"])
            for bug in file["mutations"]:
                if (result := _RESULTS.get(bug["status"])) is None or (
                    result == "no_test" and _NO_CODE in bug.get("coverage_reason", "")
                ):
                    continue
                # they are there only when the bug ran
                old, new = _short(bug.get("original", "")), _short(bug.get("mutated", ""))
                bugs.append(Bug(path, int(bug["line"]), f"`{old}` was changed to `{new}`", result))
        if nothing and all(b.result == "caught" for b in bugs):  # only by the time limit
            raise NotDone("tool", nothing)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        raise NotDone("report", "the report of Gremlins cannot be read") from None
    return bugs


def _short(text: str) -> str:
    return " ".join(text.split())[:_TEXT]
