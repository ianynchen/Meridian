"""`RecordedEngine`: one row for each agent session, and the run scope that it reads."""

import asyncio
import logging
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.assistants.engine import (
    AgentProfile,
    EngineCapabilities,
    EngineSettings,
    EngineTurn,
    Workspace,
)
from meridian.application.assistants.prompts import (
    named_prompts,
    open_prompt_record,
    open_session_prompts,
    review_system,
    session_prompts,
    ste_system,
)
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.run_scope import RunScope, _scope, current_run, run_step
from meridian.application.ports import AgentSessionRow

LOGGER = "meridian.application.assistants.recorded_engine"
SETTINGS = EngineSettings(
    scratch_dir=Path("scratch"),
    profiles={
        "default": AgentProfile("claude", "sonnet"),
        "deep": AgentProfile("claude", "opus", effort="high"),
        "coder": AgentProfile("codex", "gpt", effort="low"),
    },
    verbs={"default": "default", "review": "deep"},
)


def good(cost: float | None = None, **usage: object) -> EngineTurn:
    return EngineTurn(True, {"a": 1}, None, usage, cost_usd=cost)


def bad(reason: str, **usage: object) -> EngineTurn:
    return EngineTurn(False, None, reason, usage)


class FakeSession:
    tool_limit_reached = True

    def __init__(self, turns: Sequence[EngineTurn | BaseException]) -> None:
        self._turns = list(turns)
        self.prompts: list[str] = []
        self.closed = 0
        self.close_error: Exception | None = None

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        if not self._turns:
            await asyncio.Event().wait()
        turn = self._turns.pop(0)
        if isinstance(turn, BaseException):
            raise turn
        return turn

    async def web_calls(self) -> list[str]:
        return ["a query"]

    async def refusals(self) -> list[str]:
        return ["rm"]

    async def pages(self) -> dict[str, str]:
        return {"https://a.example": "text"}

    async def close(self) -> None:
        self.closed += 1
        if self.close_error is not None:
            raise self.close_error


class FakeEngine:
    def __init__(self, *turns: EngineTurn | BaseException) -> None:
        self.session = FakeSession(turns)
        self.opened: list[dict[str, Any]] = []
        self.error: Exception | None = None
        self.closed = 0

    async def open_session(self, **given: Any) -> FakeSession:
        self.opened.append(given)
        if self.error is not None:
            raise self.error
        return self.session

    def capabilities(self, verb: str) -> EngineCapabilities:
        return EngineCapabilities(web_search=verb, fetch_url=None)

    async def aclose(self) -> None:
        self.closed += 1


class FakeStore:
    def __init__(self, error: Exception | None = None) -> None:
        self.rows: list[AgentSessionRow] = []
        self._error = error

    async def add_agent_session(self, row: AgentSessionRow) -> None:
        if self._error is not None:
            raise self._error
        self.rows.append(row)

    async def agent_sessions(self, run_id: object) -> list[AgentSessionRow]:
        return self.rows


async def opened(inner: FakeEngine, store: FakeStore, **given: Any) -> Any:
    engine = RecordedEngine(inner, SETTINGS, store, 56)
    return await engine.open_session(
        **{"session_id": "s-1", "system_prompt": "sp", "output_schema": {}, "verb": "draft"} | given
    )


async def row_of(*turns: EngineTurn | BaseException) -> AgentSessionRow:
    """The row of a session with these turns."""
    store = FakeStore()
    with session_prompts():
        session = await opened(FakeEngine(*turns), store)
    for _ in turns:
        with suppress(RuntimeError):
            await session.turn("go")
    await session.close()
    (row,) = store.rows
    return row


async def test_the_row_has_the_declaration_version() -> None:
    assert (await row_of(good())).declaration == 56


async def test_two_good_turns_make_one_row_at_the_close() -> None:
    inner = FakeEngine(good(0.25, input_tokens=1, output_tokens=2), good(0.5, input_tokens=10))
    store = FakeStore()
    with session_prompts():
        session = await opened(inner, store)
        assert (await session.turn("one")).usage == {"input_tokens": 1, "output_tokens": 2}
        await session.turn("two")
    assert store.rows == []
    await session.close()
    (row,) = store.rows
    assert inner.session.prompts == ["one", "two"] and inner.session.closed == 1
    assert (row.session_id, row.verb, row.turns) == ("s-1", "draft", 2)
    assert row.usage == {"input_tokens": 11, "output_tokens": 2}
    assert row.cost_usd == 0.75
    assert (row.outcome, row.reason, row.trace_id) == ("answered", None, None)
    assert (row.run_kind, row.run_id, row.step) == (None, None, None)
    assert row.started_at.tzinfo is not None and row.started_at <= row.ended_at


