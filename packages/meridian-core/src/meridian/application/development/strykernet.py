"""Planted bugs for C# with Stryker.NET (MERIDIAN-275), an `Adapter` of `plantedbugs.py`: starts the
tool. `mutationreport.py` reads its report, and `dotnetprojects.py` has the project of a file and its
solution."""

import contextlib
import json
import logging
import os
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath

from meridian.application.development.dotnetprojects import project_of, projects_of, solution_of
from meridian.application.development.mutationreport import read_report
from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Reason,
    Target,
    Tried,
    run_each,
)
from meridian.application.development.plantedfindings import blocks

logger = logging.getLogger(__name__)

_VERSION = "5.2.0"
#: Files that a tool makes: no test asserts on one.
_MADE = re.compile(r"\.g\.cs$|\.[Dd]esigner\.cs$|(?:^|/)(?:Migrations|obj)/")
#: What can come before the first code of a file. Stryker.NET looks for the mark there.
_HEAD = re.compile(r"(?:\s+|(?://|#)[^\n]*|/\*.*?\*/)*", re.DOTALL)
_GENERATED = re.compile("<auto-?generated")
_WHY_GENERATED = "the file says that it is generated"
_LOGS = ("*logger.*", "_log.*", "log.*", "Console.Write*")
_BLIND = "test coverage capture failed"
_NO_ANALYSIS = "Failed to analyze project builds"
_RED = "the tests fail before a bug is planted"
#: What Stryker.NET says when it stops.
_STOPS: tuple[tuple[str, Reason, str], ...] = (
    ("Initial testrun has", "baseline", _RED),
    ("Initial test run could not be completed", "baseline", _RED),
    ("No test result reported", "no_tests", "no test file for the changed code"),
    ("Test discovery failed", "runner", "Stryker.NET cannot start the tests"),
    ("Initial build failed", "tool", "the solution does not build"),
)


class StrykerNet:
    language = "csharp"

    def takes(self, path: str) -> bool:
        return path.endswith(".cs") and not _MADE.search(path)

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        repo = bench.repo.resolve()  # as the report has it
        sources = {
            path: file.read_text("utf-8-sig", "replace", newline="")
            for path in dict.fromkeys(t.path for t in targets)
            if not (file := repo / path).is_symlink()
        }
        made = [
            path
            for path, text in sources.items()
            if (head := _HEAD.match(text)) and _GENERATED.search(head[0])
        ]
        more = f" and {len(made) - 3} more" if len(made) > 3 else ""
        note = f"Stryker.NET planted no bug in {', '.join(made[:3])}{more}: {_WHY_GENERATED}."
        none = Tried((), note=note if made else "", not_tried=dict.fromkeys(made, _WHY_GENERATED))
        left = [t for t in targets if t.path in sources and t.path not in made]
        if not left:
            return none
        tried = await run_each(
            "Stryker.NET", "project", left,
            lambda path: project_of(repo, path) or PurePosixPath(path).parent,
            partial(_run, bench, repo, sources, {}),
        )  # fmt: skip
        return replace(
            tried,
            note=" ".join(filter(None, [tried.note, none.note])),
            not_tried={**tried.not_tried, **none.not_tried},
        )


