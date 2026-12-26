"""The telemetry of an improvement (MERIDIAN-259): its trace, those of its replays, and their
results. Numbers and names only: no text of a person, a document, a prompt or an agent."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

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

_ID = "meridian.improvement.id"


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
async def improvement_run(improvement_id: UUID, prompt: str) -> AsyncIterator[ImprovementSpan]:
    """The block is the improvement of `prompt`: a run of its own kind, with a trace and a metric.
    All its traces are one session in LangFuse."""
    entries = {_ID: str(improvement_id), LANGFUSE_SESSION: str(improvement_id)}
    async with own_run(
        "improvement", improvement_id, f"improve: {prompt}", entries, step="improve"
    ) as run:
        yield ImprovementSpan(run)


def traced(review: JudgeOfStep) -> JudgeOfStep:
    """`review` with a trace for each call. The review below it counts on the metric of the runs, as
    a replay. For the block of `improvement_run`."""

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
        async with own_run("replay", uuid4(), name, entries) as run:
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
            run.ended("succeeded")
            return score

    return one
