"""The metric of the score of a review: of the real ones (MERIDIAN-260), and of the replays of an
improvement. Numbers and names only. It uses only the API: with no SDK set up it does nothing."""

from collections.abc import Awaitable, Callable, Sequence
from functools import cache

from opentelemetry import metrics

from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.appraisal_groups import Group
from meridian.application.ports import AgentSessionStore, AppraisalRow
from meridian.application.review_quality import (
    REVIEW_PROMPT,
    count_items,
    review_version,
    score_value,
)


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _scores() -> metrics.Histogram:
    return metrics.get_meter(AGENT_SPANS).create_histogram(
        "meridian.evaluation.score",
        unit="1",
        description="The score of a review: a real one, or a replay of an improvement.",
        explicit_bucket_boundaries_advisory=[n / 10 for n in range(1, 11)],
    )


def count_score(value: float, *, step: str, text: str, case: str) -> None:
    """One measurement. No hash and no id: each value would be a new series."""
    attributes = {
        "gen_ai.evaluation.name": "review",
        "meridian.improvement.step": step,
        "meridian.improvement.text": text,
        "meridian.improvement.case": case,
    }
    _scores().record(value, attributes)


def measured_reviews(
    sessions: AgentSessionStore,
) -> Callable[[Group, Sequence[AppraisalRow]], Awaitable[None]]:
    """Measures a judged full review with the version of its own text, which can be older than the
    one in use. A review whose version is not known is left out."""

    async def measure(group: Group, rows: Sequence[AppraisalRow]) -> None:
        assert group.run_id is not None  # a full review
        found = await sessions.agent_sessions(group.run_id)
        reviewers = [s for s in found if any(p["title"] in REVIEW_PROMPT for p in s.prompts)]
        versions = {review_version(s) for s in reviewers}
        version = versions.pop() if len(versions) == 1 else None
        if version is None:
            return
        counts = count_items(r for r in rows if r.view == "raised")
        not_asked = sum(r.view == "not-asked" for r in rows)
        count_score(
            score_value(counts, not_asked), step="real", text=f"v{version}", case=group.doc_type
        )

    return measure
