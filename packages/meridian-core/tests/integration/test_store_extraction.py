"""Migration 0005 and the extraction write: one FRD per PRD, in one transaction (DEC-0021)."""

import asyncio
from uuid import UUID, uuid4

import pytest
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.ports import (
    ChildExists,
    NewDocument,
    NewRevision,
    NewSuggestion,
    NewThread,
    NewThreadMessage,
    RunInProgress,
)

ENGINE = "engine:meridian"


async def new_prd(store: MeridianStore) -> UUID:
    prd = await store.create_document(
        NewDocument(
            id=uuid4(),
            doc_type="prd",
            stream="requirements",
            prefix="ACME",
            title="Acme",
            created_by="human:op",
            brief_problem="p",
            brief_proposal="q",
        )
    )
    return prd.id


async def count(store: MeridianStore, table: str) -> int:
    async with store._tx() as conn:
        cur = await conn.execute(store._q(f"SELECT count(*) AS n FROM {{s}}.{table}"))
        return (await cur.fetchone())["n"]  # type: ignore[index]


def extraction(prd_id: UUID):
    frd, rev = uuid4(), uuid4()
    document = NewDocument(
        id=frd,
        doc_type="frd",
        stream="requirements",
        prefix="ACME",
        title="Acme",
        created_by="human:op",
        parent_id=prd_id,
    )
    revision = NewRevision(
        id=rev,
        document_id=frd,
        base_seq=None,
        content={"a": 1},
        content_hash="h",
        declaration_version=6,
        saved_by="human:op",
        review_request_id=uuid4(),
        item_hashes={},
        cites=[],
    )
    suggestions = [NewSuggestion(uuid4(), 0, "Per the PRD.", [], {})]
    thread = NewThread(
        id=uuid4(),
        document_id=frd,
        block_id="b1",
        kind="finding",
        severity="advisory",
        class_="missing",
        raised_against=ENGINE,
        raised_on_revision=rev,
    )
    threads = [(thread, NewThreadMessage(uuid4(), thread.id, "gap", ENGINE))]
    return document, revision, suggestions, threads


async def test_insert_extraction_writes_all_parts_and_ends_the_run(meridian_store: MeridianStore):
    prd = await new_prd(meridian_store)
    run = await meridian_store.start_run(prd, "extract", None)
    frd = await meridian_store.insert_extraction(
        *extraction(prd), run_id=run.id, attempts=2, usage={"tokens": 5}
    )
    assert frd.parent_id == prd
    assert await meridian_store.children_of(prd) == [frd]
    revision = await meridian_store.latest_revision(frd.id)
    assert revision is not None and revision.seq == 1
    assert await count(meridian_store, "review_request") == 1
    assert await count(meridian_store, "suggestion") == 1
    assert await count(meridian_store, "thread") == 1
    assert await count(meridian_store, "thread_message") == 1
    done = await meridian_store.get_run(run.id)
    assert (done.state, done.attempts, done.usage) == ("succeeded", 2, {"tokens": 5})


async def test_a_second_extraction_for_the_same_prd_writes_nothing(meridian_store: MeridianStore):
    prd = await new_prd(meridian_store)
    first = await meridian_store.start_run(prd, "extract", None)
    await meridian_store.insert_extraction(
        *extraction(prd), run_id=first.id, attempts=1, usage=None
    )
    second = await meridian_store.start_run(prd, "extract", None)
    with pytest.raises(ChildExists):
        await meridian_store.insert_extraction(
            *extraction(prd), run_id=second.id, attempts=1, usage=None
        )
    assert await count(meridian_store, "document") == 2
    assert await count(meridian_store, "revision") == 1
    assert await count(meridian_store, "suggestion") == 1
    assert await count(meridian_store, "thread") == 1
    assert (await meridian_store.get_run(second.id)).state == "running"


async def test_a_foreign_run_on_the_parent_refuses_the_extraction(meridian_store: MeridianStore):
    prd = await new_prd(meridian_store)
    await meridian_store.start_run(prd, "revise", None)
    with pytest.raises(RunInProgress):
        await meridian_store.insert_extraction(
            *extraction(prd), run_id=uuid4(), attempts=1, usage=None
        )
    assert await meridian_store.children_of(prd) == []


async def test_children_of_is_empty_for_a_prd_without_an_frd(meridian_store: MeridianStore):
    assert await meridian_store.children_of(await new_prd(meridian_store)) == []


@pytest.mark.fresh_schema
async def test_migration_0005_rolls_back_and_applies_again(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        migrations = read_migrations(str(MIGRATIONS_DIR))
        last = migrations.filter(lambda m: m.id == "0005-one-frd")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def has(table: str) -> bool:
        async with meridian_store._tx() as conn:
            cur = await conn.execute(
                "SELECT to_regclass(%s) IS NOT NULL AS found",
                (f"{meridian_store.schema_name}.{table}",),
            )
            return (await cur.fetchone())["found"]  # type: ignore[index]

    assert not await has("feature_node") and await has("document_one_frd")
    await asyncio.to_thread(run, "rollback")
    assert await has("feature_node") and not await has("document_one_frd")
    await asyncio.to_thread(run, "apply")
    assert not await has("feature_node") and await has("document_one_frd")
