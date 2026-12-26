"""The spans, the metrics and the log lines of an improvement (MERIDIAN-259): the real replay, scorer
and proposer on the real store, with a scripted agent."""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode
from span_recorder import SpanRecorder
from test_draft_runner import nothing
from test_improvement_replay import FINDING, WRONG, case, dsn
from test_improvement_score import costs, judged, matched
from test_review_quality import NOTHING, Saved
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.engine import (
    DEFAULT_PROFILE,
    AgentEngine,
    AgentProfile,
    EngineCapabilities,
    EngineSettings,
    EngineTurn,
)
from meridian.application.assistants.prompts import REVIEW_PARTS, part_texts, review_around
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.improvement.improvements import (
    Improvements,
    ImprovementSettings,
    Order,
)
from meridian.application.improvement.improver import Limits, PromptImprover
from meridian.application.improvement.judge import ReviewJudge
from meridian.application.improvement.proposer import PromptProposer
from meridian.application.improvement.replay import ReviewReplay
from meridian.application.improvement.score import ReviewScorer, SessionsInMemory
from meridian.application.improvement.telemetry import traced
from meridian.application.ports import AgentSessionStore

LEARN, CHECK = replace(case(), name="learn-one", use="learn"), case()
#: The secret words of the documents, the prompts and the agents: none may go out.
TEXTS = ("Better rule", "MARKER-WHY", "MARKER-NOTE", "MARKER-REASON", "MARKER-REFUSAL", "Clerks")


@dataclass
class Session:
    answer: Callable[[str], EngineTurn]
    tool_limit_reached: bool = False

    async def turn(self, prompt: str) -> EngineTurn:
        await asyncio.sleep(0)
        return self.answer(prompt)

    async def web_calls(self) -> list[str]:
        return []

    async def close(self) -> None: ...


@dataclass
class Agent:
    """Answers each verb. The review with the new text has a good finding, the other a bad one.
    `usage_limit`: the verb that gets no answer. `refused`: no review passes the checks."""

    usage_limit: str | None = None
    refused: bool = False
    verbs: list[str] = field(default_factory=list)

    async def open_session(self, *, verb: str, system_prompt: str, **_: Any) -> Session:
        self.verbs.append(verb)

        def answer(prompt: str) -> EngineTurn:
            if verb == self.usage_limit:
                return nothing("usage limit reached")
            if verb == "review" and self.refused:
                return turn(WRONG)
            if verb == "review":
                note = "MARKER-NOTE good" if "Better rule" in system_prompt else "MARKER-NOTE"
                return costs(turn(review(new_items=[{**FINDING, "note": note}])), 0.25)
            if verb == "appraise":
                over = {} if "MARKER-NOTE good" in prompt else {"need": "nothing"}
                return judged({**over, "reason": "MARKER-REASON"})
            if verb == "match-defects":
                return matched(["D1"])
            parts = part_texts(REVIEW_PARTS)
            find = REVIEW_PARTS[0]
            texts = {**parts, find: parts[find] + "\nBetter rule."}
            return turn({"why": "MARKER-WHY", "parts": texts})

        return Session(answer)

    def capabilities(self, verb: str) -> EngineCapabilities:
        return EngineCapabilities(web_search=None, fetch_url=None)

    async def aclose(self) -> None: ...


class Decisions:
    """The owner refused one text."""

    async def offer(self) -> None: ...

    async def refusals(self) -> list[str]:
        return ["MARKER-REFUSAL"]

    async def left_text(self) -> None: ...


@dataclass
class World:
    improvements: Improvements
    agent: Agent

    async def run(self) -> tuple[UUID, Any]:
        """One improvement, started in a request."""
        with trace.get_tracer("api").start_as_current_span("request"):
            found = await self.improvements.start(operator())
            await asyncio.sleep(0)  # the answer to a request takes a turn of the loop
        async with asyncio.timeout(60):
            while (row := (await self.improvements.list())[0]).state == "running":
                await asyncio.sleep(0.02)
        await self.improvements.aclose()  # the span of the improvement has ended too
        return found, row


