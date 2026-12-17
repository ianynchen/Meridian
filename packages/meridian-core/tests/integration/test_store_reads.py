"""The reads of the store: no transaction, and fresh data after each write (MERIDIAN-128)."""

import asyncio
from uuid import UUID, uuid4

import psycopg
import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.ports import NewDocument, NewRevision, StaleBase
from meridian.application.request_cache import request_cache


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[psycopg.AsyncConnection, bool]]:
    """Each query's connection, and whether it was in autocommit mode."""
    queries: list[tuple[psycopg.AsyncConnection, bool]] = []
    execute = psycopg.AsyncCursor.execute

    async def spy(cursor, *args, **kwargs):
        queries.append((cursor.connection, cursor.connection.autocommit))
        return await execute(cursor, *args, **kwargs)

    monkeypatch.setattr(psycopg.AsyncCursor, "execute", spy)
    return queries


async def new_document(store: MeridianStore) -> UUID:
    row = NewDocument(
        id=uuid4(),
        doc_type="prd",
        stream="requirements",
        prefix="ACME",
        title="Acme",
        created_by="human:op",
        brief_problem="p",
        brief_proposal="q",
    )
    return (await store.create_document(row)).id


def revision(document_id: UUID, base_seq: int | None) -> NewRevision:
    return NewRevision(
        id=uuid4(),
        document_id=document_id,
        base_seq=base_seq,
        content={},
        content_hash="h",
        declaration_version=1,
        saved_by="human:op",
        review_request_id=None,
        item_hashes={},
        cites=(),
    )


async def test_a_read_has_no_transaction_and_a_write_has_one(
    meridian_store: MeridianStore, sent: list[tuple[psycopg.AsyncConnection, bool]]
) -> None:
    document_id = await new_document(meridian_store)
    assert sent and not any(autocommit for _, autocommit in sent)
    sent.clear()
    assert await meridian_store.get_document(document_id) is not None
    assert [autocommit for _, autocommit in sent] == [True]


async def test_a_read_gives_its_connection_back_as_it_was(
    meridian_store: MeridianStore, sent: list[tuple[psycopg.AsyncConnection, bool]]
) -> None:
    await meridian_store.get_document(uuid4())
    with pytest.raises(LookupError):
        await meridian_store.get_run(uuid4())
    with pytest.raises(psycopg.errors.UndefinedTable):
        async with meridian_store._read() as conn:
            await conn.execute("SELECT 1 FROM no_such_table")
    assert [autocommit for _, autocommit in sent] == [True, True, True]
    for used, _ in sent:
        assert not used.autocommit
        assert used.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
    async with meridian_store.pool.connection() as conn:
        assert not conn.autocommit


async def test_a_read_cancelled_twice_gives_the_cancel(meridian_store: MeridianStore) -> None:
    used: list[psycopg.AsyncConnection] = []

    async def slow_read() -> None:
        async with meridian_store._read() as conn:
            used.append(conn)
            await conn.execute("SELECT pg_sleep(30)")

    active = psycopg.pq.TransactionStatus.ACTIVE
    async with asyncio.timeout(10):
        read = asyncio.create_task(slow_read())
        while not used or used[0].info.transaction_status != active:
            await asyncio.sleep(0.01)
        read.cancel()
        await asyncio.sleep(0)  # psycopg starts to stop the query
        read.cancel()
        with pytest.raises(asyncio.CancelledError):
            await read
        assert used[0].closed  # the pool replaces it

        pool = meridian_store.pool
        present = [await pool.getconn() for _ in range(pool.min_size)]
        try:
            assert not any(conn.autocommit for conn in present)
            idle = psycopg.pq.TransactionStatus.IDLE
            assert all(conn.info.transaction_status == idle for conn in present)
        finally:
            for conn in present:
                await pool.putconn(conn)


async def test_a_lost_connection_keeps_its_error(meridian_store: MeridianStore) -> None:
    with pytest.raises(psycopg.errors.AdminShutdown):
        async with meridian_store._read() as conn:
            await conn.execute("SELECT pg_terminate_backend(pg_backend_pid())")


async def test_a_read_after_a_write_is_fresh(meridian_store: MeridianStore) -> None:
    document_id = await new_document(meridian_store)
    with request_cache():
        assert await meridian_store.latest_revision(document_id) is None
        saved = await meridian_store.save_revision(revision(document_id, None), None, ())
        assert await meridian_store.latest_revision(document_id) == saved


async def test_a_write_that_raises_also_empties_the_cache(
    meridian_store: MeridianStore, sent: list[tuple[psycopg.AsyncConnection, bool]]
) -> None:
    document_id = await new_document(meridian_store)
    with request_cache():
        sent.clear()
        await meridian_store.latest_revision(document_id)
        await meridian_store.latest_revision(document_id)
        assert len(sent) == 1
        with pytest.raises(StaleBase):
            await meridian_store.save_revision(revision(document_id, 7), None, ())
        sent.clear()
        await meridian_store.latest_revision(document_id)
        assert len(sent) == 1
