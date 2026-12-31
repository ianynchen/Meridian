"""Save, edit, comment and settle against the real scratch store (document-storage §4, §5)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from binnacle_core import Actor
from psycopg import sql
from test_store_documents import prd
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import (
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    ProposalPending,
    RatificationRefused,
)
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import NewThread, ProposalNotLive, StaleBase, ThreadNotFound
from meridian.domain.authoring import (
    DeleteBlock,
    IllegalOp,
    InsertAfter,
    ReplaceBlock,
    StoredContent,
    content_hash,
)
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")
OP = operator().as_str()


async def query(store: MeridianStore, template: str, *params: object) -> list[dict[str, Any]]:
    """Raw SQL in the store's schema (`{s}`), for what the port does not expose."""
    async with store._pool.connection() as conn:
        stmt = sql.SQL(template).format(s=sql.Identifier(store.schema_name))
        cur = await conn.execute(stmt, params)
        return await cur.fetchall() if cur.description else []


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": [],
    }
    return {**base, **over}


def stored(row_content: object) -> StoredContent:
    return StoredContent.model_validate(row_content)


async def new_prd(service: AuthoringService, **draft: Any) -> tuple[UUID, StoredContent, UUID]:
    """A PRD with a live first-draft proposal: (document id, its content, proposal id)."""
    doc = await service.create_document(
        doc_type="prd",
        title="Acme",
        prefix="ACME",
        brief_problem="Orders get lost.",
        brief_proposal="Track every order.",
        actor=operator(),
    )
    proposal = await service.submit_draft(doc.id, payload(**draft), AGENT)
    return doc.id, stored(proposal.content), proposal.id


async def revision_one(service: AuthoringService, **draft: Any) -> tuple[UUID, StoredContent]:
    """A PRD saved as revision 1 with no proposal live."""
    doc_id, content, proposal_id = await new_prd(service, **draft)
    await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=operator())
    return doc_id, content


def question_on_goal() -> dict[str, Any]:
    return {"kind": "question", "rating": "blocking", "section": "goals",
            "item": "G1", "note": "Per week or per month?"}  # fmt: skip


async def states(store: MeridianStore, doc_id: UUID) -> dict[str, tuple[str, str | None]]:
    rows = await query(
        store, "SELECT block_id, kind, state, state_reason FROM {s}.thread WHERE document_id = %s",
        doc_id,
    )  # fmt: skip
    return {f"{r['kind']}@{r['block_id']}": (r["state"], r["state_reason"]) for r in rows}


async def test_save_consumes_the_proposal_with_edits_on_top(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content, proposal_id = await new_prd(service)
    problem = content.narrative["business-problem"][0].block_id
    assert problem is not None
    row = await service.save(
        doc_id,
        base_seq=None,
        proposal_id=proposal_id,
        edits=[BlockEdit(block_id=problem, markdown="Orders get lost in transit.")],
        actor=operator(),
    )

    saved = stored(row.content)
    assert row.seq == 1 and row.saved_by == OP
    assert saved.narrative["business-problem"][0].authored_by == OP
    assert saved.narrative["business-problem"][0].text == "Orders get lost in transit."
    assert saved.narrative["product-description"][0].authored_by == AGENT.as_str()
    assert row.declaration_version == load_declaration().version
    assert row.content_hash == content_hash(saved, load_declaration().normalization)
    proposals = await query(
        meridian_store, "SELECT state, saved_revision_id FROM {s}.proposal WHERE id = %s",
        proposal_id,
    )  # fmt: skip
    assert proposals == [{"state": "saved", "saved_revision_id": row.id}]
    assert await meridian_store.live_proposal(doc_id) is None


async def test_save_refuses_agents_stale_bases_and_empty_pure_saves(service: AuthoringService):
    doc_id, content, proposal_id = await new_prd(service)
    with pytest.raises(ValueError, match="human"):
        await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=AGENT)
    with pytest.raises(StaleBase):
        await service.save(doc_id, base_seq=3, proposal_id=proposal_id, actor=operator())
    await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=operator())
    with pytest.raises(ValueError, match="edit"):
        await service.save(doc_id, base_seq=1, proposal_id=None, actor=operator())
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    with pytest.raises(StaleBase):
        await service.save(
            doc_id, base_seq=None, proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown="x")], actor=operator(),
        )  # fmt: skip


