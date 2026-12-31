"""The last write of a task of the development stage. Without it the row stays active with no task
behind it."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


async def land(
    write: Callable[[], Awaitable[None]], what: str, closed: asyncio.Event, every: float
) -> None:
    """`write`, tried again each `every` seconds until it lands or Meridian stops (`closed`): the
    stop then ends the row. `what`: the row in the log."""
    while True:
        try:
            return await write()
        except Exception:
            logger.exception("%s: the end cannot be written; trying again", what)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(closed.wait(), every)
        if closed.is_set():
            return
