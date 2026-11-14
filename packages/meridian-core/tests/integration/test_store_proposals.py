"""The authoring services against the real scratch store (document-storage §4, §5, §7)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from binnacle_core import Actor
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import (
    NewProposal,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ThreadClose,
    ThreadNotFound,
)
from meridian.domain.authoring import DeleteBlock, InsertAfter, ReplaceBlock, StoredContent

AGENT = Actor("agent", "prd-assistant")


async def query(store: MeridianStore, template: str, *params: object) -> list[dict[str, Any]]:
    """Raw SQL in the store's schema (`{s}`), for what the port does not expose."""
    async with store._pool.connection() as conn:
        stmt = sql.SQL(template).format(s=sql.Identifier(store.schema_name))
        cur = await conn.execute(stmt, params)
        return await cur.fetchall() if cur.description else []


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def new_prd(service: AuthoringService) -> UUID:
    doc = await service.create_document(
        doc_type="prd",
        title="Acme",
        prefix="ACME",
        brief_problem="Orders get lost.",
        brief_proposal="Track every order.",
        actor=operator(),
    )
    return doc.id


def payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [
                {"id": "GOAL-ACME-001", "outcome": "No lost orders", "success_metric": "0 per week"}
            ],
        },
        "review_items": [],
    }
    return {**base, **over}


def stored(row_content: object) -> StoredContent:
    return StoredContent.model_validate(row_content)


async def test_create_prd_rejects_blank_brief_and_non_brief_types(service: AuthoringService):
    with pytest.raises(ValueError, match="brief"):
        await service.create_document(
            doc_type="prd", title="A", prefix="A", brief_problem=" ", brief_proposal="x",
            actor=operator(),
        )  # fmt: skip
    with pytest.raises(ValueError, match="brief"):
        await service.create_document(
            doc_type="frd", title="A", prefix="A", brief_problem="x", brief_proposal="y",
            actor=operator(),
        )  # fmt: skip


async def test_first_draft_is_a_live_proposal_with_threads_and_no_review_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [
        {"kind": "recommendation", "rating": "major", "section": "goals",
         "item": "GOAL-ACME-001", "note": "Is zero realistic?"},
        {"kind": "assumption", "rating": "advisory", "section": "goals",
         "item": None, "note": "Goals are weekly."},
        {"kind": "confirmation", "rating": "advisory", "section": "personas",
         "item": "#1", "note": "One persona enough?"},
    ]  # fmt: skip
    row = await service.submit_draft(doc_id, payload(review_items=items), AGENT)

    assert row.state == "live"
    assert "review_items" not in row.content
    content = stored(row.content)
    goal_block = content.structured["goals"][0]["block_id"]
    persona_block = content.structured["personas"][0]["block_id"]
    threads = {t.block_id: t for t in await meridian_store.open_threads(doc_id)}
    assert set(threads) == {goal_block, content.section_headers["goals"], persona_block}
    assert threads[goal_block].severity == "major"
    assert threads[goal_block].kind == "recommendation"
    assert threads[goal_block].raised_on_proposal == row.id
    bodies = await query(
        meridian_store, "SELECT body, author FROM {s}.thread_message WHERE thread_id = %s",
        threads[goal_block].id,
    )  # fmt: skip
    assert bodies == [{"body": "Is zero realistic?", "author": "agent:prd-assistant"}]
    assert threads[content.section_headers["goals"]].kind == "assumption"
    assert (await meridian_store.live_proposal(doc_id)).id == row.id  # type: ignore[union-attr]


async def test_findings_refuse_and_store_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    bad = payload(structured={"personas": [{"name": "Clerk", "description": "x"}]})
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc_id, bad, AGENT)
    assert err.value.findings
    assert await meridian_store.live_proposal(doc_id) is None
    assert await meridian_store.open_threads(doc_id) == []


async def test_forced_rating_dodge_is_refused_end_to_end(service: AuthoringService):
    doc_id = await new_prd(service)
    structured = payload()["structured"] | {
        "open-questions": [{"question": "Which db?", "class": "ARCH-DETERMINING"}]
    }
    dodge = {"kind": "question", "rating": "advisory", "section": "open-questions",
             "item": "#1", "note": "later"}  # fmt: skip
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(
            doc_id, payload(structured=structured, review_items=[dodge]), AGENT
        )
    assert err.value.findings


async def test_second_submit_supersedes_and_withdraws_only_orphans(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    two_goals = payload()["structured"] | {
        "goals": [
            {"id": "GOAL-ACME-001", "outcome": "a", "success_metric": "b"},
            {"id": "GOAL-ACME-002", "outcome": "c", "success_metric": "d"},
        ]
    }
    items = [
        {"kind": "recommendation", "rating": "major", "section": "goals",
         "item": "GOAL-ACME-002", "note": "goal note"},
    ]  # fmt: skip
    first = await service.submit_draft(
        doc_id, payload(structured=two_goals, review_items=items), AGENT
    )
    goal_block = stored(first.content).structured["goals"][1]["block_id"]
    problem_block = stored(first.content).narrative["business-problem"][0].block_id
    assert len(await meridian_store.open_threads(doc_id)) == 1

    # deleting the second goal leaves its thread's block only in the first proposal
    second = await service.submit_changes(
        doc_id,
        [DeleteBlock(block_id=goal_block), ReplaceBlock(block_id=problem_block, markdown="New.")],
        [],
        AGENT,
    )
    assert second.id != first.id
    assert goal_block not in stored(second.content).block_ids()
    assert await meridian_store.open_threads(doc_id) == []
    live = await meridian_store.live_proposal(doc_id)
    assert live is not None and live.id == second.id
    assert second.change_list[0]["op"] == "delete"


async def test_thread_on_a_carried_block_stays_open(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "recommendation", "rating": "major", "section": "goals",
              "item": "GOAL-ACME-001", "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    problem_block = stored(first.content).narrative["business-problem"][0].block_id
    await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=problem_block, markdown="Changed.")], [], AGENT
    )
    assert len(await meridian_store.open_threads(doc_id)) == 1


