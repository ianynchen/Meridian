"""Ratification, the outbox payload and the reads against the real scratch store
(document-storage §2, §6, §7)."""

import inspect
from dataclasses import fields
from typing import Any
from uuid import UUID

import pytest
from binnacle_core import Actor
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.authoring.render import render_markdown
from meridian.application.authoring.service import ChecksFailed, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import (
    RatificationRow,
    ReviewAlreadyComplete,
    ReviewRequestNotFound,
)
from meridian.domain.authoring import (
    DeleteBlock,
    InsertAfter,
    MarkersTooDeep,
    ReplaceBlock,
    StoredContent,
    canonical_form,
    content_hash,
    renormalized,
)
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")
ENGINE = Actor("engine", "meridian")
DECL = load_declaration()


async def query(store: MeridianStore, template: str, *params: object) -> list[dict[str, Any]]:
    async with store._pool.connection() as conn:
        stmt = sql.SQL(template).format(s=sql.Identifier(store.schema_name))
        cur = await conn.execute(stmt, params)
        return await cur.fetchall() if cur.description else []


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


def payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "narrative": {
            "business-problem": ["Orders get **lost**."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": items,
    }


def blocking() -> dict[str, Any]:
    return {"kind": "question", "rating": "blocking", "section": "goals",
            "item": "G1", "note": "Per week or per month?"}  # fmt: skip


def recommendation() -> dict[str, Any]:
    return {"kind": "recommendation", "rating": "blocking", "section": "goals",
            "item": "G1", "note": "Add a target date."}  # fmt: skip


async def revision_one(
    service: AuthoringService, items: list[dict[str, Any]] | None = None
) -> UUID:
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload(items or []), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await reviewed(service, doc.id)
    return doc.id


async def reviewed(service: AuthoringService, doc_id: UUID) -> None:
    """Complete every open review request, as Meridian does when the agent's review of the
    request returns complete (spec §6)."""
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=ENGINE)


