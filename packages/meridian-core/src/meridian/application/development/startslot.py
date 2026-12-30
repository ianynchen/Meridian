"""The one start check that goes now: from its `running` row to the end of the row (MERIDIAN-293).
The service takes the row and starts the task."""

import asyncio
import logging
import time

from meridian.application.assistants.run_scope import own_run
from meridian.application.development.coding import Job, first_line
from meridian.application.development.land import land
from meridian.application.development.ports import DevelopmentStore, StartCheckRow
from meridian.application.development.report import clean
from meridian.application.development.start_metrics import start_ended
from meridian.application.development.startrun import StartResult, run_start
from meridian.application.development.workspace import hide_of
from meridian.application.tickets.service import TicketService

logger = logging.getLogger(__name__)


class StartSlot:
    def __init__(
        self, store: DevelopmentStore, tickets: TicketService, closed: asyncio.Event, every: float
    ) -> None:
        """`closed` and `every`: see `land`."""
        self._store = store
        self._tickets = tickets
        self._closed = closed
        self._every = every

    async def run(self, check: StartCheckRow, job: Job) -> None:
        """The row ends on each path but a cancel, which only a stop of Meridian gives: a row that
        stays `running` blocks each later check."""
        started = time.perf_counter()
        place = {"meridian.document.id": str(check.tdd_id)}
        async with own_run("development", check.id, "start check", place) as span:
            result = await self._result(check, job)

            async def end() -> None:
                await self._store.end_start_check(
                    check.id,
                    "interrupted" if result is None else result.state,
                    sha=None if result is None else result.sha,
                    reason=None if result is None else result.reason,
                    output="" if result is None else result.output,
                )

            await land(end, f"start check {check.id}", self._closed, self._every)
            if result is not None:
                span.ended(result.state)
                start_ended(result.state, time.perf_counter() - started)

    async def _result(self, check: StartCheckRow, job: Job) -> StartResult | None:
        """None when the repo is not in Systems now or has no start command now."""
        try:
            read = await self._tickets.read(check.tdd_id)
            repos = read.found[1] if read and read.found else ()
            repo = next((r for r in repos if r.id == check.repo_id), None)
            if repo is None or repo.start_command is None:
                return None
            return await run_start(check, repo, job)
        except Exception as error:
            logger.exception("start check %s stopped on an error", check.id)
            hide = hide_of(job.workspaces.folder(check.id))
            return StartResult("red", None, clean(first_line(error), hide), "")
