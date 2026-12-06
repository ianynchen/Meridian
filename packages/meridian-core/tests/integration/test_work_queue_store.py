"""The work queue tables (migration 0031): one queue per TDD, replaced whole."""

import asyncio
from uuid import UUID, uuid4

import pytest
from psycopg.errors import UndefinedTable
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import QueueEntryRow, QueueRebuilt

SOURCES = {"tdd": str(uuid4()), "low_level": {"orders": str(uuid4())}}


@pytest.fixture
async def tdd_id(meridian_store: MeridianStore) -> UUID:
    service = AuthoringService(meridian_store, load_declaration())
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
        brief_proposal="q", actor=operator(),
    )  # fmt: skip
    return doc.id


def entry(
    work_order: str, *, wave: int | None = 1, position: int = 0, rank: int = 0, title: str = "T"
) -> QueueEntryRow:
    return QueueEntryRow(
        plan_id=uuid4(), plan_revision_id=uuid4(), component="orders", work_order=work_order,
        title=title, wave=wave, rank=rank, order=position, moved=False,
        waiting=None if wave is not None else {"reason": "plan-not-ratified"},
        needs=["WO-0"], modules=["MOD-A"],
    )  # fmt: skip


async def test_replace_then_read_the_queue(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    assert await meridian_store.queue(tdd_id) is None
    entries = [
        entry("WO-3", wave=None, position=2), entry("WO-2", wave=2, position=1),
        entry("WO-1", wave=1, position=0),
    ]  # fmt: skip
    built = await meridian_store.replace_queue(tdd_id, "operator", SOURCES, entries)
    read = await meridian_store.queue(tdd_id)
    assert read == built
    assert read is not None and read.built_by == "operator" and read.sources == SOURCES
    # waves first, the waiting entries last
    assert [e.work_order for e in read.entries] == ["WO-1", "WO-2", "WO-3"]
    assert list(read.entries) == [entries[2], entries[1], entries[0]]


async def test_replace_again_replaces_every_entry(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    await meridian_store.replace_queue(tdd_id, "a", SOURCES, [entry("WO-1"), entry("WO-2")])
    second = await meridian_store.replace_queue(tdd_id, "b", SOURCES, [entry("WO-9")])
    read = await meridian_store.queue(tdd_id)
    assert read == second
    assert read is not None and [e.work_order for e in read.entries] == ["WO-9"]
    assert read.built_by == "b"


async def test_save_entries_keeps_built_at(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    built = await meridian_store.replace_queue(tdd_id, "a", SOURCES, [entry("WO-1")])
    moved = await meridian_store.save_queue_entries(tdd_id, [entry("WO-1", wave=2)], built.built_at)
    assert (moved.built_at, moved.built_by, moved.sources) == (
        built.built_at, built.built_by, built.sources,
    )  # fmt: skip
    assert [e.wave for e in moved.entries] == [2]
    assert await meridian_store.queue(tdd_id) == moved


async def test_save_entries_of_a_rebuilt_queue_is_refused(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    """A move read the queue, then a rebuild committed: the move's save changes nothing."""
    old = await meridian_store.replace_queue(tdd_id, "a", SOURCES, [entry("WO-1")])
    rebuilt = await meridian_store.replace_queue(tdd_id, "b", SOURCES, [entry("WO-2")])
    with pytest.raises(QueueRebuilt):
        await meridian_store.save_queue_entries(tdd_id, [entry("WO-1", wave=2)], old.built_at)
    assert await meridian_store.queue(tdd_id) == rebuilt


async def test_two_builds_at_once_leave_one_whole_queue(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    one = [entry(f"A-{n}", position=n) for n in range(5)]
    two = [entry(f"B-{n}", position=n) for n in range(7)]
    for _ in range(5):
        await asyncio.gather(
            meridian_store.replace_queue(tdd_id, "a", SOURCES, one),
            meridian_store.replace_queue(tdd_id, "b", SOURCES, two),
        )
        read = await meridian_store.queue(tdd_id)
        assert read is not None
        assert list(read.entries) in (one, two)


@pytest.mark.fresh_schema
async def test_migration_0031_rolls_back_and_applies_again(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0031-work-queue")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await meridian_store.replace_queue(tdd_id, "a", SOURCES, [entry("WO-1")])
    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedTable):
        await meridian_store.queue(tdd_id)
    await asyncio.to_thread(run, "apply")
    assert await meridian_store.queue(tdd_id) is None
    built = await meridian_store.replace_queue(tdd_id, "a", SOURCES, [entry("WO-1")])
    assert await meridian_store.queue(tdd_id) == built


@pytest.mark.skip(reason="the store has no document delete; the cascade is the migration's FK")
async def test_the_queue_goes_with_its_tdd() -> None: ...