async def test_ratify_writes_row_and_exact_outbox_payload(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    rev = await meridian_store.latest_revision(doc_id)
    assert rev is not None
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert (row.revision_id, row.content_hash) == (rev.id, rev.content_hash)
    assert row.ratified_by == operator().as_str()
    assert row.items_snapshot == []
    assert (await meridian_store.get_document(doc_id)).state == "ratified"  # type: ignore[union-attr]

    stored = StoredContent.model_validate(rev.content)
    [out] = await query(meridian_store, "SELECT * FROM {s}.outbox WHERE document_id = %s", doc_id)
    assert out["event_kind"] == "document_ratified"
    assert out["occurred_at"] == row.ratified_at
    assert out["payload"] == {
        "payload_version": 1,
        "markdown": render_markdown(DECL, "Acme", stored, layer="normalized"),
        "content": canonical_form(stored, DECL.normalization),
        "content_hash": rev.content_hash,
        "declaration_version": rev.declaration_version,
    }
    assert "**" not in out["payload"]["markdown"]


async def test_human_only_and_unknown_document(service: AuthoringService):
    doc_id = await revision_one(service)
    with pytest.raises(ValueError, match="human"):
        await service.ratify(doc_id, revision_seq=1, actor=AGENT)


async def test_open_blocking_item_refuses_and_deferred_one_does_not(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service, [blocking()])
    with pytest.raises(RatificationRefused, match="blocking") as err:
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert "Per week" not in err.value.reason  # lists the item, not the body
    assert await meridian_store.ratifications(doc_id) == []
    (thread,) = await meridian_store.open_threads(doc_id)
    await service.defer_item(thread.id, "Decide after the pilot.", operator())
    await reviewed(service, doc_id)  # the review the deferral requested (DEC-0019)
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert row.items_snapshot == [
        {"id": str(thread.id), "kind": "question", "severity": "blocking",
         "state": "deferred", "block_id": thread.block_id,
         "state_reason": "Decide after the pilot.", "reopened_reason": None,
         "replies": ["Per week or per month?"]}
    ]  # fmt: skip


async def test_open_blocking_items_refuse_until_closed(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A blocking item gates until it is closed: there is no acknowledgement (FR-1.6)."""
    doc_id = await revision_one(service, [recommendation(), recommendation(), blocking()])
    with pytest.raises(RatificationRefused, match="3 blocking items open"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    threads = await meridian_store.open_threads(doc_id)
    [question] = [t for t in threads if t.kind == "question"]
    first, second = [t for t in threads if t.kind == "recommendation"]
    await service.defer_item(question.id, "Decide after the pilot.", operator())
    await reviewed(service, doc_id)  # the review the deferral requested (DEC-0019)
    with pytest.raises(RatificationRefused, match="2 blocking items open") as err:
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert "target date" not in err.value.reason
    await service.accept_item(first.id, operator())
    with pytest.raises(RatificationRefused, match="1 blocking item open"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    await service.reject_item(second.id, "Dates are set elsewhere.", operator())
    await reviewed(service, doc_id)  # the agent's one response to the rejection
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    states = {i["id"]: i["state"] for i in row.items_snapshot}
    assert states == {
        str(first.id): "accepted", str(second.id): "rejected", str(question.id): "deferred"
    }  # fmt: skip


async def test_a_major_item_is_refused_at_raise_under_v15(service: AuthoringService):
    """v15 has two ratings (design-evidence §2a): `major` is not one of them."""
    with pytest.raises(ChecksFailed) as err:
        await revision_one(service, [{**recommendation(), "rating": "major"}])
    assert "review-rating-unknown" in {f.code for f in err.value.findings}


async def test_an_open_advisory_item_does_not_gate(service: AuthoringService):
    advisory = {**recommendation(), "rating": "advisory"}
    doc_id = await revision_one(service, [advisory])
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert [i["state"] for i in row.items_snapshot] == ["open"]


@pytest.mark.parametrize("version", [1, 2])
async def test_a_major_of_an_older_declaration_is_stored_blocking_and_gates(
    meridian_store: MeridianStore, version: int
):
    """v1 and v2 still declare `major`. A `major` raised under them is stored `blocking`
    (migration 0014 removed `major` from the thread CHECK) and gates like one."""
    service = AuthoringService(meridian_store, load_declaration(version))
    doc_id = await revision_one(
        service,
        [{**recommendation(), "rating": "major"}, {**recommendation(), "rating": "advisory"}],
    )
    rev = await meridian_store.latest_revision(doc_id)
    assert rev is not None and rev.declaration_version == version
    with pytest.raises(RatificationRefused, match="^1 blocking item open"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    [gating] = [t for t in await meridian_store.open_threads(doc_id) if t.severity == "blocking"]
    await service.accept_item(gating.id, operator())
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert {i["severity"]: i["state"] for i in row.items_snapshot} == {
        "blocking": "accepted", "advisory": "open"
    }  # fmt: skip


@pytest.mark.parametrize(("version", "struck_is_a_change"), [(2, False), (3, True)])
async def test_striking_a_block_out_changes_the_hash_only_under_v3(
    meridian_store: MeridianStore, version: int, struck_is_a_change: bool
):
    """Owner ruling (2026-11-15): from v3 a struck-out requirement is a change. A v2
    revision keeps v2's rules, and its ratification attests the hash under them."""
    service = AuthoringService(meridian_store, load_declaration(version))
    doc_id = await revision_one(service)
    block = await first_block(service, doc_id)
    for seq, markdown in ((1, "MUST encrypt at rest."), (2, "~~MUST encrypt at rest.~~")):
        await service.save(
            doc_id, base_seq=seq, proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown=markdown)], actor=operator(),
        )  # fmt: skip
    plain, struck = [await meridian_store.revision(doc_id, seq) for seq in (2, 3)]
    assert plain is not None and struck is not None
    assert (plain.declaration_version, struck.declaration_version) == (version, version)
    assert (plain.content_hash != struck.content_hash) is struck_is_a_change
    await reviewed(service, doc_id)
    row = await service.ratify(doc_id, revision_seq=3, actor=operator())
    assert row.content_hash == struck.content_hash


STRUCK, PLAIN = "~~MUST encrypt at rest.~~", "MUST encrypt at rest."


async def struck_v2_draft(meridian_store: MeridianStore) -> tuple[UUID, str]:
    """A draft saved under v2 whose business-problem block is struck out (revision 2)."""
    v2 = AuthoringService(meridian_store, load_declaration(2))
    doc_id = await revision_one(v2)
    block = await first_block(v2, doc_id)
    await v2.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown=STRUCK)], actor=operator(),
    )  # fmt: skip
    await reviewed(v2, doc_id)
    return doc_id, block


