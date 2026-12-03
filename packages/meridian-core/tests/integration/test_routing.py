"""A child's finding on its parent goes to the parent (design-evidence §2, §2.1)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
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
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.authoring import AuthoringService, ChecksFailed, RatificationRefused
from meridian.application.authoring.service import can_defer
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import NewThread, RunInProgress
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


async def test_a_round_finding_lands_on_the_parent_with_the_reviews_rating(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    before = {t.id for t in await service.threads(low_id)}
    advisory = routed("CON-ACME-01", "advisory", note="CON-ACME-01 is out of date.")
    _, runs = runner(
        service, suggest(DESIGN_2, items=[routed("CON-ACME-01", "blocking"), advisory])
    )
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert {t.id for t in await service.threads(low_id)} == before  # nothing on the child
    routed_here = [t for t in await service.threads(tdd_id) if t.origin_document_id is not None]
    _, block = await block_of(meridian_store, tdd_id, "CON-ACME-01")
    bodies = {m.thread_id: m.body for m in await service.thread_messages(tdd_id)}
    [thread] = [t for t in routed_here if bodies[t.id] == "CON-ACME-01 does not match the code."]
    assert (thread.origin_document_id, thread.severity, thread.state) == (
        low_id,
        "blocking",
        "open",
    )
    # The advisory one, on the same cited parent item CON-ACME-01, stays advisory (§2.1).
    [other] = [t for t in routed_here if t.id != thread.id]
    assert (other.block_id, other.severity) == (block, "advisory")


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
    chains = RunCoordinator(runs)
    await service.request_review(low_id, operator())
    await chains.start_review(low_id)
    await chains.wait_idle()
    [run] = [r for r in await service.runs_for(low_id) if r.verb == "review"]
    assert run.state == "succeeded"
    (_, (_, _, _, session)) = fake.sessions
    assert "CON-ACME-01 does not match the code." in session.prompts[0]
    assert len(await service.raised_on_parent(low_id)) == 2


async def test_a_review_returns_its_item_ids_in_the_order_given(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The evidence rows link a finding by this order (`_ReviewRuns._evidence_output`)."""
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
    await raise_on_parent(service, low_id, **routed("CON-ACME-01", "blocking"))
    reason = "The TDD has 1 open item from this document"
    assert reason in (await service.gate(low_id)).reasons
    await reviewed(service, low_id)
    seq = (await meridian_store.latest_revision(low_id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused, match=f"^{reason}$"):
        await service.ratify(low_id, revision_seq=seq, actor=operator())
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    await service.accept_item(thread.id, operator())
    assert reason not in (await service.gate(low_id)).reasons


async def test_a_routed_advisory_item_keeps_its_rating_and_defers(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("DELTA-ACME-001", "advisory"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.severity == "advisory"
    await service.defer_item(thread.id, "Later.", operator())
    assert (await service.thread(thread.id)).state == "deferred"


async def test_a_routed_item_keeps_its_rating_when_the_child_starts_to_cite_its_parent_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Owner ruling 2026-11-29 (design-evidence §2.1): the review's rating stands; a cite
    does not force `blocking` (trial 7: the review's own text said advisory)."""
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("DELTA-ACME-001", "advisory"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    _, runs = runner(service, suggest(DESIGN_2))  # phase 2
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    await accept_all(service, low_id)  # the child's new revision cites DELTA-ACME-001
    assert (await service.thread(thread.id)).severity == "advisory"
    await service.defer_item(thread.id, "Later.", operator())
    assert (await service.thread(thread.id)).state == "deferred"


async def test_an_advisory_routed_item_on_a_cited_parent_item_stays_advisory(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01", "advisory"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.severity == "advisory"
    assert "The TDD has 1 open item from this document" not in (await service.gate(low_id)).reasons


async def test_a_routed_blocking_item_is_not_deferred_on_the_tdd(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01", "blocking"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.severity == "blocking"  # the review's rating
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
    await raise_on_parent(service, low_id, **routed("CON-ACME-01.read_orders", "blocking"))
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
    assert "no ancestor's latest revision has item CON-ACME-99" in refused.value.findings[0].message


async def test_an_frd_finding_on_its_parent_lands_on_the_prd(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id, _ = await chain(service, meridian_store)
    await raise_on_parent(service, frd_id, **routed("NFR-ACME-001", "blocking", section="features"))
    await raise_on_parent(service, frd_id, **routed("NFR-ACME-002", section="features"))
    tightened, other = [t for t in await service.threads(prd_id) if t.origin_document_id == frd_id]
    _, block = await block_of(meridian_store, prd_id, "NFR-ACME-001")
    assert (tightened.block_id, tightened.severity) == (block, "blocking")  # the review's rating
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


async def test_a_routed_item_records_its_place_in_the_child(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    assert thread.anchor_meta == {"child_section": "design-decisions", "child_item": None}


async def test_reject_with_fix_in_child_raises_the_finding_on_the_child(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The parent is right, so the child changes: the finding must not disappear with the
    rejection (trial 6, ac35622f)."""
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    await service.reject_item(thread.id, "The TDD is right.", operator(), fix_in_child=True)
    assert (await service.thread(thread.id)).state == "rejected"
    [moved] = [
        t for t in await service.threads(low_id) if t.state == "open" and t.class_ == "conflict"
    ]
    assert (moved.severity, moved.kind) == ("blocking", "finding")
    content = await latest(meridian_store, low_id)  # the recorded place: the section itself
    assert moved.block_id == content.section_headers["design-decisions"]
    [first] = [m for m in await service.thread_messages(low_id) if m.thread_id == moved.id]
    assert "CON-ACME-01 does not match the code." in first.body
    assert "The TDD is right." in first.body
    gate = (await service.gate(low_id)).reasons
    assert "The TDD has 1 open item from this document" not in gate
    assert any("blocking item" in r for r in gate)


async def test_fix_in_child_on_a_local_item_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await cited(service, meridian_store)
    await service.raise_items(
        low_id, [ReviewItem.model_validate({**routed("CON-ACME-01"), "parent_item": None})], agent()
    )
    [local] = [
        t for t in await service.threads(low_id) if t.state == "open" and t.class_ == "conflict"
    ]
    with pytest.raises(ValueError, match="only to an item that a child raised"):
        await service.reject_item(local.id, "No.", operator(), fix_in_child=True)
    assert (await service.thread(local.id)).state == "open"


async def test_fix_in_child_with_no_recorded_place_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """An item routed before the place was recorded: the owner fixes the child by hand."""
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    async with meridian_store._pool.connection() as conn:  # an old row: no anchor_meta
        await conn.execute(
            sql.SQL("UPDATE {}.thread SET anchor_meta = NULL WHERE id = %s").format(
                meridian_store._schema
            ),
            (thread.id,),
        )
    with pytest.raises(ValueError, match="no recorded place in the child"):
        await service.reject_item(thread.id, "The TDD is right.", operator(), fix_in_child=True)
    assert (await service.thread(thread.id)).state == "open"


async def test_fix_in_child_while_a_child_run_works_changes_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The rejection and the child's finding are one transaction (review finding 1)."""
    tdd_id, low_id = await cited(service, meridian_store)
    await raise_on_parent(service, low_id, **routed("CON-ACME-01"))
    [thread] = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    revision = await meridian_store.latest_revision(low_id)
    assert revision is not None
    await service.start_run(low_id, "review", revision.id)
    with pytest.raises(RunInProgress):
        await service.reject_item(thread.id, "The TDD is right.", operator(), fix_in_child=True)
    assert (await service.thread(thread.id)).state == "open"
    assert not [t for t in await service.threads(low_id) if t.class_ == "conflict"]


async def test_fix_in_child_lands_on_the_child_item_or_its_section(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    content = await latest(meridian_store, low_id)
    section, first = next(
        (name, entry)
        for name, entries in content.structured.items()
        for entry in entries
        if entry.get("id")
    )
    dd = str(first["id"])
    for _ in range(2):
        await raise_on_parent(service, low_id, **routed("CON-ACME-01", section=section, item=dd))
    on_item, gone = [t for t in await service.threads(tdd_id) if t.origin_document_id == low_id]
    await service.reject_item(on_item.id, "The TDD is right.", operator(), fix_in_child=True)
    [moved] = [t for t in await service.threads(low_id) if t.class_ == "conflict"]
    assert moved.block_id == str(first["block_id"])
    async with meridian_store._pool.connection() as conn:  # the child's item is gone since
        await conn.execute(
            sql.SQL("UPDATE {}.thread SET anchor_meta = %s WHERE id = %s").format(
                meridian_store._schema
            ),
            (Jsonb({"child_section": section, "child_item": "NO-SUCH-ITEM"}), gone.id),
        )
    await service.reject_item(gone.id, "The TDD is right.", operator(), fix_in_child=True)
    moved_again = [
        t for t in await service.threads(low_id) if t.class_ == "conflict" and t.id != moved.id
    ]
    assert [t.block_id for t in moved_again] == [content.section_headers[section]]


async def frd_requirement(
    store: MeridianStore, tdd_id: UUID, section: str = "functional-requirements", n: int = 0
) -> tuple[UUID, str, str]:
    """(frd_id, section, id) of the n-th item of an FRD section: the grandparent of a
    low-level TDD's parent."""
    frd_id = (await store.get_document(tdd_id)).parent_id  # type: ignore[union-attr]
    assert frd_id is not None
    content = await latest(store, frd_id)
    return frd_id, section, str(content.structured[section][n]["id"])


async def test_a_low_level_tdd_raises_an_item_on_an_frd_requirement(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    frd_id, _, req = await frd_requirement(meridian_store, tdd_id)
    await raise_on_parent(service, low_id, **routed(req, "blocking"))
    [thread] = [t for t in await service.threads(frd_id) if t.origin_document_id == low_id]
    _, block = await block_of(meridian_store, frd_id, req)
    assert (thread.document_id, thread.block_id, thread.severity) == (frd_id, block, "blocking")
    assert [t.id for t in await service.raised_on_parent(low_id)] == [thread.id]
    assert "The FRD has 1 open item from this document" in (await service.gate(low_id)).reasons


async def test_an_id_only_in_a_ratified_ancestor_revision_is_not_a_home(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    # A criterion that nothing cites, so that dropping it passes the FRD's checks.
    frd_id, section, req = await frd_requirement(meridian_store, tdd_id, "acceptance-criteria", 1)
    assert (await service.ancestor_item_homes(low_id))[req] == frd_id
    assert (await service.ancestor_item_homes(low_id))["CON-ACME-01"] == tdd_id
    _, block = await block_of(meridian_store, frd_id, req)
    base = await meridian_store.latest_revision(frd_id)
    assert base is not None
    run = await service.start_run(frd_id, "revise", base.id)
    drop = {"section": section, "action": "delete", "block_id": block, "after": None, "item": None}
    await service.submit_suggestions(
        frd_id, [("Drop it.", [drop])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd_id)
    assert req not in await service.ancestor_item_homes(low_id)


async def test_the_gate_names_each_ancestor_that_holds_an_open_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await cited(service, meridian_store)
    _, _, req = await frd_requirement(meridian_store, tdd_id)
    await raise_on_parent(service, low_id, **routed(req, "blocking"))
    await raise_on_parent(service, low_id, **routed("CON-ACME-01", "blocking"))
    reasons = (await service.gate(low_id)).reasons
    assert "The TDD has 1 open item from this document" in reasons
    assert "The FRD has 1 open item from this document" in reasons
    assert (await service.raised_on_parent(low_id))[0].document_id == tdd_id  # parent first
