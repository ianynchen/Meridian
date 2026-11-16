"""The PRD draft runner: one agent run, the repair loop and its outcome (journey §2, §3).

A run takes the document's run lock (`start_run`) and ends in exactly one of two ways:
the draft is stored as the run's suggestion and the run `succeeded` in one transaction
(`submit_draft` with the run id), or the run `failed` with a reason and nothing is stored
(`fail_run`). Either way releases the lock.
"""

import asyncio
import logging
from uuid import UUID

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    PRD_DRAFT_SYSTEM,
    prd_draft_prompt,
    repair_prompt,
    retry_prompt,
)
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import format_instructions, output_schema
from meridian.application.identity import agent
from meridian.application.ports import RunRow
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

#: FR-1.15's cap on attempts per run, the first included (journey §2).
MAX_ATTEMPTS = 3


class DraftRunner:
    """Runs the PRD draft verb through an `AgentEngine`.

    Concurrency: one instance serves the whole process. The store's run lock, not this
    class, keeps one run per document; `start_prd_draft` schedules the work on the running
    event loop and holds each task until it ends.
    """

    def __init__(
        self, service: AuthoringService, declaration: Declaration, engine: AgentEngine
    ) -> None:
        self._service = service
        self._engine = engine
        self._system = format_instructions(declaration, "prd") + "\n" + PRD_DRAFT_SYSTEM
        self._schema = output_schema(declaration, "prd")
        self._tasks: set[asyncio.Task[RunRow]] = set()

    async def start_prd_draft(self, document_id: UUID) -> RunRow:
        """Start a first-draft run in the background and return its `running` row.

        Raises `ValueError` when the document already has a revision or a suggestion
        waits (a draft is only ever the first content), `RunInProgress` when another run
        works on the document, and `DocumentNotFound`. Nothing is started when it raises.
        """
        view = await self._service.document_view(document_id)
        if view.latest_revision is not None:
            raise ValueError("the document has a revision; a first draft is not possible")
        if view.live_proposal is not None:
            raise ValueError("a suggestion waits for a decision; decide it first")
        run = await self._service.start_run(document_id, "draft", None)
        task = asyncio.create_task(self.run_prd_draft(run))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_log_escaped)
        return run

    async def run_prd_draft(self, run: RunRow) -> RunRow:
        """Do the work of `run` and return its final row.

        Attempt 1 sends the title and brief. A turn with no structured output, or output
        that fails the checks, is an attempt; the reason or the findings go back in the
        same session, up to `MAX_ATTEMPTS`. Any other error fails the run with
        `"<type>: <message>"`. The session is always closed. Does not raise for a failed
        run; a run already ended elsewhere (failed at restart) is logged and left as is.
        """
        usage: dict[str, object] = {}
        attempt = 0
        reason = ""
        try:
            doc = (await self._service.document_view(run.document_id)).document
            session = await self._engine.open_session(
                session_id=str(run.id), system_prompt=self._system, output_schema=self._schema
            )
            try:
                prompt = prd_draft_prompt(
                    doc.title, doc.brief_problem or "", doc.brief_proposal or ""
                )
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    turn = await session.turn(prompt)
                    _add_usage(usage, turn.usage)
                    if not turn.ok or turn.structured_output is None:
                        reason = turn.reason or "no structured output"
                        prompt = retry_prompt(reason)
                        continue
                    try:
                        await self._service.submit_draft(
                            run.document_id,
                            turn.structured_output,
                            agent(),
                            run_id=run.id,
                            attempts=attempt,
                            usage=usage,
                        )
                    except ChecksFailed as exc:
                        reason = f"The draft failed the checks {MAX_ATTEMPTS} times: " + "; ".join(
                            f.message for f in exc.findings[:3]
                        )
                        prompt = repair_prompt(exc.findings)
                        continue
                    done = await self._service.get_run(run.id)
                    _log_outcome(done)
                    return done
            finally:
                await session.close()
        except Exception as exc:  # noqa: BLE001 - any error fails the run; _fail logs it
            return await self._fail(run, f"{type(exc).__name__}: {exc}", attempt, usage, exc)
        return await self._fail(run, reason, attempt, usage)

    async def wait_idle(self) -> None:
        """Wait until every run this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # `gather` of finished tasks does not yield; without this a task that ended
            # but has not left the set yet would spin here, as its discard callback runs
            # only when the loop gets a turn.
            await asyncio.sleep(0)

    async def _fail(
        self,
        run: RunRow,
        reason: str,
        attempts: int,
        usage: dict[str, object],
        error: Exception | None = None,
    ) -> RunRow:
        """Record the failure. `error` is the unexpected exception, if any; it is logged
        only when this run was still running, because a run that already ended elsewhere
        (failed at restart) makes `submit_draft` raise as expected."""
        ids = {"document_id": str(run.document_id), "run_id": str(run.id)}
        try:
            done = await self._service.fail_run(run.id, reason, attempts, usage)
        except ValueError:
            # Already ended elsewhere (failed at restart): that record stands.
            logger.warning("draft run already ended", extra=ids)
            return await self._service.get_run(run.id)
        if error is not None:
            logger.error("draft run error", exc_info=error, extra=ids)
        _log_outcome(done)
        return done


def _add_usage(total: dict[str, object], usage: dict[str, object]) -> None:
    """Add each numeric value of `usage` to `total`, key by key."""
    for key, value in usage.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            current = total.get(key, 0)
            assert isinstance(current, int | float)
            total[key] = current + value


def _log_outcome(run: RunRow) -> None:
    logger.info(
        "draft run ended",
        extra={
            "document_id": str(run.document_id),
            "run_id": str(run.id),
            "state": run.state,
            "attempts": run.attempts,
            "usage": run.usage,
            "reason": run.reason,
        },
    )


def _log_escaped(task: "asyncio.Task[RunRow]") -> None:
    """Log what `run_prd_draft` could not record itself (the store failed while it
    recorded the failure), so no task error is lost."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("draft run task error", exc_info=exc)
