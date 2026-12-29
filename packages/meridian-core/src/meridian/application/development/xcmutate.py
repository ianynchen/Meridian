"""Planted bugs for Swift packages with xcmutate (MERIDIAN-279), an `Adapter` of `plantedbugs.py`:
starts the tool and reads its report."""

import asyncio
import json
import logging
import re
import shlex
import sys
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Reason,
    Target,
    Tried,
    run_each,
)
from meridian.application.development.plantedfindings import Bug, Result

logger = logging.getLogger(__name__)

_VERSION = "0.22.0"
_NAME = f"xcmutate-{_VERSION}-macos-universal"
_URL = f"https://github.com/RyoHirota68/xcmutate/releases/download/v{_VERSION}/{_NAME}.tar.gz"
_SHA256 = "c74855f375dd5ea0be1098f40f919f2bde87f55b61255927dae363d49d80154a"
_MANIFEST = re.compile(r"Package(@swift-.*)?\.swift")
#: The seconds that the tool has to stop its tests and to write its report.
_STOP = 10
#: No usual test sees a log. The tool knows the usual names itself. Not `log`: also a function of
#: mathematics.
_CONFIG = "aridCalls: [logger, Logger]\n"
#: The exit codes of a run with a report. With 7 some bugs could not run.
_ENDED = (0, 7)
_TIME = "the time limit"
#: What the tool says when its time limit comes, also before the error of a build that it stopped.
_CUT = re.compile(r"^xcmutate: the time limit \(", re.MULTILINE)
_NO_TEST = "no test for the code of the package"
#: What it says when it stops.
_STOPS: tuple[tuple[str, Reason, str], ...] = (
    (r"\[baseline\] no tests ran", "no_tests", _NO_TEST),
    (r"\[baseline\]", "baseline", "the tests fail before a bug is planted"),
    (r"\[build\] .*wrote no test product", "no_tests", _NO_TEST),
    (r"\[build\]", "tool", "Swift cannot build the package with `swift build`"),
)
_RESULTS: dict[str, Result] = {
    "Killed": "caught",
    "Crash": "caught",
    "Timeout": "caught",
    "Survived": "not_caught",
    "NotReached": "no_test",
}
_NOT_RUN = ("RunnerError", "NotActivated")
#: The other reasons are places where the tool never plants a bug.
_IGNORED = {
    "inactive-if-config": "not in the build of the tests on this system",
    "disabled-by-comment": "a comment turns the bugs off",
}
#: The types of target whose code no test can run.
_NEVER_TESTED = ("plugin", "snippet")
_TEXT = 300


class Xcmutate:
    language = "swift"

    def takes(self, path: str) -> bool:
        file = PurePosixPath(path)
        return (
            file.suffix == ".swift"
            and not _MANIFEST.fullmatch(file.name)
            and not {"Pods", "Carthage"} & set(file.parts[:-1])
        )

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        if sys.platform != "darwin":
            raise NotDone("runner", "the tool for Swift runs only on macOS")
        package_of = partial(_package_of, bench.repo)
        packages = {package_of(t.path) for t in targets}
        return await run_each(
            "xcmutate", "package", targets, package_of, partial(_run, bench, packages)
        )


def _package_of(repo: Path, path: str) -> PurePosixPath:
    above = PurePosixPath(path).parents
    return next((f for f in above if (repo / f / "Package.swift").is_file()), above[-1])


async def _run(
    bench: Bench, packages: Collection[PurePosixPath], n: int, package: PurePosixPath,
    files: Mapping[str, Collection[int]],
) -> Tried:  # fmt: skip
    if not (bench.repo / package / "Package.swift").is_file():
        raise NotDone("runner", "no Swift package for the file")
    left_out = await _not_in_tests(bench, n, package, files)
    files = {path: lines for path, lines in files.items() if path not in left_out}
    if not files:
        return Tried((), note=_note(left_out), not_tried=left_out)
    out = shlex.quote(str(bench.out))
    # for each package: the tests of the one before could change the tool
    code, _ = await bench.shell(
        f"cd {out} && curl -fsSL -o {_NAME}.tar.gz {_URL}"
        f" && echo '{_SHA256}  {_NAME}.tar.gz' | shasum -a 256 -c && tar xzf {_NAME}.tar.gz",
        bench.deadline,
    )
    if code:
        logger.warning("planted bugs (swift): the download of xcmutate failed, exit %d", code)
        raise NotDone("tool", "xcmutate cannot be downloaded")
    left = int(bench.deadline - asyncio.get_running_loop().time()) - _STOP
    if left < 1:
        raise TimeoutError
    # a package below this one has its own run, with its own tests
    below = [f"{p}/**" for p in packages if p != package and p.is_relative_to(package)]
    exclude = "".join(f" --exclude {shlex.quote(p)}" for p in sorted(below))
    bench.write(f"config-{n}.yml", _CONFIG)
    # SWIFTPM_BUILD_DIR: the tool looks for the tests in the usual build folder. NSUnbufferedIO: else
    # a crash loses the end of the output, and the tool cannot say that it was one. `--config` and
    # `--accepted`: files of the repo could turn the bugs off. `--disable-sandbox`: macOS refuses the
    # sandbox of Swift in that of the run. The log is a file: the reason can come before a long output.
    code, _ = await bench.shell(
        f"cd {shlex.quote(str(bench.repo / package))} && env -u SWIFTPM_BUILD_DIR"
        f" NSUnbufferedIO=YES {out}/{_NAME}/xcmutate run --runner swiftpm --package ."
        f" --since {shlex.quote(bench.base)} --config {out}/config-{n}.yml"
        f" --accepted {out}/accepted-{n}.json --work-dir {out}/work-{n}{exclude}"
        f" --enable-operator arithmetic --time-limit {left}s --report json:{out}/report-{n}.json"
        " --build-arg=--disable-sandbox --test-arg=--disable-sandbox"
        f" > {out}/log-{n}.txt 2>&1",
        bench.deadline,
    )
    if code not in _ENDED:
        logger.warning("planted bugs (swift): xcmutate failed, exit %d", code)
        raise _reason(bench.read(f"log-{n}.txt"))
    tried = read_report(bench.read(f"report-{n}.json"), files)
    return replace(
        tried,
        note=" ".join(filter(None, [_note(left_out), tried.note])),
        not_tried={**left_out, **tried.not_tried},
    )


