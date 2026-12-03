"""An answer that chooses an option whose "Conflicts:" names ids raises one blocking conflict
item on each id, in the document that holds it (research.md §18): code does it, the answer is
still written, and the item names the person who chose."""

import logging
from uuid import UUID

import pytest
from test_answer_slice import run_answer
from test_frd import change
from test_low_level_design_runner import low_level, runner, suggest
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import ThreadRow


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def question(conflicts_b: str) -> str:
    """A design question in the prompt's format: A breaks nothing, B names `conflicts_b`."""
    return (
        "**Q1. Import store.** (from CON-ACME-01: the orders API)\n"
        "Stakes if we pick wrong: a rework of the import.\n"
        "- **A. Keep the hidden PRD.** Pros: simple. Cons: one more row."
        " Conflicts: none found.\n"
        "- **B. Only the lists leave out the hidden PRD.**\n"
        f"  Pros: no row. Cons: two texts. Conflicts: {conflicts_b}\n"
        "\n"
        "Recommendation: A, because it breaks nothing."
    )


#: The answer run's output: one suggestion that writes the decision.
ANSWER = turn(
    {
        "suggestions": [
            {
                "reason": "The answer.",
                "changes": [
                    change(
                        "design-decisions",
                        {
                            "question": "Where is the import store?",
                            "state": "decided",
                            "alternatives": "A or B.",
                            "choice": "B",
                            "rationale": "The owner's.",
                        },
                    )
                ],
            }
        ],
        "review_items": [],
        "coherence": [{"group": "summary", "result": "ok", "note": "It agrees."}],
    }
)


