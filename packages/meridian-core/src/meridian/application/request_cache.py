"""A local cache with the life of one request (MERIDIAN-128).

With an open cache, a read method marked with `cached_read` reads the same thing once. With none,
it reads each time. Each request has its own cache, and each write empties it.
"""

from collections.abc import Awaitable, Callable, Coroutine, Hashable, Iterator
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import Any, cast

#: What `RequestCache.get` gives for a key with no value: `None` is a value.
MISSING = object()


class RequestCache:
    """The results of the reads of one request."""

    def __init__(self) -> None:
        self._found: dict[Hashable, object] = {}
        self._closed = False

    def get(self, key: Hashable) -> object:
        """The value of `key`, or `MISSING`."""
        return self._found.get(key, MISSING)

    def put(self, key: Hashable, value: object) -> None:
        """Keep `value`; a closed cache keeps nothing."""
        if not self._closed:
            self._found[key] = value

    def clear(self) -> None:
        self._found.clear()

    def close(self) -> None:
        """Empty the cache for good: a task that outlives the request reads fresh data."""
        self._closed = True
        self.clear()


_open: ContextVar[RequestCache | None] = ContextVar("request_cache", default=None)


@contextmanager
def request_cache() -> Iterator[RequestCache]:
    """Open an empty cache for the block, and close it at the end."""
    cache = RequestCache()
    token = _open.set(cache)
    try:
        yield cache
    finally:
        _open.reset(token)
        cache.close()


def forget_reads() -> None:
    """Empty the open cache, if there is one."""
    if (cache := _open.get()) is not None:
        cache.clear()


def cached_read[**P, R](
    method: Callable[P, Awaitable[R]],
) -> Callable[P, Coroutine[Any, Any, R]]:
    """Mark a read method: with an open cache, an equal call gives the result of the first one."""

    @wraps(method)
    async def read(*args: P.args, **kwargs: P.kwargs) -> R:
        if (cache := _open.get()) is None:
            return await method(*args, **kwargs)
        key = (
            id(args[0]),
            method.__qualname__,
            tuple(_hashable(a) for a in args[1:]),
            tuple((name, _hashable(a)) for name, a in sorted(kwargs.items())),
        )
        found = cache.get(key)
        if found is MISSING:
            found = await method(*args, **kwargs)
            cache.put(key, found)
        return cast(R, _copy(found))

    return read


def _hashable(argument: object) -> object:
    if isinstance(argument, AbstractSet):  # also the keys of a dict
        return frozenset(argument)
    return tuple(argument) if isinstance(argument, list) else argument


def _copy(result: object) -> object:
    """A new list or dict for each caller, so a change of one does not reach the next."""
    if isinstance(result, list):
        return list(result)
    return dict(result) if isinstance(result, dict) else result
