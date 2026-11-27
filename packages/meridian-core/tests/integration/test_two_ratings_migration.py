"""Migration 0014: two ratings, `blocking` and `advisory` (design-evidence §2a)."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation
from test_store_documents import prd
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.ports import NewThread


@pytest.mark.fresh_schema
async def test_migration_0014_turns_major_into_blocking_and_rolls_back(
    meridian_store: MeridianStore,
):
    doc = (await meridian_store.create_document(prd())).id

    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0014-two-ratings")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def insert(severity: str) -> Any:
        [t] = await meridian_store.insert_threads(
            [NewThread(uuid4(), doc, "b1", "question", severity)]
        )
        return t

    with pytest.raises(CheckViolation):
        await insert("major")
    await asyncio.to_thread(run, "rollback")
    major = await insert("major")  # the old CHECK allows it again
    await asyncio.to_thread(run, "apply")
    [thread] = [t for t in await meridian_store.open_threads(doc) if t.id == major.id]
    assert thread.severity == "blocking"
    with pytest.raises(CheckViolation):
        await insert("major")
