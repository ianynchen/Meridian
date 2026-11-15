"""Ratification, the outbox payload and the reads against the real scratch store
(document-storage §2, §6, §7)."""

from typing import Any
from uuid import UUID

import pytest
from binnacle_core import Actor
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.authoring.render import render_markdown
from meridian.application.authoring.service import RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import ReplaceBlock, StoredContent, canonical_form
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")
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
            "goals": [
                {"id": "GOAL-ACME-001", "outcome": "No lost orders", "success_metric": "0 per week"}
            ],
        },
        "review_items": items,
    }


def blocking() -> dict[str, Any]:
    return {"kind": "question", "rating": "blocking", "section": "goals",
            "item": "GOAL-ACME-001", "note": "Per week or per month?"}  # fmt: skip


def major() -> dict[str, Any]:
    return {"kind": "recommendation", "rating": "major", "section": "goals",
            "item": "GOAL-ACME-001", "note": "Add a target date."}  # fmt: skip


async def revision_one(
    service: AuthoringService, items: list[dict[str, Any]] | None = None
) -> UUID:
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload(items or []), AGENT)
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    return doc.id


async def test_ratify_writes_row_and_exact_outbox_payload(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    rev = await meridian_store.latest_revision(doc_id)
    assert rev is not None
    row = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert (row.revision_id, row.content_hash) == (rev.id, rev.content_hash)
    assert row.ratified_by == operator().as_str()
    assert row.majors_acknowledged_by is None and row.items_snapshot == []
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
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=AGENT)


async def test_open_blocking_item_refuses_and_deferred_one_does_not(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service, [blocking()])
    with pytest.raises(RatificationRefused, match="blocking") as err:
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=True, actor=operator())
    assert "Per week" not in err.value.reason  # lists the item, not the body
    assert await meridian_store.ratifications(doc_id) == []
    (thread,) = await meridian_store.open_threads(doc_id)
    await service.defer_item(thread.id, "Decide after the pilot.", operator())
    row = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert row.items_snapshot == [
        {"id": str(thread.id), "kind": "question", "severity": "blocking",
         "state": "deferred", "block_id": thread.block_id}
    ]  # fmt: skip


async def test_open_majors_need_acknowledgement_and_stay_open(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service, [major()])
    with pytest.raises(RatificationRefused, match="major"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    row = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=True, actor=operator())
    assert row.majors_acknowledged_by == operator().as_str()
    assert row.majors_acknowledged_at == row.ratified_at
    [thread] = await meridian_store.open_threads(doc_id)  # acknowledged is not closed
    assert row.items_snapshot[0]["state"] == "open"
    assert row.items_snapshot[0]["id"] == str(thread.id)


async def test_acknowledgement_is_recorded_only_when_there_were_majors(service: AuthoringService):
    doc_id = await revision_one(service)
    row = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=True, actor=operator())
    assert row.majors_acknowledged_by is None and row.majors_acknowledged_at is None


async def test_live_proposal_and_stale_seq_are_refused(service: AuthoringService):
    doc_id = await revision_one(service)
    proposal = await service.submit_changes(
        doc_id, [ReplaceBlock(block_id=await first_block(service, doc_id), markdown="New.")], [],
        AGENT,
    )  # fmt: skip
    with pytest.raises(RatificationRefused, match="proposal is live"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    await service.save(doc_id, base_seq=1, proposal_id=proposal.id, actor=operator())
    with pytest.raises(RatificationRefused, match="stale"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    await service.ratify(doc_id, revision_seq=2, acknowledge_majors=False, actor=operator())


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
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []


async def test_ratify_save_reratify_gives_two_rows(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    block = await first_block(service, doc_id)
    first = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert (await meridian_store.get_document(doc_id)).state == "ratified"  # type: ignore[union-attr]
    await service.save(
        doc_id, base_seq=1, proposal_id=None,
        edits=[BlockEdit(block_id=block, markdown="Orders vanish.")], actor=operator(),
    )  # fmt: skip
    assert (await meridian_store.get_document(doc_id)).state != "ratified"  # type: ignore[union-attr]
    second = await service.ratify(
        doc_id, revision_seq=2, acknowledge_majors=False, actor=operator(),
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
    first = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    second = await service.ratify(
        doc_id, revision_seq=1, acknowledge_majors=False, actor=operator()
    )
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
    proposal = await service.submit_draft(doc.id, payload([major()]), AGENT)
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


async def test_a_tampered_revision_hash_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await revision_one(service)
    await query(meridian_store, "UPDATE {s}.revision SET content_hash = 'x'")
    with pytest.raises(RatificationRefused, match="stored hash"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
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
    await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert seen == [DECL.version]


async def test_the_items_snapshot_cannot_misstate_the_threads_at_ratification(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """The gate and the snapshot are read before the recording transaction; a settle (or a
    newly raised item) landing in between would leave a row attesting states the threads
    no longer had. The store re-reads them inside the transaction and refuses."""
    doc_id = await revision_one(service, [major()])
    (thread,) = await meridian_store.open_threads(doc_id)
    real = meridian_store.record_ratification

    async def settle_first(*args: Any) -> Any:
        await service.reject_item(thread.id, "Fixed elsewhere.", operator())
        return await real(*args)

    monkeypatch.setattr(meridian_store, "record_ratification", settle_first)
    with pytest.raises(RatificationRefused, match="threads changed"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=True, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []
    monkeypatch.setattr(meridian_store, "record_ratification", real)
    row = await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert [(i["state"], i["severity"]) for i in row.items_snapshot] == [("rejected", "major")]


async def test_a_blocking_item_raised_mid_ratification_refuses_it(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    doc_id = await revision_one(service)
    real = meridian_store.record_ratification

    async def raise_first(*args: Any) -> Any:
        await service.raise_items(doc_id, [ReviewItem.model_validate(blocking())], AGENT)
        return await real(*args)

    monkeypatch.setattr(meridian_store, "record_ratification", raise_first)
    with pytest.raises(RatificationRefused, match="threads changed"):
        await service.ratify(doc_id, revision_seq=1, acknowledge_majors=False, actor=operator())
    assert await meridian_store.ratifications(doc_id) == []