@pytest.fixture
async def world(meridian_store: MeridianStore) -> World:
    saved = Saved(AuthoringService(meridian_store, load_declaration()), meridian_store)
    doc = await saved.document()
    run = await saved.review(doc)
    await saved.items(doc, "raised", run, [NOTHING])
    await saved.add(doc, "round", {}, run, created_at=datetime.now(UTC))
    agent = Agent()

    def on(store: AgentSessionStore) -> AgentEngine:
        settings = EngineSettings(Path("unused"), {DEFAULT_PROFILE: AgentProfile("claude", "m")})
        return RecordedEngine(agent, settings, store, load_declaration().version)  # type: ignore[arg-type]

    @asynccontextmanager
    async def make(order: Order) -> AsyncIterator[PromptImprover]:
        declaration, settings = load_declaration(), RunnerSettings()
        replay = ReviewReplay(ScratchSchemas(dsn()), on, declaration, settings)
        scorer = ReviewScorer(declaration, settings, on)
        proposer = PromptProposer(
            on(SessionsInMemory()),
            part_texts(REVIEW_PARTS),
            (LEARN, CHECK),
            review_around(),
            refusals=order.refusals,
        )
        judge = ReviewJudge(replay.run, scorer.score, 4, traced)
        yield PromptImprover(
            judge, proposer, (LEARN, CHECK), Limits(order.rounds, repeats=1, runs=1)
        )

    settings = ImprovementSettings(after=1, rounds=1)
    table, versions = ImprovementTable(meridian_store), Decisions()
    return World(Improvements(table, versions, make, lambda: settings), agent)