@pytest.mark.parametrize("via_proposal", [False, True])
async def test_a_save_under_v3_re_derives_a_v2_drafts_text(
    meridian_store: MeridianStore, via_proposal: bool
):
    """A draft moves to the latest declaration at its next save (piece-2 §3): an untouched
    block's frozen v2 text is re-derived from its markdown, so the struck block is struck
    in the v3 revision and its hash is not the plain text's."""
    doc_id, block = await struck_v2_draft(meridian_store)
    v3 = AuthoringService(meridian_store, load_declaration(3))
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    other = StoredContent.model_validate(latest.content).narrative["product-description"][0]
    assert other.block_id is not None
    edit = "A tracker for every order."
    if via_proposal:
        proposal = await v3.submit_changes(
            doc_id, [ReplaceBlock(block_id=other.block_id, markdown=edit)], [], AGENT
        )
        await v3.save(doc_id, base_seq=2, proposal_id=proposal.id, actor=operator())
    else:
        await v3.save(
            doc_id, base_seq=2, proposal_id=None,
            edits=[BlockEdit(block_id=other.block_id, markdown=edit)], actor=operator(),
        )  # fmt: skip
    rev = await meridian_store.revision(doc_id, 3)
    assert rev is not None and rev.declaration_version == 3
    saved = StoredContent.model_validate(rev.content)
    [struck] = saved.narrative["business-problem"]
    assert (struck.block_id, struck.markdown, struck.text) == (block, STRUCK, STRUCK)
    unstruck = struck.model_copy(update={"markdown": PLAIN, "text": PLAIN})
    plain = saved.model_copy(
        update={"narrative": {**saved.narrative, "business-problem": (unstruck,)}}
    )
    rules = load_declaration(3).normalization
    assert rev.content_hash == content_hash(saved, rules) != content_hash(plain, rules)
    await reviewed(v3, doc_id)
    assert (await v3.ratify(doc_id, revision_seq=3, actor=operator())).content_hash == (
        rev.content_hash
    )


async def test_a_comment_follows_a_struck_v2_block_reinserted_under_v3(
    meridian_store: MeridianStore,
):
    """Carry-forward compares the v2 revision's blocks under v3's rules too: a struck
    block deleted and reinserted unchanged is a move, not a deletion."""
    doc_id, block = await struck_v2_draft(meridian_store)
    v3 = AuthoringService(meridian_store, load_declaration(3))
    comment = await v3.comment(doc_id, block, "Still needed?", operator())
    proposal = await v3.submit_changes(
        doc_id,
        [DeleteBlock(block_id=block), InsertAfter(section_id="business-problem", markdown=STRUCK)],
        [],
        AGENT,
    )
    await v3.save(doc_id, base_seq=2, proposal_id=proposal.id, actor=operator())
    [thread] = [t for t in await meridian_store.open_threads(doc_id) if t.id == comment.id]
    rev = await meridian_store.revision(doc_id, 3)
    assert rev is not None
    [reinserted] = StoredContent.model_validate(rev.content).narrative["business-problem"]
    assert thread.block_id == reinserted.block_id != block


async def test_a_thread_follows_a_struck_v2_proposal_block_reinserted_under_v3(
    meridian_store: MeridianStore,
):
    """A live proposal from before v3 holds a struck block no revision has; the v3
    proposal that supersedes it deletes and reinserts that block unchanged. Its thread
    moves to the reinserted block, not withdrawn: both sides compare under v3's rules."""
    v2 = AuthoringService(meridian_store, load_declaration(2))
    doc_id = await revision_one(v2)
    live = await v2.submit_changes(
        doc_id, [InsertAfter(section_id="business-problem", markdown=STRUCK)], [], AGENT
    )
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    kept = StoredContent.model_validate(latest.content).block_ids()
    [block] = [
        b.block_id
        for b in StoredContent.model_validate(live.content).narrative["business-problem"]
        if b.block_id not in kept
    ]
    assert block is not None
    comment = await v2.comment(doc_id, block, "Still needed?", operator())
    v3 = AuthoringService(meridian_store, load_declaration(3))
    successor = await v3.submit_changes(
        doc_id,
        [DeleteBlock(block_id=block), InsertAfter(section_id="business-problem", markdown=STRUCK)],
        [],
        AGENT,
    )
    [reinserted] = [
        b.block_id
        for b in StoredContent.model_validate(successor.content).narrative["business-problem"]
        if b.block_id not in kept
    ]
    [thread] = [t for t in await meridian_store.open_threads(doc_id) if t.id == comment.id]
    assert thread.block_id == reinserted != block


