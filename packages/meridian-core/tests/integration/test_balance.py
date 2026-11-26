"""The balance between human and agent on items (DEC-0019; journey §4): deferral and
requested reviews, reopen once, overrule, and the ratification snapshot's two sides."""

from typing import Any
from uuid import UUID

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import NewThreadMessage, RunInProgress, ThreadRow

DECL = load_declaration()
REOPENED = "A reopened item can only be accepted or overruled"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


def item(kind: str, rating: str, note: str) -> dict[str, Any]:
    return {"kind": kind, "rating": rating, "section": "goals", "item": "G1", "note": note}


async def document(service: AuthoringService, items: list[dict[str, Any]]) -> UUID:
    """One saved revision carrying `items`, with its save's review complete."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    payload = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": items,
    }
    proposal = await service.submit_draft(doc.id, payload, agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await reviewed(service, doc.id)
    return doc.id


async def reviewed(service: AuthoringService, doc_id: UUID) -> None:
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=engine())


async def threads(service: AuthoringService, doc_id: UUID) -> list[ThreadRow]:
    return await service._store.threads(doc_id)


async def reopened(service: AuthoringService, doc_id: UUID) -> ThreadRow:
    """A blocking item, rejected and then reopened by the review."""
    [thread] = await threads(service, doc_id)
    await service.reject_item(thread.id, "Not important.", operator())
    return await service.reopen_item(thread.id, "FR-1.10 needs a measure.", engine())


async def test_deferring_a_blocking_item_requests_a_review_and_an_advisory_one_does_not(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(
        service, [item("recommendation", "blocking", "Add a date."),
                  item("recommendation", "advisory", "Shorter.")],
    )  # fmt: skip
    blocking_item, advisory = sorted(
        await threads(service, doc_id), key=lambda t: t.severity != "blocking"
    )
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    await service.defer_item(blocking_item.id, "After the pilot.", operator())
    await service.defer_item(advisory.id, "Later.", operator())
    pending = [r for r in await service.review_requests(doc_id) if r.completed_at is None]
    assert [(r.reason, r.thread_id, r.revision_id) for r in pending] == [
        ("deferral", blocking_item.id, latest.id)
    ]


async def test_request_review_writes_one_requested_request(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service, [])
    with pytest.raises(ValueError, match="human"):
        await service.request_review(doc_id, agent())
    first = await service.request_review(doc_id, operator())
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    assert (first.reason, first.thread_id, first.revision_id) == ("requested", None, latest.id)
    assert await service.request_review(doc_id, operator()) == first
    assert len(await service.review_requests(doc_id)) == 2  # the save's and this one


async def test_request_review_needs_a_saved_revision(service: AuthoringService):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    with pytest.raises(ValueError, match="no saved revision"):
        await service.request_review(doc.id, operator())
    assert await service.review_requests(doc.id) == []


async def test_reopen_once_with_the_evidence_as_a_reply(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    thread = await reopened(service, doc_id)
    assert thread.state == "open" and thread.reopened_at is not None
    bodies = [m.body for m in await meridian_store.thread_messages(doc_id)]
    assert bodies == ["Add a date.", "FR-1.10 needs a measure."]
    assert not (await service.gate(doc_id)).can_ratify  # it gates again
    with pytest.raises(ValueError, match="never reopened"):
        await service.reopen_item(thread.id, "Again.", engine())
    # closed again by any route, it still cannot be reopened a second time
    await meridian_store.set_thread_state(thread.id, "rejected", "No.", None)
    with pytest.raises(ValueError, match="never reopened"):
        await service.reopen_item(thread.id, "Again.", engine())


async def test_reopen_refusals(service: AuthoringService):
    doc_id = await document(
        service, [item("recommendation", "blocking", "Add a date."),
                  item("recommendation", "advisory", "Shorter.")],
    )  # fmt: skip
    blocking_item, advisory = sorted(
        await threads(service, doc_id), key=lambda t: t.severity != "blocking"
    )
    with pytest.raises(ValueError, match="never reopened"):  # open, never closed
        await service.reopen_item(blocking_item.id, "Evidence.", engine())
    await service.reject_item(blocking_item.id, "Not important.", operator())
    await service.reject_item(advisory.id, "Not important.", operator())
    with pytest.raises(ValueError, match="blocking"):  # advisory
        await service.reopen_item(advisory.id, "Evidence.", engine())
    with pytest.raises(ValueError, match="human"):
        await service.reopen_item(blocking_item.id, "Evidence.", operator())
    with pytest.raises(ValueError, match="evidence"):
        await service.reopen_item(blocking_item.id, "  ", agent())
    assert (await service.reopen_item(blocking_item.id, "Evidence.", agent())).state == "open"


async def test_reopen_inside_its_own_run_only(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    [thread] = await threads(service, doc_id)
    await service.defer_item(thread.id, "After the pilot.", operator())
    run = await meridian_store.start_run(doc_id, "review", None)
    with pytest.raises(RunInProgress):
        await service.reopen_item(thread.id, "Evidence.", engine())
    assert (await service.reopen_item(thread.id, "Evidence.", engine(), run_id=run.id)).state == (
        "open"
    )


async def test_a_reopened_item_is_only_accepted_or_overruled(service: AuthoringService):
    doc_id = await document(service, [item("question", "blocking", "Per week?")])
    thread = await reopened(service, doc_id)
    with pytest.raises(ValueError, match=f"^{REOPENED}$"):
        await service.reject_item(thread.id, "Still no.", operator())
    with pytest.raises(ValueError, match=f"^{REOPENED}$"):
        await service.defer_item(thread.id, "Later.", operator())
    await service.accept_item(thread.id, operator())  # a question too, once reopened
    [after] = await threads(service, doc_id)
    assert after.state == "accepted"


async def test_overrule_closes_the_item_and_the_gate_stops_counting_it(
    service: AuthoringService,
):
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    thread = await reopened(service, doc_id)
    with pytest.raises(ValueError, match="human"):
        await service.overrule_item(thread.id, "We set it later.", agent())
    row = await service.overrule_item(thread.id, "We set it later.", operator())
    assert (row.state, row.state_reason) == ("overruled", "We set it later.")
    await reviewed(service, doc_id)  # the rejection's review
    assert (await service.gate(doc_id)).can_ratify


async def test_overrule_needs_a_reopened_open_item(service: AuthoringService):
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    [thread] = await threads(service, doc_id)
    with pytest.raises(ValueError, match="only a reopened item"):
        await service.overrule_item(thread.id, "We set it later.", operator())
    reopen = await reopened(service, doc_id)
    with pytest.raises(ValueError, match="typed reason"):
        await service.overrule_item(reopen.id, " ", operator())


async def test_the_ratification_snapshot_keeps_reasons_and_replies(service: AuthoringService):
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    thread = await reopened(service, doc_id)
    await service.reply(thread.id, "The pilot sets it.", operator())
    await service.overrule_item(thread.id, "We set it later.", operator())
    await reviewed(service, doc_id)
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert row.items_snapshot == [
        {"id": str(thread.id), "kind": "recommendation", "severity": "blocking",
         "state": "overruled", "block_id": thread.block_id,
         "state_reason": "We set it later.", "reopened_reason": "Not important.",
         "replies": ["Add a date.", "FR-1.10 needs a measure.", "The pilot sets it."]}
    ]  # fmt: skip


async def test_messages_written_in_one_transaction_keep_their_order(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The review run writes a reply and a reopen's evidence in one transaction: the
    order is the writing order, not the ids' (journey §4, rule 5)."""
    doc_id = await document(service, [item("recommendation", "blocking", "Add a date.")])
    [thread] = await threads(service, doc_id)
    first, second = (
        NewThreadMessage(UUID(int=n), thread.id, body, agent().as_str())
        for n, body in ((2**128 - 1, "First."), (1, "Second."))
    )
    async with meridian_store._tx() as conn:
        await meridian_store._insert_message(conn, first)
        await meridian_store._insert_message(conn, second)
    bodies = [m.body for m in await meridian_store.thread_messages(doc_id)]
    assert bodies == ["Add a date.", "First.", "Second."]
