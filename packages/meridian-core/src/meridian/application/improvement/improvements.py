"""Starts, stops and records the improvements of the review prompt in `meridian serve`, one at a
time (MERIDIAN-259)."""

import asyncio
import logging
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from binnacle_core import Actor

from meridian.application.assistants.prompts import REVIEW_PARTS, part_texts
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.improver import Progress
from meridian.application.improvement.ports import (
    EndState,
    Improvement,
    ImprovementRuns,
    ImprovementStore,
    RunningStep,
)
from meridian.application.improvement.replay import ReplayFailed, failure_of
from meridian.application.improvement.report import ImprovementReport, first_report
from meridian.application.improvement.telemetry import improvement_run
from meridian.application.improvement.to_its_end import to_its_end
from meridian.application.review_quality import is_bad
from meridian.application.systems.model import strip_userinfo

logger = logging.getLogger(__name__)

_PROMPT = "review"

type _Rows = list[Improvement]  # in the class, `list` is a method


class NotReady(Exception):
    """There are not enough new reviews, or none of them has a bad result. The message says which."""


class NotRunning(Exception):
    """The improvement has ended already."""


@dataclass(frozen=True)
class ImprovementSettings:
    """`after`: how many judged reviews a start needs. `rounds`: the most new texts."""

    after: int = 10
    rounds: int = 12


@dataclass(frozen=True)
class Readiness:
    """Whether an improvement can start. `reviews`: those judged since the last one that ended, of
    the `needed` ones; `bad`: their bad results. `running`: where the running one is."""

    ready: bool
    reviews: int
    needed: int
    bad: int
    running: RunningStep | None


class Improver(Protocol):
    async def improve(self, texts: Mapping[str, str], progress: Progress) -> Verdict: ...


# Gives the parts of one improvement with this limit of rounds, and closes them after the block.
type MakeImprover = Callable[[int], AbstractAsyncContextManager[Improver]]


class Improvements:
    """`settings` gives those of now: they are read at each `readiness` and `start`."""

    def __init__(
        self,
        store: ImprovementStore,
        make_improver: MakeImprover,
        settings: Callable[[], ImprovementSettings],
    ) -> None:
        self._store = store
        self._make_improver = make_improver
        self._settings = settings
        self._tasks: dict[UUID, asyncio.Task[None]] = {}

    async def readiness(self) -> Readiness:
        """Cheap: each page asks for it."""
        needed = self._settings().after
        reviews, answers = await self._store.new_reviews()
        bad = sum(count for answer, count in answers if is_bad(answer))
        running = await self._store.running()
        ready = running is None and reviews >= needed and bad > 0
        return Readiness(ready, reviews, needed, bad, running)

    async def start(self, by: Actor) -> UUID:
        """Start one, and give its id. Raises `ImprovementRuns` and `NotReady`."""
        now = await self.readiness()
        if now.running is not None:
            raise ImprovementRuns("An improvement runs already")
        if now.reviews < now.needed:
            raise NotReady(f"{now.reviews} of {now.needed} new reviews are judged")
        if not now.ready:
            raise NotReady("The new reviews have no bad result")
        rounds, texts = self._settings().rounds, part_texts(REVIEW_PARTS)
        row = Improvement(
            id=uuid4(), prompt=_PROMPT, state="running", rounds=rounds, started_by=by.as_str(),
            started_at=datetime.now(UTC), ended_at=None, start_texts=texts, best_texts=None,
            report=first_report(texts, rounds), outcome=None, error=None,
        )  # fmt: skip
        await self._store.add(row)
        task = asyncio.create_task(self._run(row))
        self._tasks[row.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(row.id, None))
        return row.id

    async def stop(self, improvement_id: UUID) -> None:
        """Stop it, and return when nothing of it is at work. Raises `LookupError` for an unknown
        id and `NotRunning`."""
        task = self._tasks.get(improvement_id)
        if task is not None:
            task.cancel()
            await asyncio.wait([task])
        # also a task that had no first step, and a row whose end the database did not take
        stopped = await self._store.end(improvement_id, "stopped", datetime.now(UTC))
        if task is None and not stopped:
            if all(row.id != improvement_id for row in await self._store.all()):
                raise LookupError(f"no improvement {improvement_id}")
            raise NotRunning("The improvement does not run")

    async def stop_left(self, reason: str) -> int:
        """Record as stopped what a crash left running. For the start of Meridian only."""
        return await self._store.stop_running(datetime.now(UTC), reason)

    async def aclose(self) -> None:
        """Stop the running one."""
        for improvement_id in tuple(self._tasks):
            await self.stop(improvement_id)

    async def _run(self, row: Improvement) -> None:
        """The whole improvement. Its errors and the first cancel end in the record."""
        latest = row.report
        writes = asyncio.Lock()  # an older report never comes after a newer one

        async def progress(report: ImprovementReport) -> None:
            nonlocal latest
            latest = report
            async with writes:
                await self._store.save_report(row.id, latest)

        async with improvement_run(row.id, row.prompt, row.start_texts) as span:
            logger.info("The improvement of the %s prompt starts", row.prompt)
            state: EndState = "ended"
            found: Verdict | None = None
            error: Exception | None = None
            try:
                work = self._improve(row, progress)
                found = await to_its_end(work, stoppable=True)
            except asyncio.CancelledError:
                state = "stopped"
            except Exception as failure:  # noqa: BLE001 - each one ends in the record
                state, error = "failed", failure
            span.ended(state, found, error)
            reason = None if error is None else _reason(error)
            _log_end(state, found, reason, latest)
            await self._record_end(row.id, state, found, reason, latest)

    async def _improve(self, row: Improvement, progress: Progress) -> Verdict:
        async with self._make_improver(row.rounds) as improver:
            return await improver.improve(row.start_texts, progress)

    async def _record_end(
        self,
        improvement_id: UUID,
        state: EndState,
        found: Verdict | None,
        reason: str | None,
        report: ImprovementReport,
    ) -> None:
        """A cancel goes on only when the write has ended."""
        outcome = None if found is None else found.outcome
        end = self._store.end(
            improvement_id, state, datetime.now(UTC), report=report, outcome=outcome, error=reason
        )
        try:
            await to_its_end(end)
        except Exception as error:  # noqa: BLE001 - `stop` and the next start repair the row
            logger.error("The end of the improvement is not recorded: %s", _reason(error))

    # last: after it, `list` is this method in the class
    async def list(self) -> _Rows:
        """Each improvement with its report, the newest first."""
        return await self._store.all()


def _reason(error: Exception) -> str:
    """For the owner and the log, with no user and no password of a URL."""
    shown = error if isinstance(error, ReplayFailed) else failure_of(error)
    return strip_userinfo(str(shown))


def _log_end(
    state: EndState, found: Verdict | None, reason: str | None, report: ImprovementReport
) -> None:
    if state == "failed":
        logger.error("The improvement failed after %d reviews: %s", report.reviews, reason)
    elif found is None:
        logger.info("The improvement is stopped after %d reviews", report.reviews)
    else:
        logger.info(
            "The improvement ended after %d reviews: %s, %.0f%% fewer bad findings, p = %.3f",
            report.reviews, found.outcome, 100 * found.fewer_bad, found.p_value,
        )  # fmt: skip
