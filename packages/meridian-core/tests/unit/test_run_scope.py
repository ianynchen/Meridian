"""The run scope and the spans of a run and of its sessions (MERIDIAN-247)."""

import asyncio
import logging
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import baggage, trace
from opentelemetry.sdk.trace import Span
from opentelemetry.trace import StatusCode, format_trace_id
from span_recorder import SpanRecorder
from test_recorded_engine import FakeEngine, FakeStore, bad, good, opened

from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.prompts import _load, session_prompts
from meridian.application.assistants.run_scope import (
    RunScope,
    current_run,
    marked_runs,
    own_run,
    run_scope,
    run_step,
)

MARKER = "MARKER-7731"
NAME = "run: draft"


class Documents:
    """A chain of documents, the root first."""

    def __init__(self, *types: str, error: Exception | None = None) -> None:
        self.ids = [uuid4() for _ in types]
        self._docs = {
            doc_id: SimpleNamespace(
                id=doc_id, doc_type=t, parent_id=self.ids[n - 1] if n else None, title=MARKER,
                prefix=MARKER,
            )
            for n, (doc_id, t) in enumerate(zip(self.ids, types, strict=True))
        }  # fmt: skip
        self._error = error
        self.reads = 0

    async def document(self, document_id: UUID) -> Any:
        self.reads += 1
        if self._error is not None:
            raise self._error
        return self._docs[document_id]

    async def document_view(self, document_id: UUID) -> Any:
        raise AssertionError("the place of a run needs the row, not the view")


def scope(documents: Documents, run_id: UUID | None = None, **given: Any) -> Any:
    doc = documents.ids[-1]
    return run_scope(documents, "document", run_id or uuid4(), doc, NAME, step="draft", **given)


def probe() -> None:
    """A span of another library."""
    with trace.get_tracer("other").start_as_current_span("probe"):
        pass


def entries(run_id: UUID, project: UUID | None, name: str) -> dict[str, str]:
    """What each span below the run has of it."""
    group = {} if project is None else {"langfuse.session.id": str(project)}
    return {
        "meridian.run.id": str(run_id),
        "meridian.run.kind": "document",
        "langfuse.trace.name": name,
    } | group


async def test_the_run_span_names_the_run_and_the_project(spans: SpanRecorder) -> None:
    documents, run_id = Documents("prd", "frd", "tdd"), uuid4()
    async with scope(documents, run_id, attributes={"meridian.extra": "x"}) as run:
        assert current_run() == RunScope("document", run_id)
        run.ended("succeeded")
    [span] = spans.ended
    assert (span.name, span.parent, span.links) == ("run: draft tdd", None, ())
    assert span.instrumentation_scope is not None
    assert span.instrumentation_scope.name == AGENT_SPANS == "meridian.agents"
    assert dict(span.attributes or {}) == {
        "meridian.run.id": str(run_id),
        "meridian.run.kind": "document",
        "meridian.document.id": str(documents.ids[-1]),
        "meridian.extra": "x",
        "meridian.run.state": "succeeded",
        "langfuse.session.id": str(documents.ids[0]),
        "langfuse.trace.name": "run: draft tdd",
        "langfuse.observation.type": "chain",
        "gen_ai.operation.name": "invoke_workflow",
    }
    assert span.status.status_code is StatusCode.UNSET
    assert current_run() is None


async def test_a_development_run_keeps_its_name(spans: SpanRecorder) -> None:
    documents = Documents("prd", "tdd")
    async with run_scope(
        documents, "development", uuid4(), documents.ids[-1], "run: coding WO-1", step="coding"
    ):
        pass
    assert [s.name for s in spans.ended] == ["run: coding WO-1"]


async def test_each_span_below_a_run_has_its_entries(spans: SpanRecorder) -> None:
    documents, run_id = Documents("prd", "tdd"), uuid4()
    async with run_scope(
        documents, "document", run_id, documents.ids[-1], "run: describe", step="describe"
    ):
        await asyncio.create_task(asyncio.to_thread(probe))
    expected = entries(run_id, documents.ids[0], "run: describe tdd")
    assert dict(spans.one("probe").attributes or {}) == expected