def attributes(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def named(spans: SpanRecorder, start: str) -> list[ReadableSpan]:
    return [s for s in spans.ended if s.name.startswith(start)]


def parent(spans: SpanRecorder, span: ReadableSpan) -> ReadableSpan:
    assert span.parent is not None
    [found] = [s for s in spans.ended if s.context.span_id == span.parent.span_id]
    return found


async def test_a_whole_improvement_has_its_traces_its_results_and_its_metrics(
    world: World, spans: SpanRecorder, measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "meridian")
    found, row = await world.run()
    assert (row.state, row.outcome, row.report.reviews) == ("ended", "no-gain-shown", 10)

    # the improvement: a trace of its own, with a link to its request
    [own], request = named(spans, "improve: "), spans.one("request")
    assert (own.name, own.parent) == ("improve: review", None)
    assert [x.context for x in own.links] == [request.context]
    assert attributes(request)["meridian.run.id"] == str(found)
    result = {
        "meridian.run.id": str(found),
        "meridian.run.kind": "improvement",
        "meridian.run.state": "ended",
        "meridian.improvement.outcome": "no-gain-shown",
        "meridian.improvement.fewer_bad": 1.0,
        "meridian.improvement.p_value": row.report.verdict.p_value,
    }
    assert result.items() <= attributes(own).items()
    assert own.status.status_code is StatusCode.UNSET

    # each replay: a trace of its own, with the case, the step and the score
    replays = named(spans, "replay: ")
    assert all(s.parent is None and [x.context for x in s.links] == [own.context] for s in replays)
    steps = Counter((s.name, attributes(s)["meridian.improvement.step"]) for s in replays)
    assert steps == {
        ("replay: learn-one", "round 0"): 1, ("replay: learn-one", "round 1"): 3,
        ("replay: learn-one", "repeat"): 2,
        ("replay: learn-one", "final check"): 2, ("replay: order-tracker", "final check"): 2,
    }  # fmt: skip
    first = next(s for s in replays if attributes(s)["meridian.improvement.step"] == "round 0")
    shown = {
        "meridian.run.kind": "replay",
        "meridian.run.state": "succeeded",
        "meridian.improvement.id": str(found),
        "meridian.review.case": "learn-one",
        "meridian.review.score": 0.0,
        "meridian.review.useful": 0,
        "meridian.review.bad": 1,
        "meridian.review.not_asked": 0,
        "meridian.review.defects_found": 1,
    }
    assert shown.items() <= attributes(first).items()

    # the runs and the sessions, also those that start through the thread of GEPA
    runs = spans.runs()
    assert Counter(s.name for s in runs) == {"run: review prd": 10}
    assert {parent(spans, s).name.split(":")[0] for s in runs} == {"replay"}
    sessions = Counter(
        (attributes(s)["meridian.session.verb"], parent(spans, s).name.split(":")[0])
        for s in named(spans, "session")
    )
    assert sessions == {
        ("review", "run"): 10, ("appraise", "replay"): 10, ("match-defects", "replay"): 10,
        ("improve", "improve"): 1,
    }  # fmt: skip
    for span in (*replays, *runs):
        below = [s for s in spans.ended if s.context.trace_id == span.context.trace_id]
        assert {attributes(s)["meridian.run.kind"] for s in below} == {"replay"}
        assert {attributes(s)["langfuse.trace.name"] for s in below} == {
            f"replay: {attributes(span)['meridian.review.case']}"
        }

    # one session in LangFuse for all of it
    traces = [s for s in spans.ended if s.name != "request"]
    assert {attributes(s)["langfuse.session.id"] for s in traces} == {str(found)}

    assert measured.counts() == {
        ("improvement", "improve", "ended", None): 1,
        ("replay", "replay", "succeeded", None): 10,
    }
    metrics, sent = measured.metrics()
    names = ("step", "text", "case")
    assert {
        tuple((p.attributes or {})[f"meridian.improvement.{name}"] for name in names): p.count
        for p in metrics["meridian.evaluation.score"].data.data_points
    } == {  # each review is one of a replay: none is measured as `real`
        ("learn", "current", "learn-one"): 2, ("learn", "new", "learn-one"): 2,
        ("repeat", "current", "learn-one"): 1, ("repeat", "new", "learn-one"): 1,
        ("final", "current", "learn-one"): 1, ("final", "new", "learn-one"): 1,
        ("final", "current", "order-tracker"): 1, ("final", "new", "order-tracker"): 1,
    }  # fmt: skip
    assert str(found) not in sent

    lines = [r for r in caplog.records if ".improvement" in r.name and r.levelno == logging.INFO]
    said = "\n".join(r.getMessage() for r in lines)
    for word in ("starts", "Learn", "Round 1 of 1", "Repeat", "Final check", "no-gain-shown"):
        assert word in said
    for text in TEXTS:
        assert text not in spans.text() and text not in caplog.text


async def test_a_failure_is_an_error_with_its_type(
    world: World, spans: SpanRecorder, measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    world.agent.usage_limit = "improve"
    _, row = await world.run()
    assert (row.state, row.error) == ("failed", "usage limit reached")
    [own] = named(spans, "improve: ")
    assert own.status.status_code is StatusCode.ERROR
    assert (attributes(own)["meridian.run.state"], attributes(own)["error.type"]) == ("failed", "ReplayFailed")  # fmt: skip
    assert "meridian.improvement.outcome" not in attributes(own)
    assert measured.counts() == {
        ("improvement", "improve", "failed", "ReplayFailed"): 1,
        ("replay", "replay", "succeeded", None): 2,
    }
    levels = Counter(r.levelno for r in caplog.records if ".improvement" in r.name)
    assert levels[logging.WARNING] == levels[logging.ERROR] == 1  # the repeat, and the end


async def test_a_replay_whose_judge_fails_is_an_error(
    world: World, spans: SpanRecorder, measured: MetricRecorder
) -> None:
    world.agent.usage_limit = "match-defects"
    await world.run()
    replays = named(spans, "replay: ")
    assert len(replays) == 2  # it was repeated one time
    for span in replays:
        assert span.status.status_code is StatusCode.ERROR
        assert attributes(span)["error.type"] == "ReplayFailed"
    assert measured.counts()[("replay", "replay", None, "ReplayFailed")] == 2


async def test_a_replay_that_fails_before_its_review_is_an_error(
    world: World, measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(*_: object) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(ReviewReplay, "_copy", fails)
    _, row = await world.run()
    assert row.error == "OSError: the disk is full"
    assert measured.counts() == {
        ("improvement", "improve", "failed", "ReplayFailed"): 1,
        ("replay", "replay", None, "ReplayFailed"): 2,
    }


async def test_a_replay_with_a_refused_answer_is_a_success(
    world: World, measured: MetricRecorder
) -> None:
    """The text under test gets the score 0; nothing is broken."""
    world.agent.refused = True
    _, row = await world.run()
    assert (row.state, row.report.tried[0].scores) == ("ended", {"learn-one": 0.0})
    assert measured.counts() == {
        ("improvement", "improve", "ended", None): 1,
        ("replay", "replay", "succeeded", None): row.report.reviews,
    }


async def test_a_stop_is_no_error(
    world: World, spans: SpanRecorder, measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    turning = asyncio.Event()

    async def never(*_: object) -> EngineTurn:
        turning.set()
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(Session, "turn", never)
    found = await world.improvements.start(operator())
    async with asyncio.timeout(30):
        await turning.wait()
        await world.improvements.stop(found)
    [own], [replay] = named(spans, "improve: "), named(spans, "replay: ")
    assert attributes(own)["meridian.run.state"] == "stopped"
    for span in (own, replay):
        assert span.status.status_code is StatusCode.UNSET and "error.type" not in attributes(span)
    assert measured.counts() == {
        ("improvement", "improve", "stopped", None): 1, ("replay", "replay", None, None): 1,
    }  # fmt: skip


async def test_with_no_telemetry_the_improvement_is_the_same(world: World) -> None:
    _, row = await world.run()
    assert (row.state, row.outcome, row.report.reviews) == ("ended", "no-gain-shown", 10)
    assert [t.why for t in row.report.tried] == ["", "MARKER-WHY"]
