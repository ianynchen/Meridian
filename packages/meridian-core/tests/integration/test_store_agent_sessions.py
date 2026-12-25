"""The table `agent_session` (migrations 0054 and 0055): one row for each opening of an agent session."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation, UndefinedTable
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants.engine import AgentProfile, EngineSettings, EngineTurn
from meridian.application.assistants.prompts import session_prompts
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.run_scope import RunScope, _scope
from meridian.application.ports import AgentSessionRow, AgentSessionStore

T0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


def session(run_id: UUID | None = None, **over: object) -> AgentSessionRow:
    base = AgentSessionRow(
        id=uuid4(), session_id="s-1", run_kind="document" if run_id else None, run_id=run_id,
        verb=None, step=None, backend="claude", model="opus", effort=None, prompts=[], turns=1,
        outcome="answered", reason=None, usage={}, cost_usd=None, started_at=T0,
        ended_at=T0 + timedelta(seconds=5), trace_id=None,
        declaration=None,
    )  # fmt: skip
    return replace(base, **over)


async def test_a_row_with_nulls_comes_back_equal(meridian_store: MeridianStore) -> None:
    store: AgentSessionStore = meridian_store
    run_id = uuid4()
    row = session(run_id)
    await store.add_agent_session(row)
    assert await store.agent_sessions(run_id) == [row]


async def test_a_row_with_all_fields_comes_back_equal(meridian_store: MeridianStore) -> None:
    run_id = uuid4()
    row = session(
        run_id, run_kind="development", verb="review", step="fix 2", effort="high",
        prompts=[{"title": "review", "version": 3, "hash": "ab12"}], turns=4, outcome="failed",
        reason="refused: no output", usage={"input_tokens": 10, "prompts": {"a.md": "h"}},
        cost_usd=0.25, trace_id="0af7651916cd43dd8448eb211c80319c",
        declaration=56,
    )  # fmt: skip
    await meridian_store.add_agent_session(row)
    assert await meridian_store.agent_sessions(run_id) == [row]


async def test_two_rows_with_one_session_id_are_both_kept_in_order(
    meridian_store: MeridianStore,
) -> None:
    run_id = uuid4()
    later = session(run_id, step="fix 1", started_at=T0 + timedelta(minutes=1))
    first = session(run_id, step="code")
    await meridian_store.add_agent_session(later)
    await meridian_store.add_agent_session(first)
    assert await meridian_store.agent_sessions(run_id) == [first, later]


async def test_a_session_outside_a_run_and_other_runs_are_not_listed(
    meridian_store: MeridianStore,
) -> None:
    await meridian_store.add_agent_session(session())
    assert await meridian_store.agent_sessions(uuid4()) == []


@pytest.mark.parametrize(
    "over",
    [
        {"run_kind": "document", "run_id": None},
        {"run_kind": None, "run_id": uuid4()},
        {"outcome": "done"},
        {"run_kind": "other", "run_id": uuid4()},
        {"turns": -1},
    ],
)
async def test_a_bad_row_is_refused(meridian_store: MeridianStore, over: dict[str, object]) -> None:
    with pytest.raises(CheckViolation):
        await meridian_store.add_agent_session(session(**over))


async def test_a_session_whose_values_hold_nul_still_has_its_row(
    meridian_store: MeridianStore,
) -> None:
    """Postgres refuses NUL in text and in jsonb; `RecordedEngine` cleans the values."""
    inner = AsyncMock()
    inner.open_session.return_value.turn.return_value = EngineTurn(
        False, None, "exit 1:\x00\x1b[31m bad\n\tpath", {"in\x00put": 3}
    )
    settings = EngineSettings(Path("scratch"), {"default": AgentProfile("claude", "opus")})
    run = RunScope("document", uuid4())
    with _scope(run), session_prompts({"ste.md": "ab\x00c"}):
        session = await RecordedEngine(inner, settings, meridian_store, 56).open_session(
            session_id="s-1", system_prompt="sp", output_schema={}
        )
    await session.turn("go")
    await session.close()
    (row,) = await meridian_store.agent_sessions(run.run_id)
    assert row.reason == "exit 1:[31m bad\n\tpath"
    assert row.usage == {"input": 3}
    assert [p["hash"] for p in row.prompts] == ["abc"]


@pytest.mark.fresh_schema
async def test_the_migration_goes_down_and_up_again(meridian_store: MeridianStore) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(
            lambda m: m.id in ("0054-agent-session", "0055-appraisal")
        )
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    run_id = uuid4()
    await meridian_store.add_agent_session(session(run_id))
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedTable):
        await meridian_store.agent_sessions(run_id)
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.agent_sessions(run_id) == []
