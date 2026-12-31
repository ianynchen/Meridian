"""The rules of an integration run (MERIDIAN-158): a run that builds the system tests of one
integration work order. One agent writes the tests, a second one corrects the product code, and
code keeps each of them out of the files of the other. Pure: no store, no clone."""

import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from fnmatch import fnmatch
from typing import Literal

from meridian.application.development.languages import (
    is_config,
    is_manifest,
    is_runner_config,
    is_test,
)
from meridian.application.development.ports import (
    EARLIER_TEST,
    SCENARIO_BREAK,
    SCENARIO_TEST,
    BreakResult,
    DevEventRow,
    DevRunRow,
    FindingRow,
    IntegrationRecord,
)
from meridian.application.docmodel.queue import INTEGRATION

__all__ = [
    "Break",
    "IntegrationRecord",
    "Taker",
    "at_head",
    "break_results",
    "corrects",
    "for_tests",
    "is_integration",
    "next_taker",
    "product_changed",
    "protected_of",
    "protected_problems",
    "taker",
    "tester_problems",
]

#: A part of a name that says that a folder or a file is for tests.
_FOR_TESTS = frozenset(
    {
        "test",
        "tests",
        "testing",
        "testutil",
        "testutils",
        "e2e",
        "fixture",
        "fixtures",
        "mock",
        "mocks",
    }
)
#: Between the parts of a name: `-`, `_`, `.` and a change of case.
_PARTS = re.compile(r"[-_.]|(?<=[a-z])(?=[A-Z])|(?<=[A-Z0-9])(?=[A-Z][a-z])")
_COMPOSE = ("compose*.yml", "compose*.yaml", "docker-compose*.yml", "docker-compose*.yaml")

#: The agent that takes a finding.
Taker = Literal["tester", "corrector"]


@dataclass(frozen=True)
class Break:
    """One small change of the product code that the test of `scenario` must find: `old`, which is
    in the file `path` one time, becomes `new`."""

    scenario: str
    path: str
    old: str
    new: str
    why: str


def is_integration(run: DevRunRow) -> bool:
    return run.component == INTEGRATION


def at_head(run: DevRunRow, head: str) -> dict[str, IntegrationRecord]:
    """The field of an integration run that goes with each new head of its pull request: the clone
    never goes back behind a pushed commit. None for a component run."""
    return {"integration": replace(run.integration, head=head)} if run.integration else {}


def break_results(run: DevRunRow) -> Mapping[str, BreakResult] | None:
    """The result of the break of each scenario at the head of the run; None when no scenario step
    ended there with the tests and the breaks of its report."""
    step = run.integration.step if run.integration else None
    return step.breaks if step and step.head == run.head_sha else None


def for_tests(path: str) -> bool:
    """A file that the test agent may change: a test or a file whose path says that it is for
    tests, a Compose file, a configuration file, a package manifest or a lock file. Each other
    file is part of the product, in each format."""
    *folders, name = path.split("/")
    return (
        is_test(path)
        or is_config(path)
        or is_manifest(path)
        or is_runner_config(path)
        or name == "conftest.py"
        or any(fnmatch(name, p) for p in _COMPOSE)
        or any(x.lower() in _FOR_TESTS for part in (*folders, name) for x in _PARTS.split(part))
    )


def product_changed(paths: Sequence[str]) -> bool:
    return not all(for_tests(p) for p in paths)


def protected_of(paths: Sequence[str]) -> tuple[str, ...]:
    """The protected files among the files that the test agent committed, each one time. A
    correction or a merge of the base branch can need a manifest, a lock or a configuration file.
    The configuration of a test runner is protected: it can hide a red test."""
    return tuple(dict.fromkeys(p for p in paths if not is_config(p) and not is_manifest(p)))


