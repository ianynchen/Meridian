"""Planted bugs for Rust with cargo-mutants (MERIDIAN-267), an `Adapter` of `plantedbugs.py`:
starts the tool and reads its report. `cargobuild.py` knows which code is in the build."""

import asyncio
import json
import logging
import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

from meridian.application.development.cargobuild import End, not_in_build
from meridian.application.development.cargofeatures import feature_options
from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Target,
    Tried,
    run_each,
)
from meridian.application.development.plantedfindings import Bug, Result, blocks

logger = logging.getLogger(__name__)

_VERSION = "27.1.0"
_RESULTS: dict[str, Result] = {
    "CaughtMutant": "caught",
    "Timeout": "caught",
    "MissedMutant": "not_caught",
}
#: The exit codes of a run that came to its end: all caught, one not caught, one at its time limit,
#: and no bug planted because the tests or the build fail.
_ENDED = frozenset({0, 2, 3, 4})
#: The last line of the tool after a signal. It keeps the results that it has.
_STOPPED = re.compile(r"^Error: interrupted$", re.MULTILINE)
#: The seconds that the tool has to stop its tests.
_STOP = 10
#: `rustfmt` looks for the mark in the same lines.
_GENERATED = re.compile(r"\A(?:.*\n){0,4}.*@generated")
_NOT_BUILT = "not in the build of the tests on this system"
_TEXT = 300
_UNREADABLE = "the report of cargo-mutants cannot be read"


class CargoMutants:
    language = "rust"

    def takes(self, path: str) -> bool:
        return path.endswith(".rs") and "vendor" not in PurePosixPath(path).parts[:-1]

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        found = await _workspaces(bench, {t.path for t in targets})
        return await run_each(
            "cargo-mutants", "workspace", targets, found.__getitem__, partial(_run, bench)
        )


async def _workspaces(bench: Bench, paths: Collection[str]) -> dict[str, PurePosixPath]:
    """The folder of the workspace of each file. That of its package when cargo names none in the
    clone: the tool then gives the reason."""
    package = {}
    for path in paths:
        above = PurePosixPath(path).parents
        package[path] = next(
            (f for f in above if (bench.repo / f / "Cargo.toml").is_file()), above[-1]
        )
    folders = sorted(set(package.values()))
    asks = "; ".join(
        f"(cd {shlex.quote(str(bench.repo / f))} && cargo locate-project --workspace"
        " --message-format plain || echo)"
        for f in folders
    )
    names = "workspaces.txt"
    await bench.shell(
        f"{{ {asks}; }} 2>/dev/null > {shlex.quote(str(bench.out / names))}", bench.deadline
    )
    root = bench.repo.resolve()
    found = {
        folder: PurePosixPath(Path(line).parent.relative_to(root))
        for folder, line in zip(folders, bench.read(names).split("\n"), strict=False)
        if line and Path(line).parent.is_relative_to(root)
    }
    return {path: found.get(folder, folder) for path, folder in package.items()}


async def _run(
    bench: Bench, n: int, workspace: PurePosixPath, files: Mapping[str, Collection[int]]
) -> Tried:
    if not (bench.repo / workspace / "Cargo.toml").is_file():
        raise NotDone("runner", "no Cargo.toml for the file")
    sources = {
        path: text
        for path in files
        if PurePosixPath(path).is_relative_to(workspace)  # the tool does not look outside
        and not (file := bench.repo / path).is_symlink()  # the tool stops on one
        and not _GENERATED.match(text := file.read_text("utf-8", "replace", newline=""))
    }
    if not sources:
        return Tried(())
    out = shlex.quote(str(bench.out))
    code, _ = await bench.shell(
        f"cd {out} && cargo install --locked --version {_VERSION} cargo-mutants", bench.deadline
    )
    if code:
        logger.warning("planted bugs (rust): cargo install failed, exit %d", code)
        raise NotDone("tool", "cargo-mutants did not start, it needs Rust 1.88")
    # A path outside the workspace works only in place, and the clone is lent. The second
    # `--workspace` is for each `cargo test`, also the one before the first bug: with
    # `--test-workspace`, that one runs only the tests of the changed packages, and a red test of
    # another package catches each bug. The tests of a bug are in a process group of their own, so
    # the end of the command does not stop them: the tool does, on a signal. A tenth of the time is
    # for `not_in_build`.
    left = (bench.deadline - asyncio.get_running_loop().time()) * 0.9 - _STOP
    bench.write(f"{n}.diff", _diff(workspace, files, sources))
    features = await feature_options(bench, n, workspace)
    code, output = await bench.shell(
        f"cd {shlex.quote(str(bench.repo / workspace))} || exit;"
        f' "$CARGO_HOME"/bin/cargo-mutants mutants --no-config --in-place --in-diff {out}/{n}.diff'
        f" {shlex.join(['--workspace', '--cargo-arg=--workspace', *features])}"
        f" --output {out}/{n} & tool=$!;"
        f" (sleep {max(left, 0):.0f}; kill $tool) >/dev/null 2>&1 & wait $tool",
        bench.deadline,
    )
    stopped = bool(_STOPPED.search(output))
    if not stopped and code not in _ENDED:
        logger.warning("planted bugs (rust): cargo-mutants failed, exit %d", code)
        raise NotDone("tool", "cargo-mutants stopped on an error")
    report = f"{n}/mutants.out/outcomes.json"
    if not (bench.out / report).exists():
        if stopped:
            raise TimeoutError
        if not code:  # no place for a bug on the changed lines
            return Tried(())
    text = bench.read(report)
    found = read_report(text, workspace, files, sources)
    if stopped and not found:
        raise TimeoutError
    untested = set[tuple[str, int]]()
    if stopped:
        planned = bench.read(f"{n}/mutants.out/mutants.json")
        untested = _untested(planned, text, workspace, files)
    ends = {end for _, end in found if end}
    absent, sure = await not_in_build(bench, n, workspace, sources, ends, features)
    names = sorted({path for path, _, _ in absent})
    shown = ", ".join(names[:3])
    if not names:
        note = ""
    elif sure:
        note = f"Some code of {shown} is {_NOT_BUILT}, so its bugs do not count."
    else:
        note = (
            f"Cargo could not show that some code of {shown} is in the build of the tests, so its"
            " bugs that no test caught do not count."
        )
    why = _NOT_BUILT if sure else "cargo could not show that this code is in the build"
    return Tried(
        tuple(bug for bug, end in found if end not in absent),
        complete=not stopped,
        note=note,
        left_out=dict.fromkeys(untested, "the time limit")
        | {
            (bug.path, line): why
            for bug, end in found
            if end in absent
            for line in files[bug.path]
            if bug.covers(line)
        },
    )


