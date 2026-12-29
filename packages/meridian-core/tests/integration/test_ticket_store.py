"""The ticket map (migration 0036): one row for each work order and target, and the run guard."""

from uuid import UUID, uuid4

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

TARGET = "github.com/acme/orders"


@pytest.fixture
async def tdd_id(meridian_store: MeridianStore) -> UUID:
    service = AuthoringService(meridian_store, load_declaration())
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
        brief_proposal="q", actor=operator(),
    )  # fmt: skip
    return doc.id


async def test_begin_twice_returns_the_same_row(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    plan = uuid4()
    first = await meridian_store.begin_ticket(tdd_id, plan, "WO-1", TARGET, "github.com")
    again = await meridian_store.begin_ticket(tdd_id, plan, "WO-1", TARGET, "github.com")
    assert first == again
    assert first.dedupe_key == f"{tdd_id}/{plan}/WO-1@{TARGET}"
    assert first.state == "pending" and first.blocked_by_done == []
    await meridian_store.begin_ticket(tdd_id, plan, "WO-1", "github.com/acme/other", "github.com")
    assert len(await meridian_store.ticket_links(tdd_id)) == 2


async def test_state_changes(meridian_store: MeridianStore, tdd_id: UUID) -> None:
    row = await meridian_store.begin_ticket(tdd_id, uuid4(), "WO-1", TARGET, "github.com")
    key, rev = row.dedupe_key, uuid4()
    await meridian_store.ticket_failed(key, "boom")
    [got] = await meridian_store.ticket_links(tdd_id)
    assert (got.state, got.error) == ("failed", "boom")

    retry = await meridian_store.begin_ticket(tdd_id, row.plan_id, "WO-1", TARGET, "github.com")
    assert (retry.state, retry.error) == ("pending", None)  # a failed row is retried

    await meridian_store.ticket_made(key, "991", "#12", "https://x/12", rev)
    [got] = await meridian_store.ticket_links(tdd_id)
    assert (got.state, got.error, got.external_id, got.number, got.url) == (
        "made", None, "991", "#12", "https://x/12",
    )  # fmt: skip
    assert got.plan_revision_id == rev and got.made_at is not None

    await meridian_store.ticket_blocked(key, "WO-0")
    await meridian_store.ticket_blocked(key, "WO-2")
    new_rev = uuid4()
    await meridian_store.ticket_revision(key, new_rev)
    await meridian_store.ticket_removed_noted(key)
    await meridian_store.ticket_moved(key, True)
    [got] = await meridian_store.ticket_links(tdd_id)
    assert got.blocked_by_done == ["WO-0", "WO-2"] and got.plan_revision_id == new_rev
    assert got.removed_noted_at is not None
    assert (got.state, got.left_open) == ("moved", True)
    assert (
        await meridian_store.begin_ticket(tdd_id, row.plan_id, "WO-1", TARGET, "x")
    ).state == "moved"

    # the work order moves back to this target: its ticket is made here again
    await meridian_store.ticket_made(key, "991", "#12", "https://x/12", rev)
    [got] = await meridian_store.ticket_links(tdd_id)
    assert (got.state, got.left_open) == ("made", False)


async def test_a_done_ticket_stays_done_until_a_new_ticket_is_made(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    row = await meridian_store.begin_ticket(tdd_id, uuid4(), "WO-1", TARGET, "github.com")
    key, rev = row.dedupe_key, uuid4()
    await meridian_store.ticket_made(key, "991", "#12", "https://x/12", rev)
    [got] = await meridian_store.ticket_links(tdd_id)
    assert got.done_at is None
    await meridian_store.ticket_done(key)
    [first] = await meridian_store.ticket_links(tdd_id)
    assert first.done_at is not None
    await meridian_store.ticket_done(key)
    assert await meridian_store.ticket_links(tdd_id) == [first]
    # the work order moved away and back: a done ticket is not used again
    await meridian_store.ticket_moved(key, False)
    await meridian_store.ticket_made(key, "992", "#13", "https://x/13", rev)
    [got] = await meridian_store.ticket_links(tdd_id)
    assert (got.url, got.done_at) == ("https://x/13", None)


async def test_one_run_per_tdd_and_restart_clears(
    meridian_store: MeridianStore, tdd_id: UUID
) -> None:
    assert await meridian_store.start_ticket_run(tdd_id) is True
    assert await meridian_store.start_ticket_run(tdd_id) is False
    await meridian_store.end_ticket_run(tdd_id)
    assert await meridian_store.start_ticket_run(tdd_id) is True
    assert await meridian_store.clear_ticket_runs() == 1
    assert await meridian_store.start_ticket_run(tdd_id) is True