async def test_pure_edit_save_over_the_latest_revision(service: AuthoringService):
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    row = await service.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown="Changed.")], actor=operator(),
    )  # fmt: skip
    assert row.seq == 2
    assert stored(row.content).narrative["business-problem"][0].text == "Changed."


async def test_submit_draft_is_refused_once_a_revision_exists(service: AuthoringService):
    doc_id, _ = await revision_one(service)
    with pytest.raises(ValueError, match="change list"):
        await service.submit_draft(doc_id, payload(), AGENT)


async def test_submit_changes_is_based_on_the_latest_revision_when_nothing_is_live(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content = await revision_one(service)
    latest = await meridian_store.latest_revision(doc_id)
    block = content.narrative["business-problem"][0].block_id
    assert latest is not None and block is not None
    proposal = await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=block, markdown="Better.")], [], AGENT
    )
    assert proposal.base_revision_id == latest.id
    assert stored(proposal.content).narrative["business-problem"][0].text == "Better."


async def test_edit_on_a_block_the_proposal_deleted_names_it(service: AuthoringService):
    narrative = {"business-problem": ["Orders get lost."], "product-description": ["A.", "B."]}
    doc_id, content, proposal_id = await new_prd(service, narrative=narrative)
    revision = await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=operator())
    assert revision.seq == 1
    gone = content.narrative["product-description"][0].block_id
    assert gone is not None
    proposal = await service.submit_changes(doc_id, [DeleteBlock(block_id=gone)], [], AGENT)
    with pytest.raises(ValueError, match=gone):
        await service.save(
            doc_id, base_seq=1, proposal_id=proposal.id,
            edits=[BlockEdit(block_id=gone, markdown="x")], actor=operator(),
        )  # fmt: skip


async def test_edit_touching_identity_is_illegal(service: AuthoringService):
    doc_id, content, proposal_id = await new_prd(service)
    goal = content.structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    for key in ("id", "block_id"):
        fields = {"outcome": "o", "success_metric": "m", key: "GOAL-ACME-009"}
        with pytest.raises(IllegalOp):
            await service.save(
                doc_id, base_seq=None, proposal_id=proposal_id,
                edits=[BlockEdit(block_id=goal, fields=fields)], actor=operator(),
            )  # fmt: skip