async def _run(
    bench: Bench, repo: Path, sources: Mapping[str, str],
    runners: dict[PurePosixPath | None, str], n: int, project: PurePosixPath,
    files: Mapping[str, Iterable[int]],
) -> Tried:  # fmt: skip
    """One project: with several, Stryker.NET does not say which one no test reaches, and red tests
    of one would hide the others. `runners`: the test runner of each solution that was asked."""
    if project.suffix != ".csproj":
        raise NotDone("runner", "no C# project for the file")
    solution = solution_of(repo, project)
    projects = projects_of(repo, solution)
    # Stryker.NET uses a solution only in its folder, and takes one that it finds there
    place = repo / (solution or project).parent
    if solution not in runners:
        restored = [solution] if solution else projects
        runners[solution] = await _runner(bench, repo, place, restored, projects)
    options = {
        **(
            {"solution": str(repo / solution)}
            if solution
            else {"test-projects": [str(repo / p) for p in projects]}
        ),
        "project": str(repo / project),
        "mutate": [
            f"{repo / path}{_ranges(sources[path], lines)}" for path, lines in files.items()
        ],
        "test-runner": runners[solution],
        "reporters": ["json"],
        "concurrency": 1,  # the tests of two bugs could share a file or a port
        "break-on-initial-test-failure": True,
        "ignore-mutations": ["string"],
        "ignore-methods": _LOGS,
    }
    config, log, report = f"config-{n}.json", f"log-{n}.txt", f"report-{n}"
    bench.write(config, json.dumps({"stryker-config": options}))
    paths = [shlex.quote(str(bench.out / name)) for name in (config, report, log)]
    try:
        # in a file: the reason can come before a long output of a test
        code, _ = await bench.shell(
            f"cd {shlex.quote(str(place))} && dotnet tool exec dotnet-stryker@{_VERSION} --yes --"
            f" -f {paths[0]} -O {paths[1]} > {paths[2]} 2>&1",
            bench.deadline, local_ports=True,  # it talks to the tests over one
        )  # fmt: skip
    finally:
        _put_back(repo)
    _check(code, " ".join(bench.read(log).split()))  # its lines have at most 80 characters
    bugs = read_report(
        bench.read(f"{report}/reports/mutation-report.json"), "Stryker.NET",
        lambda name: os.path.relpath(name, repo),
    )  # fmt: skip
    return Tried(tuple(bugs))


async def _runner(
    bench: Bench, repo: Path, place: Path, restored: Sequence[PurePosixPath],
    projects: Sequence[PurePosixPath],
) -> str:  # fmt: skip
    """`mtp` when a test project uses the Microsoft Testing Platform (xunit v3). With the wrong
    runner Stryker.NET stops, or sees no test. Only the packages of a project say it."""
    restore, ask = (
        f"for p in {shlex.join(str(repo / p) for p in paths)}; do dotnet {command}; done"
        for paths, command in (
            (restored, 'restore "$p" > /dev/null'),
            (projects, 'msbuild "$p" -getProperty:IsTestingPlatformApplication'),
        )
    )
    code, _ = await bench.shell(
        f"cd {shlex.quote(str(place))} && {{ {restore}; {ask}; }} | grep -qix true", bench.deadline
    )
    return "vstest" if code else "mtp"


def _ranges(text: str, lines: Iterable[int]) -> str:
    """The lines as Stryker.NET wants them: from and to a character of the file, in UTF-16."""
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line.encode("utf-16-le")) // 2 + 1)
    return "".join(f"{{{starts[a - 1]}..{starts[b]}}}" for a, b in blocks(lines))


def _put_back(repo: Path) -> None:
    """Stryker.NET leaves its copy of each DLL next to the tests, and the DLL with the bugs when the
    time limit stops it. Git ignores both."""
    for kept in repo.rglob("*.dll.stryker-unchanged"):
        with contextlib.suppress(OSError):
            kept.replace(kept.with_suffix(""))


def _check(code: int, said: str) -> None:
    """A `NotDone` when the tool has no result, or one that is not right."""
    if _BLIND in said:  # it then goes on and reports each bug as not caught
        raise NotDone("no_tests", "Stryker.NET saw no test that runs code of the project")
    if not code:
        return
    logger.warning("planted bugs (csharp): Stryker.NET failed, exit %d", code)
    for words, reason, text in _STOPS:
        if words in said:
            raise NotDone(reason, text)
    if _NO_ANALYSIS in said and "failed for frameworks" not in said:
        raise NotDone("no_tests", "no test project refers to the project")
    if f"Version: {_VERSION}" not in said:
        raise NotDone("tool", "Stryker.NET did not start, it needs the .NET SDK 10")
    raise NotDone("tool", "Stryker.NET stopped on an error")