def taker(f: FindingRow, protected: Collection[str], code_changed: bool) -> Taker:
    """`detail["taker"]` is there on a finding that one agent gave to the other one.
    `code_changed`: the run changed product code, so a note of the owner can be about it."""
    if handed := f.detail.get("taker"):
        return "tester" if handed == "tester" else "corrector"
    if f.source == SCENARIO_TEST:
        return "corrector"
    if f.source == EARLIER_TEST:  # `fails`: the old test is back; `refused`: the owner kept it
        if f.detail.get("result") == "fails":
            return "corrector"
        return "corrector" if f.detail.get("refused") and code_changed else "tester"
    if f.source == SCENARIO_BREAK or f.path in protected:
        return "tester"
    return "tester" if f.source == "owner" and not code_changed else "corrector"


def next_taker(
    findings: Sequence[FindingRow], protected: Collection[str], code_changed: bool
) -> tuple[Taker, list[FindingRow]]:
    """The agent of the next round and its findings. The test agent goes first, because a
    correction needs a correct test. A break that was not tried is no work: it waits for the
    correction of a red test."""
    findings = [f for f in findings if f.source != SCENARIO_BREAK or "not_tried" not in f.detail]
    of_tester = [f for f in findings if taker(f, protected, code_changed) == "tester"]
    return ("tester", of_tester) if of_tester else ("corrector", list(findings))


def corrects(run: DevRunRow, events: Sequence[DevEventRow]) -> Literal["code", "test"] | None:
    """What the agent of the newest round of an integration run works on; None before a round has a
    session, and for a component run. `events`: oldest first."""
    if run.integration is None:
        return None
    last = next(
        (e for e in reversed(events) if e.kind == "started" and "session" in e.detail), None
    )
    if last is None or "round" not in last.detail:
        return None
    return "test" if last.detail["session"] == run.session_id else "code"


def tester_problems(
    report: Mapping[str, object],
    changed: Sequence[str],
    text_of: Mapping[str, str | None],
    proof: Sequence[str],
) -> list[str]:
    """What is wrong with the work of the test agent, one line each. `changed`: the files of the
    commits of its session; `text_of`: the text at the head of the file of each break."""
    problems = []
    if product := [p for p in changed if not for_tests(p)]:
        problems.append(
            f"Your commits change files that are not for tests: {', '.join(product)}. Change only"
            " the tests and the files that they need. Undo these changes in a new commit."
        )
    entries = report.get("breaks")
    breaks = [b for b in entries if isinstance(b, Mapping)] if isinstance(entries, list) else []
    count = Counter(str(b.get("scenario")) for b in breaks)
    for scenario in proof:
        if count[scenario] == 0:
            problems.append(f"`breaks` has no break for the scenario {scenario}.")
        elif count[scenario] > 1:
            problems.append(
                f"`breaks` has {count[scenario]} breaks for the scenario {scenario}. Give one."
            )
    for b in breaks:
        scenario, path, old, new = (str(b.get(k) or "") for k in ("scenario", "path", "old", "new"))
        of = f"The break of {scenario}:"
        if scenario not in proof:
            problems.append(f"{of} {scenario} is not a scenario of this work order.")
        elif for_tests(path):
            problems.append(f"{of} {path} is for tests. A break changes the product.")
        elif (text := text_of.get(path)) is None:
            problems.append(f"{of} {path} is not a file of the last commit.")
        elif not old:
            problems.append(f"{of} `old` is empty.")
        elif (times := text.count(old)) != 1:
            problems.append(f"{of} `old` is {times} times in {path}. It must be there one time.")
        elif new == old:
            problems.append(f"{of} `new` is equal to `old`, so nothing changes.")
    return problems


def protected_problems(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """What the correction agent did to the protected files, one line each. `before` and `after`
    give the blob id of each file at the start and at the end of its session."""
    return [
        f"You {'changed' if path in after else 'deleted or moved'} the protected file {path}."
        " Put it back as it was."
        for path, blob in before.items()
        if after.get(path) != blob
    ]
