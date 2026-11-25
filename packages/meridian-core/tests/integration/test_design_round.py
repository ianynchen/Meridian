"""A design round (TDD decide-first §2, steps 1 and 2): it closes the questions its accepted
decisions settled, replies in threads, and may store items with no suggestion."""

from uuid import UUID

import pytest
from test_design_runner import COMPONENT_CHANGE, tdd_with_choice, with_decision

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import ThreadClose
from meridian.domain.docmodel import ReviewItem


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def question(note: str) -> ReviewItem:
    return ReviewItem(kind="question", rating="blocking", section="design-decisions", note=note)


async def decided_tdd(
    service: AuthoringService, store: MeridianStore, *notes: str
) -> tuple[UUID, list[str]]:
    """A TDD whose latest revision holds the decided D1 (choice "SQS"), with an open question
    item on Design Decisions for each of `notes`."""
    tdd_id = await tdd_with_choice(service, store)
    await with_decision(service, store, tdd_id, "decided")
    if not notes:
        return tdd_id, []
    raised = await service.raise_items(tdd_id, [question(n) for n in notes], agent())
    return tdd_id, [str(t.id) for t in raised]


async def round_(
    service: AuthoringService,
    doc_id: UUID,
    *,
    suggestions: list[tuple[str, list[dict[str, object]]]] | None = None,
    items: list[ReviewItem] | None = None,
    answered: list[dict[str, object]] | None = None,
    replies: list[dict[str, object]] | None = None,
) -> UUID:
    latest = await service.document_view(doc_id)
    assert latest.latest_revision is not None
    run = await service.start_run(doc_id, "design", latest.latest_revision.id)
    await service.submit_round(
        doc_id,
        suggestions or [],
        items or [],
        answered or [],
        replies or [],
        agent(),
        run_id=run.id,
        attempts=1,
        usage={"input_tokens": 3},
    )
    return run.id


async def test_a_round_closes_an_answered_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, (q,) = await decided_tdd(service, meridian_store, "Which queue?")
    run_id = await round_(service, tdd_id, answered=[{"item": q, "quote": "SQS"}])
    (thread,) = await service.threads(tdd_id)
    assert (thread.state, thread.state_reason) == ("answered", "Answered by: “SQS”")
    run = await service.get_run(run_id)
    assert run.state == "succeeded" and run.usage == {"input_tokens": 3}


async def test_a_round_close_with_a_stale_quote_is_skipped(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, (q1, q2) = await decided_tdd(service, meridian_store, "Which queue?", "Which db?")
    run_id = await round_(
        service,
        tdd_id,
        suggestions=[("A component.", [COMPONENT_CHANGE])],
        answered=[{"item": q1, "quote": "Kafka"}, {"item": q2, "quote": "SQS"}],
    )
    states = {str(t.id): t.state for t in await service.threads(tdd_id)}
    assert states == {q1: "open", q2: "answered"}
    assert [s.row.reason for s in await service.suggestions(tdd_id)] == ["A component."]
    run = await service.get_run(run_id)
    assert run.state == "succeeded"
    assert run.usage == {
        "input_tokens": 3,
        "skipped_closes": ["answered 1: the quote 'Kafka' does not occur in the document"],
    }


async def test_a_round_with_no_suggestion_stores_its_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await decided_tdd(service, meridian_store)
    run_id = await round_(service, tdd_id, items=[question("Which db?"), question("Which cache?")])
    notes = [
        m.body for m in await service.thread_messages(tdd_id)
    ]  # each item's first message is its note
    assert sorted(notes) == ["Which cache?", "Which db?"]
    assert await service.suggestions(tdd_id) == []
    assert (await service.get_run(run_id)).state == "succeeded"


async def test_a_round_reply_is_stored_on_its_thread(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, (q,) = await decided_tdd(service, meridian_store, "Which db?")
    await round_(service, tdd_id, replies=[{"item": q, "body": "Postgres fits; see O2."}])
    messages = [m for m in await service.thread_messages(tdd_id) if str(m.thread_id) == q]
    assert (messages[-1].body, messages[-1].author) == ("Postgres fits; see O2.", "agent:meridian")
    (thread,) = await service.threads(tdd_id)
    assert thread.state == "open"


async def test_a_round_close_on_a_thread_the_owner_settled_meanwhile_keeps_the_settlement(
    service: AuthoringService, meridian_store: MeridianStore
):
    # The store gets a close computed before its transaction, of a thread settled since.
    # (The run lock refuses an owner's settle while the run works, so the store is called
    # directly here.)
    tdd_id, (q,) = await decided_tdd(service, meridian_store, "Which queue?")
    await service.defer_item(UUID(q), "Later.", operator())
    latest = await meridian_store.latest_revision(tdd_id)
    assert latest is not None
    run = await service.start_run(tdd_id, "design", latest.id)
    close = ThreadClose(UUID(q), "answered", "Answered by: “SQS”", latest.id)
    await meridian_store.insert_suggestions(
        tdd_id, latest.id, [], [], [close], run_id=run.id, attempts=1, usage=None
    )
    (thread,) = await service.threads(tdd_id)
    assert (thread.state, thread.state_reason) == ("deferred", "Later.")
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_a_round_reply_to_an_unknown_item_fails_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, (q,) = await decided_tdd(service, meridian_store, "Which queue?")
    with pytest.raises(ChecksFailed) as failed:
        await round_(
            service,
            tdd_id,
            answered=[{"item": q, "quote": "SQS"}],
            replies=[{"item": "nope", "body": "Hi."}],
        )
    assert [f.message for f in failed.value.findings] == ["reply 1: no item 'nope'"]
    (thread,) = await service.threads(tdd_id)
    assert thread.state == "open"
    (run,) = await service.runs_for(tdd_id)
    assert run.state == "running"
