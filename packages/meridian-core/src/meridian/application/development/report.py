"""The coding agent's report (development stage spec, "The report contract"): its schema, the
code check of a report against the clone, and the cleaning of each text of a run that the
page shows (pure)."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from meridian.application.development.integration import Break, IntegrationRecord
from meridian.application.development.workspace import Access, CloneState
from meridian.application.systems.model import strip_userinfo

if TYPE_CHECKING:  # `earlierlinks` imports this module
    from meridian.application.development.earlierlinks import Link

_TEXT: dict[str, object] = {"type": "string"}


def _object(fields: Mapping[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(fields),
        "properties": dict(fields),
    }


_TEST_FIELDS: dict[str, object] = {
    "scenario": _TEXT,
    "path": {
        "type": "string",
        "description": "The test file, relative to the root of the clone.",
    },
    "name": _TEXT,
    "command": {
        "type": "string",
        "description": "The shell command that runs only this test, from the root of the clone.",
    },
}
_TEST = _object(_TEST_FIELDS)
_CHANGED: dict[str, object] = {
    "type": "array",
    "description": (
        "Each test that was there before and that you changed, moved or removed. Also one entry"
        " for a file that was there before when you only added tests to it."
    ),
    "items": _object(
        {
            "path": {
                "type": "string",
                "description": "The test file, relative to the root of the clone.",
            },
            "name": _TEXT,
            "why": _TEXT,
        }
    ),
}
_FIELDS: dict[str, object] = {
    "status": {"enum": ["done", "design_gap", "needs_services"]},
    "summary": _TEXT,
    "calls": {"type": "array", "items": _TEXT},
    "tests": {"type": "array", "items": _TEST},
    "changed_tests": _CHANGED,
    "gap": {
        "anyOf": [
            _object({"missing": _TEXT, "touches": _TEXT, "question": _TEXT}),
            {"type": "null"},
        ]
    },
    "needs": {
        "anyOf": [
            _object(
                {
                    "scenario": _TEXT,
                    "service": {
                        "type": "string",
                        "description": "Only the name of the service, such as PostgreSQL.",
                    },
                }
            ),
            {"type": "null"},
        ]
    },
}
SCHEMA = _object(_FIELDS)
_SYSTEM_TEST = _object(
    {
        **_TEST_FIELDS,
        "services": {
            "enum": ["none", "local", "docker"],
            "description": "What the test needs: `local` is a port of this machine.",
        },
    }
)
_BREAK = _object(
    {
        "scenario": _TEXT,
        "path": {
            "type": "string",
            "description": "A file of the product, relative to the root of the clone.",
        },
        "old": {"type": "string", "description": "The text to change, one time in the file."},
        "new": _TEXT,
        "why": _TEXT,
    }
)
#: The report of the test agent of an integration run.
TESTER_SCHEMA = _object(
    {
        **_FIELDS,
        "tests": {"type": "array", "items": _SYSTEM_TEST},
        "breaks": {"type": "array", "items": _BREAK},
    }
)


def _answer(*actions: str) -> dict[str, object]:
    return _object(
        {
            "id": _TEXT,
            "action": {"enum": list(actions)},
            "commit": {"type": "string", "description": "The short SHA; empty if disputed."},
            "evidence": {"type": "string", "description": "Empty if fixed."},
        }
    )


_RUNS: dict[str, object] = {
    "type": "array",
    "items": _object({"command": _TEXT, "result": _TEXT}),
}
FIX_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answers", "tests", "proof", "changed_tests"],
    "properties": {
        "answers": {"type": "array", "items": _answer("fixed", "disputed")},
        "tests": _RUNS,
        "proof": {"type": "array", "items": _TEST},
        "changed_tests": _CHANGED,
    },
}
#: The answer of a round of either agent of an integration run.
INTEGRATION_FIX_SCHEMA = _object(
    {
        "answers": {"type": "array", "items": _answer("fixed", "disputed", "other_agent")},
        "tests": _RUNS,
        "proof": {"type": "array", "items": _SYSTEM_TEST},
        "changed_tests": _CHANGED,
        "breaks": {"type": "array", "items": _BREAK},
    }
)
_GAP_FIELDS = ("missing", "touches", "question")
_NEEDS_FIELDS = ("scenario", "service")
_SHOWN = 3  # the uncommitted files that a problem names


@dataclass(frozen=True)
class FixOutcome:
    """The answer of a fix round: for each finding `fixed` with its commit, or `disputed` or
    `other_agent` with its evidence; `failed` is one clean line when the round gave no valid answer.
    `integration`: what an integration run keeps from now on."""

    answers: dict[UUID, tuple[Literal["fixed", "disputed", "other_agent"], str]]
    failed: str | None
    proof: tuple[dict[str, object], ...] = ()  # the test entries that the round changed
    breaks: tuple[Break, ...] = ()  # the breaks that the round changed
    integration: IntegrationRecord | None = None
    changed_tests: tuple[dict[str, object], ...] = ()  # earlier tests, each with its reason


def gap_of(report: Mapping[str, object]) -> dict[str, str] | None:
    """The three texts of a design gap, or None when one is missing or blank."""
    return _texts(report.get("gap"), _GAP_FIELDS)


def needs_of(report: Mapping[str, object]) -> dict[str, str] | None:
    """The scenario and the service that the run does not have, or None when one is missing."""
    return _texts(report.get("needs"), _NEEDS_FIELDS)


def _texts(value: object, fields: Sequence[str]) -> dict[str, str] | None:
    if not isinstance(value, Mapping):
        return None
    texts = {k: value.get(k) for k in fields}
    if not all(isinstance(t, str) and t.strip() for t in texts.values()):
        return None
    return {k: str(t).strip() for k, t in texts.items()}


def report_problems(
    report: Mapping[str, object],
    state: CloneState,
    branch: str,
    proof: Sequence[str],
    found: Collection[str],
    clone: Sequence[str],
    *,
    access: Access,
) -> list[str]:
    """What is wrong with `report` and the clone, one line each; [] when nothing is. `proof`:
    the scenarios of the work order; `found`: the test paths that are files at the head;
    `clone`: the forms of the clone's root; `access`: what the switch for local services gives
    the session."""
    problems = []
    if state.branch != branch:
        problems.append(
            f"The clone is on the branch {state.branch or '(none)'}. Go back to the branch"
            f" {branch} with your commits."
        )
    gap = report.get("status") == "design_gap"
    needs = report.get("status") == "needs_services"
    if not (gap or needs) and not state.commits:
        problems.append("The branch has no commit since the base. Commit your work.")
    if state.dirty:
        shown = ", ".join(state.dirty[:_SHOWN])
        more = len(state.dirty) - _SHOWN
        problems.append(
            f"These files are not committed: {shown}{f' and {more} more' if more > 0 else ''}."
            " Commit the finished work or undo it."
        )
    if gap:
        if gap_of(report) is None:
            problems.append("A design gap needs `gap` with `missing`, `touches` and `question`.")
        return problems
    if needs:
        return problems + _needs_problems(report, proof, access)
    tests = [t for t in _list(report.get("tests")) if isinstance(t, Mapping)]
    for scenario in proof:
        entries = [t for t in tests if t.get("scenario") == scenario]
        if not entries:
            problems.append(f"`tests` has no entry for the scenario {scenario}.")
        for entry in entries:
            problems += _entry_problems(entry, scenario, found, clone)
    return problems


def _needs_problems(
    report: Mapping[str, object], proof: Sequence[str], access: Access
) -> list[str]:
    needs = needs_of(report)
    if needs is None:
        return ["The status `needs_services` needs `needs` with `scenario` and `service`."]
    problems = []
    if needs["scenario"] not in proof:
        problems.append(
            f"`needs` names {needs['scenario']}, which is not a `proof` scenario of the work order."
        )
    if access.docker and access.local_ports:
        problems.append(
            "The status `needs_services` is not right: the run has Docker and local services."
            " Start the service with Compose or Testcontainers. When you cannot get it, use a"
            " stand-in, and say so in `summary`."
        )
    return problems


def _entry_problems(
    entry: Mapping[str, object], scenario: str, found: Collection[str], clone: Sequence[str]
) -> list[str]:
    """What is wrong with one test entry of `scenario`: its file and its command."""
    path = str(entry.get("path", ""))
    problems = []
    if in_clone(path, clone) is None:
        problems.append(
            f"The test file {path} of the scenario {scenario} is outside the clone."
            " Give its path relative to the root of the clone."
        )
    elif path not in found:
        problems.append(
            f"The test file {path} of the scenario {scenario} is not in the last commit."
        )
    if not str(entry.get("command", "")).strip():
        problems.append(
            f"The test {entry.get('name', '')} of the scenario {scenario} has no command."
        )
    return problems


def merge_proof(
    report: Mapping[str, object],
    entries: Sequence[Mapping[str, object]],
    key: Literal["tests", "breaks"] = "tests",
) -> dict[str, object]:
    """`report` with the entries of `key` of each scenario in `entries` replaced by `entries`."""
    changed = {e.get("scenario") for e in entries}
    kept = [
        t
        for t in _list(report.get(key))
        if not isinstance(t, Mapping) or t.get("scenario") not in changed
    ]
    return {**report, key: [*kept, *entries]}


def merge_round(report: object, outcome: FixOutcome) -> dict[str, object] | None:
    """`report` with the tests, the breaks and the changed earlier tests of a fix round; None when
    it has none."""
    if not (outcome.proof or outcome.breaks or outcome.changed_tests):
        return None
    merged = merge_proof(report if isinstance(report, Mapping) else {}, outcome.proof)
    if outcome.breaks:
        merged = merge_proof(merged, [asdict(b) for b in outcome.breaks], "breaks")
    if outcome.changed_tests:
        merged["changed_tests"] = [*_list(merged.get("changed_tests")), *outcome.changed_tests]
    return merged


def changed_problems(
    report: Mapping[str, object], touched: "Sequence[Link]", clone: Sequence[str] = ()
) -> list[str]:
    """One line for each file of `touched` with no entry in `changed_tests`. `clone`: the forms
    of the clone's root."""
    given = {
        in_clone(str(e.get("path", "")), clone)
        for e in _list(report.get("changed_tests"))
        if isinstance(e, Mapping) and str(e.get("why", "")).strip()
    }
    scenarios: dict[str, dict[str, None]] = {}
    for link in touched:
        if link.path not in given:
            scenarios.setdefault(link.path, {})[link.scenario] = None
    problems = []
    for path, of_file in scenarios.items():
        shown = ", ".join(list(of_file)[:_SHOWN])
        more = len(of_file) - _SHOWN
        problems.append(
            f"You changed {path}, which has the test of {shown}"
            f"{f' and {more} more' if more > 0 else ''}. Add an entry to `changed_tests` for each"
            " test that you changed, moved or removed there, with the reason. When you only added"
            " tests, say so."
        )
    return problems


