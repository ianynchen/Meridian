"""Suggestions (DEC-0020): accept saves at once, reject with a reason, out of date."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import BlockEdit, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import RunInProgress, SuggestionOutOfDate
from meridian.domain.authoring import StoredContent, read_hashes

DECL = load_declaration()
WAITING = "A suggestion is waiting"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


async def document(service: AuthoringService, items: Sequence[dict[str, Any]] = ()) -> UUID:
    """One saved revision (GOAL-ACME-001), with its save's review complete."""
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
        "review_items": list(items),
    }
    proposal = await service.submit_draft(doc.id, payload, agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    for request in await service.review_requests(doc.id):
        await service.complete_review(doc.id, request.id, actor=engine())
    return doc.id


async def latest(store: MeridianStore, doc_id: UUID) -> StoredContent:
    row = await store.latest_revision(doc_id)
    assert row is not None
    return StoredContent.model_validate(row.content)


async def suggest(
    store: MeridianStore, doc_id: UUID, changes: list[dict[str, Any]], ordinal: int = 0
) -> UUID:
    """Store a waiting suggestion on the latest revision, made by a finished run (the
    revise run's submit path is Task 6)."""
    base = await store.latest_revision(doc_id)
    assert base is not None
    run = await store.start_run(doc_id, "revise", base.id)
    await store.fail_run(run.id, "test run", 1, None)
    hashes = read_hashes(StoredContent.model_validate(base.content), changes)
    suggestion_id = uuid4()
    async with store._tx() as conn:
        await conn.execute(
            store._q(
                "INSERT INTO {s}.suggestion (id, document_id, run_id, base_revision_id, ordinal,"
                " reason, changes, read_hashes) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            ),
            (suggestion_id, doc_id, run.id, base.id, ordinal, "Per the note.",
             Jsonb(changes), Jsonb(hashes)),
        )  # fmt: skip
    return suggestion_id


def change(section: str, action: str, **rest: object) -> dict[str, object]:
    return {"section": section, "action": action, "block_id": None, "after": None, **rest}


def goal(label: str, outcome: str) -> dict[str, object]:
    return change(
        "goals", "insert", item={"label": label, "outcome": outcome, "success_metric": "yes"}
    )


async def problem_block(store: MeridianStore, doc_id: UUID) -> str:
    return str((await latest(store, doc_id)).narrative["business-problem"][0].block_id)


async def reword_problem(store: MeridianStore, doc_id: UUID, text: str) -> dict[str, object]:
    block = await problem_block(store, doc_id)
    return change("business-problem", "replace", block_id=block, markdown=text)


async def test_two_waiting_goal_inserts_get_different_ids(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    first = await suggest(meridian_store, doc_id, [goal("G2", "Orders ship on time")])
    second = await suggest(meridian_store, doc_id, [goal("G2", "Orders are cheap")], 1)
    await service.accept_suggestion(first, operator())
    await service.accept_suggestion(second, operator())
    goals = (await latest(meridian_store, doc_id)).structured["goals"]
    assert [(g["id"], g["outcome"]) for g in goals] == [
        ("GOAL-ACME-001", "No lost orders"),
        ("GOAL-ACME-002", "Orders ship on time"),
        ("GOAL-ACME-003", "Orders are cheap"),
    ]


async def test_accept_saves_the_next_revision_with_a_save_request(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    suggestion_id = await suggest(
        meridian_store, doc_id, [await reword_problem(meridian_store, doc_id, "Orders vanish.")]
    )
    revision = await service.accept_suggestion(suggestion_id, operator())
    assert (revision.seq, revision.saved_by) == (2, operator().as_str())
    block = (await latest(meridian_store, doc_id)).narrative["business-problem"][0]
    assert (block.markdown, block.authored_by) == ("Orders vanish.", agent().as_str())
    requests = await service.review_requests(doc_id)
    assert [(r.revision_id, r.reason, r.completed_at) for r in requests[1:]] == [
        (revision.id, "save", None)
    ]
    [view] = await service.suggestions(doc_id)
    assert (view.row.state, view.row.accepted_revision_id, view.out_of_date) == (
        "accepted", revision.id, False
    )  # fmt: skip
    with pytest.raises(ValueError, match="not waiting"):
        await service.accept_suggestion(suggestion_id, operator())


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_two_suggestions_on_different_blocks_accept_in_either_order(
    service: AuthoringService, meridian_store: MeridianStore, order: tuple[int, int]
):
    doc_id = await document(service)
    stored = await latest(meridian_store, doc_id)
    product = str(stored.narrative["product-description"][0].block_id)
    ids = [
        await suggest(
            meridian_store, doc_id, [await reword_problem(meridian_store, doc_id, "Lost.")]
        ),
        await suggest(
            meridian_store,
            doc_id,
            [change("product-description", "replace", block_id=product, markdown="A ledger.")],
            1,
        ),
    ]
    assert [v.out_of_date for v in await service.suggestions(doc_id)] == [False, False]
    for index in order:
        await service.accept_suggestion(ids[index], operator())
    final = await latest(meridian_store, doc_id)
    assert final.narrative["business-problem"][0].markdown == "Lost."
    assert final.narrative["product-description"][0].markdown == "A ledger."
    assert (await meridian_store.latest_revision(doc_id)).seq == 3  # type: ignore[union-attr]


async def test_a_suggestion_on_a_block_edited_after_it_is_out_of_date(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    suggestion_id = await suggest(
        meridian_store, doc_id, [await reword_problem(meridian_store, doc_id, "Orders vanish.")]
    )
    block = await problem_block(meridian_store, doc_id)
    await service.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown="Orders go missing.")], actor=operator(),
    )  # fmt: skip
    [view] = await service.suggestions(doc_id)
    assert view.out_of_date is True
    with pytest.raises(SuggestionOutOfDate, match="ask again with Revise"):
        await service.accept_suggestion(suggestion_id, operator())
    assert (await meridian_store.latest_revision(doc_id)).seq == 2  # type: ignore[union-attr]
    assert (await meridian_store.get_suggestion(suggestion_id)).state == "waiting"  # type: ignore[union-attr]


async def test_reject_needs_a_reason_and_a_human(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    suggestion_id = await suggest(meridian_store, doc_id, [goal("G2", "Orders ship on time")])
    with pytest.raises(ValueError, match="needs a reason"):
        await service.reject_suggestion(suggestion_id, "  ", operator())
    with pytest.raises(ValueError, match="only a human"):
        await service.reject_suggestion(suggestion_id, "No.", agent())
    with pytest.raises(ValueError, match="only a human"):
        await service.accept_suggestion(suggestion_id, agent())
    await service.reject_suggestion(suggestion_id, "Not a goal of ours.", operator())
    [view] = await service.suggestions(doc_id)
    assert (view.row.state, view.row.state_reason) == ("rejected", "Not a goal of ours.")
    assert view.row.decided_at is not None
    with pytest.raises(ValueError, match="not waiting"):
        await service.reject_suggestion(suggestion_id, "Again.", operator())


async def test_accept_while_a_run_works_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    suggestion_id = await suggest(meridian_store, doc_id, [goal("G2", "Orders ship on time")])
    await meridian_store.start_run(doc_id, "review", None)
    with pytest.raises(RunInProgress):
        await service.accept_suggestion(suggestion_id, operator())
    with pytest.raises(RunInProgress):
        await service.reject_suggestion(suggestion_id, "No.", operator())
    assert (await meridian_store.latest_revision(doc_id)).seq == 1  # type: ignore[union-attr]


async def test_an_accepted_suggestion_does_not_close_an_item_on_its_block(
    service: AuthoringService, meridian_store: MeridianStore
):
    item = {"kind": "recommendation", "rating": "blocking", "section": "goals", "item": "G1",
            "note": "Say how many orders."}  # fmt: skip
    doc_id = await document(service, [item])
    [goal_1] = (await latest(meridian_store, doc_id)).structured["goals"]
    fields = {"label": "G1", "outcome": "No lost orders", "success_metric": "under 3 a week"}
    suggestion_id = await suggest(
        meridian_store,
        doc_id,
        [change("goals", "replace", block_id=goal_1["block_id"], item=fields)],
    )
    await service.accept_suggestion(suggestion_id, operator())
    [goal_1] = (await latest(meridian_store, doc_id)).structured["goals"]
    assert (goal_1["id"], goal_1["success_metric"]) == ("GOAL-ACME-001", "under 3 a week")
    [thread] = await meridian_store.threads(doc_id)
    assert thread.state == "open"


async def test_the_gate_says_a_suggestion_is_waiting_until_it_is_decided(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await document(service)
    assert WAITING not in (await service.gate(doc_id)).reasons
    suggestion_id = await suggest(meridian_store, doc_id, [goal("G2", "Orders ship on time")])
    assert (await service.gate(doc_id)).reasons[0] == WAITING
    await service.reject_suggestion(suggestion_id, "Not now.", operator())
    assert WAITING not in (await service.gate(doc_id)).reasons


async def test_ratify_refuses_a_suggestion_stored_after_the_gate_read(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    doc_id = await document(service)
    assert (await service.gate(doc_id)).can_ratify
    real_gate = service._gate

    async def gate_then_a_run_stores_a_suggestion(*args: Any) -> Any:
        read = await real_gate(*args)
        await suggest(meridian_store, doc_id, [goal("G2", "Orders ship on time")])
        return read

    monkeypatch.setattr(service, "_gate", gate_then_a_run_stores_a_suggestion)
    with pytest.raises(RatificationRefused, match=f"^{WAITING}$"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []
