"""The review brief of a pull request head (MERIDIAN-177): the pure parts. The model's walk
is checked against the diff stat by code, and the texts of the prompt are built from the
run's findings, events and report."""

import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass

from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, size_for
from meridian.application.authoring import AuthoringService
from meridian.application.development.coding import CodingRun, Job, RunGone, first_line, hide_of
from meridian.application.development.loop import make_reviewer
from meridian.application.development.ports import (
    DevelopmentStore,
    DevEventRow,
    DevRunRow,
    FindingRow,
    NewEvent,
)
from meridian.application.development.report import clean
from meridian.application.development.review import ReviewFailed
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError
from meridian.domain.docmodel import Declaration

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


class _Stop(Exception):
    """The brief fails with this line."""


class PrBrief:
    def __init__(
        self,
        store: DevelopmentStore,
        authoring: AuthoringService,
        declaration: Declaration,
        run: DevRunRow,
        repo: Callable[[], Awaitable[RepoRow]],
        job: Job,
    ) -> None:
        """`run` is `pr_brief`, as `take_waiting` gave it; `repo` reads the run's repo."""
        assert run.head_sha is not None and run.pr_number is not None  # a run with a PR
        self._store, self._authoring, self._declaration = store, authoring, declaration
        self._run, self._read_repo, self._job = run, repo, job
        self._head = run.head_sha
        self._ws = job.workspaces
        self._hide = hide_of(self._ws.folder(run.id))
        self._prompt_chars = (
            size_for(job.limits, "code-review", "prompt_chars", DEFAULT_PROMPT_CHARS)
            or DEFAULT_PROMPT_CHARS
        )

    async def drive(self) -> None:
        """The brief, back to `pr_open`. Raises `RunGone` when another serve changed the run
        (no write); a cancel goes through."""
        try:
            await self._brief()
            return
        except RunGone:
            raise
        except _Stop as stop:
            reason = str(stop)
        except (GitError, TimeoutError) as error:
            reason = first_line(error)
        except Exception as error:
            logger.exception("the brief of run %s stopped on an error", self._run.id)
            reason = f"The brief stopped on an error: {first_line(error)}"
        await self._failed(reason)

    async def _failed(self, reason: str) -> None:
        """A `failed` event on the head, which the taker does not take again; `brief_sha` stays
        as it was."""
        detail = {"brief": True, "reason": clean(reason, self._hide)}
        try:
            await self._end(NewEvent("meridian", "failed", self._head, detail))
        except Exception:
            logger.exception("the brief of run %s: the end cannot be written", self._run.id)

    async def _brief(self) -> None:
        run, ws, head = self._run, self._ws, self._head
        repo = await self._read_repo()
        if (tip := await ws.reset(run, repo, head)) != head:
            # the owner pushed after the take: the next take reads the new head
            await self._end(NewEvent("meridian", "push", tip, {"outside": True}), head_sha=tip)
            return
        coder = CodingRun(
            self._store, self._authoring, self._declaration, run, repo, self._job,
            state="pr_brief",
        )  # fmt: skip
        brief = await coder.read_brief()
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
            raise _Stop(f"The brief gave no answer: {first_line(error)}") from error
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

    async def _end(self, event: NewEvent, **fields: object) -> None:
        if not await self._store.change_run(self._run.id, "pr_brief", "pr_open", event, **fields):
            logger.warning("the brief of run %s: the run is not pr_brief at its end", self._run.id)

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)