async def test_a_blank_edit_is_illegal_and_never_suggests_a_delete(service: AuthoringService):
    """The operator has no delete edit, so the refusal must not point them at one."""
    doc_id, content, proposal_id = await new_prd(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    with pytest.raises(IllegalOp, match="blank") as caught:
        await service.save(
            doc_id, base_seq=None, proposal_id=proposal_id,
            edits=[BlockEdit(block_id=block, markdown=" \n\n ")], actor=operator(),
        )  # fmt: skip
    assert "delete" not in str(caught.value)


async def test_a_human_edit_that_fails_the_checks_is_refused_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content, proposal_id = await new_prd(service)
    persona = content.structured["personas"][0]["block_id"]
    assert isinstance(persona, str)
    with pytest.raises(ChecksFailed) as caught:
        await service.save(
            doc_id,
            base_seq=None,
            proposal_id=proposal_id,
            edits=[BlockEdit(block_id=persona, fields={"name": "Clerk"})],
            actor=operator(),
        )
    assert caught.value.findings
    assert await meridian_store.latest_revision(doc_id) is None
    assert await meridian_store.live_proposal(doc_id) is not None


async def test_comment_anywhere_and_reply(service: AuthoringService, meridian_store: MeridianStore):
    doc_id, content, _ = await new_prd(service)
    header = content.document_header
    thread = await service.comment(doc_id, header, "Who owns this?", operator())
    assert (thread.kind, thread.severity, thread.state) == ("comment", None, "open")
    assert thread.block_id == header
    section = content.section_headers["goals"]
    await service.comment(doc_id, section, "Too vague.", operator())
    with pytest.raises(ValueError, match="nope"):
        await service.comment(doc_id, "nope", "x", operator())
    reply = await service.reply(thread.id, "Me.", AGENT)
    assert (reply.thread_id, reply.author) == (thread.id, AGENT.as_str())
    with pytest.raises(ThreadNotFound):
        await service.reply(UUID(int=1), "x", AGENT)
    first = await query(
        meridian_store, "SELECT body FROM {s}.thread_message WHERE thread_id = %s ORDER BY created_at",
        thread.id,
    )  # fmt: skip
    assert [r["body"] for r in first] == ["Who owns this?", "Me."]


async def test_question_cannot_be_accepted_is_answered_by_an_edit_and_can_be_deferred(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content, proposal_id = await new_prd(service, review_items=[question_on_goal()])
    goal = content.structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    (question,) = await meridian_store.open_threads(doc_id)
    with pytest.raises(ValueError, match="question"):
        await service.accept_item(question.id, operator())
    row = await service.save(
        doc_id,
        base_seq=None,
        proposal_id=proposal_id,
        edits=[BlockEdit(block_id=goal, fields={"outcome": "No lost orders",
                                                 "success_metric": "0 per month"})],
        actor=operator(),
    )  # fmt: skip
    assert (await states(meridian_store, doc_id))[f"question@{goal}"] == (
        "answered",
        "answered in revision 1",
    )
    decided = await query(
        meridian_store, "SELECT decided_on_revision FROM {s}.thread WHERE id = %s", question.id
    )
    assert decided == [{"decided_on_revision": row.id}]


async def test_defer_takes_a_blocking_question_out_of_the_open_set(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, _ = await new_prd(service, review_items=[question_on_goal()])
    (question,) = await meridian_store.open_threads(doc_id)
    with pytest.raises(ValueError, match="reason"):
        await service.defer_item(question.id, " ", operator())
    await service.defer_item(question.id, "Decide after the pilot.", operator())
    assert await meridian_store.open_threads(doc_id) == []
    with pytest.raises(ValueError, match="open"):
        await service.defer_item(question.id, "again", operator())


async def test_accept_reject_and_close_comment(
    service: AuthoringService, meridian_store: MeridianStore
):
    items = [
        {"kind": "recommendation", "rating": "blocking", "section": "goals",
         "item": "G1", "note": "Add a target date."},
        {"kind": "assumption", "rating": "advisory", "section": "goals",
         "item": None, "note": "Weekly."},
    ]  # fmt: skip
    doc_id, content, _ = await new_prd(service, review_items=items)
    comment = await service.comment(doc_id, content.document_header, "Note.", operator())
    by_kind = {t.kind: t for t in await meridian_store.open_threads(doc_id)}
    rec, assumption = by_kind["recommendation"], by_kind["assumption"]

    with pytest.raises(ValueError, match="close_comment"):
        await service.accept_item(comment.id, operator())
    with pytest.raises(ValueError, match="comment"):
        await service.close_comment(rec.id, operator())
    with pytest.raises(ValueError, match="human"):
        await service.accept_item(rec.id, AGENT)
    with pytest.raises(ValueError, match="reason"):
        await service.reject_item(assumption.id, "", operator())

    await service.accept_item(rec.id, operator())
    await service.reject_item(assumption.id, "Not true.", operator())
    await service.close_comment(comment.id, operator())
    got = {
        r["kind"]: (r["state"], r["state_reason"])
        for r in await query(
            meridian_store,
            "SELECT kind, state, state_reason FROM {s}.thread WHERE document_id = %s",
            doc_id,
        )
    }
    assert got == {
        "recommendation": ("accepted", f"accepted by {OP}"),
        "assumption": ("rejected", "Not true."),
        "comment": ("addressed", f"closed by {OP}"),
    }
    with pytest.raises(ValueError, match="open"):
        await service.accept_item(rec.id, operator())


async def test_addresses_on_a_saved_proposal_closes_the_comment_as_addressed(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    cited = await service.comment(doc_id, block, "Be specific.", operator())
    uncited = await service.comment(doc_id, block, "Also nice.", operator())
    proposal = await service.submit_changes(
        doc_id,
        [ReplaceBlock(block_id=block, markdown="Orders get lost in transit.",
                      addresses=(str(cited.id),))],
        [],
        AGENT,
    )  # fmt: skip
    row = await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    got = {
        r["id"]: (r["state"], r["state_reason"], r["decided_on_revision"])
        for r in await query(
            meridian_store,
            "SELECT id, state, state_reason, decided_on_revision FROM {s}.thread"
            " WHERE document_id = %s",
            doc_id,
        )
    }
    assert got[cited.id] == ("addressed", "addressed in revision 2", row.id)
    assert got[uncited.id][0] == "open"  # a comment closes only by citation or by hand


async def test_blank_line_edit_splits_and_the_first_part_keeps_id_and_open_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    comment = await service.comment(doc_id, block, "Hm.", operator())
    question = await meridian_store.open_threads(doc_id)
    assert [t.id for t in question] == [comment.id]
    row = await service.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown="Orders get lost.\n\nAnd late.")],
        actor=operator(),
    )  # fmt: skip
    blocks = stored(row.content).narrative["business-problem"]
    assert [b.text for b in blocks] == ["Orders get lost.", "And late."]
    assert blocks[0].block_id == block
    assert blocks[1].block_id not in (None, block)
    assert blocks[1].authored_by == OP
    assert [t.id for t in await meridian_store.open_threads(doc_id)] == [comment.id]


async def test_agent_changes_do_not_close_the_items_raised_on_that_proposal(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, proposal_id = await new_prd(service, review_items=[question_on_goal()])
    await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=operator())
    assert len(await meridian_store.open_threads(doc_id)) == 1


async def test_a_deleted_block_withdraws_its_open_threads_into_history(
    service: AuthoringService, meridian_store: MeridianStore
):
    goals = [
        {"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"},
        {"label": "G2", "outcome": "Fast", "success_metric": "1 day"},
    ]
    structured = {"personas": [{"name": "Clerk", "description": "Packs."}], "goals": goals}
    doc_id, content = await revision_one(
        service, structured=structured, review_items=[question_on_goal()]
    )
    goal = content.structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    comment = await service.comment(doc_id, goal, "Drop this?", operator())
    proposal = await service.submit_changes(doc_id, [DeleteBlock(block_id=goal)], [], AGENT)
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    got = await states(meridian_store, doc_id)
    assert got[f"question@{goal}"] == ("withdrawn", "block deleted in revision 2")
    assert got[f"comment@{goal}"] == ("withdrawn", "block deleted in revision 2")
    assert comment.state == "open"


async def _goal_with_recommendation(service: AuthoringService) -> tuple[UUID, str, UUID]:
    item = {"kind": "recommendation", "rating": "blocking", "section": "goals",
            "item": "G1", "note": "Add a date."}  # fmt: skip
    doc_id, content, proposal_id = await new_prd(service, review_items=[item])
    goal = content.structured["goals"][0]["block_id"]
    assert isinstance(goal, str)
    return doc_id, goal, proposal_id


async def test_an_emphasis_only_edit_leaves_the_item_open(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, goal, proposal_id = await _goal_with_recommendation(service)
    fields = {"outcome": "**No lost orders**", "success_metric": "0 per week"}
    await service.save(
        doc_id, base_seq=None, proposal_id=proposal_id,
        edits=[BlockEdit(block_id=goal, fields=fields)], actor=operator(),
    )  # fmt: skip
    assert (await states(meridian_store, doc_id))[f"recommendation@{goal}"][0] == "open"


async def test_a_real_edit_closes_a_non_question_item_as_edited(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, goal, proposal_id = await _goal_with_recommendation(service)
    fields = {"outcome": "No lost orders by Q3", "success_metric": "0 per week"}
    await service.save(
        doc_id, base_seq=None, proposal_id=proposal_id,
        edits=[BlockEdit(block_id=goal, fields=fields)], actor=operator(),
    )  # fmt: skip
    assert (await states(meridian_store, doc_id))[f"recommendation@{goal}"] == (
        "edited",
        "edited in revision 1",
    )


async def test_settling_a_closed_thread_fails_and_leaves_it_untouched(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, goal, _ = await _goal_with_recommendation(service)
    (thread,) = await meridian_store.open_threads(doc_id)
    await service.accept_item(thread.id, operator())
    with pytest.raises(ValueError, match="not open"):
        await meridian_store.set_thread_state(thread.id, "rejected", "late", None)
    assert (await states(meridian_store, doc_id))[f"recommendation@{goal}"] == (
        "accepted",
        f"accepted by {OP}",
    )


async def test_a_save_while_a_proposal_is_live_must_name_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """DEC-0012's lock: while a proposal is live the document is locked to independent
    edits. A save names what it saves, so an operator saving their own edit can never
    attest agent content that arrived after they last looked."""
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    proposal = await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=block, markdown="Agent text.")], [], AGENT
    )
    mine = BlockEdit(block_id=block, markdown="My own text.")
    with pytest.raises(ProposalPending):
        await service.save(doc_id, base_seq=1, proposal_id=None, actor=operator())
    with pytest.raises(ProposalPending):
        await service.save(doc_id, base_seq=1, proposal_id=None, edits=[mine], actor=operator())
    with pytest.raises(ProposalNotLive):
        await service.save(doc_id, base_seq=1, proposal_id=uuid4(), actor=operator())
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None and latest.seq == 1
    assert await meridian_store.live_proposal(doc_id) is not None

    row = await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    assert stored(row.content).narrative["business-problem"][0].text == "Agent text."
    with pytest.raises(ProposalNotLive):  # consumed: naming it again names nothing live
        await service.save(
            doc_id, base_seq=2, proposal_id=proposal.id, edits=[mine], actor=operator()
        )


async def test_a_proposal_landing_mid_save_still_locks_a_pure_save(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """The lock is never raced: a proposal arriving between the pure save's reads and its
    transaction is caught under the document lock, so the save cannot commit over it and
    leave a live proposal based on a stale revision."""
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    real = meridian_store.save_revision

    async def propose_first(*args: Any) -> Any:
        await service.submit_changes(
            doc_id, [ReplaceBlock(block_id=block, markdown="Sneaky.")], [], AGENT
        )
        return await real(*args)

    monkeypatch.setattr(meridian_store, "save_revision", propose_first)
    with pytest.raises(ProposalPending):
        await service.save(
            doc_id, base_seq=1, proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown="Mine.")], actor=operator(),
        )  # fmt: skip
    latest = await meridian_store.latest_revision(doc_id)
    live = await meridian_store.live_proposal(doc_id)
    assert latest is not None and latest.seq == 1
    assert live is not None and live.base_revision_id == latest.id