def _diff(
    workspace: PurePosixPath, files: Mapping[str, Collection[int]], sources: Mapping[str, str]
) -> str:
    """The changed lines that the step gave, as a diff for the tool. One from git for these files
    has each line of a file that was moved."""
    out = []
    for path, source in sources.items():
        name, lines = PurePosixPath(path).relative_to(workspace), source.split("\n")
        # as git: with no tab, the tool does not find a name with a space
        out += [f"--- a/{name}\t", f"+++ b/{name}\t"]
        for a, b in blocks(files[path]):
            out += [f"@@ -{a - 1},0 +{a},{b - a + 1} @@", *(f"+{x}" for x in lines[a - 1 : b])]
    return "\n".join([*out, ""])


def read_report(
    text: str,
    workspace: PurePosixPath,
    files: Mapping[str, Collection[int]],
    sources: Mapping[str, str],
) -> list[tuple[Bug, End | None]]:
    """The bugs on the changed lines, `files`, of a report whose paths start at the workspace. One
    that no test caught comes with the end of its function, if it is in one. A bug that does not
    compile is left out."""
    found: list[tuple[Bug, End | None]] = []
    try:
        for outcome in json.loads(text)["outcomes"]:
            if outcome["scenario"] == "Baseline":
                if outcome["summary"] != "Success":
                    if outcome["phase_results"][-1]["phase"] == "Test":
                        raise NotDone("baseline", "the tests fail before a bug is planted")
                    raise NotDone("tool", "Cargo cannot download or build the workspace")
                continue
            mutant = outcome["scenario"]["Mutant"]
            path = str(workspace / mutant["file"])
            result = _RESULTS.get(outcome["summary"])
            if result is None or path not in sources:
                continue
            first, last = mutant["span"]["start"]["line"], mutant["span"]["end"]["line"]
            line = min((n for n in files[path] if first <= n <= last), default=None)
            if line is None:
                continue
            lines = sources[path].split("\n")
            end = None
            if result == "not_caught" and mutant["function"] is not None:
                place = mutant["function"]["span"]["end"]
                end = path, place["line"], place["column"]
                if lines[end[1] - 1][end[2] - 2] != "}":
                    raise ValueError
            change = _change(mutant, lines)
            found.append((Bug(path, line, change, result, last if last > line else None), end))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        raise NotDone("report", _UNREADABLE) from None
    return found


def _untested(
    planned: str, report: str, workspace: PurePosixPath, files: Mapping[str, Collection[int]]
) -> set[tuple[str, int]]:
    """The changed lines of the bugs that the tool planned before the first one, and that have no
    result in its report. The name of a bug has its place and its change."""
    try:
        outcomes = [x["scenario"] for x in json.loads(report)["outcomes"]]
        done = {x["Mutant"]["name"] for x in outcomes if x != "Baseline"}
        return {
            (path, n)
            for mutant in json.loads(planned)
            if mutant["name"] not in done
            for path in [str(workspace / mutant["file"])]
            for n in files.get(path, ())
            if mutant["span"]["start"]["line"] <= n <= mutant["span"]["end"]["line"]
        }
    except (ValueError, KeyError, TypeError, RecursionError):
        raise NotDone("report", _UNREADABLE) from None


def _change(mutant: Any, lines: list[str]) -> str:
    start, end, new = mutant["span"]["start"], mutant["span"]["end"], mutant["replacement"]
    if mutant["genre"] == "FnValue":
        return f"The body of `{_short(mutant['function']['function_name'])}` was changed to `{_short(new)}`"
    top, bottom = lines[start["line"] - 1], lines[end["line"] - 1]
    a, b = start["column"] - 1, end["column"] - 1
    rows = lines[start["line"] - 1 : end["line"]]
    if mutant["genre"] in ("MatchArm", "StructField"):
        rows[-1] = rows[-1][:b]
        rows[0] = rows[0][a:]
        return f"`{_short('\n'.join(rows))}` was removed"
    return f"`{_short('\n'.join(rows))}` was changed to `{_short(top[:a] + new + bottom[b:])}`"


def _short(text: str) -> str:
    return " ".join(text.split())[:_TEXT]
