"""The Tradewind engine: an isolated, tool-less Claude session per run (DEC-0018)."""

import shutil
import uuid
from pathlib import Path
from typing import Any

from tradewind import Tradewind, TradewindConfig
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.models import (
    Denial,
    ModelSpec,
    Profile,
    SessionOptions,
    SubscriptionAuth,
)

from meridian.application.assistants.engine import AgentSession, EngineSettings, EngineTurn

PROFILE = "meridian"
TIER = "standard"


class DenyAll:
    """Meridian agents have no tools: every tool call is refused."""

    async def decide(self, tool_name: str, tool_input: dict[str, Any]) -> Denial:
        return Denial(reason="Meridian agents have no tools.")


def build_config(settings: EngineSettings) -> TradewindConfig:
    profile = Profile(
        backend="claude",
        auth=SubscriptionAuth(),
        models={tier: ModelSpec(model=model) for tier, model in settings.models.items()},
        backend_options={"isolated": True},
    )
    return TradewindConfig(
        profiles={PROFILE: profile}, default_profile=PROFILE, permission_broker=DenyAll()
    )


class _TradewindSession:
    def __init__(self, session: Any, folder: Path, output_schema: dict[str, object]) -> None:
        self._session = session
        self._folder = folder
        self._output_schema = output_schema

    async def turn(self, prompt: str) -> EngineTurn:
        try:
            result = await self._session.run(prompt, output_schema=self._output_schema)
        except TurnExecutionFailed as exc:
            return EngineTurn(ok=False, structured_output=None, reason=str(exc), usage={})
        usage: dict[str, object] = dict(result.usage)
        if result.status != "completed":
            reason = f"turn {result.status} ({result.end_reason})"
        elif result.end_reason != "end_turn":
            reason = f"turn ended early: {result.end_reason}"
        elif result.structured_output is None:
            reason = "no structured output"
        else:
            return EngineTurn(
                ok=True, structured_output=result.structured_output, reason=None, usage=usage
            )
        return EngineTurn(ok=False, structured_output=None, reason=reason, usage=usage)

    async def close(self) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)


class TradewindEngine:
    def __init__(self, settings: EngineSettings) -> None:
        self._settings = settings
        self._tw = Tradewind(build_config(settings))

    async def open_session(
        self, *, session_id: str, system_prompt: str, output_schema: dict[str, object]
    ) -> AgentSession:
        # A canonical UUID keeps the folder directly under the scratch folder.
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError(f"session_id must be a canonical UUID string: {session_id!r}")
        folder = self._settings.scratch_dir / session_id
        folder.mkdir(parents=True)
        options = SessionOptions(system_prompt=system_prompt, cwd=folder, tier=TIER)
        try:
            session = await self._tw.ensure(session_id, options)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return _TradewindSession(session, folder, output_schema)

    async def aclose(self) -> None:
        await self._tw.aclose()
