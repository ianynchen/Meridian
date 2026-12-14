"""The review brief of a pull request head (MERIDIAN-177): the pure parts. The model's walk
is checked against the diff stat by code, and the texts of the prompt are built from the
run's findings, events and report."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from meridian.application.development.ports import DevEventRow, FindingRow


@dataclass(frozen=True)
class WalkStep:
    path: str
    group: str
    sentence: str
    added: int
    removed: int


def check_walk(
    raw: Sequence[Mapping[str, object]], stat: Mapping[str, tuple[int, int]]
) -> list[WalkStep]:
    """The model's steps in its order, for the files of the diff only and once each, with the
    counts of the stat; a file it left out goes at the end under "Other files"."""
    steps: dict[str, WalkStep] = {}
    for r in raw:
        path = str(r.get("path"))
        if path in stat and path not in steps:
            steps[path] = WalkStep(path, str(r.get("group")), str(r.get("sentence")), *stat[path])
    for path, (added, removed) in stat.items():
        steps.setdefault(path, WalkStep(path, "Other files", "", added, removed))
    return list(steps.values())


def history(finding: FindingRow, events: Sequence[DevEventRow]) -> list[DevEventRow]:
    """The events of one finding, in order: its `finding`, `fix`, `dispute`, `dispute_answer`."""
    return sorted(
        (e for e in events if e.detail.get("finding") == str(finding.id)), key=lambda e: e.id
    )


def _line(e: DevEventRow) -> str | None:
    d = e.detail
    if e.kind == "fix":
        return f"fix: {d.get('commit')}"
    if e.kind == "dispute":
        return f"dispute: {d.get('evidence')}"
    if e.kind == "dispute_answer":
        return f"answer: {'accepted' if d.get('accepted') else 'kept'} — {d.get('reason')}"
    return None


def brief_findings_text(findings: Sequence[FindingRow], events: Sequence[DevEventRow]) -> str:
    """The `$findings` block of the brief prompt: each finding that was not dropped, with what
    happened to it."""
    blocks = []
    for f in findings:
        if f.state == "dropped":
            continue
        lines = [f"- {f.severity} [{f.source}] {f.path}:{f.line} ({f.state}): {f.scenario}"]
        lines += [f"  {t}" for e in history(f, events) if (t := _line(e))]
        blocks.append("\n".join(lines))
    return "\n".join(blocks) or "None."


def gate_text(events: Sequence[DevEventRow], head: str) -> str:
    """The result of the last gate on `head` (else the last gate, marked with its sha)."""
    gates = [e for e in events if e.kind == "gate"]
    if not gates:
        return "No gate ran."
    on_head = [e for e in gates if e.sha == head]
    last = (on_head or gates)[-1]
    body = json.dumps(dict(last.detail), indent=2, default=str)
    return body if on_head else f"on {(last.sha or '')[:7]}\n{body}"


def _items(report: object, key: str) -> list[object]:
    items = report.get(key) if isinstance(report, Mapping) else None
    return list(items) if isinstance(items, list) else []


def calls_text(report: object) -> str:
    """The calls of the run report, one line each."""
    return "\n".join(f"- {c}" for c in _items(report, "calls")) or "None."


def tests_text(report: object) -> str:
    """The tests of the run report, one line each."""
    rows = [t for t in _items(report, "tests") if isinstance(t, Mapping)]
    return "\n".join(f"- {t['scenario']}: {t['path']}::{t['name']}" for t in rows) or "None."
