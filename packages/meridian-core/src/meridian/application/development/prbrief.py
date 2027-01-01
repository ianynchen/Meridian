"""The review brief of a pull request head (MERIDIAN-177): the pure parts. The model's walk
is checked against the diff stat by code, and the texts of the prompt are built from the
run's findings, events and report."""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from meridian.application.development.coding import CodingRun, first_line
from meridian.application.development.findings import is_outside
from meridian.application.development.integration import at_head
from meridian.application.development.ports import (
    DevEventRow,
    FindingRow,
    NewEvent,
)
from meridian.application.development.prstep import PrStep, Stop
from meridian.application.development.reviewers import make_reviewer
from meridian.application.development.reviewsession import ReviewFailed

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WalkStep:
    path: str
    group: str
    sentence: str
    added: int
    removed: int


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def check_walk(
    raw: Sequence[Mapping[str, object]], stat: Mapping[str, tuple[int, int]]
) -> list[WalkStep]:
    """The model's steps in its order, for the files of the diff only and once each, with the
    counts of the stat; a file it left out goes at the end under "Other files"."""
    steps: dict[str, WalkStep] = {}
    for r in raw:
        path, group, sentence = (_text(r.get(k)) for k in ("path", "group", "sentence"))
        if path in stat and path not in steps:
            steps[path] = WalkStep(path, group, sentence, *stat[path])
    for path, (added, removed) in stat.items():
        steps.setdefault(path, WalkStep(path, "Other files", "", added, removed))
    return list(steps.values())


def history(finding: FindingRow, events: Sequence[DevEventRow]) -> list[DevEventRow]:
    """The events of one finding, in order: its `finding`, `fix`, `dispute`, `dispute_answer`, and
    the `merge` that overruled it."""
    key = str(finding.id)

    def of(e: DevEventRow) -> bool:
        overruled = e.detail.get("overruled")
        return e.detail.get("finding") == key or (isinstance(overruled, list) and key in overruled)

    return sorted(filter(of, events), key=lambda e: e.id)


def history_text(e: DevEventRow) -> str:
    """What one event of a finding says: the commit of a fix, the evidence of a dispute, "kept
    — <reason>" or "accepted — <reason>" of an answer, that a merge overruled it; empty for any
    other kind."""
    d = e.detail
    if e.kind == "fix":
        return str(d.get("commit"))
    if e.kind == "dispute":
        return str(d.get("evidence"))
    if e.kind == "dispute_answer":
        return f"{'accepted' if d.get('accepted') else 'kept'} — {d.get('reason')}"
    if e.kind == "merge":
        return "overruled at the merge"
    return ""


_PREFIX = {"fix": "fix", "dispute": "dispute", "dispute_answer": "answer"}


def _line(e: DevEventRow) -> str | None:
    return f"{_PREFIX[e.kind]}: {history_text(e)}" if e.kind in _PREFIX else None


def brief_findings_text(findings: Sequence[FindingRow], events: Sequence[DevEventRow]) -> str:
    """The `$findings` block of the brief prompt: each finding of the task that was not dropped, with
    what happened to it."""
    blocks = []
    for f in findings:
        if f.state == "dropped" or is_outside(f):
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


class PrBrief(PrStep):
    STATE = "pr_brief"
    KEY = "brief"
    NOUN = "brief"
    LOG = "brief"

    async def _run_step(self) -> None:
        run, ws, head = self._run, self._ws, self._head
        repo = await self._read_repo()
        if (tip := await ws.reset(run, repo, head)) != head:
            # the owner pushed after the take: the next take reads the new head
            event = NewEvent("meridian", "push", tip, {"outside": True})
            await self._end(event, head_sha=tip, **at_head(run, tip))
            return
        coder = CodingRun(
            self._store, self._documents, self._declaration, run, repo, self._job,
            state="pr_brief",
        )  # fmt: skip
        brief = await coder.read_brief(decisions=False)
        fork = await ws.fork(run, repo)
        package = await ws.package(run, fork, head, limit=self._prompt_chars)
        stat = await ws.numstat(run, fork, head)
        findings = await self._store.findings(run.id)
        events = await self._store.dev_events(run.id)
        reviewer, _ = make_reviewer(
            self._job, repo, run, head, brief=brief.text, instructions=await ws.instructions(run)
        )
        try:
            out = await reviewer.brief(
                brief.text, package, brief_findings_text(findings, events),
                gate_text(events, head), calls_text(run.report), tests_text(run.report),
            )  # fmt: skip
        except ReviewFailed as error:
            raise Stop(f"The brief gave no answer: {first_line(error)}") from error
        raw = out.get("walk")
        walk = check_walk(raw if isinstance(raw, list) else [], stat)
        stored: dict[str, object] = {
            "sha": head,
            **{k: self._clean(_text(out.get(k))) for k in ("overview", "tests", "security")},
            "effort": out.get("effort"),
            "effort_why": self._clean(_text(out.get("effort_why"))),
            "walk": [
                asdict(s) | {"group": self._clean(s.group), "sentence": self._clean(s.sentence)}
                for s in walk
            ],
        }
        await self._end(
            NewEvent("meridian", "brief", head, {"effort": out.get("effort")}),
            brief=stored, brief_sha=head,
        )  # fmt: skip
