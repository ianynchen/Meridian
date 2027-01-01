"""The problems outside the task of a run (MERIDIAN-296): which findings are the same problem, the
owner's decision on each one, and the two presses, "Make ticket" and "Drop"."""

import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from uuid import UUID
from weakref import WeakValueDictionary

from meridian.application.development.findings import is_outside
from meridian.application.development.outside_metrics import outside_counted
from meridian.application.development.ports import (
    DevelopmentRefused,
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    ProblemRow,
    ProblemState,
    ProblemStore,
)
from meridian.application.development.report import harmless
from meridian.application.tickets.ports import KEY_LINE, TicketBody, TrackerError, WorkOrderRef
from meridian.application.tickets.service import TicketService
from meridian.application.trackers import IssuesTarget

HAS_TICKET = "This problem has a ticket."
#: The states of an Important finding in which the run itself handles the defect.
HANDLED = frozenset({"open", "disputed", "dispute_rejected", "fixed"})
DECIDED: frozenset[ProblemState] = frozenset({"ticket", "dropped"})
_TITLE = 120
_QUOTE = 300  # a minified line is longer than a tracker takes


def _first_line(f: NewFinding | FindingRow) -> str:
    return f.scenario.split("\n", 1)[0].strip()


def _place(f: NewFinding | FindingRow) -> tuple[str | None, str]:
    """The file and the text that name the problem in its repo. `detail.problem` names one that has
    no line, for example an advisory of the dependency audit."""
    if named := f.detail.get("problem"):
        return None, str(named)
    return f.path, (f.quote or "").strip() or _first_line(f)


def problem_key(repo_id: UUID, f: NewFinding | FindingRow) -> str:
    """Equal for two findings of the same problem: the line number does not count."""
    path, text = _place(f)
    return hashlib.sha256("\n".join((str(repo_id), path or "", text)).encode()).hexdigest()


def _code(text: str) -> str:
    return "`" + text.strip().replace("`", "'") + "`"


def problem_body(f: FindingRow, *, key: str, title: str, link: str) -> TicketBody:
    """The ticket of a problem. `title` and `link` are those of the work order. Each part is a
    paragraph, and the link is plain text: Plane shows no Markdown."""
    name = f"{PurePosixPath(f.path).name}: " if f.path else ""
    where = []
    if f.path:
        where.append(_code(f.path if f.line is None else f"{f.path}:{f.line}"))
    if f.quote and f.quote.strip():
        where.append(_code(f.quote.strip()[:_QUOTE]))
    if f.raised_sha:
        where.append(f"Commit: {f.raised_sha}")
    parts = (
        harmless(f.scenario),
        harmless(f.why),
        "\n".join(where),
        f"Found during the work order: {harmless(title)}\nIn Meridian: {link}",
        KEY_LINE + key,
    )
    return TicketBody(
        harmless(name + _first_line(f))[:_TITLE], "\n\n".join(p for p in parts if p.strip())
    )


@dataclass(frozen=True)
class Problem:
    """The findings of one problem in a run, oldest first: the first one gives the text. `row`: the
    last press, when it was in this run."""

    findings: tuple[FindingRow, ...]
    row: ProblemRow | None


class OutsideProblems:
    """Make one for the process: its locks keep two presses on one problem apart."""

    def __init__(self, store: ProblemStore, tickets: TicketService) -> None:
        self._store = store
        self._tickets = tickets
        #: By problem key, each for as long as a press holds it: a second press on the problem waits,
        #: then finds the result of the first one.
        self._presses: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def of(self, run: DevRunRow, findings: Sequence[FindingRow]) -> list[Problem]:
        """The problems for the page of `run`: those that had their last press there, and the
        open ones that nobody decided and that no Important finding of the run handles."""
        groups: dict[str, list[FindingRow]] = {}
        for f in findings:
            if is_outside(f) and f.state != "dropped":
                groups.setdefault(problem_key(run.repo_id, f), []).append(f)
        rows = await self._store.problems(list(groups)) if groups else {}
        handled = {
            problem_key(run.repo_id, f)
            for f in findings
            if f.severity == "important" and f.state in HANDLED
        }
        found = []
        for key, same in groups.items():
            row = rows.get(key)
            mine = row is not None and row.run_id == run.id
            decided = row is not None and row.state in DECIDED
            if mine or not decided and key not in handled and any(f.state == "open" for f in same):
                found.append(Problem(tuple(same), row if mine else None))
        return found

    async def make_ticket(
        self, run: DevRunRow, f: FindingRow, target: IssuesTarget, *, link: str, actor: str
    ) -> None:
        """A ticket for the problem of `f`, the first finding of a `Problem`. No second one: a
        problem with a ticket keeps it. An error of the tracker is on the row (`failed`)."""
        key = problem_key(run.repo_id, f)
        async with self._lock(key):
            row = (await self._store.problems([key])).get(key)
            if row is not None and row.state == "ticket":
                return
            row = replace(_new_row(run, f, "pending", actor), target=target.target)
            await self._store.write_problem(row, None)
            body = problem_body(f, key=row.key, title=run.title, link=link)
            ref = WorkOrderRef(str(run.tdd_id), str(run.plan_id), run.work_order)
            detail: dict[str, object] = {"finding": str(f.id)}
            try:
                made = await self._tickets.ticket_for(target, row.key, ref, body)
            except TrackerError as error:
                row = replace(row, state="failed", error=str(error))
                detail["error"] = row.error
            else:
                row = replace(
                    row, state="ticket", external_id=made.external_id, number=made.number, url=made.url
                )  # fmt: skip
                detail |= {"number": made.number, "url": made.url}
            await self._store.write_problem(
                row, NewEvent(actor, "problem_ticket", f.raised_sha, detail)
            )
            if row.state == "ticket":
                outside_counted("ticket", f.source)

    async def drop(self, run: DevRunRow, f: FindingRow, *, actor: str) -> None:
        """The problem of `f`, the first finding of a `Problem`, needs no ticket. Raises
        `DevelopmentRefused` when it has one."""
        key = problem_key(run.repo_id, f)
        async with self._lock(key):
            row = (await self._store.problems([key])).get(key)
            if row is not None and row.state == "ticket":
                raise DevelopmentRefused(HAS_TICKET)
            if row is not None and row.state == "dropped":
                return
            event = NewEvent(actor, "problem_drop", f.raised_sha, {"finding": str(f.id)})
            await self._store.write_problem(_new_row(run, f, "dropped", actor), event)
            outside_counted("dropped", f.source)

    def _lock(self, key: str) -> asyncio.Lock:
        return self._presses.setdefault(key, asyncio.Lock())


def _new_row(run: DevRunRow, f: FindingRow, state: ProblemState, actor: str) -> ProblemRow:
    path, text = _place(f)
    return ProblemRow(
        key=problem_key(run.repo_id, f), repo_id=run.repo_id, path=path, quote=text,
        run_id=run.id, finding_id=f.id, state=state, actor=actor,
    )  # fmt: skip
