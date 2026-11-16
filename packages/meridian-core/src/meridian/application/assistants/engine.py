"""The agent engine protocol (DEC-0018): what the assistant runner needs from a model."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class EngineTurn:
    """One turn's outcome. `ok` only when the turn finished cleanly with structured output."""

    ok: bool
    structured_output: dict[str, object] | None
    reason: str | None
    usage: dict[str, object]


class AgentSession(Protocol):
    async def turn(self, prompt: str) -> EngineTurn: ...

    async def close(self) -> None: ...


class AgentEngine(Protocol):
    async def open_session(
        self, *, session_id: str, system_prompt: str, output_schema: dict[str, object]
    ) -> AgentSession: ...


@dataclass(frozen=True)
class EngineSettings:
    """`models` maps a tier name to a model id; the runner uses tier "standard"."""

    scratch_dir: Path
    models: dict[str, str]
