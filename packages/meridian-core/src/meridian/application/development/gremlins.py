"""Planted bugs for Go with Gremlins (MERIDIAN-266), an `Adapter` of `plantedbugs.py`: starts the
tool and reads its report."""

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

_TOOL = "github.com/go-gremlins/gremlins/cmd/gremlins@v0.6.0"
#: Else each bug of a module in a subfolder is SKIPPED. The sandbox has git settings of its own in
#: GIT_CONFIG_PARAMETERS, which git reads too.
_GIT = "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.relative GIT_CONFIG_VALUE_0=true"
_RESULTS: dict[str, Result] = {
    "KILLED": "caught",
    "TIMED OUT": "caught",
    "LIVED": "not_caught",
    "NOT COVERED": "no_test",
}
#: The types that are on by default. The report has no text of the change.
_CHANGES = {
    "CONDITIONALS_BOUNDARY": "The limit of the comparison at column {} was changed"
    " (for example `<` to `<=`)",
    "CONDITIONALS_NEGATION": "The comparison at column {} was changed to its opposite"
    " (for example `==` to `!=`)",
    "ARITHMETIC_BASE": "The arithmetic operator at column {} was changed (for example `+` to `-`)",
    "INCREMENT_DECREMENT": "At column {}, `++` was changed to `--`, or `--` to `++`",
    "INVERT_NEGATIVES": "The `-` at column {} was changed to `+`",
}
_OTHER = "The code at column {} was changed"
_GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$", re.MULTILINE)
_PACKAGE = re.compile(r"^package\s", re.MULTILINE)
_DECLARATION = re.compile(r"^(?:func|const|var|type)\b", re.MULTILINE)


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


async def _run(bench: Bench, n: int, module: PurePosixPath, files: Collection[str]) -> list[Bug]:
    if not (bench.repo / module / "go.mod").is_file():
        raise NotDone("runner", "no Go module for the file")
    texts = {path: _read(bench.repo / path) for path in files}
    generated = [p for p, t in texts.items() if _GENERATED.search(_PACKAGE.split(t, 1)[0])]
    for path in generated:
        del texts[path]
    if not texts:
        return []
    folder = shlex.quote(str(bench.repo / module))
    copy = shlex.quote(str(bench.out / f"copy-{n}"))
    # the tool runs the tests in a copy of the module, and each failure there is a caught bug: also
    # that of a `replace` with `../lib`, or of a `go.work`, which the copy does not have
    code, _ = await bench.shell(
        f"cp -R {folder} {copy} && cd {copy} && go test ./...", bench.deadline
    )
    if code:
        raise NotDone("baseline", "the tests fail in a copy of the module")
    report = f"report-{n}.json"
    # `.`: a comma would split the pattern, and other characters have a meaning in it
    names = (re.sub(r"[^\w/]", ".", str(PurePosixPath(p).relative_to(module))) for p in generated)
    exclude = f" --exclude-files {shlex.quote(f'^({"|".join(names)})$')}" if generated else ""
    # A bug that is slower than the first run of the tests times the coefficient counts as caught.
    # That run is too fast when its results are cached; with the default of 3 also when only its
    # build is.
    code, output = await bench.shell(
        f"cd {folder} && go clean -testcache && {_GIT} go run {_TOOL} unleash"
        f" --diff {shlex.quote(bench.base)} --coverpkg ./... -i --timeout-coefficient 10"
        f" --output {shlex.quote(str(bench.out / report))}{exclude}",
        bench.deadline,
    )
    # the exit code can come from a threshold in the `.gremlins.yaml` of the repo
    if not (bench.out / report).exists():
        if not code and "No results to report" in output:
            return []
        logger.warning("planted bugs (go): Gremlins gave no report, exit %d", code)
        if "failed to gather coverage" in output:
            raise NotDone("baseline", "the tests fail before a bug is planted")
        raise NotDone("tool", "Gremlins did not start")
    return [
        b
        for b in read_report(bench.read(report), module)
        # it also goes through the modules inside this one
        if b.path in texts and not (b.result == "no_test" and _no_code(texts[b.path], b.line))
    ]


def _read(path: Path) -> str:
    """The text of a file that the agent could change, or nothing."""
    try:
        # `is_file`: a pipe would block
        return path.read_text("utf-8", "replace") if path.is_file() else ""
    except OSError:
        return ""


def _no_code(text: str, line: int) -> bool:
    """Whether the line is in a `const`, `var` or `type` outside a function: Go measures no coverage
    there."""
    above = _DECLARATION.findall("\n".join(text.split("\n")[:line]))
    return bool(above) and above[-1] != "func"


def read_report(text: str, module: PurePath) -> list[Bug]:
    """The bugs of a report, whose paths start at the module. A bug that did not run is left out,
    but not one that no test reaches."""
    bugs = []
    try:
        for file in json.loads(text)["files"]:
            path = str(module / file["file_name"])
            for bug in file["mutations"]:
                if (result := _RESULTS.get(bug["status"])) is None:
                    continue
                change = _CHANGES.get(bug["type"], _OTHER).format(int(bug["column"]))
                bugs.append(Bug(path, int(bug["line"]), change, result))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        raise NotDone("report", "the report of Gremlins cannot be read") from None
    return bugs
