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
    NewReviewRequest,
    NewRevision,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ReviewAlreadyComplete,
    ReviewRequestNotFound,
    StaleBase,
    StaleRevision,
    StaleThreads,
    ThreadClose,
    ThreadNotFound,
    ThreadReanchor,
)

HUMAN = "human:ianynchen"
AGENT = "agent:prd-assistant"
ENGINE = "engine:meridian"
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
    return NewRevision(uuid4(), doc, base, CONTENT, "h", 1, by, uuid4(), {}, [])


async def reviewed(store: MeridianStore, doc: UUID) -> None:
    """Complete every open review request of `doc`, as Meridian does after the agent's
    review returns (spec §6)."""
    for request in await store.review_requests(doc):
        if request.completed_at is None:
            await store.complete_review(doc, request.id, ENGINE)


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
    frd = await meridian_store.create_document(
        prd(doc_type="frd", parent_id=parent.id, brief_problem=None, brief_proposal=None)
    )
    assert frd.doc_type == "frd"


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
        [NewThread(uuid4(), doc, "b1", "finding", "blocking", raised_on_proposal=p1.id)]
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
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "question", "blocking")]
    )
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
    await reviewed(meridian_store, doc)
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
    await reviewed(meridian_store, doc)
    assert await state(doc) == "draft"
    await meridian_store.record_ratification(rat(doc, r1.id), {})
    assert await state(doc) == "ratified"
    await meridian_store.save_revision(rev(doc, 1), None, [])
    assert await state(doc) == "draft"


async def test_parent_reratification_makes_child_draft(meridian_store: MeridianStore) -> None:
    parent = (await meridian_store.create_document(prd())).id
    pr = await meridian_store.save_revision(rev(parent, None), None, [])
    await reviewed(meridian_store, parent)
    p_rat = await meridian_store.record_ratification(rat(parent, pr.id), {})
    # seed a child pinned to the parent ratification by hand (piece 6 creates children)
    child = (
        await meridian_store.create_document(prd(parent_id=parent, doc_type="tdd", stream="design"))
    ).id
    cr = await meridian_store.save_revision(rev(child, None), None, [])
    await reviewed(meridian_store, child)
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
    await reviewed(meridian_store, doc)
    at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    await meridian_store.record_ratification(rat(doc, r.id, at=at), {"payload_version": 1})
    [row] = await query(meridian_store, "SELECT * FROM {s}.outbox WHERE document_id = %s", doc)
    assert row["event_kind"] == "document_ratified" and row["revision_id"] == r.id
    assert row["occurred_at"] == at and row["payload"] == {"payload_version": 1}
    assert row["drained_at"] is None


async def test_ratify_refused_while_a_proposal_is_live(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    await reviewed(meridian_store, doc)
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
    await reviewed(meridian_store, doc)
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


async def test_an_empty_human_identity_cannot_ratify(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    await reviewed(meridian_store, doc)
    ratification = NewRatification(uuid4(), doc, r.id, "h", "human:", datetime.now(UTC), [])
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
    t = NewThread(uuid4(), doc, "b", "question", "blocking")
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
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "question", "blocking")]
    )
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
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "question", "blocking")]
    )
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