async def test_a_comment_records_where_it_was_raised(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Threads record where they were raised (spec §3), and that is only knowable when
    the thread is written: a block the live proposal holds was commented on the
    proposal, a block only the latest revision holds on that revision."""
    doc_id, content = await revision_one(service)
    latest = await meridian_store.latest_revision(doc_id)
    problem = content.narrative["business-problem"][0].block_id
    product = content.narrative["product-description"][0].block_id
    assert latest is not None and problem is not None and product is not None
    on_revision = await service.comment(doc_id, problem, "Before any proposal.", operator())
    assert (on_revision.raised_on_proposal, on_revision.raised_on_revision) == (None, latest.id)

    proposal = await service.submit_changes(
        doc_id,
        [DeleteBlock(block_id=product),
         InsertAfter(section_id="product-description", markdown="A new tracker.")],
        [], AGENT,
    )  # fmt: skip
    added = stored(proposal.content).narrative["product-description"][0].block_id
    assert added is not None
    for block in (added, problem):  # new in the proposal, and carried into it
        thread = await service.comment(doc_id, block, "On the proposal.", operator())
        assert (thread.raised_on_proposal, thread.raised_on_revision) == (proposal.id, None)
    gone = await service.comment(doc_id, product, "Only the revision has this.", operator())
    assert (gone.raised_on_proposal, gone.raised_on_revision) == (None, latest.id)


async def test_an_agent_may_comment_but_never_settles(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Spec §7: agents propose, comment and raise items, and nothing else."""
    doc_id, content, _ = await new_prd(service)
    thread = await service.comment(doc_id, content.document_header, "Scope?", AGENT)
    [message] = await query(
        meridian_store, "SELECT author FROM {s}.thread_message WHERE thread_id = %s", thread.id
    )
    assert message["author"] == AGENT.as_str()
    with pytest.raises(ValueError, match="human"):
        await service.close_comment(thread.id, AGENT)


async def test_a_comment_and_its_message_land_together(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """A failure writing the message must not leave an open comment that says nothing."""
    doc_id, content, _ = await new_prd(service)

    async def boom(*_: Any) -> Any:
        raise RuntimeError("the message write failed")

    monkeypatch.setattr(meridian_store, "_insert_message", boom)
    with pytest.raises(RuntimeError, match="message write"):
        await service.comment(doc_id, content.document_header, "Scope?", AGENT)
    assert await meridian_store.threads(doc_id) == []


async def test_a_human_act_needs_a_named_human(
    service: AuthoringService, meridian_store: MeridianStore
):
    """`human:` with no name is no one; the service says so instead of leaving it to the
    schema's CHECK as a raw driver error."""
    nobody = Actor("human", "")
    doc_id, _, proposal_id = await new_prd(service)
    with pytest.raises(ValueError, match="names no one"):
        await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=nobody)
    with pytest.raises(ValueError, match="names no one"):
        await service.reject_proposal(doc_id, "No.", nobody)
    assert await meridian_store.latest_revision(doc_id) is None
    assert await meridian_store.live_proposal(doc_id) is not None


def review_item(**over: Any) -> ReviewItem:
    base: dict[str, Any] = {"kind": "question", "rating": "blocking", "section": "goals",
                            "item": "GOAL-ACME-001", "note": "Which week?"}  # fmt: skip
    return ReviewItem.model_validate({**base, **over})


async def test_raise_items_on_the_live_proposal_and_on_the_latest_revision(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Review mode (piece 4): items raised without a content change, anchored and
    checked like a submission's, recording where they were raised."""
    doc_id, content, proposal_id = await new_prd(service)
    goal = content.structured["goals"][0]["block_id"]
    [on_proposal] = await service.raise_items(doc_id, [review_item()], AGENT)
    assert (on_proposal.block_id, on_proposal.kind, on_proposal.severity) == (
        goal, "question", "blocking",
    )  # fmt: skip
    assert (on_proposal.raised_on_proposal, on_proposal.raised_on_revision) == (proposal_id, None)
    [body] = await query(
        meridian_store, "SELECT body, author FROM {s}.thread_message WHERE thread_id = %s",
        on_proposal.id,
    )  # fmt: skip
    assert body == {"body": "Which week?", "author": AGENT.as_str()}

    await service.save(doc_id, base_seq=None, proposal_id=proposal_id, actor=operator())
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    [on_revision] = await service.raise_items(
        doc_id, [review_item(kind="assumption", rating="advisory", item=None)], AGENT
    )
    assert on_revision.block_id == content.section_headers["goals"]
    assert (on_revision.raised_on_proposal, on_revision.raised_on_revision) == (None, latest.id)


async def test_raise_items_refuses_what_a_submission_would(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    with pytest.raises(ValueError, match="no content"):
        await service.raise_items(doc.id, [review_item()], AGENT)
    doc_id, _, _ = await new_prd(service)
    with pytest.raises(ValueError, match="no review items"):
        await service.raise_items(doc_id, [], AGENT)
    with pytest.raises(ChecksFailed):
        await service.raise_items(doc_id, [review_item(kind="hunch")], AGENT)
    with pytest.raises(ChecksFailed):
        await service.raise_items(doc_id, [review_item(item="GOAL-ACME-404")], AGENT)
    with pytest.raises(ChecksFailed) as caught:  # an agent's CRLF: something to repair
        await service.raise_items(doc_id, [review_item(note="Which\r\nweek?")], AGENT)
    [finding] = caught.value.findings
    assert (finding.code, finding.section, finding.item, finding.field) == (
        "door-control",
        "goals",
        "GOAL-ACME-001",
        "note",
    )
    assert await meridian_store.open_threads(doc_id) == []


@pytest.mark.parametrize(
    ("markdown", "code"),
    [
        ("# My heading", "door-forgery"),
        ("x\n<!-- mdid:abc -->", "door-forgery"),
        ("Mine\n---", "door-forgery"),
        ("Mine\n<pre>", "door-forgery"),
        ("Lost\x00.", "door-control"),
        (" __x" * 40 + "x__ " * 40, "door-nesting"),
    ],
)
async def test_an_operator_edit_obeys_the_door_rules_too(
    service: AuthoringService, meridian_store: MeridianStore, markdown: str, code: str
):
    """The operator sees the door's refusals exactly as the agent's repair loop does."""
    doc_id, content = await revision_one(service)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    with pytest.raises(ChecksFailed) as caught:
        await service.save(
            doc_id, base_seq=1, proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown=markdown)], actor=operator(),
        )  # fmt: skip
    assert {f.code for f in caught.value.findings} == {code}
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None and latest.seq == 1


async def test_a_settle_racing_a_save_does_not_fail_the_save(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """The edit would close the item as `edited`, but the operator rejects it between the
    save's close computation and its transaction: the save lands and the rejection
    stands."""
    doc_id, goal, proposal_id = await _goal_with_recommendation(service)
    (thread,) = await meridian_store.open_threads(doc_id)
    real = meridian_store.save_revision

    async def settle_first(*args: Any) -> Any:
        await service.reject_item(thread.id, "Settled concurrently.", operator())
        return await real(*args)

    monkeypatch.setattr(meridian_store, "save_revision", settle_first)
    fields = {"outcome": "No lost orders by Q3", "success_metric": "0 per week"}
    row = await service.save(
        doc_id, base_seq=None, proposal_id=proposal_id,
        edits=[BlockEdit(block_id=goal, fields=fields)], actor=operator(),
    )  # fmt: skip
    assert row.seq == 1
    assert (await states(meridian_store, doc_id))[f"recommendation@{goal}"] == (
        "rejected",
        "Settled concurrently.",
    )


async def test_a_blocking_item_survives_delete_and_reinsert_of_the_same_content(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The gate bypass: deleting a block and reinserting identical content used to
    withdraw its items, so ratification passed with no human settling them. The thread
    follows the content to its successor block instead, and still blocks."""
    doc_id, content = await revision_one(service, review_items=[question_on_goal()])
    goal = content.structured["goals"][0]
    same = {k: v for k, v in goal.items() if k not in ("block_id", "authored_by")}
    proposal = await service.submit_changes(
        doc_id,
        [DeleteBlock(block_id=str(goal["block_id"])),
         InsertAfter(section_id="goals", fields=same)],
        [], AGENT,
    )  # fmt: skip
    successor = stored(proposal.content).structured["goals"][0]["block_id"]
    assert successor != goal["block_id"]
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    (question,) = await meridian_store.open_threads(doc_id)
    assert (question.kind, question.block_id) == ("question", successor)
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=Actor("engine", "meridian"))
    with pytest.raises(RatificationRefused, match="blocking"):
        await service.ratify(doc_id, revision_seq=2, actor=operator())


async def test_a_redraft_of_the_same_content_keeps_the_items_on_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Superseding with a full redraft mints fresh ids for everything: items on content
    the redraft carries unchanged follow it rather than being withdrawn."""
    doc_id, _, _ = await new_prd(service, review_items=[question_on_goal()])
    second = await service.submit_draft(doc_id, payload(), AGENT)
    goal = stored(second.content).structured["goals"][0]["block_id"]
    (question,) = await meridian_store.open_threads(doc_id)
    assert question.block_id == goal


async def test_a_thread_never_jumps_to_a_block_that_already_said_the_same(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Two sections both read "TBD.": replacing one by deleting it must withdraw its
    comment, not move it onto the other section's untouched placeholder."""
    narrative = {"business-problem": ["TBD."], "product-description": ["TBD."]}
    doc_id, content = await revision_one(service, narrative=narrative)
    problem = content.narrative["business-problem"][0].block_id
    product = content.narrative["product-description"][0].block_id
    assert problem is not None and product is not None
    thread = await service.comment(doc_id, product, "Who owns this?", operator())
    proposal = await service.submit_changes(
        doc_id,
        [InsertAfter(section_id="product-description", after=product,
                     markdown="A real description."),
         DeleteBlock(block_id=product)],
        [], AGENT,
    )  # fmt: skip
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    moved = await meridian_store.get_thread(thread.id)
    assert moved is not None
    assert (moved.block_id, moved.state) == (product, "withdrawn")


async def test_a_reanchored_thread_records_where_it_came_from(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The move rewrites the thread's anchor, so the engine notes the old and new block
    ids on the thread: the original anchor is never lost."""
    doc_id, content = await revision_one(service, review_items=[question_on_goal()])
    goal = content.structured["goals"][0]
    same = {k: v for k, v in goal.items() if k not in ("block_id", "authored_by")}
    proposal = await service.submit_changes(
        doc_id,
        [DeleteBlock(block_id=str(goal["block_id"])),
         InsertAfter(section_id="goals", fields=same)],
        [], AGENT,
    )  # fmt: skip
    successor = stored(proposal.content).structured["goals"][0]["block_id"]
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    (question,) = await meridian_store.open_threads(doc_id)
    rows = await query(
        meridian_store,
        "SELECT body, author FROM {s}.thread_message WHERE thread_id = %s ORDER BY created_at",
        question.id,
    )
    assert [r["author"] for r in rows] == [AGENT.as_str(), "engine:meridian"]
    assert str(goal["block_id"]) in rows[1]["body"] and str(successor) in rows[1]["body"]


async def test_raise_items_stores_the_class_of_a_finding(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, _ = await new_prd(service)
    finding = review_item(kind="finding", rating="blocking", item=None, **{"class": "conflict"})
    [thread] = await service.raise_items(doc_id, [finding], AGENT)
    assert thread.class_ == "conflict"


async def test_set_explanations_writes_each_threads_explanation_and_leaves_the_others(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The explanation is a column, not a message: answer runs read only the messages."""
    doc_id, content, _ = await new_prd(service)
    first = await service.comment(doc_id, content.document_header, "Who owns this?", operator())
    other = await service.comment(doc_id, content.document_header, "Why now?", operator())
    explanation = {"background": "B.", "plain": "P.", "says": [{"id": None, "quote": "Q"}],
                   "absent": None, "effect": "E."}  # fmt: skip

    await meridian_store.set_explanations([(first.id, explanation)])

    got = {t.id: t.explanation for t in await service.threads(doc_id)}
    assert got == {first.id: explanation, other.id: None}
    assert [m.body for m in await service.thread_messages(doc_id)] == ["Who owns this?", "Why now?"]


async def test_a_thread_keeps_its_example(meridian_store: MeridianStore) -> None:
    doc = (await meridian_store.create_document(prd())).id
    example = {"requirement": "REQ-LIB-007", "read": {"b1": "h"}}
    rows = await meridian_store.insert_threads(
        [
            NewThread(uuid4(), doc, "b1", "question", "blocking", "example", example=example),
            NewThread(uuid4(), doc, "b2", "question", "blocking"),
        ]
    )
    assert [r.example for r in rows] == [example, None]
    found = await meridian_store.get_thread(rows[0].id)
    assert found is not None
    assert found.example == example


@pytest.mark.fresh_schema
async def test_migration_0061_adds_the_example_column_and_rolls_back(
    meridian_store: MeridianStore,
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0061-examples")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def columns() -> int:
        return len(
            await query(
                meridian_store,
                "SELECT 1 FROM information_schema.columns WHERE table_schema = %s"
                " AND table_name = 'thread' AND column_name = 'example'",
                meridian_store.schema_name,
            )
        )

    await meridian_store.create_document(prd())  # opens the pool
    assert await columns() == 1
    await asyncio.to_thread(run, "rollback")
    assert await columns() == 0
    await asyncio.to_thread(run, "apply")
    assert await columns() == 1
