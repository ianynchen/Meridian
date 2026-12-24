"""One fresh agent session that judges a change: it reads the clone through the source tools and
runs commands at its head (MERIDIAN-170). The reviewer and the decision check use it."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import AgentEngine, AgentSession, EngineTool
from meridian.application.assistants.prompts import retry_prompt, session_prompts
from meridian.application.assistants.run_scope import run_step
from meridian.application.assistants.sessions import attempt_numbers, source_lines
from meridian.application.assistants.sources import TOOL_SPECS, SourceReads
from meridian.application.development.runs import Runs

VERB = "code-review"


class ReviewFailed(Exception):
    """The agent gave no structured output in any attempt."""


class ReviewSession:
    def __init__(self, session: AgentSession, max_attempts: int | None) -> None:
        self._session, self._max_attempts = session, max_attempts

    async def ask(self, prompt: str) -> dict[str, object]:
        """The output of a turn; a turn with no output is tried again."""
        reason = ""
        for _ in attempt_numbers(self._max_attempts):
            turn = await self._session.turn(retry_prompt(reason) if reason else prompt)
            if turn.ok and turn.structured_output is not None:
                return turn.structured_output
            reason = turn.reason or "no structured output"
        raise ReviewFailed(reason)

    async def ask_once(self, prompt: str) -> dict[str, object] | None:
        """The output of one turn, or None."""
        turn = await self._session.turn(prompt)
        return turn.structured_output if turn.ok else None


class ReviewSessions:
    """Opens the sessions of one profile on one clone."""

    def __init__(
        self, engine: AgentEngine, profile: str, reads: SourceReads, limits: Limits
    ) -> None:
        self._engine, self._profile, self._reads, self._limits = engine, profile, reads, limits

    @property
    def sources(self) -> str:
        """The `$sources` block of a prompt."""
        return source_lines(self._reads)

    @asynccontextmanager
    async def open(
        self, step: str, system: Callable[[], str], schema: dict[str, object], runs: Runs | None
    ) -> AsyncIterator[ReviewSession]:
        """A session of the run's `step`, with the tool `run` when it has `runs`. Its list has the
        prompt files that `system` and the block read. After it, no command runs and the clone is
        at its head."""
        with session_prompts():
            with run_step(step):
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=system(),
                    output_schema=schema,
                    tools=[
                        *(
                            EngineTool(
                                s.name,
                                s.description,
                                s.input_schema,
                                getattr(self._reads, s.method),
                            )
                            for s in TOOL_SPECS
                        ),
                        *([runs.tool] if runs else []),
                    ],
                    verb=VERB,
                    profile=self._profile,
                )
            try:
                yield ReviewSession(session, self._limits.max_attempts)
            finally:
                try:
                    if runs:
                        await runs.close()
                finally:
                    await session.close()