async def test_every_save_opens_a_review_request_in_its_transaction(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = rev(doc, None)
    saved = await meridian_store.save_revision(r, None, [])
    [request] = await meridian_store.review_requests(doc)
    assert (request.id, request.revision_id, request.reason) == (
        r.review_request_id,
        saved.id,
        "save",
    )
    assert (request.thread_id, request.completed_at, request.completed_by) == (None, None, None)
    with pytest.raises(StaleBase):  # a refused save opens nothing
        await meridian_store.save_revision(rev(doc, None), None, [])
    assert len(await meridian_store.review_requests(doc)) == 1


async def test_ratification_waits_for_every_open_review(meridian_store: MeridianStore) -> None:
    """The store re-checks the review condition under the document lock, so a review
    requested after the service's gate read still refuses the ratification."""
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    with pytest.raises(StaleThreads, match="review"):
        await meridian_store.record_ratification(rat(doc, r.id), {})
    assert await meridian_store.ratifications(doc) == []
    await reviewed(meridian_store, doc)
    await meridian_store.record_ratification(rat(doc, r.id), {})


async def test_completing_a_review_is_recorded_once(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = rev(doc, None)
    await meridian_store.save_revision(r, None, [])
    done = await meridian_store.complete_review(doc, r.review_request_id, ENGINE)
    assert done.completed_by == ENGINE and done.completed_at is not None
    with pytest.raises(ReviewAlreadyComplete):
        await meridian_store.complete_review(doc, r.review_request_id, ENGINE)
    other = (await meridian_store.create_document(prd())).id
    with pytest.raises(ReviewRequestNotFound):  # another document's request
        await meridian_store.complete_review(other, r.review_request_id, ENGINE)
    with pytest.raises(ReviewRequestNotFound):
        await meridian_store.complete_review(doc, uuid4(), ENGINE)
    [request] = await meridian_store.review_requests(doc)
    assert request == done


async def test_a_review_of_a_revision_completes_the_requests_it_covers(
    meridian_store: MeridianStore,
) -> None:
    """A review reads the whole revision, so it answers every open request of the
    document on that revision or an earlier one (spec §6); a request on a later
    revision stays open, and nothing else is touched."""
    doc = (await meridian_store.create_document(prd())).id
    r1 = await meridian_store.save_revision(rev(doc, None), None, [])
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "blocking")]
    )
    rejection = NewReviewRequest(uuid4(), doc, r1.id, "rejection", t.id)
    await meridian_store.set_thread_state(t.id, "rejected", "no", None, rejection)
    second = rev(doc, r1.seq)
    await meridian_store.save_revision(second, None, [])
    other = (await meridian_store.create_document(prd())).id
    await meridian_store.save_revision(rev(other, None), None, [])

    done = await meridian_store.complete_review(doc, second.review_request_id, ENGINE)
    assert done.id == second.review_request_id
    requests = await meridian_store.review_requests(doc)
    assert len(requests) == 3
    assert all(r.completed_by == ENGINE for r in requests)
    [untouched] = await meridian_store.review_requests(other)
    assert untouched.completed_at is None


async def test_a_review_never_answers_a_request_made_after_it(
    meridian_store: MeridianStore,
) -> None:
    """A rejection made while the review of the same revision runs was never seen by
    that review, so completing the review leaves the rejection's request open
    (piece-4 decision 6's one response is still owed)."""
    doc = (await meridian_store.create_document(prd())).id
    first = rev(doc, None)
    r1 = await meridian_store.save_revision(first, None, [])
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "blocking")]
    )
    rejection = NewReviewRequest(uuid4(), doc, r1.id, "rejection", t.id)
    await meridian_store.set_thread_state(t.id, "rejected", "no", None, rejection)
    await meridian_store.complete_review(doc, first.review_request_id, ENGINE)
    by_id = {r.id: r for r in await meridian_store.review_requests(doc)}
    assert by_id[first.review_request_id].completed_at is not None
    assert by_id[rejection.id].completed_at is None
    with pytest.raises(StaleThreads, match="review"):
        await meridian_store.record_ratification(rat(doc, r1.id), {})


async def test_a_settle_with_a_review_takes_the_document_lock_first(
    meridian_store: MeridianStore,
) -> None:
    """The rejection's request is timed after the document lock, so its `requested_at`
    follows commit order with saves; a request for no document is refused by the lock,
    before any insert."""
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "blocking")]
    )
    stray = NewReviewRequest(uuid4(), uuid4(), r.id, "rejection", t.id)
    with pytest.raises(DocumentNotFound):
        await meridian_store.set_thread_state(t.id, "rejected", "no", None, stray)
    [thread] = await meridian_store.threads(doc)
    assert thread.state == "open"


async def test_a_request_is_timed_when_it_holds_the_lock_not_when_its_transaction_began(
    meridian_store: MeridianStore,
) -> None:
    """A rejection whose transaction begins before a save's request but commits after it
    is timed after that request (spec §6), so a review of the save never answers it."""
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    await reviewed(meridian_store, doc)
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "blocking")]
    )
    save_like = uuid4()
    rejection = NewReviewRequest(uuid4(), doc, r.id, "rejection", t.id)
    async with meridian_store._pool.connection() as conn, conn.transaction():
        lock = sql.SQL("SELECT 1 FROM {s}.document WHERE id = %s FOR UPDATE").format(
            s=sql.Identifier(meridian_store.schema_name)
        )
        await conn.execute(lock, (doc,))
        settle = asyncio.create_task(
            meridian_store.set_thread_state(t.id, "rejected", "no", None, rejection)
        )
        await asyncio.sleep(0.2)  # the rejection's transaction has begun and waits
        assert not settle.done()
        insert = sql.SQL(
            "INSERT INTO {s}.review_request (id, document_id, revision_id, reason,"
            " requested_at) VALUES (%s, %s, %s, 'save', clock_timestamp())"
        ).format(s=sql.Identifier(meridian_store.schema_name))
        await conn.execute(insert, (save_like, doc, r.id))
    await settle
    by_id = {q.id: q for q in await meridian_store.review_requests(doc)}
    assert by_id[rejection.id].requested_at > by_id[save_like].requested_at


