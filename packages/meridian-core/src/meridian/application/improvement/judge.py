"""The judge of a text of the review prompt (MERIDIAN-259): one replay of a review and its score."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.replay import (
    Replayed,
    ReplayFailed,
    failure_of,
    once_more,
)
from meridian.application.improvement.score import ReviewScore

# Reviews a case with the texts under test. The last value names the step that asks for it.
type JudgeOfStep = Callable[[ReviewCase, Mapping[str, str], str], Awaitable[ReviewScore]]


def _as_it_is(review: JudgeOfStep) -> JudgeOfStep:
    return review


class ReviewJudge:
    """A `JudgeOfStep`. It repeats a review that failed one time, and not more than `at_once` work
    at the same time, over all steps. `traced` gets what makes one try, and gives what is called
    in its place."""

    def __init__(
        self,
        replay: Callable[[ReviewCase, Mapping[str, str]], AbstractAsyncContextManager[Replayed]],
        score: Callable[[ReviewCase, Replayed], Awaitable[ReviewScore]],
        at_once: int,
        traced: Callable[[JudgeOfStep], JudgeOfStep] = _as_it_is,
    ) -> None:
        self._replay = replay
        self._score = score
        self._at_once = asyncio.Semaphore(at_once)
        self._try = traced(self._one_try)

    async def __call__(self, case: ReviewCase, texts: Mapping[str, str], step: str) -> ReviewScore:
        """Raises `ReplayFailed` when the repeat fails too."""
        async with self._at_once:
            return await once_more(
                lambda: self._try(case, texts, step), f"a review of {case.name} ({step})"
            )

    async def _one_try(self, case: ReviewCase, texts: Mapping[str, str], step: str) -> ReviewScore:
        try:
            async with self._replay(case, texts) as replayed:
                return await self._score(case, replayed)
        except ReplayFailed:
            raise
        except Exception as error:  # noqa: BLE001 - for example the database, in the block
            raise failure_of(error) from None
