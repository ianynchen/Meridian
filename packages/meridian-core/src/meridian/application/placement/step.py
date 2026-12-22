"""The placement step (MERIDIAN-229): a state machine over two writes. Write 1 is the
ratification of a TDD (authoring). Write 2 makes the planned entries in Systems. State A: the
ratification exists and Systems has no record for it. State B: Systems has the record. The step
repeats write 2 until state B. It stores no state; the ports give it. It keeps only the last
error of each waiting document: after a restart `start` tries again at once."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.placement.ports import Planner, RatifiedDesigns

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlacementState:
    state: Literal["none", "waiting", "done"]  # none: not ratified, or no placement in the type
    error: str | None  # the last failed try, in state waiting
    entries: int  # planned entries made, in state done


class PlacementStep:
    def __init__(
        self,
        designs: RatifiedDesigns,
        planner: Planner,
        waits: Sequence[float] = (5, 30, 120, 300),
    ) -> None:
        self._designs = designs
        self._planner = planner
        self._waits = waits
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._errors: dict[UUID, str] = {}
        self._again: set[UUID] = set()  # told again while its task was alive
        self._first: dict[UUID, asyncio.Event] = {}  # set when the task's first try has ended

    async def start(self) -> None:
        """Each ratified design in state A gets a try. Never raises: it runs at start-up."""
        try:
            designs = await self._designs.ratified_designs()
        except Exception:
            logger.exception("the ratified designs were not listed")
            return
        for design in designs:
            try:
                if await self._planner.planned(design.ratification_id) is None:
                    self.ratified(design.document_id)
            except Exception:
                logger.exception("placement of %s was not started", design.document_id)

    def ratified(self, document_id: UUID) -> None:
        """Schedule tries for the document until state B. Never raises."""
        if document_id in self._tasks:
            self._again.add(document_id)
            return
        try:
            task = asyncio.create_task(self._repeat(document_id))
        except Exception:
            logger.exception("placement of %s was not scheduled", document_id)
            return
        self._tasks[document_id] = task
        self._first[document_id] = asyncio.Event()

    async def first_try(self, document_id: UUID) -> None:
        """Wait until the first try of the task that `ratified` scheduled has ended, whether
        it worked or failed; return at once when the document has no task."""
        event = self._first.get(document_id)
        if event is not None:
            await event.wait()

    async def try_now(self, document_id: UUID) -> PlacementState:
        """One try at once; the state after it. The error of a failed try is kept as the
        error of the document."""
        try:
            design = await self._designs.ratified_design(document_id)
            if design is not None and await self._planner.planned(design.ratification_id) is None:
                await self._planner.plan(design.ratification_id, document_id, design.place)
            found = await self.state(document_id)
            if found.state != "waiting":
                self._errors.pop(document_id, None)
            return found
        except Exception as error:
            logger.exception("placement of %s failed", document_id)
            self._errors[document_id] = str(error)
            return PlacementState("waiting", str(error), 0)

    async def state(self, document_id: UUID) -> PlacementState:
        design = await self._designs.ratified_design(document_id)
        if design is None:
            return PlacementState("none", None, 0)
        entries = await self._planner.planned(design.ratification_id)
        if entries is None:
            return PlacementState("waiting", self._errors.get(document_id), 0)
        return PlacementState("done", None, entries)

    async def aclose(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _repeat(self, document_id: UUID) -> None:
        try:
            while True:
                tries = 0
                while (await self.try_now(document_id)).state == "waiting":
                    self._ended_first(document_id)
                    await asyncio.sleep(self._waits[min(tries, len(self._waits) - 1)])
                    tries += 1
                self._ended_first(document_id)
                if document_id not in self._again:
                    break
                self._again.discard(document_id)  # a ratification came in during the round
        finally:
            self._ended_first(document_id)
            self._first.pop(document_id, None)
            self._tasks.pop(document_id, None)
            self._errors.pop(document_id, None)
            self._again.discard(document_id)

    def _ended_first(self, document_id: UUID) -> None:
        event = self._first.get(document_id)
        if event is not None:
            event.set()