async def test_the_proposal_diff_shows_what_its_save_will_freeze(
    meridian_store: MeridianStore,
):
    """A v2 revision with a struck block and a struck field; a v3 proposal edits another
    block. The proposal's diff names the struck block and field as changed, because the
    save re-derives them under v3; the revision diff after the save, which reads the v2
    revision under v2's rules, says the same, and the hash moves with them."""
    doc_id, block = await struck_v2_draft(meridian_store)
    v2 = AuthoringService(meridian_store, load_declaration(2))
    rev2 = await meridian_store.latest_revision(doc_id)
    assert rev2 is not None
    content = StoredContent.model_validate(rev2.content)
    goal = str(content.structured["goals"][0]["block_id"])
    fields = {"outcome": "~~No lost orders~~", "success_metric": "0 per week"}
    await v2.save(
        doc_id, base_seq=2, proposal_id=None,
        edits=[BlockEdit(block_id=goal, fields=fields)], actor=operator(),
    )  # fmt: skip
    other = content.narrative["product-description"][0].block_id
    assert other is not None
    v3 = AuthoringService(meridian_store, load_declaration(3))
    proposal = await v3.submit_changes(
        doc_id, [ReplaceBlock(block_id=other, markdown="A tracker for every order.")], [], AGENT
    )
    expected = {(block, "text_changed"), (goal, "text_changed"), (other, "text_changed")}
    assert {(c.block_id, c.kind) for c in await v3.diff_view(doc_id)} == expected
    await v3.save(doc_id, base_seq=3, proposal_id=proposal.id, actor=operator())
    assert {(c.block_id, c.kind) for c in await v3.diff_view(doc_id, against_seq=3)} == expected
    rev3, rev4 = [await meridian_store.revision(doc_id, seq) for seq in (3, 4)]
    assert rev3 is not None and rev4 is not None
    assert rev3.content_hash != rev4.content_hash


def refusing_on_call(n: int) -> Any:
    """`renormalized`, refusing on its `n`th call as the normalizer refuses too deep a
    nesting: no real declaration change can provoke it, since v3 strips less than v2."""
    calls = 0

    def fake(content: StoredContent, rules: Any) -> StoredContent:
        nonlocal calls
        calls += 1
        if calls == n:
            raise MarkersTooDeep("37 nested marker runs")
        return renormalized(content, rules)

    return fake


async def test_re_deriving_at_carry_forward_reports_nesting_as_a_finding(
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """Re-deriving the latest revision for carry-forward is guarded like the base is."""
    doc_id, block = await struck_v2_draft(meridian_store)
    v3 = AuthoringService(meridian_store, load_declaration(3))
    monkeypatch.setattr("meridian.application.authoring.service.renormalized", refusing_on_call(2))
    with pytest.raises(ChecksFailed, match="door-nesting"):
        await v3.save(
            doc_id, base_seq=2, proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown="Orders vanish.")], actor=operator(),
        )  # fmt: skip


async def test_re_deriving_a_superseded_proposal_reports_nesting_as_a_finding(
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    v2 = AuthoringService(meridian_store, load_declaration(2))
    doc_id = await revision_one(v2)
    await v2.submit_changes(
        doc_id, [InsertAfter(section_id="business-problem", markdown=STRUCK)], [], AGENT
    )
    v3 = AuthoringService(meridian_store, load_declaration(3))
    monkeypatch.setattr("meridian.application.authoring.service.renormalized", refusing_on_call(1))
    with pytest.raises(ChecksFailed, match="door-nesting"):
        await v3.submit_changes(
            doc_id, [InsertAfter(section_id="business-problem", markdown=PLAIN)], [], AGENT
        )


async def test_the_gate_reads_each_rating_effect_from_the_revisions_declaration(
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch
):
    """One home for the fact: which ratings gate is the declaration's `ratification`
    effect, not a list in the service. A declaration giving `blocking` no effect lets it by."""
    doc_id = await revision_one(service, [recommendation()])
    lenient = DECL.model_copy(
        update={"ratings": tuple(
            r.model_copy(update={"ratification": "none"}) if r.id == "blocking" else r
            for r in DECL.ratings
        )}
    )  # fmt: skip
    monkeypatch.setattr(
        "meridian.application.authoring.service.load_declaration", lambda version: lenient
    )
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert [(i["severity"], i["state"]) for i in row.items_snapshot] == [("blocking", "open")]


async def test_there_is_no_majors_acknowledgement_to_give_or_record(
    meridian_store: MeridianStore,
):
    assert "acknowledge_majors" not in inspect.signature(AuthoringService.ratify).parameters
    assert not {f.name for f in fields(RatificationRow)} & {
        "majors_acknowledged_by", "majors_acknowledged_at"
    }  # fmt: skip
    await meridian_store._pool.open()
    columns = await query(
        meridian_store,
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_schema = %s AND table_name = 'ratification'",
        meridian_store.schema_name,
    )
    assert not [c for c in columns if c["column_name"].startswith("majors_")]


async def test_live_proposal_and_stale_seq_are_refused(service: AuthoringService):
    doc_id = await revision_one(service)
    proposal = await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=await first_block(service, doc_id), markdown="New.")], [],
        AGENT,
    )  # fmt: skip
    with pytest.raises(RatificationRefused, match="A suggestion is waiting"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    with pytest.raises(RatificationRefused, match="stale"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    await reviewed(service, doc_id)
    await service.ratify(doc_id, revision_seq=2, actor=operator())


async def first_block(service: AuthoringService, doc_id: UUID) -> str:
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    block_id = (
        StoredContent.model_validate(view.latest_revision.content)
        .narrative["business-problem"][0]
        .block_id
    )
    assert block_id is not None
    return block_id


async def test_the_store_recheck_backs_up_the_service_gate(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """A proposal appears after the gate read: the adapter's re-check refuses it."""
    doc_id = await revision_one(service)
    block = await first_block(service, doc_id)
    real = meridian_store.live_proposal

    async def gate_sees_none(document_id: UUID) -> None:
        monkeypatch.setattr(meridian_store, "live_proposal", real)
        await service.submit_changes(
            document_id, [ReplaceBlock(block_id=block, markdown="Raced.")], [], AGENT
        )

    monkeypatch.setattr(meridian_store, "live_proposal", gate_sees_none)
    with pytest.raises(RatificationRefused, match="proposal"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []


async def test_ratify_save_reratify_gives_two_rows(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    block = await first_block(service, doc_id)
    first = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert (await meridian_store.get_document(doc_id)).state == "ratified"  # type: ignore[union-attr]
    await service.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown="Orders vanish.")], actor=operator(),
    )  # fmt: skip
    assert (await meridian_store.get_document(doc_id)).state != "ratified"  # type: ignore[union-attr]
    await reviewed(service, doc_id)
    second = await service.ratify(
        doc_id, revision_seq=2, actor=operator(),
        parent_ratification_id=first.id,
    )  # fmt: skip
    assert second.parent_ratification_id == first.id
    assert second.revision_id != first.revision_id
    assert [r.id for r in await meridian_store.ratifications(doc_id)] == [first.id, second.id]
    assert len(await query(meridian_store, "SELECT 1 FROM {s}.outbox")) == 2


async def test_ratify_the_same_content_again_pins_nothing_new(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    first = await service.ratify(doc_id, revision_seq=1, actor=operator())
    second = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert second.id != first.id
    assert second.revision_id == first.revision_id
    assert second.content_hash == first.content_hash
    assert (await meridian_store.get_document(doc_id)).state == "ratified"  # type: ignore[union-attr]
    assert len(await meridian_store.ratifications(doc_id)) == 2


async def test_document_view_shapes(service: AuthoringService):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    empty = await service.document_view(doc.id)
    assert (empty.document.id, empty.latest_revision, empty.live_proposal) == (doc.id, None, None)
    assert empty.open_threads == ()
    proposal = await service.submit_draft(doc.id, payload([recommendation()]), AGENT)
    live = await service.document_view(doc.id)
    assert live.live_proposal is not None and len(live.open_threads) == 1
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    saved = await service.document_view(doc.id)
    assert saved.latest_revision is not None and saved.latest_revision.seq == 1
    assert saved.live_proposal is None and saved.document.state == "draft"
    assert len(saved.open_threads) == 1


async def test_diff_view_proposal_vs_latest_and_revision_vs_revision(service: AuthoringService):
    doc_id = await revision_one(service)
    with pytest.raises(ValueError, match="against_seq"):
        await service.diff_view(doc_id)
    block = await first_block(service, doc_id)
    proposal = await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=block, markdown="Changed.")], [], AGENT
    )  # fmt: skip
    changes = await service.diff_view(doc_id)
    assert [(c.block_id, c.kind) for c in changes] == [(block, "text_changed")]
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    changes = await service.diff_view(doc_id, against_seq=1)
    assert [(c.block_id, c.kind) for c in changes] == [(block, "text_changed")]
    with pytest.raises(ValueError, match="against_seq"):
        await service.diff_view(doc_id)  # nothing live and no revision named
    with pytest.raises(ValueError, match="revision 9"):
        await service.diff_view(doc_id, against_seq=9)


async def test_diff_view_reads_each_revision_under_its_own_declaration(
    meridian_store: MeridianStore,
):
    """Two v2 revisions differing only by strikethrough in a field have no change under
    v2, and a v3 service must not report one."""
    v2 = AuthoringService(meridian_store, load_declaration(2))
    doc_id = await revision_one(v2)
    rev = await meridian_store.latest_revision(doc_id)
    assert rev is not None
    goal = StoredContent.model_validate(rev.content).structured["goals"][0]
    fields = {"outcome": "~~No lost orders~~", "success_metric": "0 per week"}
    await v2.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=str(goal["block_id"]), fields=fields)], actor=operator(),
    )  # fmt: skip
    v3 = AuthoringService(meridian_store, load_declaration(3))
    assert await v2.diff_view(doc_id, against_seq=1) == ()
    assert await v3.diff_view(doc_id, against_seq=1) == ()


async def test_a_tampered_revision_hash_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    await query(meridian_store, "UPDATE {s}.revision SET content_hash = 'x'")
    with pytest.raises(RatificationRefused, match="stored hash"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []


async def test_ratify_reads_the_revision_under_its_own_declaration_version(
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch
):
    doc_id = await revision_one(service)
    seen: list[int | None] = []

    def spy(version: int | None = None):  # type: ignore[no-untyped-def]
        seen.append(version)
        return load_declaration(version)

    monkeypatch.setattr("meridian.application.authoring.service.load_declaration", spy)
    await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert seen == [DECL.version]


async def test_the_items_snapshot_cannot_misstate_the_threads_at_ratification(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """The gate and the snapshot are read before the recording transaction; a settle (or a
    newly raised item) landing in between would leave a row attesting states the threads
    no longer had. The store re-reads them inside the transaction and refuses."""
    doc_id = await revision_one(service, [{**recommendation(), "rating": "advisory"}])
    (thread,) = await meridian_store.open_threads(doc_id)
    real = meridian_store.record_ratification

    async def settle_first(*args: Any) -> Any:
        await service.reject_item(thread.id, "Fixed elsewhere.", operator())
        return await real(*args)

    monkeypatch.setattr(meridian_store, "record_ratification", settle_first)
    with pytest.raises(RatificationRefused, match="threads changed"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []
    monkeypatch.setattr(meridian_store, "record_ratification", real)
    row = await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert [(i["state"], i["severity"]) for i in row.items_snapshot] == [("rejected", "advisory")]


async def test_a_blocking_item_raised_mid_ratification_refuses_it(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    doc_id = await revision_one(service)
    real = meridian_store.record_ratification

    async def raise_first(*args: Any) -> Any:
        raised = {**blocking(), "item": "GOAL-ACME-001"}  # a saved item: its real id
        await service.raise_items(doc_id, [ReviewItem.model_validate(raised)], AGENT)
        return await real(*args)

    monkeypatch.setattr(meridian_store, "record_ratification", raise_first)
    with pytest.raises(RatificationRefused, match="threads changed"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []


async def test_every_save_requests_a_review_and_ratify_waits_for_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A saved proposal, edits on top of one, and pure edits each request a review of the
    revision they make; ratification waits until the engine records it complete."""
    doc_id = await revision_one(service)
    block = await first_block(service, doc_id)
    saves = [
        ([ReplaceBlock(block_id=block, markdown="Raced.")], []),
        ([ReplaceBlock(block_id=block, markdown="Again.")], [BlockEdit(block_id=block, markdown="Mine.")]),
        (None, [BlockEdit(block_id=block, markdown="Only mine.")]),
    ]  # fmt: skip
    for seq, (ops, edits) in enumerate(saves, 2):
        proposal = await service.submit_changes(doc_id, ops, [], AGENT) if ops else None
        revision = await service.save(
            doc_id, base_seq=seq - 1, proposal_id=proposal.id if proposal else None,
            edits=edits, actor=operator(),
        )  # fmt: skip
        open_requests = [r for r in await service.review_requests(doc_id) if r.completed_at is None]
        assert [(r.revision_id, r.reason) for r in open_requests] == [(revision.id, "save")]
        with pytest.raises(RatificationRefused, match="Review needed"):
            await service.ratify(doc_id, revision_seq=seq, actor=operator())
        await reviewed(service, doc_id)
    await service.ratify(doc_id, revision_seq=4, actor=operator())


async def test_the_review_gate_sits_after_the_revision_check_and_before_the_items(
    service: AuthoringService,
):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload([blocking()]), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    with pytest.raises(RatificationRefused, match="stale"):
        await service.ratify(doc.id, revision_seq=2, actor=operator())
    with pytest.raises(RatificationRefused, match="Review needed"):
        await service.ratify(doc.id, revision_seq=1, actor=operator())
    await reviewed(service, doc.id)
    with pytest.raises(RatificationRefused, match="1 blocking item open"):
        await service.ratify(doc.id, revision_seq=1, actor=operator())


@pytest.mark.parametrize("actor", [operator(), AGENT])
async def test_only_the_engine_completes_a_review(service: AuthoringService, actor: Actor):
    """Meridian's own code records completion after the agent call returns: the LLM
    never marks its own work done, and neither does the operator."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload([]), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    [request] = await service.review_requests(doc.id)
    with pytest.raises(ValueError, match="engine"):
        await service.complete_review(doc.id, request.id, actor=actor)
    done = await service.complete_review(doc.id, request.id, actor=ENGINE)
    assert done.completed_by == ENGINE.as_str()
    with pytest.raises(ReviewAlreadyComplete):
        await service.complete_review(doc.id, request.id, actor=ENGINE)
    with pytest.raises(ReviewRequestNotFound):
        await service.complete_review(doc.id, UUID(int=0), actor=ENGINE)


@pytest.mark.parametrize(("rating", "requested"), [("blocking", True), ("advisory", False)])
async def test_rejecting_a_gating_item_requests_the_agent_s_one_response(
    service: AuthoringService, meridian_store: MeridianStore, rating: str, requested: bool
):
    """Piece-4 decision 6: the agent may respond once to the rejection of a
    blocking item, and that response comes from this review; a rejected advisory item is not
    re-examined, so its rejection requests nothing."""
    doc_id = await revision_one(service, [{**recommendation(), "rating": rating}])
    (thread,) = await meridian_store.open_threads(doc_id)
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    await service.reject_item(thread.id, "Dates are set elsewhere.", operator())
    pending = [r for r in await service.review_requests(doc_id) if r.completed_at is None]
    if not requested:
        assert pending == []
        await service.ratify(doc_id, revision_seq=1, actor=operator())
        return
    assert [(r.reason, r.thread_id, r.revision_id) for r in pending] == [
        ("rejection", thread.id, latest.id)
    ]
    with pytest.raises(RatificationRefused, match="Review needed"):
        await service.ratify(doc_id, revision_seq=1, actor=operator())
    await reviewed(service, doc_id)
    await service.ratify(doc_id, revision_seq=1, actor=operator())


async def test_a_rejection_before_any_revision_requests_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """With no revision there is nothing to review yet; the first save requests the
    review that carries the agent's response."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p", brief_proposal="q",
        actor=operator(),
    )  # fmt: skip
    await service.submit_draft(doc.id, payload([blocking()]), AGENT)
    (thread,) = await meridian_store.open_threads(doc.id)
    await service.reject_item(thread.id, "Weekly.", operator())
    assert await service.review_requests(doc.id) == []