@pytest.mark.parametrize("end", ["success", "exception", "cancel"])
async def test_no_entry_stays_after_the_run(spans: SpanRecorder, end: str) -> None:
    waiting = asyncio.Event()
    seen: list[bool] = []

    async def work() -> None:
        try:
            async with scope(Documents("prd")):
                seen.append(bool(baggage.get_all()))
                if end == "exception":
                    raise ValueError
                if end == "cancel":
                    waiting.set()
                    await asyncio.Event().wait()
        finally:  # in the task of the run: its context is not that of the test
            seen.append(bool(baggage.get_all()))
            probe()

    task = asyncio.create_task(work())
    if end == "cancel":
        await waiting.wait()
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert seen == [True, False] and dict(spans.one("probe").attributes or {}) == {}


async def test_a_task_keeps_the_entries_of_the_run_that_started_it(spans: SpanRecorder) -> None:
    documents, first = Documents("prd"), uuid4()
    go_on = asyncio.Event()

    async def late() -> None:
        await go_on.wait()
        probe()

    async with scope(documents, first):
        task = asyncio.create_task(late())
    async with scope(Documents("prd"), uuid4()):
        go_on.set()
        await task
    expected = entries(first, documents.ids[0], "run: draft prd")
    assert dict(spans.one("probe").attributes or {}) == expected


async def test_a_run_inside_a_run_has_only_its_own_entries(spans: SpanRecorder) -> None:
    outer, inner = uuid4(), uuid4()
    async with scope(Documents("prd"), outer):
        before = dict(baggage.get_all())
        async with scope(Documents("plan"), inner):  # with no PRD
            assert dict(baggage.get_all()) == entries(inner, None, "run: draft plan")
        assert dict(baggage.get_all()) == before