async def test_a_review_of_an_older_revision_leaves_later_requests_open(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    first = rev(doc, None)
    r1 = await meridian_store.save_revision(first, None, [])
    second = rev(doc, r1.seq)
    r2 = await meridian_store.save_revision(second, None, [])
    await meridian_store.complete_review(doc, first.review_request_id, ENGINE)
    by_id = {r.id: r for r in await meridian_store.review_requests(doc)}
    assert by_id[first.review_request_id].completed_at is not None
    assert by_id[second.review_request_id].completed_at is None
    with pytest.raises(StaleThreads, match="review"):
        await meridian_store.record_ratification(rat(doc, r2.id), {})


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {s}.review_request SET completed_at = now(), completed_by = 'human:x'",
        "UPDATE {s}.review_request SET completed_at = now(), completed_by = 'engine:'",
        "UPDATE {s}.review_request SET completed_at = now()",  # both or neither
        "UPDATE {s}.review_request SET completed_by = 'engine:meridian'",
        "UPDATE {s}.review_request SET reason = 'whim'",
        "UPDATE {s}.review_request SET reason = 'rejection'",  # a rejection names its thread
    ],
)
async def test_the_review_request_schema_backstops(
    meridian_store: MeridianStore, statement: str
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    await meridian_store.save_revision(rev(doc, None), None, [])
    with pytest.raises(psycopg.errors.CheckViolation):
        await query(meridian_store, statement)


async def test_a_settle_may_open_a_review_in_its_transaction(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    r = await meridian_store.save_revision(rev(doc, None), None, [])
    await reviewed(meridian_store, doc)
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "finding", "blocking")]
    )
    review = NewReviewRequest(uuid4(), doc, r.id, "rejection", t.id)
    await meridian_store.set_thread_state(t.id, "rejected", "no", None, review)
    [_, request] = await meridian_store.review_requests(doc)
    assert (request.id, request.reason, request.thread_id) == (review.id, "rejection", t.id)
    again = NewReviewRequest(uuid4(), doc, r.id, "rejection", t.id)
    with pytest.raises(ValueError, match="not open"):  # a refused settle opens nothing
        await meridian_store.set_thread_state(t.id, "rejected", "no", None, again)
    assert len(await meridian_store.review_requests(doc)) == 2


async def test_list_documents_is_newest_first_with_state(meridian_store: MeridianStore) -> None:
    assert await meridian_store.list_documents() == []
    first = await meridian_store.create_document(prd())
    second = await meridian_store.create_document(prd())
    listed = await meridian_store.list_documents()
    assert [d.id for d in listed] == [second.id, first.id]
    assert {d.state for d in listed} == {"draft"}


async def test_a_save_that_requires_an_open_thread_writes_nothing_for_a_closed_one(
    meridian_store: MeridianStore,
) -> None:
    doc = (await meridian_store.create_document(prd())).id
    [t] = await meridian_store.insert_threads(
        [NewThread(uuid4(), doc, "b1", "question", "blocking")]
    )
    first = rev(doc, None)
    close = ThreadClose(t.id, "accepted", "yes", first.id)
    await meridian_store.save_revision(first, None, [close], required_open=t.id)
    [row] = await query(meridian_store, "SELECT state FROM {s}.thread")
    assert row == {"state": "accepted"}
    # the second press read the document before the first one, so its base is old too
    with pytest.raises(ValueError, match="not open"):
        await meridian_store.save_revision(rev(doc, None), None, [close], required_open=t.id)
    with pytest.raises(ThreadNotFound):
        await meridian_store.save_revision(rev(doc, 1), None, [], required_open=uuid4())
    latest = await meridian_store.latest_revision(doc)
    assert latest is not None and latest.seq == 1
