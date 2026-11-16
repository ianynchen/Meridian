"""The isolated Tradewind engine (DEC-0018), driven without a network."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.models import Denial, SessionOptions, SubscriptionAuth, TurnResult

from meridian.application.assistants.engine import EngineSettings
from meridian.application.assistants.tradewind_engine import (
    DenyAll,
    TradewindEngine,
    build_config,
)

SCHEMA: dict[str, object] = {"type": "object"}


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
        self.ensured: list[tuple[str, SessionOptions]] = []

    async def ensure(self, session_id: str, options: SessionOptions) -> _FakeSession:
        self.ensured.append((session_id, options))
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
    session = await engine.open_session(session_id="s1", system_prompt="sp", output_schema=SCHEMA)
    folder = tmp_path / "scratch" / "s1"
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
    ],
)
async def test_outcome_rule(
    tmp_path: Path, outcome: TurnResult | Exception, ok: bool, reason: str | None
) -> None:
    engine, _ = _engine(tmp_path, outcome)
    session = await engine.open_session(session_id="s", system_prompt="sp", output_schema=SCHEMA)
    turn = await session.turn("go")
    assert turn.ok is ok
    if ok:
        assert turn.structured_output == {"a": 1} and turn.reason is None
    else:
        assert turn.structured_output is None
        assert turn.reason is not None and reason is not None and reason in turn.reason