def fix_problems(
    answer: Mapping[str, object],
    findings: Mapping[str, str | None],
    commits: Collection[str],
    state: CloneState,
    proof: Sequence[str],
    found: Collection[str],
    clone: Sequence[str],
    *,
    refused: Collection[str],
    answered: Collection[str] = (),
    handed: Collection[str] = (),
    conflicts: Collection[str] = (),
) -> list[str]:
    """What is wrong with a fix round's `answer`, one line each; [] when nothing is.
    `findings`: the id of each finding of the round and its test scenario (None if it has
    none); `commits`: the short and full SHAs since the round began; `proof`, `found`, `clone`:
    as for `report_problems`, for the entries of `proof`; `refused`: the ids of the findings whose
    exception the owner refused. In an integration run, `answered`: those of the system tests about
    which the owner answered a question; `handed`: those that an agent gave away already;
    `conflicts`: those of a merge conflict, which Meridian gave to the agent of its files."""
    ids = findings.keys()
    entries_of = [e for e in _list(answer.get("proof")) if isinstance(e, Mapping)]
    problems = []
    for entry in entries_of:
        scenario = str(entry.get("scenario", ""))
        if scenario in proof:
            problems += _entry_problems(entry, scenario, found, clone)
        else:
            problems.append(
                f"`proof` has an entry for {scenario}, which is not a scenario of the work order."
            )
    changed = [e for e in _list(answer.get("breaks")) if isinstance(e, Mapping)]
    given = {e.get("scenario") for e in (*entries_of, *changed)}
    entries = [e for e in _list(answer.get("answers")) if isinstance(e, Mapping)]
    seen: set[str] = set()
    for entry in entries:
        fid = str(entry.get("id", ""))
        if fid not in ids:
            problems.append(
                f"`answers` has an entry for {fid}, which is not a finding of this round."
            )
            continue
        if fid in seen:
            problems.append(f"`answers` has two entries for the finding {fid}.")
            continue
        seen.add(fid)
        if entry.get("action") == "fixed":
            sha = str(entry.get("commit", ""))
            # a wrong command or break needs no commit: its new entry is the fix
            if sha not in commits and not (not sha and findings[fid] in given - {None}):
                problems.append(
                    f"The finding {fid} is `fixed` with {sha or 'no commit'}, which is not a commit of this round."
                )
        elif entry.get("action") == "other_agent" and fid in conflicts:
            problems.append(
                f"The finding {fid} is `other_agent`, but Meridian gave this conflict to you because"
                " of its files. Resolve the whole merge, or dispute the finding."
            )
        elif entry.get("action") == "other_agent" and fid in handed:
            problems.append(
                f"The finding {fid} is `other_agent`, but it was given already, one time. Answer it"
                " yourself."
            )
        elif fid in answered:
            problems.append(
                f"The finding {fid} is `{entry.get('action')}`, but the owner answered the question"
                " about this system test: read the answer. When it shows that the product is wrong,"
                " correct the product. When it shows that the test is wrong, give the same answer"
                " again."
            )
        elif fid in refused:
            problems.append(
                f"The finding {fid} is `{entry.get('action')}`, but the owner refused the exception:"
                " fix the code."
            )
        elif not str(entry.get("evidence", "")).strip():
            problems.append(f"The finding {fid} is `{entry.get('action')}` without evidence.")
    problems += [f"`answers` has no entry for the finding {i}." for i in sorted(set(ids) - seen)]
    if state.dirty:
        shown = ", ".join(state.dirty[:_SHOWN])
        more = len(state.dirty) - _SHOWN
        problems.append(
            f"These files are not committed: {shown}{f' and {more} more' if more > 0 else ''}."
            " Commit the finished work or undo it."
        )
    return problems


