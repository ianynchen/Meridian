"""Work that a cancel does not leave half done (MERIDIAN-259)."""

import asyncio
from collections.abc import Coroutine
from typing import Any


async def to_its_end[T](work: Coroutine[Any, Any, T], *, stoppable: bool = False) -> T:
    """Do `work` in a task of its own and wait until it has ended; a cancel of the caller goes on
    only then. With `stoppable`, `work` gets the first cancel, and no later one: its own cleanup
    is not disturbed. Without it, `work` gets none. The result or the error of `work` is lost when
    the caller was cancelled."""
    task = asyncio.create_task(work)
    cancelled: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.wait([task])
        except asyncio.CancelledError as error:
            if stoppable and cancelled is None:
                task.cancel()
            cancelled = error
    if cancelled is not None:
        if not task.cancelled():
            task.exception()  # read, or asyncio logs it as never retrieved
        raise cancelled
    return task.result()
