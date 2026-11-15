"""The meridian schema and its store adapter against real Postgres (document-storage §3-§6)."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.ports import (
    DocumentNotFound,
    LiveProposal,
    NewDocument,
    NewProposal,
    NewRatification,
    NewRevision,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    StaleBase,
    StaleRevision,
    ThreadClose,
    ThreadNotFound,
    ThreadReanchor,
)

HUMAN = "human:ianynchen"
AGENT = "agent:prd-assistant"
CONTENT = {"document_type": "prd", "prefix": "ACME"}


async def query(store: MeridianStore, template: str, *params: object) -> list[dict[str, Any]]:
    """Run raw SQL in the store's schema (`{s}`), for what the port does not expose."""
    async with store._pool.connection() as conn:
        stmt = sql.SQL(template).format(s=sql.Identifier(store.schema_name))
        cur = await conn.execute(stmt, params)
        return await cur.fetchall() if cur.description else []


def prd(**over: object) -> NewDocument:
    base: dict[str, object] = {
        "id": uuid4(),
        "doc_type": "prd",
        "stream": "requirements",
        "prefix": "ACME",
        "title": "Acme",
        "created_by": HUMAN,
        "brief_problem": "p",
        "brief_proposal": "q",
    }
    return NewDocument(**{**base, **over})  # type: ignore[arg-type]


def rev(doc: UUID, base: int | None, by: str = HUMAN) -> NewRevision:
    return NewRevision(uuid4(), doc, base, CONTENT, "h", 1, by)


def rat(
    doc: UUID, rev_id: UUID, parent: UUID | None = None, at: datetime | None = None
) -> NewRatification:
    return NewRatification(
        uuid4(), doc, rev_id, "h", HUMAN, at or datetime.now(UTC), [], parent_ratification_id=parent
    )


async def test_create_and_get_document(meridian_store: MeridianStore) -> None:
    new = prd()
    row = await meridian_store.create_document(new)
    assert row.id == new.id and row.state == "draft" and row.brief_problem == "p"
    assert await meridian_store.get_document(new.id) == row
    assert await meridian_store.get_document(uuid4()) is None


async def test_prd_requires_brief_but_frd_does_not(meridian_store: MeridianStore) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        await meridian_store.create_document(prd(brief_problem=None))
    parent = await meridian_store.create_document(prd())
    # an FRD needs a feature node (FR-1.14), which only piece 6 creates
    with pytest.raises(psycopg.errors.CheckViolation):
        await meridian_store.create_document(
            prd(doc_type="frd", parent_id=parent.id, brief_problem=None, brief_proposal=None)
        )