async def asked(
    service: AuthoringService, store: MeridianStore, conflicts_b: str, *, local: bool = False
) -> tuple[UUID, UUID, UUID, UUID]:
    """(frd_id, tdd_id, low_id, question_id): a low-level TDD whose round asked `question`;
    with `local`, the low-level TDD has a Design Decision first."""
    tdd_id, low_id = await low_level(service, store)
    if local:
        await add(service, store, low_id, "design-decisions",
                  {"question": "Which queue?", "state": "pending", "alternatives": "None."})  # fmt: skip
    item = {"kind": "question", "rating": "blocking", "section": "design-decisions",
            "note": question(conflicts_b)}  # fmt: skip
    _, runs = runner(service, suggest(items=[item]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [thread] = [t for t in await service.threads(low_id) if t.kind == "question"]
    tdd = (await service.document_view(tdd_id)).document
    assert tdd.parent_id is not None
    return tdd.parent_id, tdd_id, low_id, thread.id


async def answer(service: AuthoringService, question_id: UUID, reply: str) -> UUID:
    """The run id of an answer run after `reply` by the operator; it succeeded."""
    await service.reply(question_id, reply, operator())
    _, run_id = await run_answer(service, question_id, ANSWER)
    assert (await service.get_run(run_id)).state == "succeeded"
    return run_id


async def conflicts(service: AuthoringService, doc_id: UUID) -> list[tuple[ThreadRow, str]]:
    """The open conflict items of the document, with their first messages."""
    messages = await service.thread_messages(doc_id)
    return [
        (t, next(m.body for m in messages if m.thread_id == t.id))
        for t in await service.threads(doc_id)
        if t.class_ == "conflict" and t.state == "open"
    ]


#: The rule's log line when it fails (`_chosen_conflicts`): a silent crash also raises nothing.
FAILED = "the chosen option's conflicts were not raised"


async def block_of(store: MeridianStore, doc_id: UUID, item_id: str) -> str:
    latest = await store.latest_revision(doc_id)
    assert latest is not None
    return next(
        str(entry["block_id"])
        for entries in latest.content["structured"].values()
        for entry in entries
        if entry.get("id") == item_id
    )


async def test_a_chosen_option_that_breaks_a_parent_requirement_raises_an_item_there(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id, low_id, q = await asked(
        service, meridian_store, "CON-ACME-01 (the API keeps the hidden PRD)."
    )
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    assert len(await service.suggestions(low_id)) == 1  # the answer is still written
    [(thread, note)] = await conflicts(service, tdd_id)
    assert (thread.kind, thread.severity, thread.origin_document_id) == (
        "finding",
        "blocking",
        low_id,
    )
    assert thread.block_id == await block_of(meridian_store, tdd_id, "CON-ACME-01")
    # the person who chose, by user name, never the role "owner"
    assert note == (
        'ianynchen chose option B of "Q1. Import store." (design-decisions), which names this'
        " conflict: CON-ACME-01 (the API keeps the hidden PRD). Change CON-ACME-01 so that it"
        " agrees with the choice, or ask ianynchen to choose again."
    )
    assert await conflicts(service, low_id) == []


async def test_the_item_reaches_the_grandparent(
    service: AuthoringService, meridian_store: MeridianStore
):
    frd_id, tdd_id, low_id, q = await asked(
        service, meridian_store, "REQ-ACME-001 (the failed import keeps no PRD)."
    )
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    [(thread, note)] = await conflicts(service, frd_id)
    assert thread.block_id == await block_of(meridian_store, frd_id, "REQ-ACME-001")
    assert thread.origin_document_id == low_id
    assert note.startswith("ianynchen chose option B of")
    assert "Change REQ-ACME-001 so that it agrees with the choice" in note
    assert await conflicts(service, tdd_id) == []


async def test_the_portal_reply_of_an_option_raises_the_same_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id, _, q = await asked(
        service, meridian_store, "CON-ACME-01 (the API keeps the hidden PRD)."
    )
    await answer(service, q, "Only the lists leave out the hidden PRD.")  # the radio's text

    [(_, note)] = await conflicts(service, tdd_id)
    assert note.startswith("ianynchen chose option B of")


async def test_none_found_and_free_text_raise_nothing(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.ERROR)
    frd_id, tdd_id, low_id, q = await asked(
        service, meridian_store, "CON-ACME-01 (the API keeps the hidden PRD)."
    )
    await answer(service, q, "A: keep it")  # A says "Conflicts: none found"
    await answer(service, q, "Do what keeps the import simple.")  # names no option

    for doc_id in (frd_id, tdd_id, low_id):
        assert await conflicts(service, doc_id) == []
    assert FAILED not in caplog.text


@pytest.mark.parametrize("none", ["none.", "None", "NONE found."])
async def test_a_none_line_in_any_case_raises_nothing(
    service: AuthoringService, meridian_store: MeridianStore, none: str
):
    frd_id, tdd_id, low_id, q = await asked(service, meridian_store, none)
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    for doc_id in (frd_id, tdd_id, low_id):
        assert await conflicts(service, doc_id) == []


async def test_a_conflict_with_no_known_id_is_one_item_on_the_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    frd_id, tdd_id, low_id, q = await asked(
        service,
        meridian_store,
        "REQ-ACME-999 and `run.document_id` is NOT NULL with a foreign key (migration 0003).",
    )
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    [(thread, note)] = await conflicts(service, low_id)
    question_thread = await service.thread(q)
    assert thread.block_id == question_thread.block_id  # the question's section
    assert note.endswith("Change the design or the code rule, or ask ianynchen to choose again.")
    assert await conflicts(service, tdd_id) == await conflicts(service, frd_id) == []


async def test_an_id_of_this_document_is_a_local_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, tdd_id, low_id, q = await asked(
        service, meridian_store, "DD-ACME1-01 (the queue keeps the PRD).", local=True
    )
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    [(thread, note)] = await conflicts(service, low_id)
    assert thread.block_id == await block_of(meridian_store, low_id, "DD-ACME1-01")
    assert thread.origin_document_id is None
    assert "Change DD-ACME1-01 so that it agrees with the choice" in note
    assert await conflicts(service, tdd_id) == []


async def test_a_second_answer_run_raises_no_duplicate(
    service: AuthoringService, meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.ERROR)
    _, tdd_id, _, q = await asked(
        service, meridian_store, "CON-ACME-01 (the API keeps the hidden PRD)."
    )
    await answer(service, q, "B: only the lists leave out the hidden PRD")
    await answer(service, q, "B: only the lists leave out the hidden PRD")

    assert len(await conflicts(service, tdd_id)) == 1
    assert FAILED not in caplog.text
