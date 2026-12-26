"""The search for a better text of a prompt (MERIDIAN-259): GEPA decides which text to go on from
and which new text to keep; the judge and the proposer do the work. Only this module knows GEPA."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from statistics import fmean
from typing import Any

from gepa.api import optimize
from gepa.core.adapter import EvaluationBatch, ProposalFn
from gepa.core.result import GEPAResult
from gepa.utils import MaxCandidateProposalsStopper

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.proposer import PromptProposer, ProposalFailed
from meridian.application.improvement.score import Fault, ReviewScore
from meridian.application.improvement.to_its_end import to_its_end

logger = logging.getLogger(__name__)

# The replay of a case with the texts under test, and its score.
Judge = Callable[[ReviewCase, Mapping[str, str]], Awaitable[ReviewScore]]


@dataclass(frozen=True)
class Tried:
    """A text that the search kept, `{file: text}`. `why`: the reason of the proposer, empty for
    the start text. `scores`: the value of its review of each case, by the name of the case."""

    texts: dict[str, str]
    why: str
    scores: dict[str, float]

    @property
    def mean(self) -> float:
        """The average of `scores`."""
        return fmean(self.scores.values())


class PromptLearner:
    """Searches for a better text with `rounds` proposals at most. All `cases` are judged at the
    same time; a limit is the task of the `judge`. It keeps no state between calls."""

    def __init__(
        self, judge: Judge, proposer: PromptProposer, cases: Sequence[ReviewCase], rounds: int
    ) -> None:
        self._judge = judge
        self._proposer = proposer
        self._cases = cases
        self._rounds = rounds

    async def learn(self, texts: Mapping[str, str]) -> list[Tried]:
        """Each different text that GEPA kept, in the order of the search; the start `texts` are
        the first. A failure of the judge or of the proposer's engine (`ReplayFailed`) ends the
        search and comes out; a `ProposalFailed` is a lost try. When this returns, raises or is
        cancelled, no review, no proposal and no thread is still at work."""
        calls = _LoopCalls()
        adapter = _Adapter(self._judge, self._proposer, calls, texts)
        # GEPA is synchronous, so it has a thread
        result = await to_its_end(
            _in_thread(lambda: self._search(adapter, texts), calls.stop), stoppable=True
        )
        kept: dict[frozenset[tuple[str, str]], Tried] = {}
        for candidate, scores in zip(result.candidates, result.val_subscores, strict=True):
            key = frozenset(candidate.items())
            by_case = {self._cases[index].name: score for index, score in scores.items()}
            kept.setdefault(key, Tried(candidate, adapter.whys[key], by_case))
        return [*kept.values()]

    def _search(
        self, adapter: "_Adapter", texts: Mapping[str, str]
    ) -> GEPAResult[ReviewScore, int]:
        """In the thread."""
        result: GEPAResult[ReviewScore, int] = optimize(
            seed_candidate=dict(texts),
            trainset=[*self._cases],
            adapter=adapter,
            module_selector="all",
            reflection_minibatch_size=len(self._cases),
            skip_perfect_score=False,
            stop_callbacks=[
                MaxCandidateProposalsStopper(self._rounds),
                lambda gepa_state: adapter.failure is not None,
            ],
            logger=_DebugLog(),
            seed=0,
        )
        if adapter.failure is not None:
            raise adapter.failure
        return result


class _LoopCalls:
    """Runs the async work of the thread in the event loop, one call at a time. All state is read
    and changed in the loop, so after `stop` no work starts, also not a call already on its way."""

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._task: asyncio.Task[Any] | None = None
        self._stopped = False

    def result[T](self, work: Callable[[], Awaitable[T]]) -> T:
        """For the thread: waits for `work`, which has the context of the thread."""
        return asyncio.run_coroutine_threadsafe(self._run(work), self._loop).result()

    async def _run[T](self, work: Callable[[], Awaitable[T]]) -> T:
        if self._stopped:
            raise asyncio.CancelledError
        self._task = asyncio.current_task()
        return await work()

    def stop(self) -> None:
        """For the loop: cancels the work, and refuses all later work."""
        self._stopped = True
        if self._task is not None:
            self._task.cancel()


class _Adapter:
    """What GEPA calls, in its thread. `whys`: the reason of each text, empty for the
    start. `failure`: the error that ended a proposal and must end the search."""

    def __init__(
        self,
        judge: Judge,
        proposer: PromptProposer,
        calls: _LoopCalls,
        start: Mapping[str, str],
    ) -> None:
        self._judge = judge
        self._proposer = proposer
        self._calls = calls
        self.whys = {frozenset(start.items()): ""}
        self.failure: Exception | None = None
        # GEPA declares it as an attribute, so a method of this name does not pass mypy
        self.propose_new_texts: ProposalFn | None = self._propose

    def evaluate(
        self, batch: list[ReviewCase], candidate: dict[str, str], capture_traces: bool = False
    ) -> EvaluationBatch[tuple[str, Sequence[Fault]], ReviewScore]:
        """GEPA lets an error of it through."""
        scores = self._calls.result(lambda: self._scores(batch, candidate))
        return EvaluationBatch(
            outputs=scores,
            scores=[score.value for score in scores],
            trajectories=[
                (case.name, score.faults) for case, score in zip(batch, scores, strict=True)
            ],
        )

    async def _scores(
        self, batch: Sequence[ReviewCase], texts: Mapping[str, str]
    ) -> list[ReviewScore]:
        async def judged(case: ReviewCase) -> ReviewScore:
            return await self._judge(case, texts)

        try:
            async with asyncio.TaskGroup() as group:  # a failure cancels the others
                tasks = [group.create_task(judged(case)) for case in batch]
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        return [task.result() for task in tasks]

    def make_reflective_dataset(
        self,
        candidate: dict[str, str],
        eval_batch: EvaluationBatch[tuple[str, Sequence[Fault]], ReviewScore],
        components_to_update: list[str],
    ) -> Mapping[str, Sequence[Mapping[str, Any]]]:
        """One entry for each case. A review judges all parts together, so each part has the same."""
        found = [{"case": case, "faults": faults} for case, faults in eval_batch.trajectories or ()]
        return dict.fromkeys(components_to_update, found)

    def _propose(
        self,
        candidate: dict[str, str],
        reflective_dataset: Mapping[str, Sequence[Mapping[str, Any]]],
        components_to_update: list[str],
    ) -> dict[str, str]:
        """The new texts, or none for a lost try. It never raises: GEPA hides an error and
        makes the same call again."""
        found = reflective_dataset[components_to_update[0]]
        faults = {entry["case"]: entry["faults"] for entry in found}
        try:
            proposal = self._calls.result(lambda: self._proposer.propose(candidate, faults))
        except ProposalFailed as error:
            logger.info("a proposal is lost: %s", error)
            return {}
        except Exception as error:  # noqa: BLE001 - the search raises it when GEPA has stopped
            self.failure = error
            return {}
        self.whys.setdefault(frozenset({**candidate, **proposal.texts}.items()), proposal.why)
        return proposal.texts


class _DebugLog:
    """GEPA prints its log when it gets no logger."""

    def log(self, message: str) -> None:
        logger.debug("%s", message)


async def _in_thread[T](work: Callable[[], T], stop: Callable[[], None]) -> T:
    """`work` in a thread of its own, with the context of the caller. A cancel calls `stop`, and
    goes on when the thread has ended."""
    with ThreadPoolExecutor(1, "prompt-learner") as pool:
        done = asyncio.get_running_loop().run_in_executor(pool, copy_context().run, work)
        try:
            await asyncio.wait([done])
        except asyncio.CancelledError:
            stop()
            await asyncio.wait([done])
            done.exception()  # read, or asyncio logs it as never retrieved
            raise
        return done.result()
