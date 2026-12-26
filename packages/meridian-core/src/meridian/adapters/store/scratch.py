"""Scratch schemas for the replays of an improvement (MERIDIAN-259)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from psycopg import sql

from meridian.adapters.store.store import MeridianStore
from meridian.application.improvement.to_its_end import to_its_end

_PREFIX = "improve_"
#: The connections of one scratch store: replays run at the same time as the owner's runs.
_CONNECTIONS = 2


class ScratchSchemas:
    """Makes and drops the schemas `improve_<12 hex>` in the database of `dsn`. Implements
    `ScratchStores`."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    @asynccontextmanager
    async def open(self) -> AsyncIterator[MeridianStore]:
        """A store on a new, migrated schema, which is dropped after the block. A cancel goes on
        only when the schema is gone."""
        name = f"{_PREFIX}{uuid4().hex[:12]}"
        store = MeridianStore(self._dsn, schema_name=name, connections=_CONNECTIONS)
        try:
            # the migration is in a thread: it would make the schema again after the drop
            await to_its_end(store.apply_migrations())
            yield store
        finally:
            await to_its_end(self._end(store))

    async def drop_left(self) -> int:
        """Drop each schema that a crash left behind, and give their number. For the start of
        Meridian only: it drops the schemas of open blocks too."""
        async with await self._connect() as conn:
            found = await conn.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname ~ %s",
                (f"^{_PREFIX}[0-9a-f]{{12}}$",),
            )
            names = [str(name) for (name,) in await found.fetchall()]
        for name in names:
            await self._drop(name)
        return len(names)

    async def _end(self, store: MeridianStore) -> None:
        try:
            await store.aclose()
        finally:
            await self._drop(store.schema_name)

    async def _drop(self, name: str) -> None:
        async with await self._connect() as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name))
            )

    async def _connect(self) -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
