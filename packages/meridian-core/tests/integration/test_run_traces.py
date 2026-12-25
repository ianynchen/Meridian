"""Each session row and each session span belongs to its run and has its step (MERIDIAN-247): the
real runner, coordinator and development service on the real store; the engines are the fakes of
the other tests, behind the real `RecordedEngine`."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from metric_recorder import MetricRecorder
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode, format_trace_id
from psycopg import sql
from span_recorder import SpanRecorder
from test_builder_pass import built, reviewed
from test_consistency_pass import OLD, RISK, STALE, replacing
from test_consistency_pass import fixed as fix_turn
from test_development_decisions import world  # noqa: F401
from test_development_service import (  # noqa: F401
    FIX_SCHEMA,
    Ask,
    Host,
    Make,
    Turn,
    engine,
    fix_answer,
    gate_tools,
    good,
    green,
    host,
    important,
    make,
    make_due,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    tickets_done,
    tools,
)
from test_draft_runner import FakeEngine, new_prd, ready_prd
from test_draft_runner import good as drafted
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_sources import low
from test_low_level_state import Design, service  # noqa: F401
from test_low_level_state import design as one_design  # noqa: F401
from test_plan_fix_loop import LAYER, NO_QUESTION, answers, fix, written
from test_rating_pass import a_quote, finding, rated
from test_research_runner import SubjectEngine, claim, found, joined
from test_research_runner import runner as research_runner
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import AgentProfile, EngineSettings, EngineTurn
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.decisions.model import UnpinnedRow
from meridian.application.development.ports import NewEvent
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import AgentSessionRow
from meridian.application.systems.git import GitError

MARKER = "MARKER-7731"
#: What each span below a run has of it.
ENTRIES = ("meridian.run.id", "meridian.run.kind", "langfuse.session.id", "langfuse.trace.name")
PROFILES = defaultdict(lambda: AgentProfile("claude", "opus"))


def recorded(fake: Any, store: MeridianStore) -> Any:
    """`fake` behind the real `RecordedEngine`."""

    class Inner:
        async def open_session(self, **given: Any) -> Any:
            for name in ("workspace", "profile"):  # the document fakes do not take them
                if given[name] is None:
                    del given[name]
            return await fake.open_session(**given)

        def capabilities(self, verb: str) -> Any:
            return fake.capabilities(verb)

    settings = EngineSettings(Path("scratch"), PROFILES)
    return RecordedEngine(Inner(), settings, store, load_declaration().version)  # type: ignore[arg-type]


def run_ids(spans: SpanRecorder) -> list[str]:
    return [str((s.attributes or {})["meridian.run.id"]) for s in spans.runs()]


def of_run(spans: SpanRecorder, run_id: UUID) -> list[ReadableSpan]:
    return [s for s, i in zip(spans.runs(), run_ids(spans), strict=True) if i == str(run_id)]


async def agree(
    spans: SpanRecorder, store: MeridianStore, run_id: UUID, kind: str
) -> list[AgentSessionRow]:
    """The rows of the run, when they and the spans say the same; each span has ended."""
    assert len(spans.started) == len(spans.ended)
    rows = await store.agent_sessions(run_id)
    assert {(r.run_kind, r.run_id) for r in rows} <= {(kind, run_id)}
    told = sorted(
        (format_trace_id(run.context.trace_id), str(s.attributes["meridian.session.id"]),
         s.attributes.get("meridian.session.step"))
        for run in of_run(spans, run_id) for s in spans.sessions(run) if s.attributes
    )  # fmt: skip
    assert sorted((r.trace_id or "", r.session_id, r.step) for r in rows) == told
    for run in of_run(spans, run_id):
        of_the_run = dict(run.attributes or {})
        own = {k: of_the_run[k] for k in ENTRIES if k in of_the_run}
        assert own["langfuse.trace.name"] == run.name
        for session in spans.sessions(run):
            has = session.attributes or {}
            assert {k: has[k] for k in ENTRIES if k in has} == own
    return rows


# -- documents


async def test_a_review_with_its_side_sessions_and_then_a_consistency_pass(
    service: AuthoringService, meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    doc_id = await low(service, meridian_store)
    await add(service, meridian_store, doc_id, "risks", OLD)
    quote = await a_quote(meridian_store, doc_id)
    fake = FakeEngine(
        [built(), reviewed(new_items=[finding(quote)]), turn({"gaps": []}), rated((1, "advisory"))]
    )
    settings = RunnerSettings(rating_pass=True, completeness_pass=True, consistency_pass=True)
    chains = RunCoordinator(
        DraftRunner(service, load_declaration(), recorded(fake, meridian_store), settings=settings)
    )
    await service.request_review(doc_id, operator())
    with trace.get_tracer("web").start_as_current_span("request") as request:
        await chains.start_review(doc_id)
        await chains.wait_idle()
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    block = str(latest.content["structured"]["risks"][0]["block_id"])  # type: ignore[index,call-overload]
    await add(service, meridian_store, doc_id, "risks", RISK)
    await service.request_review(doc_id, operator())
    fake.script += [STALE, fix_turn(replacing(block))]
    await chains.start_review(doc_id)
    await chains.wait_idle()

    runs = {r.verb: r for r in await service.runs_for(doc_id)}
    assert {v: r.state for v, r in runs.items()} == dict.fromkeys(
        ("builder", "review", "consistency", "revise"), "succeeded"
    )
    seen = {
        v: [(row.verb, row.step) for row in await agree(spans, meridian_store, r.id, "document")]
        for v, r in runs.items()
    }
    assert seen == {
        "builder": [("builder", None)],
        "review": [("review", None), ("complete", None), ("rate", None)],
        "consistency": [("consistency", None)],
        "revise": [("revise", None)],
    }
    assert [s.name for s in spans.runs()] == [
        f"run: {v} low-level-tdd" for v in ("builder", "review", "consistency", "revise")
    ]
    assert len({s.context.trace_id for s in spans.runs()}) == 4
    for span in spans.runs():
        attributes = span.attributes or {}
        assert span.parent is None and attributes["meridian.run.state"] == "succeeded"
        assert attributes["meridian.document.id"] == str(doc_id)
    first, second = spans.runs()[:2]
    assert [[x.context for x in s.links] for s in (first, second)] == [
        [request.get_span_context()]
    ] * 2


async def test_a_run_shows_each_document_that_it_loads(
    service: AuthoringService, meridian_store: MeridianStore, spans: SpanRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The package that makes database spans is not a dependency of core: a read of the store
    opens the span `query` here, to show whose child a query is."""
    doc_id = await low(service, meridian_store)
    for name in ("get_document", "get_revision", "latest_revision"):
        monkeypatch.setattr(meridian_store, name, queried(getattr(meridian_store, name)))
    chains = RunCoordinator(
        DraftRunner(
            service, load_declaration(), recorded(FakeEngine([built(), reviewed()]), meridian_store)
        )
    )
    await service.request_review(doc_id, operator())
    await chains.start_review(doc_id)
    await chains.wait_idle()
    loads = [s for s in spans.ended if s.name.startswith("load document: ")]
    types = {s.name.removeprefix("load document: ") for s in loads}
    assert {"low-level-tdd", "tdd", "frd", "prd"} <= types
    under = {s.context.span_id: s for s in loads}
    for load in loads:
        own = set(load.attributes or {}) - set(ENTRIES)  # the run's entries come on each span
        assert own == {"meridian.document.id", "meridian.document.type"}
        assert load.parent is None or load.parent.span_id not in under
    asked = {q.parent.span_id for q in spans.ended if q.name == "query" and q.parent}
    assert {load.name for load in loads if load.context.span_id in asked} >= {
        f"load document: {t}" for t in types
    }
    assert {s.name for s in spans.ended if s.parent and s.parent.span_id in under} == {"query"}
    assert MARKER not in spans.text()


