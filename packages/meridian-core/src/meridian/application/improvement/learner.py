"""The search for a better text of a prompt (MERIDIAN-259): GEPA decides which text to go on from
and which new text to keep; the judge and the proposer do the work. Only this module knows GEPA."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from statistics import fmean
from typing import Any, Protocol, cast

from gepa.api import optimize
from gepa.core.adapter import EvaluationBatch, ProposalFn
from gepa.core.callbacks import CandidateSelectedEvent, GEPACallback, ValsetEvaluatedEvent
from gepa.core.result import GEPAResult
from gepa.utils import MaxCandidateProposalsStopper

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.proposer import Proposal, ProposalFailed
from meridian.application.improvement.score import Fault, ReviewScore

logger = logging.getLogger(__name__)

# The replay of a case with the texts under test, and its score.
Judge = Callable[[ReviewCase, Mapping[str, str]], Awaitable[ReviewScore]]
# Gets the number of each round when it starts, from 1.
OnRound = Callable[[int], Awaitable[None]]


class Proposer(Protocol):
    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal: ...


async def _nobody(_: int) -> None: ...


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
    same time; a limit is the task of the `judge`. An error of `on_round` ends the search too. It
    keeps no state between calls."""

    def __init__(
        self,
        judge: Judge,
        proposer: Proposer,
        cases: Sequence[ReviewCase],
        rounds: int,
        on_round: OnRound = _nobody,
    ) -> None:
        self._judge = judge
        self._proposer = proposer
        self._cases = cases
        self._rounds = rounds
        self._on_round = on_round

    async def learn(self, texts: Mapping[str, str]) -> list[Tried]:
        """Each different text that GEPA kept, in the order of the search; the start `texts` are
        the first. A failure of the judge or of the proposer's engine (`ReplayFailed`) ends the
        search and comes out; a `ProposalFailed` is a lost try. When this returns, raises or is
        cancelled, no review, no proposal and no thread is still at work."""
        calls = _LoopCalls()
        watch = _Watch()
        adapter = _Adapter(self._judge, self._proposer, calls, watch, self._on_round)
        # GEPA is synchronous, so it has a thread
        result = await _in_thread(lambda: self._search(adapter, watch, texts), calls.stop)
        kept: dict[frozenset[tuple[str, str]], Tried] = {}
        for candidate, why, scores in zip(
            result.candidates, watch.kept, result.val_subscores, strict=True
        ):
            by_case = {self._cases[index].name: score for index, score in scores.items()}
            kept.setdefault(frozenset(candidate.items()), Tried(candidate, why, by_case))
        return [*kept.values()]

    def _search(
        self, adapter: "_Adapter", watch: "_Watch", texts: Mapping[str, str]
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
            callbacks=[cast(GEPACallback, watch)],  # each method of it is optional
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


class _Watch:
    """What GEPA says of its search. `round`: the one that works now, 0 before the first. `kept`:
    the reason of each text that it keeps, in its order: that of the last proposal, and empty for
    the start text."""

    def __init__(self) -> None:
        self.round = 0
        self.proposed = ""
        self.kept: list[str] = []

    def on_candidate_selected(self, event: CandidateSelectedEvent) -> None:
        """The first event of a round. GEPA hides an error of a callback, so the adapter tells."""
        self.round = event["iteration"]

    def on_valset_evaluated(self, event: ValsetEvaluatedEvent) -> None:
        """GEPA calls it one time for each text that it keeps, the start text too."""
        self.kept.append(self.proposed)


class _Adapter:
    """What GEPA calls to do the work, in its thread. `failure`: the error that ended a proposal
    and must end the search."""

    def __init__(
        self,
        judge: Judge,
        proposer: Proposer,
        calls: _LoopCalls,
        watch: _Watch,
        on_round: OnRound,
    ) -> None:
        self._judge = judge
        self._proposer = proposer
        self._calls = calls
        self._watch = watch
        self._on_round = on_round
        self._told = 0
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
        if self._watch.round != self._told:
            self._told = self._watch.round
            await self._on_round(self._told)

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
        except ProposalFailed:  # its message can have the title of a document of the owner
            logger.info("a proposal is lost")
            return {}
        except Exception as error:  # noqa: BLE001 - the search raises it when GEPA has stopped
            self.failure = error
            return {}
        self._watch.proposed = proposal.why
        return proposal.texts


class _DebugLog:
    """GEPA prints its log when it gets no logger."""

    def log(self, message: str) -> None:
        logger.debug("%s", message)


async def _in_thread[T](work: Callable[[], T], stop: Callable[[], None]) -> T:
    """`work` in a thread of its own, with the context of the caller. The first cancel calls `stop`,
    and each cancel goes on only when the thread has ended: `work` waits for the event loop, so the
    loop must not wait for the thread."""
    cancelled: asyncio.CancelledError | None = None
    with ThreadPoolExecutor(1, "prompt-learner") as pool:
        done = asyncio.get_running_loop().run_in_executor(pool, copy_context().run, work)
        while not done.done():
            try:
                await asyncio.wait([done])
            except asyncio.CancelledError as error:
                if cancelled is None:
                    stop()
                cancelled = error
    if cancelled is not None:
        done.exception()  # read, or asyncio logs it as never retrieved
        raise cancelled
    return done.result()
