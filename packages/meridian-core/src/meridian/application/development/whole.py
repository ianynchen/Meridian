"""A step that a cancel must not stop half way."""

import asyncio
from collections.abc import Coroutine
from typing import Any


async def whole[T](step: Coroutine[Any, Any, T]) -> T:
    """`step` to its end, also when the caller is cancelled (then the cancel goes on)."""
    task = asyncio.ensure_future(step)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise
