"""The HTTP call of every tracker adapter: rate-limit waits and one error type.

On a 429, or a GitHub secondary-limit 403 (a 403 with `Retry-After` or
`X-RateLimit-Remaining: 0`), wait `Retry-After` or until `X-RateLimit-Reset`,
at most 60 s, and try again, up to 3 times. Every failure becomes a
`TrackerError` whose text never holds the token.
"""

import time
from asyncio import sleep
from collections.abc import Awaitable, Callable, Collection
from typing import Final

import httpx

from meridian.application.tickets.ports import TrackerError

MAX_WAIT: Final = 60.0
RETRIES: Final = 3


def _rate_limited(reply: httpx.Response) -> bool:
    if reply.status_code == 429:
        return True
    return reply.status_code == 403 and (
        "retry-after" in reply.headers or reply.headers.get("x-ratelimit-remaining") == "0"
    )


def _wait(reply: httpx.Response) -> float:
    after, reset = reply.headers.get("retry-after"), reply.headers.get("x-ratelimit-reset")
    try:
        seconds = float(after) if after else float(reset) - time.time() if reset else MAX_WAIT
    except ValueError:  # an HTTP-date Retry-After
        seconds = MAX_WAIT
    return min(max(seconds, 0.0), MAX_WAIT)


async def with_retry(
    tracker: str,
    token: str,
    call: Callable[[], Awaitable[httpx.Response]],
    *,
    allow: Collection[int] = (),
) -> httpx.Response:
    """The successful reply of `call`, or one whose status is in `allow`; `TrackerError`
    otherwise. `tracker` names it in the text ("Plane"); `token` is masked out of any text
    the tracker sends back."""
    for attempt in range(RETRIES + 1):
        try:
            reply = await call()
        except httpx.HTTPError as error:
            raise TrackerError(
                f"{tracker} could not be reached ({type(error).__name__})"
            ) from error
        if not _rate_limited(reply) or attempt == RETRIES:
            break
        await sleep(_wait(reply))
    if reply.is_success or reply.status_code in allow:
        return reply
    if reply.status_code in (401, 403) and not _rate_limited(reply):
        raise TrackerError(f"{tracker} refused the token ({reply.status_code})")
    first = (reply.text.strip().splitlines() or [reply.reason_phrase])[0].replace(token, "***")
    raise TrackerError(f"{tracker} said {reply.status_code}: {first[:200]}")
