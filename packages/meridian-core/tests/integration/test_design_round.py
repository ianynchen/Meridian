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
from meridian.application.authoring import CALLS_CLASS, AuthoringService, ChecksFailed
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
DD3_CHANGE = change(
    "design-decisions",
    {"label": "D3", "question": "Which cache?", "state": "decided", "choice": "None",
     "alternatives": "None.", "rationale": "Cheap."},
)  # fmt: skip


def group(result: str, *quotes: str) -> dict[str, object]:
    """The answer of the group `choice`, with its `quotes`."""
    answer = {"group": "choice", "result": result, "note": "One line.", "quotes": list(quotes)}
    return {"coherence": [answer]}


OK = group("ok")
CONFLICT = group("conflict", "Managed.", "Known.", "Cheap.")
LATE = change(
    "design-decisions",
    {"label": "D4", "question": "Which log?", "state": "decided", "choice": "None",
     "alternatives": "None.", "rationale": "Late."},
)  # fmt: skip
LATER = change(
    "design-decisions",
    {"label": "D5", "question": "Which mail?", "state": "decided", "choice": "None",
     "alternatives": "None.", "rationale": "Later."},
)  # fmt: skip


def writes(*changes: dict[str, object], items: list[dict[str, object]], **round_: object) -> object:
    """A round that suggests `changes`, raises `items` and answers as `round_` says."""
    return turn(
        {"suggestions": [{"reason": "Write.", "changes": list(changes)}], "review_items": items,
         "answered": [], "replies": [], **round_}
    )  # fmt: skip


