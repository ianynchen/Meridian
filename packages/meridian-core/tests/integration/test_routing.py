"""A child's finding on its parent goes to the parent (design-evidence §2, §2.1)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_frd import accept_all, latest, reviewed
from test_low_level_design_runner import (
    DESIGN_1,
    DESIGN_2,
    designing,
    low_level,
    runner,
    suggest,
)
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import chain
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService, ChecksFailed, RatificationRefused
from meridian.application.authoring.service import can_defer
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import NewThread
from meridian.domain.docmodel import ReviewItem


def routed(parent_item: str, rating: str = "advisory", **extra: Any) -> dict[str, Any]:
    return {"kind": "finding", "rating": rating, "section": "design-decisions", "class": "conflict",
            "note": f"{parent_item} does not match the code.", "parent_item": parent_item, **extra}  # fmt: skip


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def cited(service: AuthoringService, store: MeridianStore) -> tuple[UUID, UUID]:
    """(tdd_id, low_id): the low-level TDD of C1, with its design 1 saved; it cites CON-ACME-01."""
    tdd_id, low_id = await designing(service, store)
    _, runs = runner(service, suggest(DESIGN_1))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    await accept_all(service, low_id)
    return tdd_id, low_id


async def block_of(store: MeridianStore, doc_id: UUID, item_id: str) -> tuple[str, str]:
    """(section, block id) of item `item_id` in the latest revision."""
    content = await latest(store, doc_id)
    return next(
        (section, str(entry["block_id"]))
        for section, entries in content.structured.items()
        for entry in entries
        if entry.get("id") == item_id
    )


async def raise_on_parent(service: AuthoringService, doc_id: UUID, **item: Any) -> None:
    await service.raise_items(doc_id, [ReviewItem.model_validate(item)], agent())


def test_can_defer_refuses_a_routed_blocking_item_on_any_document():
    assert not can_defer("tdd", "blocking", routed=True)
    assert can_defer("tdd", "advisory", routed=True)
    assert can_defer("tdd", "blocking", routed=False)
    assert not can_defer("low-level-tdd", "blocking", routed=False)


async def test_a_round_finding_on_a_cited_parent_item_lands_on_the_parent_as_blocking(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    before = {t.id for t in await service.threads(low_id)}
    _, runs = runner(service, suggest(DESIGN_2, items=[routed("CON-ACME-01")]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert {t.id for t in await service.threads(low_id)} == before  # nothing on the child
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id is not None]
    _, block = await block_of(meridian_store, tdd_id, "CON-ACME-01")
    assert (thread.origin_document_id, thread.block_id, thread.severity, thread.state) == (
        low_id,
        block,
        "blocking",
        "open",
    )


async def test_the_next_round_gets_the_open_routed_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    fake, runs = runner(service, suggest(DESIGN_2, items=[routed("DELTA-ACME-001")]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    assert "CON-ACME-01 does not match the code." in session.prompts[0]
    assert "parent_item" in session.prompts[0]


async def test_a_low_level_review_routes_a_finding_and_gets_the_open_ones(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    new = routed("DELTA-ACME-001", item=None, quote="It does 1.", quote_other="It does 2.")
    groups = [
        {"group": g, "result": "ok", "note": "It agrees."}
        for g in ("summary", "CD-ACME1-01", "EH-ACME1-01")
    ]
    built = turn({"questions": []})  # the builder pass of a first low-level review (§5)
    fake, runs = runner(service, built, turn(review(new_items=[new], coherence=groups)))
    await service.request_review(low_id, operator())
    await runs.start_review(low_id)
    await runs.wait_idle()
    [run] = [r for r in await service.runs_for(low_id) if r.verb == "review"]
    assert run.state == "succeeded"
    (_, (_, _, _, session)) = fake.sessions
    assert "CON-ACME-01 does not match the code." in session.prompts[0]
    assert len(await service.raised_on_parent(low_id)) == 2


async def test_a_review_returns_its_item_ids_in_the_order_given(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The evidence rows link a finding by this order (`DraftRunner._evidence_output`)."""
    tdd_id, low_id = await cited(service, meridian_store)
    base = await meridian_store.latest_revision(low_id)
    assert base is not None
    run = await service.start_run(low_id, "review", base.id)
    local = {"kind": "finding", "rating": "advisory", "section": "design-decisions",
             "class": "conflict", "note": "Local."}  # fmt: skip
    output = review(new_items=[routed("CON-ACME-01"), local])
    ids = await service.apply_review(
        low_id, output, agent(), run_id=run.id, attempts=1, usage=None, started_at=run.started_at
    )
    assert [(await service.thread(i)).document_id for i in ids] == [tdd_id, low_id]