WORKSPACE = Workspace(Path("clone"), "coder", (), (), (), {}, "main")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ({"verb": "review"}, ("claude", "opus", "high")),
        ({"verb": "draft"}, ("claude", "sonnet", None)),
        ({"verb": None}, ("claude", "sonnet", None)),
        ({"verb": "review", "profile": "coder"}, ("codex", "gpt", "low")),
        ({"verb": "review", "workspace": WORKSPACE}, ("codex", "gpt", "low")),
    ],
)
async def test_the_row_has_the_profile_that_the_session_used(
    given: dict[str, Any], expected: tuple[str, str, str | None]
) -> None:
    inner, store = FakeEngine(), FakeStore()
    session = await opened(inner, store, **given)
    await session.close()
    row = store.rows[0]
    assert (row.backend, row.model, row.effort) == expected
    assert given.items() <= inner.opened[0].items()


async def test_the_last_turn_decides_the_outcome() -> None:
    failed = await row_of(good(), bad("turn ended early: max_tokens"))
    assert (failed.outcome, failed.reason) == ("failed", "turn ended early: max_tokens")
    answered = await row_of(bad("no structured output"), good())
    assert (answered.outcome, answered.reason, answered.turns) == ("answered", None, 2)


async def test_a_cancelled_turn_makes_a_stopped_row() -> None:
    inner, store = FakeEngine(good(input_tokens=3)), FakeStore()
    session = await opened(inner, store)

    async def work() -> None:
        try:
            await session.turn("one")
            await session.turn("never ends")
        finally:
            await session.close()

    task = asyncio.create_task(work())
    while len(inner.session.prompts) < 2:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (row,) = store.rows
    assert (row.outcome, row.reason, row.turns) == ("stopped", None, 1)
    assert row.usage == {"input_tokens": 3}


async def test_a_turn_that_raises_makes_a_failed_row_and_the_error_goes_on() -> None:
    store = FakeStore()
    session = await opened(FakeEngine(RuntimeError("no engine")), store)
    with pytest.raises(RuntimeError, match="no engine"):
        await session.turn("go")
    await session.close()
    assert (store.rows[0].outcome, store.rows[0].reason) == ("failed", "RuntimeError: no engine")


async def test_a_session_closed_before_a_turn_ended_is_stopped() -> None:
    row = await row_of()
    assert (row.outcome, row.turns, row.reason) == ("stopped", 0, None)


async def test_the_cost_is_none_only_when_no_turn_has_one() -> None:
    assert (await row_of(good(), good())).cost_usd is None
    assert (await row_of(good(), good(0.5))).cost_usd == 0.5
    assert (await row_of(good(0.0))).cost_usd == 0.0


async def test_the_list_is_that_of_the_open_with_the_files_of_later_turns() -> None:
    """A lost session closes after the list of the next one is open (`attempts`)."""
    store = FakeStore()
    first = open_session_prompts()
    ste_system()
    session = await opened(FakeEngine(good()), store)
    review_system()  # the file of a later turn
    open_session_prompts({"repair.md": "x"})
    await session.close()
    assert store.rows[0].prompts == named_prompts(first)
    assert [p["title"] for p in store.rows[0].prompts] == [
        "review-find",
        "review-system",
        "review-worth",
        "review-write",
        "ste",
    ]


async def test_no_open_list_gives_an_empty_one_and_one_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    open_prompt_record()  # closes the list
    store = FakeStore()
    with caplog.at_level(logging.WARNING, LOGGER):
        session = await opened(FakeEngine(good()), store, verb="review")
        await session.turn("go")
        await session.close()
    assert store.rows[0].prompts == []
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and "review" in record.getMessage()


