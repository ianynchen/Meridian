"""A PRD change reaches its FRD: the gate, the checks at each PRD ratification, and saves
that known failures do not block (DEC-0016; journey §7)."""

from uuid import UUID

import pytest
from test_frd import G1, G2, extract, goal_block, latest, prd, reviewed
from test_store_parent_state import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import (
    AuthoringService,
    BlockEdit,
    ChecksFailed,
    RatificationRefused,
)
from meridian.application.authoring.service import ParentStatus
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import DeleteBlock


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def seq(store: MeridianStore, doc_id: UUID) -> int:
    row = await store.latest_revision(doc_id)
    assert row is not None
    return row.seq


async def edit_goal(service: AuthoringService, store: MeridianStore, prd_id: UUID, outcome: str):
    """A block edit of the PRD's first goal's outcome."""
    goal = (await latest(store, prd_id)).structured["goals"][0]
    fields = {k: v for k, v in goal.items() if k not in ("id", "block_id", "authored_by")}
    await service.save(
        prd_id, base_seq=await seq(store, prd_id), proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(goal["block_id"]), fields={**fields, "outcome": outcome})],
    )  # fmt: skip


async def ratify_prd(service: AuthoringService, store: MeridianStore, prd_id: UUID) -> None:
    await reviewed(service, prd_id)
    await service.ratify(prd_id, revision_seq=await seq(store, prd_id), actor=operator())


async def delete_g2(service: AuthoringService, store: MeridianStore, prd_id: UUID) -> None:
    goals = (await latest(store, prd_id)).structured["goals"]
    block = str(next(g["block_id"] for g in goals if g["id"] == G2))
    proposal = await service.submit_changes(prd_id, [DeleteBlock(block_id=block)], [], agent())
    await service.save(
        prd_id, base_seq=await seq(store, prd_id), proposal_id=proposal.id, actor=operator()
    )


async def engine_conflicts(service: AuthoringService, frd_id: UUID) -> list[tuple[str, str]]:
    """(block id, note) of each open `engine:` conflict finding."""
    first: dict[UUID, tuple[str, str]] = {}
    for m in await service.thread_messages(frd_id):
        first.setdefault(m.thread_id, (m.body, m.author))
    return [
        (t.block_id, first[t.id][0])
        for t in await service.threads(frd_id)
        if (t.state, t.kind, t.class_, t.severity) == ("open", "finding", "conflict", "blocking")
        and first[t.id][1] == "engine:meridian"
    ]


async def test_a_prd_save_gates_the_frd(service: AuthoringService, meridian_store: MeridianStore):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    assert await service.parent_status(frd_id) == ParentStatus(prd_id, 1, True)
    assert await service.parent_status(prd_id) is None
    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    assert await service.parent_status(frd_id) == ParentStatus(prd_id, 2, False)
    reason = "The PRD changed (revision 2, not ratified)"
    assert reason in (await service.gate(frd_id)).reasons
    with pytest.raises(RatificationRefused) as err:
        await service.ratify(frd_id, revision_seq=await seq(meridian_store, frd_id),
                             actor=operator())  # fmt: skip
    assert err.value.reason == reason


async def test_a_prd_ratification_raises_the_frd_failures_once(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    await delete_g2(service, meridian_store, prd_id)
    await ratify_prd(service, meridian_store, prd_id)

    feat2 = str((await latest(meridian_store, frd_id)).structured["features"][1]["block_id"])
    conflicts = await engine_conflicts(service, frd_id)
    assert {block for block, _ in conflicts} == {feat2}
    assert len([note for _, note in conflicts if G2 in note]) == 1
    requests = [r for r in await service.review_requests(frd_id) if r.completed_at is None]
    latest_frd = await meridian_store.latest_revision(frd_id)
    assert latest_frd is not None
    assert [(r.reason, r.revision_id) for r in requests] == [("parent_changed", latest_frd.id)]

    # Another PRD ratification that keeps G2 deleted raises nothing twice.
    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    await ratify_prd(service, meridian_store, prd_id)
    assert sorted(await engine_conflicts(service, frd_id)) == sorted(conflicts)

    # The known failure does not block an unrelated save; a new failure does.
    feat = (await latest(meridian_store, frd_id)).structured["features"][0]
    fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
    block = str(feat["block_id"])
    await service.save(
        frd_id, base_seq=await seq(meridian_store, frd_id), proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=block, fields={**fields, "name": "Order tracking"})],
    )  # fmt: skip
    with pytest.raises(ChecksFailed) as failed:
        await service.save(
            frd_id, base_seq=await seq(meridian_store, frd_id), proposal_id=None,
            actor=operator(),
            edits=[BlockEdit(block_id=block, fields={**fields, "goals": ["GOAL-ACME-009"]})],
        )  # fmt: skip
    assert [f.code for f in failed.value.findings] == ["ref-unresolved"]


