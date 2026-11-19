"""Migration 0006: a child is draft while its parent is draft (DEC-0016; journey §7)."""

import asyncio
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from test_frd import (
    accept_all,
    change,
    extract,
    latest,
    prd,
    reviewed,
)
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import NewReviewRequest


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def ratified_frd(service: AuthoringService, store: MeridianStore) -> tuple[UUID, UUID]:
    prd_id = await prd(service)
    frd = await extract(service, store, prd_id)
    await accept_all(service, frd.id)
    base = await store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)
    details = [
        (f"Details of FEAT-ACME-0{n}.", [
            change("functional-requirements",
                   {"label": "R1", "statement": f"It does {n}.", "feature": f"FEAT-ACME-0{n}"}),
            change("acceptance-criteria",
                   {"requirement": "R1", "criterion": {"shape": "invariant", "always": f"{n}"}}),
        ])
        for n in (1, 2)
    ]  # fmt: skip
    await service.submit_suggestions(
        frd.id, details, [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd.id)
    await reviewed(service, frd.id)
    seq = (await store.latest_revision(frd.id)).seq  # type: ignore[union-attr]
    await service.ratify(frd.id, revision_seq=seq, actor=operator())
    return prd_id, frd.id


async def state(store: MeridianStore, doc_id: UUID) -> str:
    async with store._tx() as conn:
        cur = await conn.execute(
            f"SELECT state FROM {store.schema_name}.document_state WHERE document_id = %s",
            (doc_id,),
        )
        return (await cur.fetchone())["state"]  # type: ignore[index]


async def test_an_frd_is_draft_while_its_prd_is_draft_and_after_a_new_ratification(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    assert (await state(meridian_store, frd_id), await state(meridian_store, prd_id)) == (
        "ratified", "ratified"
    )  # fmt: skip

    block = str((await latest(meridian_store, prd_id)).structured["goals"][0]["block_id"])
    goal = (await latest(meridian_store, prd_id)).structured["goals"][0]
    fields = {k: v for k, v in goal.items() if k not in ("id", "block_id", "authored_by")}
    await service.save(
        prd_id, base_seq=1, proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=block, fields={**fields, "outcome": "Fewer lost orders"})],
    )  # fmt: skip
    assert (await state(meridian_store, frd_id), await state(meridian_store, prd_id)) == (
        "draft", "draft"
    )  # fmt: skip

    await reviewed(service, prd_id)
    await service.ratify(prd_id, revision_seq=2, actor=operator())
    assert (await state(meridian_store, prd_id), await state(meridian_store, frd_id)) == (
        "ratified", "draft"
    )  # fmt: skip


async def test_a_parent_changed_request_can_be_inserted(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    revision = await meridian_store.latest_revision(frd_id)
    assert revision is not None
    row = await meridian_store.request_review(
        NewReviewRequest(uuid4(), frd_id, revision.id, "parent_changed")
    )
    assert row.reason == "parent_changed"


@pytest.mark.fresh_schema
async def test_migration_0006_rolls_back_and_applies_again(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)

    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0006-parent-changed")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def accepts_parent_changed() -> bool:
        revision = await meridian_store.latest_revision(frd_id)
        assert revision is not None
        try:
            await meridian_store.request_review(
                NewReviewRequest(uuid4(), frd_id, revision.id, "parent_changed")
            )
        except CheckViolation:
            return False
        return True

    await asyncio.to_thread(run, "rollback")
    assert not await accepts_parent_changed()
    await asyncio.to_thread(run, "apply")
    assert await accepts_parent_changed()
    assert await state(meridian_store, frd_id) == "ratified"