def queried(read: Any) -> Any:
    async def traced(*given: Any) -> Any:
        with trace.get_tracer("db").start_as_current_span("query"):
            return await read(*given)

    return traced


async def test_a_review_a_fix_and_the_next_review_are_three_runs(
    service: AuthoringService, meridian_store: MeridianStore, one_design: Design,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    plan_id = await written(service, one_design)
    fake = FakeEngine(
        [NO_QUESTION, turn(review(new_items=[LAYER])), fix(service, plan_id),
         answers(service, plan_id)]
    )  # fmt: skip
    spans_before = len(spans.runs())
    chains = RunCoordinator(
        DraftRunner(service, load_declaration(), recorded(fake, meridian_store))
    )
    await chains.start_review(plan_id)
    await chains.wait_idle()
    runs = list(reversed(await service.runs_for(plan_id)))[-4:]
    assert [r.verb for r in runs] == ["builder", "review", "plan-fix", "review"]
    for run, verb in zip(runs, ("executor", "review", "plan-fix", "review"), strict=True):
        [row] = await agree(spans, meridian_store, run.id, "document")
        step = "work order: WO-ACME3-01" if verb == "executor" else None
        assert (row.verb, row.step) == (verb, step)
    mine = spans.runs()[spans_before:]
    assert run_ids(spans)[spans_before:] == [str(r.id) for r in runs]
    assert len({s.context.trace_id for s in mine}) == 4


async def test_the_executor_sessions_name_their_work_orders(
    service: AuthoringService, meridian_store: MeridianStore, one_design: Design,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    plan_id = await written(service, one_design)
    second = {
        "title": "Set up",
        "goal": "The web starts.",
        "builds": ["LF-ACME3-01"],
        "no_proof": "Set-up.",
    }
    await add(service, meridian_store, plan_id, "work-orders", second)
    fake = FakeEngine([NO_QUESTION, NO_QUESTION, turn(review())])
    chains = RunCoordinator(
        DraftRunner(service, load_declaration(), recorded(fake, meridian_store))
    )
    await service.request_review(plan_id, operator())
    await chains.start_review(plan_id)
    await chains.wait_idle()
    run = next(r for r in await service.runs_for(plan_id) if r.verb == "builder")
    rows = await agree(spans, meridian_store, run.id, "document")
    told = {i: session.prompts[0] for i, _, _, session in fake.sessions}
    assert {r.step for r in rows} == {"work order: WO-ACME3-01", "work order: WO-ACME3-02"}
    for row in rows:  # the first `title` of the prompt is that of the session's own work order
        own = "Serve a page" if row.step == "work order: WO-ACME3-01" else "Set up"
        assert told[row.session_id].split('"title": "', 1)[1].startswith(own)


async def test_research_with_two_subjects_and_the_join(
    service: AuthoringService, meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    doc_id = await new_prd(service)
    ask = [{"question": "What is the budget?", "rating": "advisory"}]
    fake = SubjectEngine(
        {"features": [found(claim(), ask=ask)], "domain": [found(claim(), ask=ask)],
         "join": [joined([[1, 2]])]}
    )  # fmt: skip
    runs = research_runner(service, recorded(fake, meridian_store))
    run = await runs.start_research(doc_id, [], ["features", "domain"])
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    rows = await agree(spans, meridian_store, run.id, "document")
    assert sorted(r.step or "" for r in rows) == ["join", "subject: domain", "subject: features"]
    [span] = spans.runs()
    assert (span.attributes or {})["langfuse.session.id"] == str(doc_id)
    # the title, the brief and the prefix of a person are on no span
    assert "Tracker" not in spans.text() and "ACME" not in spans.text()


async def test_the_review_of_all_plans(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    fake = FakeEngine([turn({"findings": []})])
    runs = DraftRunner(service, load_declaration(), recorded(fake, meridian_store))
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    [row] = await agree(spans, meridian_store, run.id, "document")
    [span] = spans.runs()
    assert (row.verb, span.name) == ("system-review", "run: system-review integration-plan")
    assert (span.attributes or {})["meridian.run.state"] == "succeeded"


async def test_two_document_runs_at_the_same_time(
    service: AuthoringService, meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    gate = asyncio.Event()
    fake = FakeEngine([drafted(), drafted()], gate)
    runs = DraftRunner(service, load_declaration(), recorded(fake, meridian_store))
    first = await runs.start_prd_draft(await ready_prd(service))
    second = await runs.start_prd_draft(await ready_prd(service))
    async with asyncio.timeout(20):
        while len(fake.sessions) < 2:
            await asyncio.sleep(0.01)
    gate.set()
    await runs.wait_idle()
    for run in (first, second):
        [row] = await agree(spans, meridian_store, run.id, "document")
        assert row.session_id == str(run.id)


async def test_a_document_run_at_its_time_cap(
    service: AuthoringService,
    meridian_store: MeridianStore,
    spans: SpanRecorder,
    measured: MetricRecorder,
) -> None:
    fake = FakeEngine([], asyncio.Event())
    limits = {"draft": Limits(time_cap_seconds=0.3)}
    runs = DraftRunner(
        service, load_declaration(), recorded(fake, meridian_store),
        settings=RunnerSettings(limits=limits),
    )  # fmt: skip
    run = await runs.start_prd_draft(await ready_prd(service))
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "failed"
    [row] = await agree(spans, meridian_store, run.id, "document")
    assert row.outcome == "stopped"
    [span] = spans.runs()
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert (span.attributes or {})["meridian.run.state"] == "failed"
    assert measured.counts() == {("document", "draft", "failed", "_OTHER"): 1}


async def test_the_pin_proposal_is_outside_a_run(
    meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    fake = FakeEngine([turn({"answers": []}), turn({"answers": []})])
    row = UnpinnedRow(uuid4(), "Use REST.", "An API style.", "architecture", "", (), None)
    with pytest.raises(ValueError):
        await PinProposer(recorded(fake, meridian_store))(
            [row], [], [("architecture", "Design")], {}
        )
    async with await psycopg.AsyncConnection.connect(meridian_store._dsn) as conn:
        found_rows = await (
            await conn.execute(
                sql.SQL("SELECT run_kind, run_id, step FROM {}.agent_session").format(
                    sql.Identifier(meridian_store.schema_name)
                )
            )
        ).fetchall()
    assert found_rows == [(None, None, None)]
    assert spans.runs() == [] and len(spans.started) == len(spans.ended) == 1


# -- development


@pytest.mark.unreviewed
@pytest.mark.unbriefed
async def test_each_pass_of_a_development_run_is_one_trace(
    world: Any,
    host: Host,
    meridian_store: MeridianStore,
    spans: SpanRecorder,
    measured: MetricRecorder,
) -> None:
    await world.decide("Retry 3 times")

    async def reviewing(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "review":
            other = {"path": "README.md", "quote": ask.line("README.md"), "scenario": "S2 fails"}
            return {"spec": [], "findings": [important(ask), important(ask) | other]}
        if ask.kind == "answer":
            return {"decision": "accept", "reason": "it holds"}
        if ask.kind == "lens":
            return {"findings": [important(ask)], "unchecked": []}
        if ask.kind == "verify":
            entry = {"decision": "drop", "severity": "nit", "reason": "r", "proof_wrong": None}
            return {"entries": [{"id": f"F{n}", **entry} for n in (1, 2, 3)], "duplicates": []}
        if ask.kind == "brief":
            return {"overview": "o", "tests": "t", "security": "s", "effort": 1,
                    "effort_why": "w", "walk": []}  # fmt: skip
        return None

    async def coding(t: Turn) -> EngineTurn:
        """The first finding is fixed and the second one disputed."""
        if t.session.schema is not FIX_SCHEMA:
            return await good(t)
        done = fix_answer(t)
        assert done.structured_output is not None
        done.structured_output["answers"][1] |= {  # type: ignore[index]
            "action": "disputed", "commit": "", "evidence": "README.md:1 holds it",
        }  # fmt: skip
        return done

    world.engine.reviews[W1] = reviewing
    world.engine.scripts[W1] = coding
    world.parts["engine"] = recorded(world.engine, meridian_store)
    dev = await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("pr_open", None)
    host.states[run.pr_number] = green(run)
    await dev.poll_once()
    await dev.wait_idle()
    run = await world.run()
    assert run.brief_sha == run.head_sha, (run.verdict, run.verdict_reasons)

    rows = await agree(spans, meridian_store, run.id, "development")
    passes = of_run(spans, run.id)
    names = ("coding", "review", "pr_review", "pr_brief")
    assert [s.name for s in passes] == [f"run: {state} {W1}" for state in names]
    assert len({s.context.trace_id for s in passes}) == 4
    steps = [
        sorted(str((x.attributes or {}).get("meridian.session.step")) for x in spans.sessions(s))
        for s in passes
    ]
    assert steps == [
        ["None"],
        ["answer", "decisions", "fix 1", "re-review", "review"],
        # the fix moved the head, so the PR review also checks the decisions
        ["decisions", "lens: correctness", "lens: security", "lens: spec", "verify"],
        ["brief"],
    ]
    assert {r.verb for r in rows if r.step in (None, "fix 1")} == {"code"}
    assert {r.verb for r in rows if r.step not in (None, "fix 1")} == {"code-review"}
    states = [(s.attributes or {}).get("meridian.run.state") for s in passes]
    assert states == ["coded", "pr_open", None, None]
    # the passes of all three runs of the wave
    assert measured.counts() == Counter(
        ("development", s.name.split()[1], (s.attributes or {}).get("meridian.run.state"), None)
        for s in spans.runs()
    )
    for s in passes:
        attributes = s.attributes or {}
        assert attributes["meridian.work_order"] == W1
        assert attributes["meridian.document.id"] == str(run.tdd_id)
        assert "langfuse.session.id" in attributes
    assert "S1 fails" not in spans.text() and "Retry 3" not in spans.text()


async def test_two_development_runs_at_the_same_time(
    world: Any, meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    """The runs that the end of another run starts, too, have only their own id."""
    gate = world.engine.hold(W1, W3)
    world.parts |= {"engine": recorded(world.engine, meridian_store), "parallel": 2}
    dev = world.make(**world.parts)
    await dev.start_wave(world.ready.tdd, 1, operator())
    async with asyncio.timeout(60):
        while len(world.engine.sessions) < 2:
            await asyncio.sleep(0.01)
    gate.set()
    await dev.wait_idle()
    runs = await meridian_store.dev_runs(world.ready.tdd)
    assert len(runs) == 3
    for run in runs:
        assert run.state == "pr_open", run.error
        rows = await agree(spans, meridian_store, run.id, "development")
        assert [(r.verb, r.step) for r in rows] == [("code", None), ("code-review", "review")]
        assert rows[0].session_id == run.session_id
        passes = of_run(spans, run.id)
        assert [s.name for s in passes] == [
            f"run: coding {run.work_order}", f"run: review {run.work_order}",
        ]  # fmt: skip
        assert all(s.parent is None for s in passes)


async def test_a_failed_fix_round_after_the_pr_has_the_error_status(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    dev = make(engine=recorded(engine, meridian_store))
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    await make_due(meridian_store, run)

    async def broken(*_: object) -> None:
        raise GitError(MARKER)

    monkeypatch.setattr(Workspaces, "reset", broken)
    await dev.poll_once()
    await dev.wait_idle()
    last = (await meridian_store.dev_events(run.id))[-1]
    assert (last.kind, last.detail["reason"]) == ("failed", MARKER)
    span = of_run(spans, run.id)[-1]
    assert span.name == f"run: fixing {W1}"
    assert (span.attributes or {})["meridian.run.state"] == "failed"
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert MARKER not in spans.text()


@pytest.mark.unreviewed
async def test_a_failed_pr_review_has_the_error_status(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    async def no_lens(ask: Ask) -> EngineTurn | None:
        return EngineTurn(False, None, MARKER, {}) if ask.kind == "lens" else None

    engine.reviews[W1] = no_lens
    dev = make(engine=recorded(engine, meridian_store))
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    span = of_run(spans, run.id)[-1]
    assert span.name == f"run: pr_review {W1}"
    assert (span.attributes or {})["meridian.run.state"] == "failed"
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert MARKER not in spans.text()


async def test_a_run_in_a_freed_slot_has_no_link_to_the_press_before(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    dev = make(engine=recorded(engine, meridian_store), parallel=1)
    with trace.get_tracer("web").start_as_current_span("request") as request:
        await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    first, *others = spans.runs()
    assert [x.context for x in first.links] == [request.get_span_context()]
    assert len(others) == 5  # three work orders, each with its coding and its review
    for span in others:
        assert span.links == () and "meridian.request.trace_id" not in (span.attributes or {})


async def test_the_wave_request_has_the_ids_of_its_runs_and_no_run_id(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    gate = engine.hold(W1)
    dev = make(engine=recorded(engine, meridian_store), parallel=1)
    with trace.get_tracer("web").start_as_current_span("request") as request:
        await dev.start_wave(ready.tdd, 1, operator())
        await engine.started(W1)  # the first run began, in the request's context
    gate.set()
    await dev.wait_idle()
    attributes = request.attributes or {}  # type: ignore[attr-defined]
    runs = await meridian_store.dev_runs(ready.tdd)
    assert set(attributes["meridian.run.ids"]) == {str(r.id) for r in runs}
    assert "meridian.run.id" not in attributes
    first = spans.runs()[0]
    assert [x.context for x in first.links] == [request.get_span_context()]


async def test_start_again_names_its_run_on_the_request(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    dev = make(engine=recorded(engine, meridian_store), parallel=1)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert await meridian_store.change_run(
        run.id, run.state, "failed", NewEvent("meridian", "failed", detail={}), pr_number=None
    )
    engine.entered.pop(W1)  # of the first pass: wait for the next one's
    gate = engine.hold(W1)
    with trace.get_tracer("web").start_as_current_span("request") as request:
        await dev.start_again(run.id, operator())
        await engine.started(W1)
    gate.set()
    await dev.wait_idle()
    attributes = request.attributes or {}  # type: ignore[attr-defined]
    assert attributes["meridian.run.id"] == str(run.id)
    assert "meridian.run.ids" not in attributes


async def test_the_poll_span_has_no_run_id_after_a_poll_that_starts_a_run(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    tickets: Any, hub: Any, spans: SpanRecorder,
) -> None:  # fmt: skip
    dev = make(engine=recorded(engine, meridian_store), parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    before = len(spans.runs())
    await dev.poll_once()
    await dev.wait_idle()
    assert len(spans.runs()) > before  # the poll started a run
    [poll] = [x for x in spans.ended if x.name == "development poll"]
    assert not {"meridian.run.id", "meridian.run.ids"} & set(poll.attributes or {})
    assert any(x.links and x.links[0].context == poll.context for x in spans.runs())


async def test_a_development_run_at_its_time_cap(
    world: Any, meridian_store: MeridianStore, spans: SpanRecorder
) -> None:
    async def slow(t: Turn) -> EngineTurn:
        await asyncio.Event().wait()
        raise AssertionError

    world.engine.scripts[W1] = slow
    world.parts |= {
        "engine": recorded(world.engine, meridian_store), "parallel": 3,
        "limits": {"code": Limits(time_cap_seconds=5)},
    }  # fmt: skip
    await world.drive()
    run = await world.run()
    assert (run.state, run.error) == ("failed", "The session reached its time limit of 5 seconds.")
    [row] = await agree(spans, meridian_store, run.id, "development")
    assert (row.outcome, row.step) == ("stopped", None)
    [span] = of_run(spans, run.id)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)


async def test_a_stop_of_meridian_ends_the_spans_with_no_error(
    make: Make, ready: Integration, engine: Any, meridian_store: MeridianStore,
    spans: SpanRecorder,
) -> None:  # fmt: skip
    engine.hold(W1)
    dev = make(engine=recorded(engine, meridian_store))
    await dev.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "interrupted"
    [row] = await agree(spans, meridian_store, run.id, "development")
    assert row.outcome == "stopped"
    [span] = of_run(spans, run.id)
    assert (span.status.status_code, span.events) == (StatusCode.UNSET, ())
