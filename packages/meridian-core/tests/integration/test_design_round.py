"""A design round (TDD decide-first §2, steps 1 and 2): it closes the questions its accepted
decisions settled, replies in threads, and may store items with no suggestion."""

from uuid import UUID

import pytest
from test_design_runner import (
    CALLS,
    COMPONENT_CHANGE,
    DECISION_CHANGE,
    QUESTION,
    ask,
    runner,
    tdd_with_choice,
    with_decision,
)
from test_frd import change
from test_revise_runner import turn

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


async def test_revision_block_hashes_list_each_revision_by_block_id(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await decided_tdd(service, meridian_store)
    revisions = await service.revision_block_hashes(tdd_id)
    seqs = [seq for seq, _ in revisions]
    assert seqs == sorted(seqs) and len(seqs) >= 2
    first, last = revisions[0][1], revisions[-1][1]
    assert set(first) < set(last)  # each block has a hash; later revisions add blocks


DD2_CHANGE = change(
    "design-decisions",
    {"label": "D2", "question": "Which db?", "state": "decided", "choice": "PG",
     "alternatives": "None.", "rationale": "Known."},
)  # fmt: skip
PAIR = ("DD-ACME-01", "DD-ACME-02")
CONFLICT_Q = {"kind": "question", "rating": "blocking", "section": "design-decisions",
              "item": "DD-ACME-02", "note": "DD-ACME-01 says SQS; DD-ACME-02 says PG. Which holds?"}  # fmt: skip


def checks(
    *results: str,
    pair: tuple[str, str] = PAIR,
    quote: str | None = "Managed.",
    quote_other: str | None = "Known.",
) -> dict[str, object]:
    """The answers of the decision check; `quote` is of DD-ACME-01, `quote_other` of DD-ACME-02."""
    return {
        "decision_checks": [
            {
                "pair": list(pair),
                "result": r,
                "note": "One line.",
                "quote": quote,
                "quote_other": quote_other,
            }
            for r in results
        ]
    }


async def paired(service: AuthoringService, store: MeridianStore) -> UUID:
    """A TDD in the rounds whose latest revision holds two decided decisions that one accepted
    suggestion made (DD-ACME-01 and DD-ACME-02)."""
    tdd_id = await tdd_with_choice(service, store)
    _, runs = runner(
        service,
        turn({"suggestions": [{"reason": "Two.", "changes": [DECISION_CHANGE, DD2_CHANGE]}],
              "review_items": [], "answered": [], "replies": []}),
    )  # fmt: skip
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(tdd_id)
    await service.accept_suggestion(waiting.row.id, operator())
    return tdd_id


async def round_prompts(
    service: AuthoringService, tdd_id: UUID, *script: object
) -> tuple[list[str], str]:
    """(the prompts of the session, the state of the run) of a design round playing `script`."""
    fake, runs = runner(service, *script)  # type: ignore[arg-type]
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    return fake.sessions[0][3].prompts, (await service.get_run(run.id)).state


async def test_the_first_prompt_lists_the_pairs_decided_together(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    prompts, _ = await round_prompts(service, tdd_id, ask(CONFLICT_Q))
    assert "Decided together; check these first" in prompts[0]
    assert "DD-ACME-01 and DD-ACME-02" in prompts[0]


async def test_calls_item_with_a_missing_pair_answer_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    prompts, state = await round_prompts(service, tdd_id, ask(CALLS), ask(CALLS, **checks("ok")))
    assert "decision-check-missing" in prompts[1]
    assert state == "succeeded"


async def test_calls_item_with_a_conflict_answer_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    prompts, state = await round_prompts(
        service,
        tdd_id,
        ask(CALLS, CONFLICT_Q, **checks("conflict")),
        ask(CONFLICT_Q, **checks("conflict")),
    )
    assert "decision-check-conflict" in prompts[1]
    assert state == "succeeded"
    assert [t.block_id is not None for t in await service.threads(tdd_id)] == [True]


async def test_a_conflict_answer_needs_a_question_on_the_later_decision(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    other = {**CONFLICT_Q, "item": "DD-ACME-01"}
    prompts, state = await round_prompts(
        service, tdd_id, ask(other, **checks("conflict")), ask(CONFLICT_Q, **checks("conflict"))
    )
    assert "decision-check-conflict" in prompts[1] and "DD-ACME-02" in prompts[1]
    assert state == "succeeded"


async def test_a_round_without_the_calls_item_needs_no_answers(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    prompts, state = await round_prompts(service, tdd_id, ask(QUESTION))
    assert len(prompts) == 1 and state == "succeeded"


async def test_a_reversed_pair_answer_matches_the_pair(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    reverse = (PAIR[1], PAIR[0])
    prompts, state = await round_prompts(service, tdd_id, ask(CALLS, **checks("ok", pair=reverse)))
    assert len(prompts) == 1 and state == "succeeded"
    prompts, state = await round_prompts(
        service,
        tdd_id,
        ask(CALLS, CONFLICT_Q, **checks("conflict", pair=reverse)),
        ask(CONFLICT_Q, **checks("conflict")),
    )
    assert "decision-check-conflict" in prompts[1] and state == "succeeded"


async def test_conflict_quotes_from_the_wrong_decisions_are_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    for bad in (
        checks("conflict", quote="Managed.", quote_other="Managed."),  # both from one DD
        checks("conflict", quote="Not in the document.", quote_other="Known."),
        checks("conflict", quote=None, quote_other=None),
    ):
        prompts, state = await round_prompts(
            service, tdd_id, ask(CONFLICT_Q, **bad), ask(CONFLICT_Q, **checks("conflict"))
        )
        assert "decision-check-conflict" in prompts[1] and "quote" in prompts[1]
        assert state == "succeeded"


async def test_conflict_quotes_in_the_other_order_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await paired(service, meridian_store)
    swapped = checks("conflict", quote="Known.", quote_other="Managed.")
    prompts, state = await round_prompts(service, tdd_id, ask(CONFLICT_Q, **swapped))
    assert len(prompts) == 1 and state == "succeeded"