def in_clone(path: str, clone: Sequence[str]) -> str | None:
    """`path` relative to the root of the clone (`clone`: the forms of the root): without
    `./`, and without the root when it is absolute; None when it is outside the clone."""
    for root in clone:
        if path.startswith(f"{root}/"):
            path = path[len(root) + 1 :]
            break
    while path.startswith("./"):
        path = path[2:]
    if path.startswith(("/", "~")) or ".." in path.split("/"):
        return None
    return path


def test_paths(report: Mapping[str, object]) -> set[str]:
    return {str(t.get("path", "")) for t in _list(report.get("tests")) if isinstance(t, Mapping)}


def break_paths(report: Mapping[str, object]) -> set[str]:
    return {str(b.get("path", "")) for b in _list(report.get("breaks")) if isinstance(b, Mapping)}


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


#: A color code (`ESC[31m`) or a terminal link (`ESC]8;;file:///…`) of a command's output.
_TERMINAL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
#: A scheme-less `user:password@`, after `strip_userinfo` took the ones in a URL.
_USERINFO = re.compile(r"[^\s/:@'\"]+:[^\s/@'\"]+@")
#: A URL with a host is kept whole; `file:///…` has none, so its path is hidden.
_URL = r"[A-Za-z][\w+.-]*://(?!/)[^\s'\"]*"
_WORD = r"(?<![\w.~/$-])"
#: A path starts a word (`s/a/b/` and `./x` are no paths), or follows a short option: `-I/usr/x`.
_BEFORE = rf"(?:{_WORD}|(?<={_WORD}-[A-Za-z]))"
_BODY = r"(?:\\.|[^\s'\";|&<>()`,:=])*"
#: The top folders of macOS and Linux: in prose (`GET /orders`) only these are local paths.
_LOCAL = (
    r"(?:Users|home|private|tmp|var|etc|opt|usr|root|Volumes|Library|Applications|System|mnt"
    r"|srv|bin|sbin|dev|proc|sys|nix|run|workspace|work|data)(?![\w.-])"
)


