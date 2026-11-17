"""The isolated Tradewind engine (DEC-0018), driven without a network."""

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.models import Denial, SessionOptions, SubscriptionAuth, TurnResult

from meridian.application.assistants.engine import EngineSettings, EngineTool
from meridian.application.assistants.tradewind_engine import (
    TOOL_CAP,
    AllowOnly,
    DenyAll,
    TradewindEngine,
    build_config,
)

SCHEMA: dict[str, object] = {"type": "object"}
SID = str(uuid.uuid4())


def _settings(tmp_path: Path) -> EngineSettings:
    return EngineSettings(scratch_dir=tmp_path / "scratch", models={"standard": "claude-x"})


def _result(status: str, end_reason: str, output: dict[str, object] | None) -> TurnResult:
    return TurnResult(
        turn_id="t",
        status=status,  # type: ignore[arg-type]
        end_reason=end_reason,  # type: ignore[arg-type]
        final_text=None,
        usage={"input_tokens": 1},
        cost_usd=None,
        structured_output=output,
    )


@dataclass
class _FakeSession:
    outcome: TurnResult | Exception

    async def run(self, prompt: str, *, output_schema: dict[str, object]) -> TurnResult:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class _FakeTradewind:
    def __init__(self, outcome: TurnResult | Exception) -> None:
        self.outcome = outcome
        self.fail: Exception | None = None
        self.ensured: list[tuple[str, SessionOptions]] = []

    async def ensure(self, session_id: str, options: SessionOptions) -> _FakeSession:
        self.ensured.append((session_id, options))
        if self.fail is not None:
            raise self.fail
        return _FakeSession(self.outcome)


def _engine(tmp_path: Path, outcome: TurnResult | Exception) -> tuple[TradewindEngine, Any]:
    engine = TradewindEngine(_settings(tmp_path))
    fake = _FakeTradewind(outcome)
    engine._tw = fake  # type: ignore[assignment]
    return engine, fake


def test_the_profile_is_isolated_claude_on_the_subscription(tmp_path: Path) -> None:
    config = build_config(_settings(tmp_path))
    profile = config.profiles["meridian"]
    assert profile.backend == "claude"
    assert profile.backend_options == {"isolated": True}
    assert isinstance(profile.auth, SubscriptionAuth)
    assert profile.models["standard"].model == "claude-x"
    assert config.store is None


async def test_every_tool_call_is_denied() -> None:
    assert isinstance(await DenyAll().decide("anything", {}), Denial)


async def test_each_session_runs_in_its_own_empty_folder(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    folder = tmp_path / "scratch" / SID
    (_, options) = fake.ensured[0]
    assert options.cwd == folder
    assert options.tier == "standard"
    assert options.system_prompt == "sp"
    assert folder.is_dir() and list(folder.iterdir()) == []
    await session.close()
    assert not folder.exists()


@pytest.mark.parametrize(
    ("outcome", "ok", "reason"),
    [
        (_result("completed", "end_turn", {"a": 1}), True, None),
        (_result("completed", "max_tokens", {"a": 1}), False, "max_tokens"),
        (_result("completed", "end_turn", None), False, "no structured output"),
        (TurnExecutionFailed("quota"), False, "quota"),
        (_result("interrupted", "interrupted", None), False, "interrupted"),
    ],
)
async def test_outcome_rule(
    tmp_path: Path, outcome: TurnResult | Exception, ok: bool, reason: str | None
) -> None:
    engine, _ = _engine(tmp_path, outcome)
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    turn = await session.turn("go")
    assert turn.ok is ok
    if ok:
        assert turn.structured_output == {"a": 1} and turn.reason is None
    else:
        assert turn.structured_output is None
        assert turn.reason is not None and reason is not None and reason in turn.reason


async def test_a_session_id_that_is_not_a_uuid_is_refused_and_creates_nothing(
    tmp_path: Path,
) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    with pytest.raises(ValueError):
        await engine.open_session(session_id="../x", system_prompt="sp", output_schema=SCHEMA)
    assert fake.ensured == []
    assert sorted(p.name for p in tmp_path.rglob("*")) == []


async def test_a_failed_ensure_leaves_no_folder_behind(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    fake.fail = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    assert not (tmp_path / "scratch" / SID).exists()


async def test_later_turns_reuse_the_same_tradewind_session(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    await session.turn("one")
    await session.turn("two")
    assert len(fake.ensured) == 1


async def _handler(**arguments: object) -> str:
    return "ok"


_TOOL = EngineTool(
    name="list_files", description="d", input_schema={"type": "object"}, handler=_handler
)


async def test_open_session_without_tools_is_unchanged(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(session_id=SID, system_prompt="sp", output_schema=SCHEMA)
    (_, options) = fake.ensured[0]
    assert options.tools == [] and options.permission_broker is None
    assert session.tool_limit_reached is False


async def test_open_session_with_tools_passes_them_and_an_allow_only_broker(
    tmp_path: Path,
) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, tools=[_TOOL]
    )
    (_, options) = fake.ensured[0]
    assert [(t.name, t.description, t.input_schema, t.handler) for t in options.tools] == [
        ("list_files", "d", {"type": "object"}, _handler)
    ]
    assert isinstance(options.permission_broker, AllowOnly)


async def test_allow_only_counts_and_refuses_at_the_cap() -> None:
    broker = AllowOnly({"list_files"})
    for _ in range(TOOL_CAP):
        assert await broker.decide("list_files", {}) == "allow"
    denial = await broker.decide("list_files", {})
    assert isinstance(denial, Denial)
    assert denial.reason == "tool limit reached; write your answer now"
    assert denial.terminate is False
    assert TOOL_CAP == 60


async def test_allow_only_refuses_other_names() -> None:
    broker = AllowOnly({"list_files"})
    denial = await broker.decide("Bash", {})
    assert isinstance(denial, Denial) and denial.reason == "Meridian agents have no tools."
    assert broker.limit_reached is False


async def test_tool_limit_reached_flag(tmp_path: Path) -> None:
    engine, fake = _engine(tmp_path, _result("completed", "end_turn", {"a": 1}))
    session = await engine.open_session(
        session_id=SID, system_prompt="sp", output_schema=SCHEMA, tools=[_TOOL]
    )
    broker = fake.ensured[0][1].permission_broker
    for _ in range(TOOL_CAP):
        await broker.decide("list_files", {})
    assert session.tool_limit_reached is False
    await broker.decide("list_files", {})
    assert session.tool_limit_reached is True