async def test_a_store_that_fails_is_logged_once_with_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Postgres quotes the refused row in its error, so the log has only the error's type."""
    inner = FakeEngine(bad("quoted text"))
    with session_prompts(), caplog.at_level(logging.WARNING, LOGGER):
        session = await opened(inner, FakeStore(RuntimeError("row: quoted text")))
        await session.turn("go")
        await session.close()
    assert inner.session.closed == 1
    (record,) = caplog.records
    assert record.levelno == logging.ERROR
    assert "s-1" in record.getMessage() and "RuntimeError" in record.getMessage()
    assert "quoted text" not in caplog.text


async def test_an_inner_close_that_fails_still_gives_the_row() -> None:
    inner, store = FakeEngine(good()), FakeStore()
    inner.session.close_error = RuntimeError("folder")
    session = await opened(inner, store)
    with pytest.raises(RuntimeError, match="folder"):
        await session.close()
    assert len(store.rows) == 1


class SlowStore(FakeStore):
    """Its write ends when `go` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.writing, self.go = asyncio.Event(), asyncio.Event()

    async def add_agent_session(self, row: AgentSessionRow) -> None:
        self.writing.set()
        await self.go.wait()
        await super().add_agent_session(row)


@pytest.mark.parametrize("cancels", [1, 2])
async def test_a_cancel_during_the_write_waits_for_the_row_and_goes_on(cancels: int) -> None:
    store = SlowStore()
    session = await opened(FakeEngine(good()), store)
    await session.turn("go")
    task = asyncio.create_task(session.close())
    await store.writing.wait()
    for _ in range(cancels):
        task.cancel()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    assert not task.done()
    store.go.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [r.outcome for r in store.rows] == ["answered"]


async def test_a_time_cap_during_the_write_is_still_a_timeout() -> None:
    store = SlowStore()
    session = await opened(FakeEngine(), store)
    asyncio.get_running_loop().call_later(0.05, store.go.set)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await session.close()
    await session.close()  # as the `finally` of the caller
    assert len(store.rows) == 1


async def test_the_reason_has_no_credentials_of_a_url() -> None:
    row = await row_of(bad("clone of https://user:secret@host/ failed"))
    assert row.reason == "clone of https://host/ failed"


async def test_two_closes_make_one_row() -> None:
    store = FakeStore()
    session = await opened(FakeEngine(good()), store)
    await session.close()
    await session.close()
    assert len(store.rows) == 1


async def test_a_refused_open_makes_no_row() -> None:
    inner, store = FakeEngine(), FakeStore()
    inner.error = ValueError("no such profile")
    with pytest.raises(ValueError, match="no such profile"):
        await opened(inner, store)
    assert store.rows == []


async def test_the_other_members_go_to_the_inner_engine_and_session() -> None:
    inner = FakeEngine()
    session = await opened(inner, FakeStore())
    assert session.tool_limit_reached is True
    assert await session.web_calls() == ["a query"]
    assert await session.refusals() == ["rm"]
    assert await session.pages() == {"https://a.example": "text"}
    engine = RecordedEngine(inner, SETTINGS, FakeStore(), 56)
    assert engine.capabilities("review").web_search == "review"
    await engine.aclose()
    assert inner.closed == 1


async def test_the_row_has_the_run_and_the_step_of_the_open() -> None:
    store = FakeStore()
    run = RunScope("development", uuid4())
    with _scope(run), run_step("fix 1"):
        session = await opened(FakeEngine(good()), store)
    await session.close()
    row = store.rows[0]
    assert (row.run_kind, row.run_id, row.step) == ("development", run.run_id, "fix 1")


def test_a_step_holds_for_its_block_only() -> None:
    with run_step("alone"):
        assert current_run() is None  # outside a run it does nothing
    run = RunScope("document", uuid4())
    with _scope(run):
        with run_step("verify"):
            assert current_run() == RunScope("document", run.run_id, "verify")
        assert current_run() == run
    assert current_run() is None


async def test_parallel_tasks_have_their_own_step() -> None:
    async def step(name: str) -> str | None:
        with run_step(name):
            await asyncio.sleep(0)
            run = current_run()
            return run.step if run else None

    with _scope(RunScope("document", uuid4())):
        assert await asyncio.gather(step("lens: a"), step("lens: b")) == ["lens: a", "lens: b"]
