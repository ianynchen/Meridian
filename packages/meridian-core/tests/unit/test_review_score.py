"""The metric of the scores of the real reviews (MERIDIAN-260)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder

from meridian.application.assistants.appraisal_groups import Group
from meridian.application.assistants.prompts import review_files
from meridian.application.assistants.review_score import measured_reviews
from meridian.application.ports import AgentSessionRow, AppraisalRow

T0 = datetime(2026, 12, 26, tzinfo=UTC)
USEFUL = {"need": "decision", "document": "prd", "form": "good"}
NOTHING = {"need": "nothing", "document": "prd", "form": "good"}
NOT_DECIDED = {"need": "not-decided", "document": "prd", "form": "good"}
FILES = {name.removesuffix(".md"): 1 for name in review_files()} | {"review-system": 11}
RUN = uuid4()


def session(prompts: dict[str, int], verb: str = "review") -> AgentSessionRow:
    listed: list[dict[str, object]] = [
        {"title": t, "version": v, "hash": f"{t}-{v}"} for t, v in prompts.items()
    ]
    return AgentSessionRow(
        id=uuid4(), session_id="s-1", run_kind="document", run_id=RUN, verb=verb, step=None,
        backend="claude", model="opus", effort=None, prompts=listed, turns=1, outcome="answered",
        reason=None, usage={}, cost_usd=None, started_at=T0, ended_at=T0, trace_id=None,
        declaration=31,
    )  # fmt: skip


class Sessions:
    def __init__(self, *rows: AgentSessionRow) -> None:
        self._rows = list(rows)

    async def add_agent_session(self, row: AgentSessionRow) -> None: ...

    async def agent_sessions(self, run_id: UUID) -> list[AgentSessionRow]:
        assert run_id == RUN
        return self._rows


def result(view: Any, **answers: str) -> AppraisalRow:
    empty: dict[str, Any] = dict.fromkeys(("need", "document", "form", "missed"))
    return AppraisalRow(
        id=uuid4(), document_id=uuid4(), view=view, run_id=RUN, thread_id=None, session_id="a",
        topic="MARKER", reason="MARKER", quote="", threads=(), sure=True, created_at=T0,
        **{**empty, **answers},
    )  # fmt: skip


async def judged(rows: Sequence[AppraisalRow], *sessions: AgentSessionRow) -> None:
    group = Group(uuid4(), "frd", "raised", RUN, "MARKER", (), ())
    await measured_reviews(Sessions(*sessions))(group, rows)


def points(measured: MetricRecorder) -> list[Any]:
    found, sent = measured.metrics()
    assert "MARKER" not in sent
    return (
        list(found["meridian.evaluation.score"].data.data_points)
        if "meridian.evaluation.score" in found
        else []
    )


async def test_a_real_review_is_one_measurement_with_its_version(measured: MetricRecorder) -> None:
    rows = [
        result("raised", **USEFUL), result("raised", **USEFUL), result("raised", **NOTHING),
        result("raised", **NOT_DECIDED), result("round"), result("not-asked"),
        result("later-text", document="tdd"),
    ]  # fmt: skip
    # a stored version changes one part; the other sessions of the run have files of their own
    rate = session({"rate-system": 40}, verb="rate")
    await judged(rows, rate, session(FILES | {"review-find": 12, "ste": 50}))
    [point] = points(measured)
    assert (point.count, point.sum) == (1, pytest.approx(4 / (4 + 1 + 1)))
    assert point.attributes == {
        "gen_ai.evaluation.name": "review",
        "meridian.improvement.step": "real",
        "meridian.improvement.text": "v12",
        "meridian.improvement.case": "frd",
    }


@pytest.mark.parametrize(
    "sessions",
    [
        [],
        [session({})],
        [session({"review-system": 10})],  # from before the parts
        [session(FILES | {"review-find": 0})],  # a text that no version has
        [session(FILES), session(FILES | {"review-find": 12})],
    ],
)
async def test_a_review_whose_version_is_not_known_is_not_measured(
    measured: MetricRecorder, sessions: list[AgentSessionRow]
) -> None:
    await judged([result("raised", **USEFUL)], *sessions)
    assert points(measured) == []


async def test_two_sessions_with_one_text_are_one_review(measured: MetricRecorder) -> None:
    await judged([result("raised", **USEFUL)], session(FILES), session(FILES))
    [point] = points(measured)
    assert (point.count, point.attributes["meridian.improvement.text"]) == (1, "v11")
