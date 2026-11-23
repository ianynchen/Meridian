"""The Tradewind engine: an isolated, tool-less Claude session per run (DEC-0018)."""

import os
import shutil
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tradewind import Tradewind, TradewindConfig
from tradewind.domain.errors import TurnExecutionFailed
from tradewind.domain.models import (
    ApiKeyAuth,
    BrokerDecision,
    Denial,
    ModelSpec,
    Profile,
    SessionOptions,
    SubscriptionAuth,
    Tool,
)

from meridian.application.assistants.engine import (
    AgentProfile,
    AgentSession,
    EngineCapabilities,
    EngineSettings,
    EngineTool,
    EngineTurn,
)

TIER = "standard"
TOOL_CAP = 60


class DenyAll:
    """Meridian agents have no tools: every tool call is refused."""

    async def decide(self, tool_name: str, tool_input: dict[str, Any]) -> Denial:
        return Denial(reason="Meridian agents have no tools.")


class AllowOnly:
    """Allows the named tools up to TOOL_CAP calls; refuses every call after that."""

    def __init__(self, names: set[str]) -> None:
        self._names = names
        self._count = 0
        self.limit_reached = False

    async def decide(self, tool_name: str, tool_input: dict[str, Any]) -> BrokerDecision:
        if tool_name not in self._names:
            return Denial(reason="Meridian agents have no tools.")
        if self._count >= TOOL_CAP:
            self.limit_reached = True
            return Denial(reason="tool limit reached; write your answer now")
        self._count += 1
        return "allow"


_BACKEND_OPTIONS: dict[str, dict[str, object]] = {
    "claude": {"isolated": True},
    "codex": {"sandbox": "read-only"},
}
# Claude and Codex read their key from the process environment (GUIDELINES §7, owner-approved).
_KEY_ENV = {"claude": "ANTHROPIC_API_KEY", "codex": "OPENAI_API_KEY"}


def _profile(p: AgentProfile) -> Profile:
    auth = ApiKeyAuth(api_key=p.api_key) if p.backend == "langchain" else SubscriptionAuth()
    return Profile(
        backend=p.backend,
        auth=auth,
        models={TIER: ModelSpec(model=p.model)},
        backend_options=dict(_BACKEND_OPTIONS.get(p.backend, {})),
    )


def build_config(settings: EngineSettings) -> TradewindConfig:
    return TradewindConfig(
        profiles={name: _profile(p) for name, p in settings.profiles.items()},
        default_profile=settings.profile_for(None),
        permission_broker=DenyAll(),
    )


class _TradewindSession:
    def __init__(
        self,
        session: Any,
        folder: Path,
        output_schema: dict[str, object],
        broker: AllowOnly | None,
    ) -> None:
        self._session = session
        self._broker = broker
        self._folder = folder
        self._output_schema = output_schema

    @property
    def tool_limit_reached(self) -> bool:
        return self._broker is not None and self._broker.limit_reached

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
        for p in settings.profiles.values():
            if p.api_key and p.backend in _KEY_ENV:
                os.environ[_KEY_ENV[p.backend]] = p.api_key
        self._tw = Tradewind(build_config(settings))

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
    ) -> AgentSession:
        # A canonical UUID keeps the folder directly under the scratch folder.
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError(f"session_id must be a canonical UUID string: {session_id!r}")
        folder = self._settings.scratch_dir / session_id
        folder.mkdir(parents=True)
        profile = self._settings.profile_for(verb)
        broker = AllowOnly({t.name for t in tools}) if tools else None
        if broker is None:
            options = SessionOptions(
                system_prompt=system_prompt, cwd=folder, tier=TIER, profile=profile
            )
        else:
            options = SessionOptions(
                system_prompt=system_prompt,
                cwd=folder,
                tier=TIER,
                profile=profile,
                tools=[
                    Tool(
                        name=t.name,
                        description=t.description,
                        input_schema=t.input_schema,
                        handler=t.handler,
                    )
                    for t in tools
                ],
                permission_broker=broker,
            )
        try:
            session = await self._tw.ensure(session_id, options)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return _TradewindSession(session, folder, output_schema, broker)

    def capabilities(self, verb: str) -> EngineCapabilities:
        found = self._tw.capabilities(self._settings.profile_for(verb))
        return EngineCapabilities(web_search=found.web_search, fetch_url=found.fetch_url)

    async def aclose(self) -> None:
        await self._tw.aclose()