def _paths(first: str) -> re.Pattern[str]:
    quoted = rf"(?<=[\"'])(?:~/|/{first})[^\"'\n]*"
    bare = rf"{_BEFORE}(?:~/|/{first}){_BODY}"
    return re.compile(rf"({_URL})|{quoted}|{bare}")


_ANY_PATH = _paths(r"(?=[^\s'\"])")
_LOCAL_PATH = _paths(rf"/*{_LOCAL}")  # also `file:///Users/…`


def clean(text: str, hide: Sequence[str], *, limit: int | None = 300, prose: bool = False) -> str:
    """`text` as one line for the page, an event or the store: no color codes, each text of
    `hide` (the run folder) as `.`, no `user:password@`, each other local path as `<path>`, at
    most `limit` characters. With `prose` (an agent's sentence, not a command) only a path under a top
    folder of the machine is local: `/orders/{id}` stays."""
    text = _TERMINAL.sub("", text)  # first: a code can hold a path, or stand inside one
    for path in sorted(hide, key=len, reverse=True):
        text = text.replace(path, ".")
    text = _USERINFO.sub("", strip_userinfo(text))
    pattern = _LOCAL_PATH if prose else _ANY_PATH
    text = pattern.sub(lambda m: m.group(1) or "<path>", text)
    text = " ".join(text.split())
    return text if limit is None else text[:limit]
