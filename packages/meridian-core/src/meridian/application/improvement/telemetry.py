"""The telemetry of an improvement (MERIDIAN-259): its trace, those of its replays, their
results, the metric of their scores, and the owner's decisions. Numbers and names only: no text of
a person, a document, a prompt or an agent."""

import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from uuid import UUID, uuid4

from meridian.application.assistants.agent_span import mark_event
from meridian.application.assistants.review_score import count_score
from meridian.application.assistants.run_scope import (
    LANGFUSE_SESSION,
    TRACE_NAME,
    RunSpan,
    current_run,
    marked_runs,
    own_run,
)
from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.judge import JudgeOfStep
from meridian.application.improvement.score import ReviewScore

logger = logging.getLogger(__name__)

_ID = "meridian.improvement.id"
#: The texts that the current improvement starts from.
_start_texts: ContextVar[Mapping[str, str]] = ContextVar("start_texts")


def _count_score(value: float, case: ReviewCase, texts: Mapping[str, str], step: str) -> None:
    """One measurement of a replay. All rounds are one step."""
    try:
        steps = {"repeat": "repeat", "final check": "final"}
        count_score(
            value,
            step="learn" if step.startswith("round ") else steps[step],
            text="current" if texts == _start_texts.get() else "new",
            case=case.name,
        )
    except Exception as error:  # noqa: BLE001 - a metric never breaks an improvement
        logger.warning("A score is not counted: %s", type(error).__name__)


class ImprovementSpan:
    """The span of an improvement, for the one who runs it."""

    def __init__(self, run: RunSpan) -> None:
        self._run = run

    def ended(self, state: str, found: Verdict | None, error: Exception | None) -> None:
        """How it ended. `found` is None when it did not come to its end."""
        if found is not None:
            self._run.set(
                {
                    "meridian.improvement.outcome": found.outcome,
                    "meridian.improvement.fewer_bad": found.fewer_bad,
                    "meridian.improvement.p_value": found.p_value,
                }
            )
        self._run.ended(state, None if error is None else type(error).__name__)


@asynccontextmanager
async def improvement_run(
    improvement_id: UUID, prompt: str, start_texts: Mapping[str, str]
) -> AsyncIterator[ImprovementSpan]:
    """The block is the improvement of `prompt`: a run of its own kind, with a trace and a metric.
    The scores of `start_texts` count as those of the current text, all others as new. All its
    traces are one session in LangFuse."""
    entries = {_ID: str(improvement_id), LANGFUSE_SESSION: str(improvement_id)}
    async with own_run(
        "improvement", improvement_id, f"improve: {prompt}", entries, step="improve"
    ) as run:
        token = _start_texts.set(start_texts)
        try:
            yield ImprovementSpan(run)
        finally:
            _start_texts.reset(token)


def traced(review: JudgeOfStep) -> JudgeOfStep:
    """`review` with a trace, a measurement as a run and one of its score for each call. A refused
    answer is a success: it has a score. For the block of `improvement_run`."""

    async def one(case: ReviewCase, texts: Mapping[str, str], step: str) -> ReviewScore:
        improvement = current_run()
        assert improvement is not None  # the task of each review comes from the improvement
        name = f"replay: {case.name}"
        entries = {
            TRACE_NAME: name,
            LANGFUSE_SESSION: str(improvement.run_id),
            _ID: str(improvement.run_id),
            "meridian.review.case": case.name,
            "meridian.improvement.step": step,
        }
        async with own_run("replay", uuid4(), name, entries, step="replay") as run:
            with marked_runs("replay", entries):
                score = await review(case, texts, step)
            run.set(
                {
                    "meridian.review.score": score.value,
                    "meridian.review.useful": score.useful,
                    "meridian.review.bad": score.bad,
                    "meridian.review.not_asked": score.not_asked,
                    "meridian.review.defects_found": len(score.defects_found),
                }
            )
            _count_score(score.value, case, texts, step)
            run.ended("succeeded")
            return score

    return one


_SAID = {
    "approved": "The owner approved the new text of the review prompt",
    "refused": "The owner refused the new text of the review prompt",
    "chosen": "The owner chose a version of the review prompt",
}


def decided(decision: str, version: int) -> None:
    """A decision that is saved: a log line, and an event on the span of its request. `version` is
    the one in use after it; the reason of a refusal goes nowhere."""
    logger.info("%s: version %d is in use", _SAID[decision], version)
    mark_event(
        "meridian.prompt.decision",
        {"meridian.improvement.decision": decision, "meridian.prompt.version": version},
    )
