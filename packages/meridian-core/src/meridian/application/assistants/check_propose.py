"""The check-command proposal (MERIDIAN-151): one session with no tools and no web reads the
files of a repo (code read them) and proposes the one command that runs its checks."""

import asyncio
from collections.abc import Sequence
from uuid import uuid4

from meridian.application.assistants.engine import AgentEngine, AgentSession
from meridian.application.assistants.prompts import (
    check_propose_prompt,
    check_propose_system,
    open_session_prompts,
    ste_system,
)
from meridian.application.assistants.sessions import _TEXT
from meridian.application.ports import RepoRow

VERB = "check-propose"
TIME_CAP_SECONDS = 300.0

_LIST: dict[str, object] = {"type": "array", "items": _TEXT}
SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["command", "has_ci", "why", "unsure"],
    "properties": {
        "command": {"type": "string"},  # empty: no file names a check
        "has_ci": {"type": "boolean"},
        "why": _LIST,
        "unsure": _LIST,
    },
}


class CheckProposer:
    """The `Proposer` of the systems service. It keeps no state between calls."""

    def __init__(self, engine: AgentEngine) -> None:
        self._engine = engine

    async def __call__(self, repo: RepoRow, files: Sequence[tuple[str, str]]) -> dict[str, object]:
        """The proposal `{command, has_ci, why, unsure}`. A command of several lines gets one
        repair turn. Raises when the second turn fails too, or at the time cap."""
        open_session_prompts()
        first = check_propose_prompt(repo.name, repo.url, repo.branch, files)
        session: AgentSession | None = None
        try:
            async with asyncio.timeout(TIME_CAP_SECONDS):
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + check_propose_system(),
                    output_schema=SCHEMA,
                    verb=VERB,
                )
                prompt = first
                for _ in range(2):  # the first turn and one repair
                    turn = await session.turn(prompt)
                    out = turn.structured_output
                    if not turn.ok or out is None:
                        problem = turn.reason or "no structured output"
                        if turn.session_lost:  # a second turn cannot work in a lost session
                            raise ValueError(problem)
                        asked = f"Your last turn was refused: {problem}."
                    elif len(str(out["command"]).strip().splitlines()) > 1:
                        problem = "the agent gave a command of more than one line"
                        asked = "Your command has more than one line. Give one shell line."
                    else:
                        return {**out, "command": str(out["command"]).strip()}
                    prompt = f"{asked} Answer again.\n\n{first}"
                raise ValueError(problem)
        finally:
            if session is not None:
                await session.close()
