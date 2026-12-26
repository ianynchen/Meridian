"""Starts, stops and records the improvements of the review prompt in `meridian serve`, one at a
time (MERIDIAN-259)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Protocol
from uuid import UUID, uuid4

from binnacle_core import Actor

from meridian.application.assistants.prompts import REVIEW_PARTS, review_files, texts_in_use
from meridian.application.identity import engine
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.ports import (
    PROMPT,
    EndState,
    ImprovedText,
    Improvement,
    ImprovementRuns,
    ImprovementStore,
    OwnerDecisions,
    RunningStep,
)
from meridian.application.improvement.replay import ReplayFailed, failure_of
from meridian.application.improvement.report import ImprovementReport, Progress, first_report
from meridian.application.improvement.telemetry import improvement_run
from meridian.application.improvement.to_its_end import to_its_end
from meridian.application.review_quality import is_bad
from meridian.application.systems.model import strip_userinfo

logger = logging.getLogger(__name__)

#: Seconds. A restart of PostgreSQL takes less; `scripts/service.sh` kills `serve` 15 s after a stop.
_END_LIMIT = 6.0
_END_WAIT = 0.5

type _Rows = list[Improvement]  # in the class, `list` is a method


class NotReady(Exception):
    """A new text waits for the owner, there are not enough new reviews, or none of them has a bad
    result. The message says which."""


class NotRunning(Exception):
    """The improvement has ended already."""


@dataclass(frozen=True)
class ImprovementSettings:
    """`after`: how many judged reviews a start needs. `rounds`: the most new texts. `automatic`:
    Meridian starts one by itself when it is ready."""

    after: int = 10
    rounds: int = 12
    automatic: bool = False


@dataclass(frozen=True)
class Readiness:
    """Whether an improvement can start. `reviews`: those judged since the last one that ended,
    without those from before the last approval, of the `needed` ones; `bad`: their bad results.
    `rounds`: the most new texts that the next one tries. `running`: where the running one is.
    `offer`: the improvement whose better text waits for the owner, so none can start.
    `automatic`: that of the settings."""

    ready: bool
    reviews: int
    needed: int
    bad: int
    rounds: int
    running: RunningStep | None
    offer: UUID | None
    automatic: bool


@dataclass(frozen=True)
class Order:
    """What one improvement gets. `rounds`: the most new texts. `refusals`: why the owner refused
    earlier texts. `first`: the text to try first; None: the agent writes the first one too."""

    rounds: int
    refusals: Sequence[str]
    first: Mapping[str, str] | None


class Improver(Protocol):
    async def improve(self, texts: Mapping[str, str], progress: Progress) -> Verdict: ...


# Gives the parts of one improvement, and closes them after the block.
type MakeImprover = Callable[[Order], AbstractAsyncContextManager[Improver]]


class Improvements:
    """`settings` gives those of now: they are read at each `readiness` and `start`."""

    def __init__(
        self,
        store: ImprovementStore,
        decisions: OwnerDecisions,
        make_improver: MakeImprover,
        settings: Callable[[], ImprovementSettings],
    ) -> None:
        self._store = store
        self._decisions = decisions
        self._make_improver = make_improver
        self._settings = settings
        self._watch: asyncio.Task[None] | None = None
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        #: The write of each end that the database does not have yet.
        self._ends: dict[UUID, Callable[[], Awaitable[object]]] = {}

    async def readiness(
        self, offered: Callable[[], Awaitable[ImprovedText | None]] | None = None
    ) -> Readiness:
        """Cheap: each page asks for it. `offered`: for a caller that reads the offer together with
        other facts; it is called after the read of the running one."""
        await self._write_ends()
        settings = self._settings()
        needed = settings.after
        # first: the end of a running one uses the reviews up and can make an offer
        running = await self._store.running()
        reviews, answers = await self._store.new_reviews()
        bad = sum(count for answer, count in answers if is_bad(answer))
        offer = await (offered or self._decisions.offer)()
        ready = running is None and offer is None and reviews >= needed and bad > 0
        return Readiness(
            ready, reviews, needed, bad, settings.rounds, running,
            None if offer is None else offer.id, settings.automatic,
        )  # fmt: skip

    async def start(self, by: Actor) -> UUID:
        """Start one, and give its id. Raises `ImprovementRuns` and `NotReady`."""
        now = await self.readiness()
        if now.running is not None:
            raise ImprovementRuns("An improvement runs already")
        if now.offer is not None:
            raise NotReady("A new text waits for your decision")
        if now.reviews < now.needed:
            raise NotReady(f"{now.reviews} of {now.needed} new reviews are judged")
        if not now.ready:
            raise NotReady("The new reviews have no bad result")
        order = Order(
            now.rounds, await self._decisions.refusals(), await self._decisions.left_text()
        )
        rounds, texts = now.rounds, texts_in_use(REVIEW_PARTS)
        row = Improvement(
            id=uuid4(), prompt=PROMPT, state="running", rounds=rounds, started_by=by.as_str(),
            started_at=datetime.now(UTC), ended_at=None, start_texts=texts,
            base_texts=review_files(), best_texts=None, report=first_report(texts, rounds),
            outcome=None, error=None,
        )  # fmt: skip
        await self._store.add(row)
        task = asyncio.create_task(self._run(row, order))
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
        if improvement_id in self._ends:  # it ended before, with a state and a reason of its own
            return await self._write_ends()
        # also a task that had no first step
        stopped = await self._store.end(improvement_id, "stopped", datetime.now(UTC))
        if task is None and not stopped:
            if all(row.id != improvement_id for row in await self._store.all()):
                raise LookupError(f"no improvement {improvement_id}")
            raise NotRunning("The improvement does not run")

    async def stop_left(self, reason: str) -> int:
        """Record as stopped what a crash left running. For the start of Meridian only."""
        return await self._store.stop_running(datetime.now(UTC), reason)

    async def aclose(self) -> None:
        """End the watch, then stop the running one. With the database gone it takes not much more
        than `_END_LIMIT`: `serve` stops the row at its next start."""
        if self._watch is not None:  # first, so that no new one starts
            self._watch.cancel()
            await asyncio.wait([self._watch])
        for improvement_id in tuple(self._ends):
            await self._write_end(improvement_id)
        for task in tuple(self._tasks.values()):
            task.cancel()
            await asyncio.wait([task])

    def watch(self, every: float = 60.0) -> None:
        """Check each `every` seconds if one starts by itself, until `aclose`. For the process that
        owns the database only."""
        self._watch = asyncio.create_task(self._check_again_and_again(every))

    async def _check_again_and_again(self, every: float) -> None:
        while True:
            try:
                await self._start_by_itself()
            except Exception as error:  # noqa: BLE001 - the next check can do it
                logger.error("The check for an automatic start failed: %s", _reason(error))
            await asyncio.sleep(every)

    async def _start_by_itself(self) -> None:
        if not self._settings().automatic or not (await self.readiness()).ready:
            return
        # a usage limit would cost again and again: the owner starts the next one
        if await self._store.newest_state() in ("failed", "stopped"):
            return
        try:
            await self.start(engine())
        except (ImprovementRuns, NotReady):
            logger.info("No automatic start: the owner did something at the same time")

    async def _run(self, row: Improvement, order: Order) -> None:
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
                work = self._improve(row, order, progress)
                found = await to_its_end(work, stoppable=True)
            except asyncio.CancelledError:
                state = "stopped"
            except Exception as failure:  # noqa: BLE001 - each one ends in the record
                state, error = "failed", failure
            span.ended(state, found, error)
            reason = None if error is None else _reason(error)
            _log_end(state, found, reason, latest)
            await self._record_end(row.id, state, found, reason, latest)

    async def _improve(self, row: Improvement, order: Order, progress: Progress) -> Verdict:
        async with self._make_improver(order) as improver:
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
        self._ends[improvement_id] = partial(
            self._store.end, improvement_id, state, datetime.now(UTC),
            report=report, outcome=None if found is None else found.outcome, error=reason,
        )  # fmt: skip
        await to_its_end(self._write_end(improvement_id))

    async def _write_end(self, improvement_id: UUID) -> None:
        """Try for `_END_LIMIT`: after a restart of PostgreSQL the pool has broken connections. When
        it fails, `_write_ends` does it later."""
        failure: Exception | None = None
        try:
            async with asyncio.timeout(_END_LIMIT):
                while improvement_id in self._ends:
                    try:
                        await self._write_ends()
                    except Exception as error:  # noqa: BLE001 - each one is tried again
                        failure = error
                        await asyncio.sleep(_END_WAIT)
        except TimeoutError as error:
            logger.error(
                "The end of the improvement is not recorded yet: %s", _reason(failure or error)
            )

    async def _write_ends(self) -> None:
        """Write what the database does not have yet. A second write of one changes nothing."""
        for improvement_id, write in tuple(self._ends.items()):
            await write()
            self._ends.pop(improvement_id, None)

    # last: after it, `list` is this method in the class
    async def list(self) -> _Rows:
        """Each improvement with its report, the newest first."""
        await self._write_ends()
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
