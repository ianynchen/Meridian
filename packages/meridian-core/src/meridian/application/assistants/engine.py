"""The agent engine protocol (DEC-0018): what the assistant runner needs from a model."""

from collections.abc import Awaitable, Callable, Sequence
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


@dataclass(frozen=True)
class EngineTool:
    """A tool the agent may call; `handler` gets the model's arguments as keyword arguments."""

    name: str
    description: str
    input_schema: dict[str, object]
    handler: Callable[..., Awaitable[str]]


class AgentSession(Protocol):
    @property
    def tool_limit_reached(self) -> bool: ...

    async def turn(self, prompt: str) -> EngineTurn: ...

    async def close(self) -> None: ...


class AgentEngine(Protocol):
    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
    ) -> AgentSession: ...


@dataclass(frozen=True)
class EngineSettings:
    """`models` maps a tier name to a model id; the runner uses tier "standard"."""

    scratch_dir: Path
    models: dict[str, str]
