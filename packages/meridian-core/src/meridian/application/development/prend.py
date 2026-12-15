"""The end of a merged or closed PR, the one place for it: the ticket, then the run folder, then
the run's state. The state is last, so a stop of Meridian before it leaves the run as it was and
the next poll runs the step again (the worst case is a second ticket comment)."""

import logging
from datetime import UTC, datetime

from meridian.application.development.ports import DevelopmentStore, DevRunRow, NewEvent, PullState
from meridian.application.development.report import clean
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import TicketLinkRow
from meridian.application.tickets.service import TicketService

log = logging.getLogger(__name__)


class PrEnd:
    def __init__(
        self, store: DevelopmentStore, workspaces: Workspaces, tickets: TicketService,
        run: DevRunRow, ticket: TicketLinkRow | None,
    ) -> None:  # fmt: skip
        """`run`: `pr_open`, or `stopped` with a PR; `ticket`: its made ticket, or None."""
        self._store = store
        self._ws = workspaces
        self._tickets = tickets
        self._run = run
        self._ticket = ticket

    async def end(self, pull: PullState) -> None:
        """`pull`: the PR as GitHub gives it, closed. A ticket error is logged and kept in the
        event."""
        run, detail = self._run, dict[str, object]()
        reason = None if pull.merged else await self._reason()
        if self._ticket is not None:
            assert run.pr_url is not None  # a run with a PR has its URL
            try:
                if pull.merged:
                    await self._tickets.pr_merged(self._ticket, run.pr_url)
                else:
                    await self._tickets.pr_closed(self._ticket, run.pr_url, reason)
            except Exception as error:  # noqa: BLE001 - a ticket error never stops the end
                log.warning(
                    "The ticket of %s did not take the end of the PR: %s",
                    run.work_order, type(error).__name__,
                )  # fmt: skip
                detail["ticket_error"] = clean(f"{type(error).__name__}: {error}", ())
        await self._ws.remove(run.id)
        now = datetime.now(UTC)
        if pull.merged:
            by = f"github:{pull.merged_by}" if pull.merged_by else None
            await self._store.change_run(
                run.id, run.state, "merged", NewEvent("meridian", "merged", pull.head_sha, detail),
                merged_by=by, merged_at=pull.merged_at, ended_at=now,
            )  # fmt: skip
        else:
            await self._store.change_run(
                run.id, run.state, "closed", NewEvent("meridian", "closed", pull.head_sha, detail),
                ended_at=now,
            )  # fmt: skip

    async def _reason(self) -> str | None:
        """The owner's reason of the last `close` event; None for a close on GitHub."""
        events = await self._store.dev_events(self._run.id)
        reasons = [e.detail.get("reason") for e in events if e.kind == "close"]
        return str(reasons[-1]) if reasons and reasons[-1] else None