async def _not_in_tests(
    bench: Bench, n: int, package: PurePosixPath, files: Collection[str]
) -> dict[str, str]:
    """The files that no test can run, with the reason: for the tool they are only code that no test
    runs. Empty when Swift cannot read the package: the run of the tool then says why."""
    name, out, folder = f"package-{n}.json", shlex.quote(str(bench.out)), bench.repo / package
    code, _ = await bench.shell(
        f"cd {shlex.quote(str(folder))} && env -u SWIFTPM_BUILD_DIR swift package --disable-sandbox"
        f" --scratch-path {out}/describe-{n} describe --type json > {out}/{name} 2> /dev/null",
        bench.deadline,
    )
    if code:
        return {}
    try:
        # by the file itself: the folder of a target can be a link, or have other letter cases
        kinds = dict[tuple[int, int] | None, str]()
        for target in json.loads(bench.read(name))["targets"]:
            for source in target["sources"]:
                file = _file_id(folder / target["path"] / source)
                # a file can be in two targets
                if target["type"] not in _NEVER_TESTED or file not in kinds:
                    kinds[file] = target["type"]
    except (NotDone, ValueError, KeyError, TypeError, RuntimeError):
        return {}
    kinds.pop(None, None)
    found = {path: kinds.get(_file_id(bench.repo / path)) for path in files}
    return {
        path: "the file is in no target of the package"
        if kind is None
        else f"no test can run a {kind} of the package"
        for path, kind in found.items()
        if kind is None or kind in _NEVER_TESTED
    }


def _file_id(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _reason(said: str) -> NotDone:
    if _CUT.search(said):
        return NotDone("time", _TIME)
    for words, reason, text in _STOPS:
        if re.search(rf"^xcmutate: stopped: {words}", said, re.MULTILINE):
            return NotDone(reason, text)
    return NotDone("tool", "xcmutate stopped on an error")


def read_report(text: str, files: Mapping[str, Collection[int]]) -> Tried:
    """The bugs on the changed lines, `files`, of a report in the tool's own form: the one for
    Stryker does not have the full text of a change."""
    bugs: list[Bug] = []
    left_out: dict[tuple[str, int], str] = {}
    not_run = 0
    try:
        data = json.loads(text)
        # A bug that had no time has only its declaration in the report, not its line. So no line of
        # that declaration is sure to have all its results.
        pending = {key.rsplit("::", 2)[0] for key in data["pendingKeys"]}
        for one in data["results"]:
            mutant, status = one["mutant"], one["status"]
            path, result = mutant["file"], _RESULTS.get(status)
            first, last = mutant["regionLines"]["start"], mutant["regionLines"]["end"]
            lines = [n for n in files.get(path, ()) if first <= n <= last]
            if not lines:
                continue
            if status in _NOT_RUN:
                not_run += 1
                left_out |= {(path, n): "the tool could not run a bug" for n in lines}
            if result is None:
                continue
            line = min(lines)
            bugs.append(Bug(path, line, _change(mutant), result, last if last > line else None))
            if f"{path}::{mutant['enclosingDecl']}" in pending:
                left_out |= {(path, n): _TIME for n in lines}
        for one in data["ignored"]:
            path, line, why = one["file"], one["start"]["line"], _IGNORED.get(one["reason"])
            if why and line in files.get(path, ()):
                left_out[path, line] = why
        not_tried = _not_tried(data, files)
        complete = not data["interrupted"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise NotDone("report", "the report of xcmutate cannot be read") from None
    if not_run and not bugs:
        raise NotDone("tool", "xcmutate could not run a bug")
    more = f"xcmutate could not run {not_run} bug{'' if not_run == 1 else 's'}." if not_run else ""
    return Tried(
        tuple(bugs), complete=complete, note=" ".join(filter(None, [_note(not_tried), more])),
        not_tried=not_tried, left_out=left_out,
    )  # fmt: skip


def _not_tried(data: Any, files: Collection[str]) -> dict[str, str]:
    why = {
        one["file"]: "the file says that it is generated"
        if one["reason"] == "generated-code"
        else "a rule of the tool leaves the file out"
        for one in data["excluded"]["files"]
    } | {path: "the tool cannot read the file" for path, _ in data["skippedFiles"].items()}
    return {path: text for path, text in why.items() if path in files}


def _note(not_tried: Mapping[str, str]) -> str:
    groups = defaultdict[str, list[str]](list)
    for path, why in not_tried.items():
        groups[why].append(path)
    return " ".join(
        f"xcmutate planted no bug in {', '.join(paths[:3])}"
        f"{f' and {len(paths) - 3} more' if len(paths) > 3 else ''}: {why}."
        for why, paths in groups.items()
    )


def _change(mutant: Any) -> str:
    old, new = mutant["original"], mutant["replacement"]
    if new == "":
        return f"`{_short(old)}` was removed"
    if not re.search(r"\w", old):  # only an operator
        old, new = mutant["originalExpression"], mutant["mutatedExpression"]
    return f"`{_short(old)}` was changed to `{_short(new)}`"


def _short(text: str) -> str:
    return " ".join(text.split())[:_TEXT]