async def test_a_prd_ratification_waits_for_a_run_on_the_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    await reviewed(service, prd_id)
    base = await meridian_store.latest_revision(frd_id)
    assert base is not None
    await service.start_run(frd_id, "detail", base.id)
    with pytest.raises(RatificationRefused) as err:
        await service.ratify(prd_id, revision_seq=2, actor=operator())
    assert err.value.reason == "The FRD has a run working; wait for it to finish"
    assert (await service.gate(prd_id)).reasons[0] == err.value.reason
    assert len(await meridian_store.ratifications(prd_id)) == 1


async def test_the_parent_diff_base(service: AuthoringService, meridian_store: MeridianStore):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    assert await service.parent_diff_base(prd_id) is None

    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    await ratify_prd(service, meridian_store, prd_id)
    await reviewed(service, frd_id)
    await service.ratify(frd_id, revision_seq=await seq(meridian_store, frd_id), actor=operator())
    # A later PRD ratification does not move the base: the FRD's ratification pins it.
    await edit_goal(service, meridian_store, prd_id, "No lost orders at all")
    await ratify_prd(service, meridian_store, prd_id)
    prd_rev2 = await meridian_store.revision(prd_id, 2)
    assert prd_rev2 is not None
    assert await service.parent_diff_base(frd_id) == prd_rev2.id


async def test_before_any_frd_ratification_the_diff_starts_at_the_extract_base(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    frd = await extract(service, meridian_store, prd_id)
    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    await ratify_prd(service, meridian_store, prd_id)
    [run] = await service.runs_for(prd_id)
    assert await service.parent_diff_base(frd.id) == run.base_revision_id


async def test_a_prd_ratification_requests_a_review_beside_an_open_save_request(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    feat = (await latest(meridian_store, frd_id)).structured["features"][0]
    fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
    await service.save(
        frd_id, base_seq=await seq(meridian_store, frd_id), proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(feat["block_id"]), fields={**fields, "name": "Tracking"})],
    )  # fmt: skip
    await edit_goal(service, meridian_store, prd_id, "Fewer lost orders")
    await ratify_prd(service, meridian_store, prd_id)
    requests = [r for r in await service.review_requests(frd_id) if r.completed_at is None]
    assert [r.reason for r in requests] == ["save", "parent_changed"]


async def test_ratify_checks_the_refs_into_the_prd(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    g2_block = await goal_block(meridian_store, prd_id, G2)
    await delete_g2(service, meridian_store, prd_id)
    await ratify_prd(service, meridian_store, prd_id)

    async def edit_feat2(**change: object) -> None:
        feat = (await latest(meridian_store, frd_id)).structured["features"][1]
        fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
        await service.save(
            frd_id, base_seq=await seq(meridian_store, frd_id), proposal_id=None,
            actor=operator(),
            edits=[BlockEdit(block_id=str(feat["block_id"]), fields={**fields, **change})],
        )  # fmt: skip
        await reviewed(service, frd_id)

    # The save closes the finding, but `derived_from` still names G2's deleted block.
    await edit_feat2(goals=[G1])
    reason = f"Features: {g2_block} names no block of the parent"
    assert reason in (await service.gate(frd_id)).reasons
    with pytest.raises(RatificationRefused) as err:
        await service.ratify(frd_id, revision_seq=await seq(meridian_store, frd_id),
                             actor=operator())  # fmt: skip
    assert err.value.reason == reason

    await edit_feat2(derived_from=[await goal_block(meridian_store, prd_id, G1)])
    assert reason not in (await service.gate(frd_id)).reasons