async def test_second_save_on_same_base_is_refused(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    first = await meridian_store.save_revision(rev(doc, None), None, [])
    assert first.seq == 1
    await meridian_store.save_revision(rev(doc, 1), None, [])
    with pytest.raises(StaleBase):
        await meridian_store.save_revision(rev(doc, 1), None, [])
    latest = await meridian_store.latest_revision(doc)
    assert latest is not None and latest.seq == 2
    assert (await meridian_store.revision(doc, 1)) == first
    assert await meridian_store.revision(doc, 9) is None


async def test_agent_cannot_save(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    with pytest.raises(psycopg.errors.CheckViolation):
        await meridian_store.save_revision(rev(doc, None, by=AGENT), None, [])


def proposal(doc: UUID) -> NewProposal:
    return NewProposal(uuid4(), doc, None, CONTENT, AGENT)


async def test_one_live_proposal_per_document(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    first = await meridian_store.insert_proposal(proposal(doc), [])
    second = await meridian_store.insert_proposal(proposal(doc), [])
    live = await meridian_store.live_proposal(doc)
    assert live is not None and live.id == second.id
    [only] = await query(meridian_store, "SELECT state FROM {s}.proposal WHERE id = %s", first.id)
    assert only["state"] == "superseded"
    with pytest.raises(psycopg.errors.UniqueViolation):
        await query(
            meridian_store,
            "INSERT INTO {s}.proposal (id, document_id, content, authored_by, state)"
            " VALUES (%s, %s, '{{}}', 'agent:a', 'live')",
            uuid4(),
            doc,
        )


async def test_insert_proposal_withdraws_orphans_atomically(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    p1 = await meridian_store.insert_proposal(proposal(doc), [])
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "major", raised_on_proposal=p1.id)]
    )
    p2 = await meridian_store.insert_proposal(
        proposal(doc), [ThreadClose(t.id, "withdrawn", "proposal superseded", None)]
    )
    assert await meridian_store.open_threads(doc) == []
    # an unknown thread aborts the whole composite: p2 stays live
    with pytest.raises(ThreadNotFound):
        await meridian_store.insert_proposal(
            proposal(doc), [ThreadClose(uuid4(), "withdrawn", "x", None)]
        )
    live = await meridian_store.live_proposal(doc)
    assert live is not None and live.id == p2.id


async def test_reject_proposal(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    p = await meridian_store.insert_proposal(proposal(doc), [])
    await meridian_store.reject_proposal(p.id, "no", [])
    assert await meridian_store.live_proposal(doc) is None
    with pytest.raises(ProposalNotLive):
        await meridian_store.reject_proposal(p.id, "again", [])


async def test_save_promotes_proposal_and_closes_threads(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    p = await meridian_store.insert_proposal(proposal(doc), [])
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b1", "question", "major")])
    r = rev(doc, None)
    saved = await meridian_store.save_revision(
        r, p.id, [ThreadClose(t.id, "answered", "answered in revision 1", r.id)]
    )
    assert saved.id == r.id
    assert await meridian_store.live_proposal(doc) is None
    assert await meridian_store.open_threads(doc) == []
    with pytest.raises(ProposalNotLive):
        await meridian_store.save_revision(rev(doc, 1), p.id, [])
    latest = await meridian_store.latest_revision(doc)
    assert latest is not None and latest.seq == 1  # the refused save rolled back


async def test_thread_constraints_and_messages(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    with pytest.raises(psycopg.errors.CheckViolation):  # a finding needs a severity
        await meridian_store.insert_threads([NewThread(uuid4(), doc, "b", "finding")])
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b", "comment")])
    with pytest.raises(psycopg.errors.CheckViolation):  # non-open needs a reason
        await meridian_store.set_thread_state(t.id, "rejected", None, None)
    msg = await meridian_store.add_message(NewThreadMessage(uuid4(), t.id, "hi", HUMAN))
    assert msg.body == "hi"
    await meridian_store.set_thread_state(t.id, "deferred", "later", None)
    assert await meridian_store.open_threads(doc) == []
    await meridian_store.set_thread_state(t.id, "open", None, None)
    assert [x.id for x in await meridian_store.open_threads(doc)] == [t.id]


async def test_same_revision_may_be_ratified_twice(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    a = await meridian_store.record_ratification(rat(doc, r.id), {"payload_version": 1})
    b = await meridian_store.record_ratification(rat(doc, r.id), {"payload_version": 1})
    assert [x.id for x in await meridian_store.ratifications(doc)] == [a.id, b.id]


async def test_ratifying_a_stale_revision_is_refused(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r1 = await meridian_store.save_revision(rev(doc, None), None, [])
    await meridian_store.save_revision(rev(doc, 1), None, [])
    with pytest.raises(StaleRevision):
        await meridian_store.record_ratification(rat(doc, r1.id), {})
    assert await meridian_store.ratifications(doc) == []


async def test_document_state_follows_ratification_and_saves(
    meridian_store: MeridianStore,
) -> None:
    async def state(d: UUID) -> str:
        row = await meridian_store.get_document(d)
        assert row is not None
        return row.state

    doc = (await meridian_store.create_document(prd())).id
    r1 = await meridian_store.save_revision(rev(doc, None), None, [])
    assert await state(doc) == "draft"
    await meridian_store.record_ratification(rat(doc, r1.id), {})
    assert await state(doc) == "ratified"
    await meridian_store.save_revision(rev(doc, 1), None, [])
    assert await state(doc) == "draft"


async def test_parent_reratification_makes_child_draft(meridian_store: MeridianStore) -> None:
    parent = (await meridian_store.create_document(prd())).id
    pr = await meridian_store.save_revision(rev(parent, None), None, [])
    p_rat = await meridian_store.record_ratification(rat(parent, pr.id), {})
    # seed a child pinned to the parent ratification by hand (piece 6 creates children)
    child = (
        await meridian_store.create_document(
            prd(parent_id=parent, doc_type="blueprint", stream="design")
        )
    ).id
    cr = await meridian_store.save_revision(rev(child, None), None, [])
    await meridian_store.record_ratification(rat(child, cr.id, parent=p_rat.id), {})
    row = await meridian_store.get_document(child)
    assert row is not None and row.state == "ratified"
    # the re-ratification carries an older clock: insertion order, not the clock, decides
    await meridian_store.record_ratification(
        rat(parent, pr.id, at=datetime(2000, 1, 1, tzinfo=UTC)), {}
    )
    row = await meridian_store.get_document(child)
    assert row is not None and row.state == "draft"


async def test_outbox_row_lands_with_the_ratification(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    await meridian_store.record_ratification(rat(doc, r.id, at=at), {"payload_version": 1})
    [row] = await query(meridian_store, "SELECT * FROM {s}.outbox WHERE document_id = %s", doc)
    assert row["event_kind"] == "document_ratified" and row["revision_id"] == r.id
    assert row["occurred_at"] == at and row["payload"] == {"payload_version": 1}
    assert row["drained_at"] is None


async def test_ratify_refused_while_a_proposal_is_live(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    p = await meridian_store.insert_proposal(proposal(doc), [])
    with pytest.raises(LiveProposal):
        await meridian_store.record_ratification(rat(doc, r.id), {})
    assert await meridian_store.ratifications(doc) == []
    await meridian_store.reject_proposal(p.id, "no", [])
    await meridian_store.record_ratification(rat(doc, r.id), {})


async def test_concurrent_saves_on_one_base_yield_exactly_one(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    results = await asyncio.gather(
        *(meridian_store.save_revision(rev(doc, None), None, []) for _ in range(2)),
        return_exceptions=True,
    )
    assert sum(isinstance(r, StaleBase) for r in results) == 1
    assert sum(not isinstance(r, BaseException) for r in results) == 1


async def test_missing_document_is_not_a_missing_thread(meridian_store: MeridianStore) -> None:
    with pytest.raises(DocumentNotFound):
        await meridian_store.save_revision(rev(uuid4(), None), None, [])
    with pytest.raises(ThreadNotFound):
        await meridian_store.set_thread_state(uuid4(), "open", None, None)


async def test_latest_ratification_is_insertion_order_not_the_clock(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    # a later insert carrying an earlier clock still counts as latest
    await meridian_store.record_ratification(
        rat(doc, r.id, at=datetime(2030, 1, 1, tzinfo=UTC)), {}
    )
    last = await meridian_store.record_ratification(
        rat(doc, r.id, at=datetime(2020, 1, 1, tzinfo=UTC)), {}
    )
    assert (await meridian_store.ratifications(doc))[-1].id == last.id


async def test_a_comment_carries_no_severity(meridian_store: MeridianStore) -> None:
    """The gate filters by severity alone, so a comment row rated blocking would block
    ratification: the schema keeps severity to the item kinds."""
    doc = (await meridian_store.create_document(prd())).id
    with pytest.raises(psycopg.errors.CheckViolation):
        await meridian_store.insert_threads([NewThread(uuid4(), doc, "b", "comment", "blocking")])


@pytest.mark.parametrize(
    "write",
    [
        lambda store, doc: store.save_revision(rev(doc, None, by="human:"), None, []),
        lambda store, doc: store.insert_proposal(NewProposal(uuid4(), doc, None, CONTENT, ""), []),
        lambda store, doc: store.insert_proposal(
            NewProposal(uuid4(), doc, None, CONTENT, "agent:"), []
        ),
        lambda store, doc: store.create_document(prd(created_by="nobody")),
    ],
)
async def test_identity_columns_need_a_kind_and_a_non_empty_id(
    meridian_store: MeridianStore, write: Any
) -> None:
    """`Actor("human", "").as_str()` is `human:`: an empty identity must not attest."""
    doc = (await meridian_store.create_document(prd())).id
    with pytest.raises(psycopg.errors.CheckViolation):
        await write(meridian_store, doc)


async def test_an_empty_human_identity_cannot_ratify_or_acknowledge(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    now = datetime.now(UTC)
    for ratification in (
        NewRatification(uuid4(), doc, r.id, "h", "human:", now, []),
        NewRatification(uuid4(), doc, r.id, "h", HUMAN, now, [], "agent:x", now),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            await meridian_store.record_ratification(ratification, {})


async def test_a_message_author_needs_an_identity(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b", "comment")])
    with pytest.raises(psycopg.errors.CheckViolation):
        await meridian_store.add_message(NewThreadMessage(uuid4(), t.id, "hi", "human:"))


async def test_a_thread_decision_names_a_real_revision(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b", "comment")])
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        await meridian_store.set_thread_state(t.id, "addressed", "x", uuid4())


async def test_threads_and_their_first_messages_land_together(
    meridian_store: MeridianStore,
) -> None:
    """Raised items carry their note: a failing message write leaves no bare thread."""
    doc = (await meridian_store.create_document(prd())).id
    t = NewThread(uuid4(), doc, "b", "question", "major")
    orphan = NewThreadMessage(uuid4(), uuid4(), "lost", AGENT)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        await meridian_store.insert_threads(
            [t], [NewThreadMessage(uuid4(), t.id, "n", AGENT), orphan]
        )
    assert await query(meridian_store, "SELECT 1 FROM {s}.thread") == []


async def test_composite_closes_skip_a_thread_settled_since_they_were_computed(
    meridian_store: MeridianStore,
) -> None:
    """Closes are computed before the write's transaction; a settle landing in between is
    the operator's later word, so the save (or supersede, or reject) keeps it and goes
    on, instead of failing whole."""
    doc = (await meridian_store.create_document(prd())).id
    p = await meridian_store.insert_proposal(proposal(doc), [])
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b1", "question", "major")])
    await meridian_store.set_thread_state(t.id, "rejected", "settled concurrently", None)
    r = rev(doc, None)
    await meridian_store.save_revision(r, p.id, [ThreadClose(t.id, "answered", "late", r.id)])
    await meridian_store.insert_proposal(proposal(doc), [ThreadClose(t.id, "withdrawn", "x", None)])
    live = await meridian_store.live_proposal(doc)
    assert live is not None
    await meridian_store.reject_proposal(live.id, "no", [ThreadClose(t.id, "withdrawn", "y", None)])
    [row] = await query(meridian_store, "SELECT state, state_reason FROM {s}.thread")
    assert row == {"state": "rejected", "state_reason": "settled concurrently"}


async def test_a_reanchor_moves_an_open_thread_and_names_an_unknown_one(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    [t] = await meridian_store.insert_threads([NewThread(uuid4(), doc, "b1", "question", "major")])
    note = NewThreadMessage(uuid4(), t.id, "moved from b1 to b2", "engine:meridian")
    await meridian_store.save_revision(rev(doc, None), None, [], [ThreadReanchor(t.id, "b2", note)])
    assert [x.block_id for x in await meridian_store.open_threads(doc)] == ["b2"]
    [row] = await query(meridian_store, "SELECT body, author FROM {s}.thread_message")
    assert row == {"body": "moved from b1 to b2", "author": "engine:meridian"}
    stray = NewThreadMessage(uuid4(), uuid4(), "x", "engine:meridian")
    with pytest.raises(ThreadNotFound):
        await meridian_store.save_revision(
            rev(doc, 1), None, [], [ThreadReanchor(stray.thread_id, "b", stray)]
        )
    latest = await meridian_store.latest_revision(doc)
    assert latest is not None and latest.seq == 1
