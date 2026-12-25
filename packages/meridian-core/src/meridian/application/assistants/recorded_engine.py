"""The agent engine that writes the session history (MERIDIAN-247): one row for each session
that opens through it, written when the session closes, and its span."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from meridian.application.assistants.agent_span import AgentSpan, fail_current_span, harmless
from meridian.application.assistants.engine import (
    AgentProfile,
    AgentSession,
    ClosableEngine,
    EngineCapabilities,
    EngineSettings,
    EngineTool,
    EngineTurn,
    WebScope,
    Workspace,
)
from meridian.application.assistants.prompts import current_session_prompts, named_prompts
from meridian.application.assistants.run_scope import RunScope, current_run
from meridian.application.assistants.sessions import add_usage
from meridian.application.authoring.content import CONTROL_CHARS
from meridian.application.ports import AgentSessionRow, AgentSessionStore, SessionOutcome
from meridian.application.systems.model import strip_userinfo

logger = logging.getLogger(__name__)


def _clean(value: Any) -> Any:
    """`value` without control characters at any depth: Postgres refuses NUL in text and jsonb."""
    if isinstance(value, str):
        return CONTROL_CHARS.sub("", value)
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


class _RecordedSession:
    """One session: it adds up the turns, and `close` ends the span and writes the row."""

    def __init__(
        self,
        inner: AgentSession,
        store: AgentSessionStore,
        *,
        session_id: str,
        verb: str | None,
        run: RunScope | None,
        profile: AgentProfile,
        prompts: Mapping[str, str],
        started_at: datetime,
        declaration: int,
    ) -> None:
        """`prompts` is the live list: the files of later turns come into it. The session is open
        now; its span starts at `started_at`, before the open."""
        self._inner = inner
        self._store = store
        self._session_id = session_id
        self._verb = verb
        self._run = run
        self._profile = profile
        self._prompts = prompts
        self._started_at = started_at
        self._declaration = declaration
        self._turns = 0
        self._outcome: SessionOutcome = "stopped"  # until a turn ends
        self._reason: str | None = None
        self._usage: dict[str, object] = {}
        self._cost: float | None = None
        self._written = False
        self._span = AgentSpan(
            "session",
            {
                "langfuse.observation.type": "agent",
                "gen_ai.operation.name": "invoke_agent",
                "meridian.session.id": session_id,
                "meridian.session.verb": verb,
                "meridian.session.step": run.step if run else None,
                "meridian.session.backend": profile.backend,
                "meridian.session.model": profile.model,
                "meridian.session.effort": profile.effort,
            },
            root=run is None,  # a request is no agent span: LangFuse would miss the parent
            started_at=started_at,
        )
        self._trace_id = self._span.trace_id

    @property
    def tool_limit_reached(self) -> bool:
        return self._inner.tool_limit_reached

    async def turn(self, prompt: str) -> EngineTurn:
        try:
            with self._span.current():
                turn = await self._inner.turn(prompt)
        except asyncio.CancelledError:
            self._outcome, self._reason = "stopped", None
            raise
        except Exception as error:
            self._turns += 1
            self._outcome, self._reason = "failed", f"{type(error).__name__}: {error}"
            raise
        self._turns += 1
        self._outcome, self._reason = ("answered", None) if turn.ok else ("failed", turn.reason)
        add_usage(self._usage, turn.usage)
        if turn.cost_usd is not None:
            self._cost = (self._cost or 0.0) + turn.cost_usd
        return turn

    async def web_calls(self) -> list[str]:
        return await self._inner.web_calls()

    async def refusals(self) -> list[str]:
        return await self._inner.refusals()

    async def pages(self) -> dict[str, str]:
        return await self._inner.pages()

    async def close(self) -> None:
        try:
            await self._inner.close()
        finally:
            if not self._written:
                self._written = True
                self._end_span()
                await self._write_through()

    def _end_span(self) -> None:
        with harmless():
            self._span.set(
                {
                    "meridian.session.outcome": self._outcome,
                    "meridian.session.turns": self._turns,
                    "meridian.session.cost_usd": self._cost,
                    "meridian.session.prompts": [
                        f"{p['title']} v{p['version']} {p['hash']}"
                        for p in named_prompts(self._prompts)
                    ],
                }
            )
            if self._outcome == "failed":
                self._span.fail()
        self._span.end()

    async def _write_through(self) -> None:
        """The write ends before a cancel goes on, also when more than one comes."""
        write = asyncio.create_task(self._write())
        cancelled: asyncio.CancelledError | None = None
        while not write.done():
            try:
                await asyncio.shield(write)
            except asyncio.CancelledError as error:
                cancelled = error
        if cancelled is not None:
            raise cancelled

    async def _write(self) -> None:
        try:
            await self._store.add_agent_session(self._row())
        except (Exception, asyncio.CancelledError) as error:
            # Only the type: Postgres quotes the refused row, with its text, in the message.
            logger.error(
                "The row of agent session %s is lost: %s", self._session_id, type(error).__name__
            )
            if isinstance(error, asyncio.CancelledError):  # the event loop stops
                raise

    def _row(self) -> AgentSessionRow:
        return AgentSessionRow(
            id=uuid4(),
            session_id=self._session_id,
            run_kind=self._run.kind if self._run else None,
            run_id=self._run.run_id if self._run else None,
            verb=self._verb,
            step=self._run.step if self._run else None,
            backend=self._profile.backend,
            model=self._profile.model,
            effort=self._profile.effort,
            prompts=_clean(named_prompts(self._prompts)),
            turns=self._turns,
            outcome=self._outcome,
            reason=None if self._reason is None else strip_userinfo(_clean(self._reason)),
            usage=_clean(self._usage),
            cost_usd=self._cost,
            started_at=self._started_at,
            ended_at=datetime.now(UTC),
            trace_id=self._trace_id,
            declaration=self._declaration,
        )


class RecordedEngine:
    """`inner`, with a row in `store` and a span for each session. `settings` are those of
    `inner`; `declaration` is the version of the declaration that the sessions use."""

    def __init__(
        self,
        inner: ClosableEngine,
        settings: EngineSettings,
        store: AgentSessionStore,
        declaration: int,
    ) -> None:
        self._inner = inner
        self._settings = settings
        self._store = store
        self._declaration = declaration

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
        web: WebScope | None = None,
        workspace: Workspace | None = None,
        profile: str | None = None,
    ) -> AgentSession:
        started_at = datetime.now(UTC)
        run = current_run()
        try:
            session = await self._inner.open_session(
                session_id=session_id,
                system_prompt=system_prompt,
                output_schema=output_schema,
                tools=tools,
                verb=verb,
                web=web,
                workspace=workspace,
                profile=profile,
            )
        except Exception:
            if run is not None:
                fail_current_span()  # the span of the run: no session was made
            raise
        prompts = current_session_prompts()
        if prompts is None:
            logger.warning("A session of verb %s opened with no list of its prompt files", verb)
        used = self._settings.profile_of(verb, profile, workspace)
        return _RecordedSession(
            session,
            self._store,
            session_id=session_id,
            verb=verb,
            run=run,
            profile=self._settings.profiles[used],
            prompts={} if prompts is None else prompts,
            started_at=started_at,
            declaration=self._declaration,
        )

    def capabilities(self, verb: str) -> EngineCapabilities:
        return self._inner.capabilities(verb)

    async def aclose(self) -> None:
        await self._inner.aclose()