async def test_orphans_withdrawn_with_state_and_reason(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": "GOAL-ACME-001", "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    # a full redraft mints fresh ids for everything: the old goal thread is an orphan
    second = await service.submit_draft(doc_id, payload(), AGENT)
    rows = await query(
        meridian_store, "SELECT state, state_reason FROM {s}.thread WHERE document_id = %s", doc_id
    )
    assert [r["state"] for r in rows] == ["withdrawn"]
    assert str(first.id) in rows[0]["state_reason"]
    assert "superseded" in rows[0]["state_reason"]
    old = await query(meridian_store, "SELECT state FROM {s}.proposal WHERE id = %s", first.id)
    assert old[0]["state"] == "superseded" and second.state == "live"


async def test_submit_changes_without_any_base_is_refused(service: AuthoringService):
    doc_id = await new_prd(service)
    with pytest.raises(ValueError, match="draft"):
        await service.submit_changes(doc_id, [InsertAfter(section_id="x", markdown="y")], [], AGENT)


async def test_reject_records_reason_and_withdraws_orphans(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": None, "note": "n"}]  # fmt: skip
    first = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    with pytest.raises(ValueError, match="reason"):
        await service.reject_proposal(doc_id, "  ", operator())
    await service.reject_proposal(doc_id, "Wrong direction.", operator())
    assert await meridian_store.live_proposal(doc_id) is None
    # the header-anchored thread exists only in the proposal -> withdrawn
    assert await meridian_store.open_threads(doc_id) == []
    rows = await query(
        meridian_store, "SELECT state, state_reason FROM {s}.proposal WHERE id = %s", first.id
    )
    assert rows[0]["state"] == "rejected" and rows[0]["state_reason"] == "Wrong direction."
    with pytest.raises(ProposalNotLive):
        await service.reject_proposal(doc_id, "again", operator())


async def test_proposal_threads_and_first_messages_land_together(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    items = [{"kind": "assumption", "rating": "advisory", "section": "goals",
              "item": None, "note": "n"}]  # fmt: skip
    row = await service.submit_draft(doc_id, payload(review_items=items), AGENT)
    rows = await query(
        meridian_store,
        "SELECT p.id AS pid, m.body FROM {s}.proposal p"
        " JOIN {s}.thread t ON t.raised_on_proposal = p.id"
        " JOIN {s}.thread_message m ON m.thread_id = t.id WHERE p.document_id = %s",
        doc_id,
    )
    assert [(r["pid"], r["body"]) for r in rows] == [(row.id, "n")]


async def test_a_failing_write_rolls_back_proposal_threads_and_messages(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    thread = NewThread(uuid4(), doc_id, "b", "comment")
    message = NewThreadMessage(uuid4(), thread.id, "x", "agent:a")
    bad_close = ThreadClose(uuid4(), "withdrawn", "r", None)
    with pytest.raises(ThreadNotFound):
        await meridian_store.insert_proposal(
            NewProposal(uuid4(), doc_id, None, {}, "agent:a"), [bad_close], [(thread, message)]
        )
    for table in ("proposal", "thread", "thread_message"):
        assert await query(meridian_store, f"SELECT 1 FROM {{s}}.{table}") == []


async def test_narrative_item_anchor_is_refused_by_the_checks(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Piece 2 admits item anchors only in structured sections, so `#N` on a narrative
    section never reaches translation: it is a finding, and nothing is stored."""
    doc_id = await new_prd(service)
    item = {"kind": "assumption", "rating": "advisory", "section": "business-problem",
            "item": "#2", "note": "n"}  # fmt: skip
    with pytest.raises(ChecksFailed) as err:
        await service.submit_draft(doc_id, payload(review_items=[item]), AGENT)
    assert [f.code for f in err.value.findings] == ["review-anchor-unresolved"]
    assert await meridian_store.live_proposal(doc_id) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"section": "no-such-section", "item": None},
        {"section": "goals", "item": "GOAL-ACME-999"},
    ],
)
async def test_unresolvable_anchor_raises_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore, bad: dict[str, Any]
):
    doc_id = await new_prd(service)
    item = {"kind": "assumption", "rating": "advisory", "note": "n", **bad}
    with pytest.raises((ValueError, ChecksFailed)):
        await service.submit_draft(doc_id, payload(review_items=[item]), AGENT)
    assert await meridian_store.live_proposal(doc_id) is None
    assert await query(meridian_store, "SELECT 1 FROM {s}.thread") == []