async def decided_three(service: AuthoringService, store: MeridianStore) -> UUID:
    """A TDD in the rounds with three decided decisions (DD-ACME-01 to DD-ACME-03)."""
    tdd_id = await tdd_with_choice(service, store)
    _, runs = runner(
        service,
        turn({"suggestions": [{"reason": "Three.",
                               "changes": [DECISION_CHANGE, DD2_CHANGE, DD3_CHANGE]}],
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


async def test_the_first_prompt_lists_the_decision_group(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, _ = await round_prompts(service, tdd_id, ask(QUESTION))
    assert "- choice (choice):" in prompts[0]
    assert "DD-ACME-03" in prompts[0]


async def test_calls_item_with_no_group_answer_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, state = await round_prompts(
        service, tdd_id, ask(CALLS, coherence=[]), ask(CALLS, **OK)
    )
    assert "coherence-unanswered" in prompts[1] and "choice" in prompts[1]
    assert state == "succeeded"


async def question_notes(service: AuthoringService, tdd_id: UUID) -> list[str]:
    return [m.body for m in await service.thread_messages(tdd_id) if "Managed." in m.body
            or "Late." in m.body]  # fmt: skip


async def test_a_three_decision_conflict_is_asked_with_all_three_quotes(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, state = await round_prompts(service, tdd_id, ask(**CONFLICT))
    assert len(prompts) == 1 and state == "succeeded"
    [thread] = await service.threads(tdd_id)
    assert thread.kind == "question"
    [note] = await question_notes(service, tdd_id)
    assert all(q in note for q in ("Managed.", "Known.", "Cheap."))
    view = await service.document_view(tdd_id)
    [dd3] = [i for i in view.latest_revision.content["structured"]["design-decisions"]  # type: ignore[union-attr]
             if i["id"] == "DD-ACME-03"]  # fmt: skip
    assert thread.block_id == dd3["block_id"]  # on the last saved decision quoted


async def test_a_conflict_answer_with_the_calls_item_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, state = await round_prompts(service, tdd_id, ask(CALLS, **CONFLICT), ask(**CONFLICT))
    assert "coherence-conflict" in prompts[1] and "agent's calls" in prompts[1]
    assert state == "succeeded"


async def test_conflict_quotes_that_do_not_hold_two_decisions_are_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    for bad in (
        group("conflict", "Managed.", "Not in the document."),  # a stray quote
        group("conflict", "Managed."),  # one quote
        group("conflict", "Managed.", "Managed."),  # one quote twice
        group("conflict", "Managed.", "Manage"),  # two quotes of one decision
        group("conflict"),  # no quote
    ):
        prompts, state = await round_prompts(service, tdd_id, ask(**bad), ask(**CONFLICT))
        assert "coherence-conflict" in prompts[1] and "quotes" in prompts[1]
        assert state == "succeeded"


async def test_the_calls_round_that_writes_a_conflicting_decision_asks_instead(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    late = group("conflict", "Managed.", "Late.")
    prompts, state = await round_prompts(
        service, tdd_id, writes(LATE, items=[CALLS], **late), writes(LATE, items=[], **late)
    )
    assert "coherence-conflict" in prompts[1] and state == "succeeded"
    [thread] = await service.threads(tdd_id)
    assert thread.kind == "question" and thread.class_ != CALLS_CLASS
    view = await service.document_view(tdd_id)
    [dd1] = [i for i in view.latest_revision.content["structured"]["design-decisions"]  # type: ignore[union-attr]
             if i["id"] == "DD-ACME-01"]  # fmt: skip
    assert thread.block_id == dd1["block_id"]  # the last SAVED decision quoted


async def test_a_conflict_between_two_new_decisions_is_asked_on_the_section_header(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    both = group("conflict", "Late.", "Later.")
    prompts, state = await round_prompts(service, tdd_id, writes(LATE, LATER, items=[], **both))
    assert len(prompts) == 1 and state == "succeeded"
    [thread] = await service.threads(tdd_id)
    view = await service.document_view(tdd_id)
    blocks = {i["block_id"] for i in view.latest_revision.content["structured"]["design-decisions"]}  # type: ignore[union-attr]
    assert thread.kind == "question" and thread.block_id not in blocks


async def test_a_round_without_the_calls_item_needs_no_group_answer(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, state = await round_prompts(service, tdd_id, ask(QUESTION))
    assert len(prompts) == 1 and state == "succeeded"


async def test_the_decision_group_comes_before_the_scope(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await decided_three(service, meridian_store)
    prompts, state = await round_prompts(
        service, tdd_id, writes(COMPONENT_CHANGE, items=[CALLS]), ask(CALLS, **OK)
    )
    assert state == "succeeded" and len(prompts) == 2
    unanswered, scope = "coherence-unanswered — ", "design-round-scope — components/-/-"
    assert prompts[1].index(unanswered) < prompts[1].index(scope)


async def test_the_check_reads_the_accepted_questions_again_after_the_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    """MERIDIAN-200, Review Focus 3: the first prompt read the question as open."""
    tdd_id = await tdd_with_choice(service, meridian_store)
    [thread] = await service.raise_items(tdd_id, [question("Which queue?")], agent())
    await service.reply(thread.id, "SQS. Final.", operator())
    ref = str(thread.id)[:8]

    async def accepted_meanwhile(_: object) -> object:
        # the run lock refuses the owner's Accept while the run works, so the row is set directly
        async with meridian_store._tx() as conn:
            await conn.execute(
                meridian_store._q(
                    "UPDATE {s}.thread SET state = 'accepted', state_reason = %s WHERE id = %s"
                ),
                (f"accepted by {operator().as_str()}", thread.id),
            )
        return ask(QUESTION)

    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Which queue?", "state": "decided", "choice": "SQS",
         "alternatives": "None.", "rationale": f"{ref}: the owner chose SQS."},
    )  # fmt: skip
    prompts, state = await round_prompts(
        service, tdd_id, accepted_meanwhile, writes(decision, items=[])
    )
    assert state == "succeeded" and len(prompts) == 2
    assert prompts[0].endswith(f"starts its rationale with its ref):\n- {ref}: Which queue?")
    assert "design-decision-missing" in prompts[1] and ref in prompts[1]


async def test_the_open_questions_come_before_the_accepted_ones_in_the_first_prompt(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    refs = {}
    for note in ("Which queue?", "Which db?", "Which cache?"):
        [thread] = await service.raise_items(tdd_id, [question(note)], agent())
        refs[note] = str(thread.id)[:8]
        if note != "Which db?":
            await service.reply(thread.id, "Yes. Final.", operator())
            await service.accept_item(thread.id, operator())
    first, second = (
        change("design-decisions", {"label": f"D{n}", "question": note, "state": "decided",
               "choice": "Yes.", "alternatives": "No.", "rationale": f"{refs[note]}: yes."})
        for n, note in enumerate(("Which queue?", "Which cache?"), 1)
    )  # fmt: skip
    prompts, state = await round_prompts(service, tdd_id, writes(first, second, items=[]))
    assert state == "succeeded"
    assert (
        "\n\nOpen questions with their refs (a decided Design Decision that records the answer to"
        f" one starts its rationale with its ref):\n- {refs['Which db?']}: Which db?"
        "\n\nAccepted questions with no Design Decision (write each as a decided Design Decision"
        f" whose rationale starts with its ref):\n- {refs['Which queue?']}: Which queue?"
        f"\n- {refs['Which cache?']}: Which cache?" in prompts[0]
    )