async def test_the_child_gate_waits_for_the_parent_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    reason = "The TDD has 1 open item from this document"
    assert reason in (await service.gate(low_id)).reasons
    await reviewed(service, low_id)
    seq = (await meridian_store.latest_revision(low_id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused, match=f"^{reason}$"):
        await service.ratify(low_id, revision_seq=seq, actor=operator())
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    await service.accept_item(thread.id, operator())
    assert reason not in (await service.gate(low_id)).reasons


async def test_an_uncited_parent_item_keeps_the_given_rating_and_defers(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("DELTA-ACME-001", "advisory"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.severity == "advisory"
    await service.defer_item(thread.id, "Later.", operator())
    assert (await service.thread(thread.id)).state == "deferred"


async def test_a_routed_item_becomes_blocking_when_the_child_cites_its_parent_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    for _ in range(2):
        await raise_on_parent(service, low_id, **routed("DELTA-ACME-001", "advisory"))
    first, second = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert (first.severity, second.severity) == ("advisory", "advisory")
    await service.defer_item(first.id, "Later.", operator())  # uncited: it defers
    _, runs = runner(service, suggest(DESIGN_2))  # phase 2
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    await accept_all(service, low_id)  # the child's new revision cites DELTA-ACME-001
    assert (await service.thread(second.id)).severity == "blocking"
    with pytest.raises(ValueError, match="not deferred"):
        await service.defer_item(second.id, "Later.", operator())


async def test_a_routed_blocking_item_is_not_deferred_on_the_tdd(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01", "advisory"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.severity == "blocking"  # cited: the code sets the rating
    with pytest.raises(ValueError, match="not deferred"):
        await service.defer_item(thread.id, "Later.", operator())


async def test_a_deleted_parent_item_moves_the_routed_item_to_the_section_header(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await low_level(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("DELTA-ACME-001"))
    section, block = await block_of(meridian_store, tdd_id, "DELTA-ACME-001")
    base = await meridian_store.latest_revision(tdd_id)
    assert base is not None
    run = await service.start_run(tdd_id, "revise", base.id)
    drop = {"section": section, "action": "delete", "block_id": block, "after": None, "item": None}
    await service.submit_suggestions(
        tdd_id, [("Drop it.", [drop])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, tdd_id)
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    header = (await latest(meridian_store, tdd_id)).section_headers[section]
    assert (thread.block_id, thread.state) == (header, "open")
    bodies = [m.body for m in await service.thread_messages(tdd_id) if m.thread_id == thread.id]
    # The first message is the item's own text (the page's `text`).
    assert bodies[0] == "DELTA-ACME-001 (now removed): DELTA-ACME-001 does not match the code."
    assert any("DELTA-ACME-001 (now removed)" in body for body in bodies[1:])  # the move note


async def test_a_routed_item_on_an_operation_anchors_on_the_tdd_contract(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Design-review-loop §2a: the item anchors on its contract; the note keeps the name."""
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01.read_orders"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id is not None]
    _, block = await block_of(meridian_store, tdd_id, "CON-ACME-01")
    assert (thread.block_id, thread.severity) == (block, "blocking")
    [body] = [m.body for m in await service.thread_messages(tdd_id) if m.thread_id == thread.id]
    assert body == "Operation read_orders: CON-ACME-01.read_orders does not match the code."


async def test_a_review_item_on_an_operation_anchors_on_its_contract(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await cited(service, meridian_store)
    before = {t.id for t in await service.threads(tdd_id)}
    item = {"kind": "finding", "rating": "advisory", "class": "conflict", "section": "contracts",
            "item": "CON-ACME-01.read_orders", "note": "No paging."}  # fmt: skip
    await raise_on_parent(service, tdd_id, **item)
    [thread] = [t for t in await service.threads(tdd_id) if t.id not in before]
    _, block = await block_of(meridian_store, tdd_id, "CON-ACME-01")
    assert thread.block_id == block
    [body] = [m.body for m in await service.thread_messages(tdd_id) if m.thread_id == thread.id]
    assert body == "Operation read_orders: No paging."


async def test_parent_item_on_a_document_without_a_parent_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, _, _ = await chain(service, meridian_store)
    with pytest.raises(ChecksFailed) as refused:
        await raise_on_parent(service, prd_id, **routed("GOAL-ACME-01", section="goals"))
    assert "a PRD has no parent" in refused.value.findings[0].message
    assert await service.threads(prd_id) == []


async def test_an_unknown_parent_item_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    with pytest.raises(ChecksFailed) as refused:
        await raise_on_parent(service, low_id, **routed("CON-ACME-99"))
    assert "has no item CON-ACME-99" in refused.value.findings[0].message


async def test_an_frd_finding_on_its_parent_lands_on_the_prd(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id, _ = await chain(service, meridian_store)
    await raise_on_parent(service, frd_id, **routed("NFR-ACME-001", section="features"))
    await raise_on_parent(service, frd_id, **routed("NFR-ACME-002", section="features"))
    tightened, other = [t for t in await service.threads(prd_id) if t.origin_document_id == frd_id]
    _, block = await block_of(meridian_store, prd_id, "NFR-ACME-001")
    assert (tightened.block_id, tightened.severity) == (block, "blocking")  # the FRD cites it
    assert other.severity == "advisory"
    # Owner ruling 2026-11-27: only a routed item whose rating gates (blocking) holds the child.
    reasons = (await service.gate(frd_id)).reasons
    assert "The PRD has 1 open item from this document" in reasons
    assert not any("2 open items" in r for r in reasons)
    await service.accept_item(tightened.id, operator())
    assert not any("from this document" in r for r in (await service.gate(frd_id)).reasons)


@pytest.mark.fresh_schema
async def test_migration_0015_adds_the_origin_and_rolls_back(meridian_store: MeridianStore):
    prd_id, frd_id, _ = await chain(AuthoringService(meridian_store, load_declaration()),
                                    meridian_store)  # fmt: skip

    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        step = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0015-routing")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(step))
            else:
                backend.apply_migrations(backend.to_apply(step))

    new = NewThread(uuid4(), prd_id, "b1", "finding", "advisory", origin_document_id=frd_id)
    [thread] = await meridian_store.insert_threads([new])
    assert thread.origin_document_id == frd_id
    await asyncio.to_thread(run, "rollback")
    await asyncio.to_thread(run, "apply")
    [thread] = await meridian_store.threads(prd_id)
    assert thread.origin_document_id is None