async def test_an_error_of_the_baggage_never_breaks_a_run(
    spans: SpanRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError(MARKER)

    monkeypatch.setattr(baggage, "set_baggage", broken)
    async with scope(Documents("prd")) as run:
        run.ended("succeeded")
    assert (spans.one("run: draft prd").attributes or {})["meridian.run.state"] == "succeeded"
    assert "RuntimeError" in caplog.text and MARKER not in caplog.text


async def test_a_run_inside_a_request_starts_its_own_trace_with_a_link(spans: SpanRecorder) -> None:
    with trace.get_tracer("web").start_as_current_span("request") as request:
        async with scope(Documents("prd")):
            pass
        assert trace.get_current_span() is request
    run, asked = spans.one("run: draft prd"), request.get_span_context()
    assert run.parent is None and run.context.trace_id != asked.trace_id
    assert [link.context for link in run.links] == [asked]
    assert (run.attributes or {})["meridian.request.trace_id"] == format_trace_id(asked.trace_id)


async def test_the_request_that_starts_a_run_has_its_id(spans: SpanRecorder) -> None:
    run_id = uuid4()
    with trace.get_tracer("web").start_as_current_span("request") as request:
        async with scope(Documents("prd"), run_id):
            pass
    assert (request.attributes or {})["meridian.run.id"] == str(run_id)  # type: ignore[attr-defined]


async def test_a_run_inside_a_run_does_not_change_the_outer_span(spans: SpanRecorder) -> None:
    outer, inner = uuid4(), uuid4()
    with trace.get_tracer("web").start_as_current_span("request") as request:
        async with scope(Documents("prd"), outer), scope(Documents("prd"), inner):
            pass
    assert (request.attributes or {})["meridian.run.id"] == str(outer)  # type: ignore[attr-defined]


async def test_a_run_after_the_request_ended_logs_no_warning(
    spans: SpanRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    with trace.get_tracer("web").start_as_current_span("request") as request:
        pass
    with trace.use_span(request, end_on_exit=False):
        async with scope(Documents("prd")):
            pass
    assert "meridian.run.id" not in (request.attributes or {})  # type: ignore[attr-defined]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_a_root_that_is_no_prd_gives_no_session_group(spans: SpanRecorder) -> None:
    async with scope(Documents("tdd", "plan")):
        pass
    [span] = spans.ended
    assert span.name == "run: draft plan"
    assert "langfuse.session.id" not in (span.attributes or {})


async def test_a_failed_read_of_the_documents_is_logged_and_the_run_goes_on(
    spans: SpanRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    worked, run_id = False, uuid4()
    async with scope(Documents("prd", error=RuntimeError(MARKER)), run_id):
        assert dict(baggage.get_all()) == entries(run_id, None, NAME)
        worked = True
    assert worked and [s.name for s in spans.ended] == [NAME]
    [line] = caplog.records
    assert line.levelno == logging.WARNING and "RuntimeError" in line.getMessage()
    assert MARKER not in caplog.text


async def test_the_place_of_a_run_loads_no_view(spans: SpanRecorder) -> None:
    documents = Documents("prd", "frd", "tdd")
    async with scope(documents):
        pass
    assert documents.reads == 3  # one query for each document of the chain
    assert [s.name for s in spans.ended] == ["run: draft tdd"]


async def test_with_no_sdk_the_run_works_and_reads_no_document() -> None:
    documents, run_id, store = Documents("prd"), uuid4(), FakeStore()
    async with scope(documents, run_id) as run:
        assert current_run() == RunScope("document", run_id)
        assert dict(baggage.get_all()) == {}
        session = await opened(FakeEngine(good()), store)
        await session.turn("go")
        await session.close()
        run.ended("succeeded")
    assert documents.reads == 0
    assert (store.rows[0].run_id, store.rows[0].trace_id) == (run_id, None)


async def test_the_scope_before_is_back_after_the_block(spans: SpanRecorder) -> None:
    first, second = uuid4(), uuid4()
    async with scope(Documents("prd"), first):
        with run_step("verify"):
            assert current_run() == RunScope("document", first, "verify")
            async with scope(Documents("prd"), second):
                assert current_run() == RunScope("document", second)
            assert current_run() == RunScope("document", first, "verify")
        assert current_run() == RunScope("document", first)
    assert current_run() is None


async def test_an_exception_goes_on_and_leaves_only_its_type(spans: SpanRecorder) -> None:
    with pytest.raises(ValueError, match=MARKER):
        async with scope(Documents("prd")):
            raise ValueError(MARKER)
    [span] = spans.ended
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert (span.attributes or {})["error.type"] == "ValueError"
    assert span.events == () and MARKER not in spans.text()
    assert current_run() is None


async def test_a_failed_run_has_the_error_status_with_no_text(spans: SpanRecorder) -> None:
    async with scope(Documents("prd")) as run:
        run.ended("failed")
    [span] = spans.ended
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert (span.attributes or {})["meridian.run.state"] == "failed"


@pytest.mark.parametrize("reading", [True, False])
async def test_a_cancelled_run_ends_its_span_with_no_error(
    spans: SpanRecorder, reading: bool
) -> None:
    """The cancel comes in the work, or in the read of the documents."""
    waiting = asyncio.Event()
    documents = Documents("prd")

    async def forever(*_: object) -> None:
        waiting.set()
        await asyncio.Event().wait()

    if reading:
        documents.document = forever  # type: ignore[method-assign]

    async def work() -> None:
        async with scope(documents):
            await forever()

    task = asyncio.create_task(work())
    await waiting.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    [span] = spans.ended
    assert (span.status.status_code, span.status.description, span.events) == (
        StatusCode.UNSET, None, (),
    )  # fmt: skip


@pytest.mark.parametrize("call", ["start", "set_attributes", "set_status", "update_name", "end"])
async def test_an_error_of_the_tracing_code_never_breaks_a_run(
    spans: SpanRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    call: str,
) -> None:  # fmt: skip
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError(MARKER)

    monkeypatch.setattr(Span, call, broken)
    store, run_id, inner = FakeStore(), uuid4(), FakeEngine(good(), bad("no output"))
    async with scope(Documents("prd"), run_id) as run:
        session = await opened(inner, store)
        assert (await session.turn("go")).ok
        assert not (await session.turn("on")).ok
        await session.close()
        inner.error = ValueError("refused")
        with pytest.raises(ValueError, match="refused"):
            await opened(inner, store)
        run.ended("failed")
    assert [(r.run_id, r.outcome) for r in store.rows] == [(run_id, "failed")]
    assert "RuntimeError" in caplog.text and MARKER not in caplog.text


# -- the session span


async def test_the_session_span_lies_under_the_run_span(spans: SpanRecorder) -> None:
    store, inner = FakeStore(), FakeEngine(good(0.25), good(0.5))
    current: list[trace.Span] = []
    plays = inner.session.turn

    async def turn(prompt: str) -> Any:
        current.append(trace.get_current_span())
        with trace.get_tracer("tradewind").start_as_current_span("turn"):
            return await plays(prompt)

    inner.session.turn = turn  # type: ignore[method-assign]
    documents, run_id = Documents("prd"), uuid4()
    async with scope(documents, run_id):
        run_span = trace.get_current_span()
        with session_prompts({"review.md": _load("review.md").digest}), run_step("fix 1"):
            session = await opened(inner, store, verb="review", session_id="s-9")
        assert trace.get_current_span() is run_span
        await session.turn("go")
        assert trace.get_current_span() is run_span
        await session.turn("on")
        await session.close()
        await session.close()  # the second one makes no second span
    run, span = spans.one("run: draft prd"), spans.one("session")
    assert span.parent is not None and span.parent.span_id == run.context.span_id
    assert [c.get_span_context().span_id for c in current] == [span.context.span_id] * 2
    turns = [s for s in spans.ended if s.name == "turn"]
    assert [t.parent and t.parent.span_id for t in turns] == [span.context.span_id] * 2
    file = _load("review.md")
    assert dict(span.attributes or {}) == entries(run_id, documents.ids[0], "run: draft prd") | {
        "langfuse.observation.type": "agent",
        "gen_ai.operation.name": "invoke_agent",
        "meridian.session.id": "s-9",
        "meridian.session.verb": "review",
        "meridian.session.step": "fix 1",
        "meridian.session.backend": "claude",
        "meridian.session.model": "opus",
        "meridian.session.effort": "high",
        "meridian.session.outcome": "answered",
        "meridian.session.turns": 2,
        "meridian.session.cost_usd": 0.75,
        "meridian.session.prompts": (f"review v{file.version} {file.digest}",),
    }
    assert span.status.status_code is StatusCode.UNSET
    [row] = store.rows
    assert row.trace_id == format_trace_id(run.context.trace_id)


async def test_the_session_span_starts_before_the_open(spans: SpanRecorder) -> None:
    inner = FakeEngine(good())
    opens = inner.open_session

    async def slow(**given: Any) -> Any:
        await asyncio.sleep(0.05)
        return await opens(**given)

    inner.open_session = slow  # type: ignore[method-assign]
    async with scope(Documents("prd")):
        await (await opened(inner, FakeStore())).close()
    span, run = spans.one("session"), spans.one("run: draft prd")
    assert span.end_time - span.start_time >= 50_000_000  # type: ignore[operator]
    assert span.start_time >= run.start_time  # type: ignore[operator]


@pytest.mark.parametrize("turn", [bad(MARKER), RuntimeError(MARKER)])
async def test_a_failed_session_has_no_text(spans: SpanRecorder, turn: Any) -> None:
    store = FakeStore()
    async with scope(Documents("prd")):
        session = await opened(FakeEngine(turn), store)
        try:
            await session.turn(MARKER)
        except RuntimeError:
            pass
        await session.close()
    span = spans.one("session")
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert (span.attributes or {})["meridian.session.outcome"] == "failed"
    assert MARKER in (store.rows[0].reason or "") and MARKER not in spans.text()


async def test_a_session_at_the_time_cap_is_stopped_and_ends(spans: SpanRecorder) -> None:
    async with scope(Documents("prd")):
        session = await opened(FakeEngine(), FakeStore())
        try:
            async with asyncio.timeout(0.01):
                await session.turn("go")
        except TimeoutError:
            pass
        finally:
            await session.close()
    span = spans.one("session")
    assert (span.attributes or {})["meridian.session.outcome"] == "stopped"
    assert (span.status.status_code, span.events) == (StatusCode.UNSET, ())


async def test_a_refused_open_gives_the_run_the_error_status(spans: SpanRecorder) -> None:
    inner = FakeEngine()
    inner.error = ValueError(MARKER)
    async with scope(Documents("prd")) as run:
        with pytest.raises(ValueError, match=MARKER):
            await opened(inner, FakeStore())
        run.ended("succeeded")
    [span] = spans.ended  # no session span
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    assert MARKER not in spans.text()


async def test_a_session_outside_a_run_is_its_own_trace(spans: SpanRecorder) -> None:
    """Its parent would be a request, which LangFuse does not get."""
    store, inner = FakeStore(), FakeEngine(good())
    with trace.get_tracer("web").start_as_current_span("request"):
        await (await opened(inner, store)).close()
        inner.error = ValueError("refused")
        with pytest.raises(ValueError):
            await opened(inner, store)
    session, request = spans.one("session"), spans.one("request")
    assert session.parent is None and [x.context for x in session.links] == [request.context]
    assert request.status.status_code is StatusCode.UNSET
    assert store.rows[0].trace_id == format_trace_id(session.context.trace_id)
    assert store.rows[0].run_id is None


async def test_parallel_runs_and_steps_do_not_mix(spans: SpanRecorder) -> None:
    store = FakeStore()

    async def one(step: str) -> None:
        with run_step(step):
            session = await opened(FakeEngine(good()), store, session_id=step)
        await asyncio.sleep(0)
        await session.turn("go")
        await session.close()

    projects: dict[str, UUID] = {}

    async def run(run_id: UUID) -> None:
        documents = Documents("prd")
        projects[str(run_id)] = documents.ids[0]
        async with scope(documents, run_id):
            await asyncio.gather(one(f"{run_id} a"), one(f"{run_id} b"))

    await asyncio.gather(run(uuid4()), run(uuid4()))
    assert len(store.rows) == 4
    assert all(row.step == row.session_id and str(row.run_id) in row.session_id for row in store.rows)  # fmt: skip
    for run_span in spans.runs():
        run_id = (run_span.attributes or {})["meridian.run.id"]
        steps = {(s.attributes or {})["meridian.session.step"] for s in spans.sessions(run_span)}
        assert steps == {f"{run_id} a", f"{run_id} b"}
        own = entries(UUID(str(run_id)), projects[str(run_id)], "run: draft prd")
        for session in spans.sessions(run_span):
            assert own.items() <= dict(session.attributes or {}).items()
        assert {
            r.trace_id for r in store.rows if str(r.run_id) == run_id
        } == {format_trace_id(run_span.context.trace_id)}  # fmt: skip


async def test_marked_runs_are_below_their_caller_with_its_kind_and_entries(
    spans: SpanRecorder, measured: MetricRecorder
) -> None:
    documents, own, run_id = Documents("prd"), uuid4(), uuid4()
    shared = {"langfuse.session.id": "s", "x.case": "one"}
    async with own_run("replay", own, "replay: one", shared, step="replay") as outer:
        with marked_runs("replay", {"langfuse.trace.name": "replay: one", **shared}):
            async with scope(documents, run_id) as run:
                assert current_run() == RunScope("document", run_id)  # its rows stay those of a run
                probe()
                run.ended("failed")  # what the caller makes of it counts
        outer.set({"x.score": 0.5})
        outer.ended("succeeded")
    async with scope(documents):  # after the block all is as before
        pass
    replay, draft, inside = spans.one("replay: one"), spans.runs()[0], spans.one("probe")
    assert replay.parent is None
    assert draft.parent is not None and draft.parent.span_id == replay.context.span_id
    marked = {**shared, "langfuse.trace.name": "replay: one", "meridian.run.kind": "replay"}
    for span in (replay, draft, inside):
        assert marked.items() <= dict(span.attributes or {}).items()
    assert (inside.attributes or {})["meridian.run.id"] == str(run_id)
    assert (replay.attributes or {})["x.score"] == 0.5
    after = spans.runs()[1]
    assert after.parent is None and (after.attributes or {})["meridian.run.kind"] == "document"
    # the marked run is a part of its caller, so only the caller counts
    assert measured.counts() == {
        ("replay", "replay", "succeeded", None): 1, ("document", "draft", None, None): 1,
    }  # fmt: skip


async def test_a_run_of_its_own_says_the_type_of_its_error(
    spans: SpanRecorder, measured: MetricRecorder
) -> None:
    with trace.get_tracer("api").start_as_current_span("request"):
        async with own_run("improvement", uuid4(), "improve: x", {}, step="improve") as run:
            run.ended("failed", "ReplayFailed")
    span, request = spans.one("improve: x"), spans.one("request")
    assert [x.context for x in span.links] == [request.context]
    assert (request.attributes or {})["meridian.run.id"] == (span.attributes or {})[
        "meridian.run.id"
    ]
    assert (span.attributes or {})["error.type"] == "ReplayFailed"
    assert span.status.status_code is StatusCode.ERROR
    assert measured.counts() == {("improvement", "improve", "failed", "ReplayFailed"): 1}
