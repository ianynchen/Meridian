"""The reads of the store: no transaction, and fresh data after each write (MERIDIAN-128)."""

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
