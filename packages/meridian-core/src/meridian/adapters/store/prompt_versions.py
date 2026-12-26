"""The decisions on the improvements, and the table `prompt_choices` (migration 0057)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields
from datetime import datetime
from uuid import UUID

from meridian.adapters.store.store import Conn, MeridianStore
from meridian.application.improvement.ports import (
    PROMPT,
    Decision,
    ImprovedText,
    PromptChange,
    PromptHistory,
)

_COLUMNS = ", ".join(f.name for f in fields(ImprovedText))


@dataclass(frozen=True)
class _Change:
    """Implements `PromptChange`, in the transaction of `conn`."""

    store: MeridianStore
    conn: Conn
    history: PromptHistory

    async def decide(
        self,
        improvement_id: UUID,
        decision: Decision,
        by: str,
        at: datetime,
        *,
        reason: str | None = None,
        version: int | None = None,
    ) -> None:
        await self.conn.execute(
            self.store.query(
                "UPDATE {s}.improvements SET decision = %s, decided_by = %s, decided_at = %s,"
                " decision_reason = %s, version = %s WHERE id = %s"
            ),
            (decision, by, at, reason, version, improvement_id),
        )

    async def choose(self, improvement_id: UUID | None, by: str, at: datetime) -> None:
        await self.conn.execute(
            self.store.query(
                "INSERT INTO {s}.prompt_choices (prompt, improvement_id, chosen_by, chosen_at)"
                " VALUES (%s, %s, %s, %s)"
            ),
            (PROMPT, improvement_id, by, at),
        )


class PromptVersionTable:
    """Implements `PromptVersionStore`, on the pool and the schema of `store`."""

    def __init__(self, store: MeridianStore) -> None:
        self._store = store

    async def history(self) -> PromptHistory:
        async with self._store.reading() as conn:
            return await self._history(conn)

    @asynccontextmanager
    async def change(self) -> AsyncIterator[PromptChange]:
        async with self._store.transaction() as conn:
            # the lock makes check-then-write atomic; a start and an end of an improvement wait too
            await conn.execute(
                self._store.query("LOCK TABLE {s}.improvements IN SHARE ROW EXCLUSIVE MODE")
            )
            yield _Change(self._store, conn, await self._history(conn))

    async def _history(self, conn: Conn) -> PromptHistory:
        """One query, so that the choice always fits the rows. The reports are large, so they are not
        read."""
        cur = await conn.execute(
            self._store.query(
                f"SELECT {_COLUMNS}, id = (SELECT improvement_id"
                " FROM {s}.prompt_choices WHERE prompt = %s ORDER BY id DESC LIMIT 1) AS chosen"
                " FROM {s}.improvements WHERE prompt = %s ORDER BY started_at DESC, id"
            ),
            (PROMPT, PROMPT),
        )
        rows = [(row.pop("chosen"), ImprovedText(**row)) for row in await cur.fetchall()]
        chosen = next((row for is_chosen, row in rows if is_chosen), None)
        return PromptHistory([row for _, row in rows], chosen)
