"""The work queue of a TDD through the real store
(docs/superpowers/specs/2026-12-06-work-queue-design.md, "What enters the queue", "Out of
date", "Rebuild", "A cycle"): the build reads each component's plan at its latest ratified
revision, a read adds only the out-of-date notices, and a move changes one wave."""

import asyncio
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

import pytest
from test_component_dependencies import K2, STOCK, a_flow, old_tdd
from test_frd import accept_all, latest
from test_low_level_state import C1, C2, C3, K1, READ, add_scenarios, edit, service  # noqa: F401
from test_tdd_ratify import CRITERIA, REQS, add, chain, complete_tdd, ratify
from test_work_queue_store import run

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.authoring import content as authoring_content
from meridian.application.authoring import service as authoring_service
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.queue import MoveRefused, QueueCycle, Waiting
from meridian.application.identity import agent, operator

#: The work order of each component's plan (one each, the plan's prefix is the low-level's).
W1, W2, W3 = "WO-ACME1-01", "WO-ACME2-01", "WO-ACME3-01"


@dataclass
class Queue:
    tdd: UUID
    low: dict[str, UUID]  # by component


@pytest.fixture
async def design(service: AuthoringService, meridian_store: MeridianStore) -> Queue:  # noqa: F811
    return await three(service, meridian_store)


async def three(
    service: AuthoringService,  # noqa: F811
    store: MeridianStore,
    *,
    draft: tuple[str, ...] = (),
) -> Queue:
    """A ratified TDD with Api (C1, provides K1), Store (C2, calls K1) and Web (C3), and a
    low-level TDD per component, ratified unless in `draft`; no plan yet."""
    _, _, tdd_id = await chain(service, store)
    await complete_tdd(service, store, tdd_id)
    for label, name in (("C2", "Store"), ("C3", "Web")):
        await add(service, store, tdd_id, "components",
                  {"label": label, "name": name, "op": "add", "responsibility": "Does.",
                   "module": name, "module_op": "new", "repo": name.lower()})  # fmt: skip
    await add(service, store, tdd_id, "risks", {"risk": "Load.", "mitigation": "Cache."})
    await edit(service, store, tdd_id, "contracts", 0, parties=[C1, C2], provider=C1)
    await ratify(service, store, tdd_id)
    low: dict[str, UUID] = {}
    flows = {C1: a_flow(implements=READ), C2: a_flow(calls=READ), C3: a_flow()}
    for component in (C1, C2, C3):
        doc = await service.start_child(tdd_id, operator(), component)
        if component != C3:
            await add(service, store, doc.id, "contract-details",
                      {"contract": K1, "operations": [READ], "detail": "Fields."})  # fmt: skip
        # The Api realizes the FRD's requirements: its scenario names them and their criteria,
        # so each criterion has a path to a work order (a_plan proves every scenario).
        realizes = REQS if component == C1 else []
        await add(service, store, doc.id, "design-summary",
                  {"summary": "It serves.", "realizes": realizes})  # fmt: skip
        await add(service, store, doc.id, "flows", flows[component])
        await add_scenarios(service, store, doc.id, [*realizes, *CRITERIA] if realizes else [])
        if component not in draft:
            await ratify(service, store, doc.id)
        low[component] = doc.id
    return Queue(tdd_id, low)


async def a_plan(
    service: AuthoringService,  # noqa: F811
    store: MeridianStore,
    low_id: UUID,
    *,
    ratified: bool = True,
) -> UUID:
    """The plan of a low-level TDD: one work order that builds every flow and contract detail
    and proves every scenario."""
    low = (await latest(store, low_id)).structured
    plan = await service.start_child(low_id, operator())
    await add(service, store, plan.id, "plan-summary",
              {"goal": "It serves.", "checks": ["scripts/check.sh"]})  # fmt: skip
    built = [str(i["id"]) for s in ("flows", "contract-details") for i in low.get(s, ())]
    await add(service, store, plan.id, "work-orders", {
        "title": "Serve", "goal": "It serves.", "builds": built,
        "proof": [str(s["id"]) for s in low["integration-scenarios"]],
    })  # fmt: skip
    if ratified:
        await ratify(service, store, plan.id)
    return plan.id


def waves(view: object) -> dict[str, int | None]:
    return {e.ref[1]: e.wave for e in view.entries}  # type: ignore[attr-defined]


async def test_build_queues_the_ratified_plans_and_lists_the_rest(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    assert await queue.view(design.tdd) is None
    with pytest.raises(ValueError, match="not a TDD"):
        await queue.build(design.low[C1], operator())
    store_plan = await a_plan(service, meridian_store, design.low[C2])
    web_plan = await a_plan(service, meridian_store, design.low[C3])

    view = await queue.build(design.tdd, operator())
    assert view.status == {C1: "no-plan", C2: "queued", C3: "queued"}
    assert view.names == {C1: "Api", C2: "Store", C3: "Web"}
    assert view.plan_ids == {C2: store_plan, C3: web_plan}
    assert list(view.plan_ids) == [C2, C3]  # the TDD's order, not the waves' (W3 is first)
    assert waves(view) == {W3: 1, W2: None}
    [store] = [e for e in view.entries if e.ref == (C2, W2)]
    assert store.waiting == Waiting("no-plan", C1)
    assert (view.built_by, view.notices, view.notes) == (operator().as_str(), (), ())
    assert await queue.view(design.tdd) == view

    # Api's plan is a draft: Api stays out, and Store's work order waits on it
    await a_plan(service, meridian_store, design.low[C1], ratified=False)
    assert await queue.view(design.tdd) == view  # the queue does not change by itself
    view = await queue.build(design.tdd, operator())
    assert view.status == {C1: "plan-not-ratified", C2: "queued", C3: "queued"}
    [store] = [e for e in view.entries if e.ref == (C2, W2)]
    assert store.waiting == Waiting("plan-not-ratified", C1)
    assert waves(view) == {W3: 1, W2: None}


async def test_a_cycle_in_old_data_refuses_and_keeps_the_queue(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Data from before #140, when no check refused a work-order cycle across components: a
    v24 TDD (no `provider`); Api serves K1 and asks K2, Store serves K2 and asks K1, and each
    plan builds both of its flows in one work order."""
    tdd_id = await old_tdd(meridian_store)
    lows = {}
    for component, serves, asks in ((C1, READ, STOCK), (C2, STOCK, READ)):
        low = (await service.start_child(tdd_id, operator(), component)).id
        for contract, op in ((K1, READ), (K2, STOCK)):
            await add(service, meridian_store, low, "contract-details",
                      {"contract": contract, "operations": [op], "detail": "Fields."})  # fmt: skip
        await add(service, meridian_store, low, "design-summary", {"summary": "It serves."})
        await add(service, meridian_store, low, "flows", a_flow(implements=serves))
        await add(service, meridian_store, low, "flows", a_flow(calls=asks))
        await add_scenarios(service, meridian_store, low)
        await ratify(service, meridian_store, low)
        lows[component] = low
    await a_plan(service, meridian_store, lows[C2])
    before = await queue.build(tdd_id, operator())
    assert waves(before) == {W2: None}  # it needs Api, which has no plan

    # Both patches are needed: the save calls it in `content`, the gate in `service`.
    with monkeypatch.context() as pre_140:  # the save and the gate before the check existed
        pre_140.setattr(authoring_content, "check_across_components", lambda *_: [])
        pre_140.setattr(authoring_service, "check_across_components", lambda *_: [])
        await a_plan(service, meridian_store, lows[C1])
    with pytest.raises(QueueCycle, match="^Cycle: Api → Store → Api. Fix it in the TDD.$"):
        await queue.build(tdd_id, operator())
    after = await queue.view(tdd_id)  # the stored queue is the one before
    assert after is not None and after.notices == ("Api has a ratified plan now.",)
    assert replace(after, notices=()) == before


async def test_a_plan_back_to_draft_gives_a_notice_and_rebuild_drops_it(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    built = await queue.build(design.tdd, operator())
    assert waves(built) == {W1: 1, W3: 1, W2: 2}

    # the flow the Api plan builds changes: the plan goes back to draft
    await edit(service, meridian_store, design.low[C1], "flows", 0, name="serve all")
    read = await queue.view(design.tdd)
    assert read is not None and read.notices == ("The Api plan changed after this build.",)
    assert read.entries == built.entries

    rebuilt = await queue.build(design.tdd, operator())
    assert rebuilt.status[C1] == "plan-not-ratified"
    assert waves(rebuilt) == {W3: 1, W2: None}
    assert rebuilt.notices == ()


async def test_a_component_that_got_a_ratified_plan_gives_a_notice(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2):
        await a_plan(service, meridian_store, design.low[component])
    built = await queue.build(design.tdd, operator())
    await a_plan(service, meridian_store, design.low[C3])
    read = await queue.view(design.tdd)
    assert read is not None and read.notices == ("Web has a ratified plan now.",)
    assert read.entries == built.entries and read.status == built.status


async def test_the_tdd_and_a_low_level_tdd_ratified_again_give_notices(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    await queue.build(design.tdd, operator())
    await edit(service, meridian_store, design.tdd, "risks", 0, mitigation="Shed load.")
    await ratify(service, meridian_store, design.tdd)
    await edit(service, meridian_store, design.low[C2], "design-summary", 0, summary="It keeps.")
    await ratify(service, meridian_store, design.low[C2])
    read = await queue.view(design.tdd)
    # the change of its low-level TDD makes the Store plan a draft too
    assert read is not None and read.notices == (
        "The TDD changed after this build.",
        "The Store low-level TDD changed after this build.",
        "The Store plan changed after this build.",
    )


async def test_move_and_refusal_through_the_service(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    built = await queue.build(design.tdd, operator())
    with pytest.raises(MoveRefused, match=f"^{W2} needs it$"):
        await queue.move(design.tdd, plans[C1], W1, "later")
    with pytest.raises(MoveRefused, match=f"^{W1} must come first$"):
        await queue.move(design.tdd, plans[C2], W2, "earlier")
    for plan_id, work_order in ((plans[C3], "WO-ACME3-09"), (uuid4(), W3)):
        with pytest.raises(MoveRefused, match=f"^{work_order} is not in the queue$"):
            await queue.move(design.tdd, plan_id, work_order, "later")
    assert await queue.view(design.tdd) == built

    moved = await queue.move(design.tdd, plans[C3], W3, "later")
    assert waves(moved) == {W1: 1, W3: 2, W2: 2}
    assert [e.ref[1] for e in moved.entries if e.moved] == [W3]
    assert (moved.built_at, moved.built_by) == (built.built_at, built.built_by)
    assert await queue.view(design.tdd) == moved


async def test_rebuild_keeps_a_valid_move(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    await queue.build(design.tdd, operator())
    await queue.move(design.tdd, plans[C3], W3, "later")
    rebuilt = await queue.build(design.tdd, operator())
    assert waves(rebuilt) == {W1: 1, W3: 2, W2: 2}
    assert [e.ref[1] for e in rebuilt.entries if e.moved] == [W3]
    assert rebuilt.notes == ()


async def test_a_low_level_tdd_never_ratified_is_named_so(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    design = await three(service, meridian_store, draft=(C1,))
    for component in (C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    view = await queue.build(design.tdd, operator())
    assert view.status == {C1: "low-level-not-ratified", C2: "queued", C3: "queued"}
    [store] = [e for e in view.entries if e.ref == (C2, W2)]
    assert store.waiting == Waiting("low-level-not-ratified", C1)


async def test_a_component_gone_from_the_tdd_leaves_the_queue(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    content = await latest(meridian_store, design.tdd)
    [web] = [c for c in content.structured["components"] if c["id"] == C3]
    base = await meridian_store.latest_revision(design.tdd)
    assert base is not None
    run = await service.start_run(design.tdd, "revise", base.id)
    gone = [{"section": "components", "action": "delete", "block_id": web["block_id"]}]
    await service.submit_suggestions(
        design.tdd, [("Web goes.", gone)], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, design.tdd)
    await ratify(service, meridian_store, design.tdd)
    view = await queue.build(design.tdd, operator())
    assert view.status == {C1: "queued", C2: "queued"}
    assert waves(view) == {W1: 1, W2: 2}


async def test_a_move_after_a_rebuild_in_another_tab_is_refused(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    await queue.build(design.tdd, operator())
    save = meridian_store.save_queue_entries

    async def rebuilt_first(*args: object) -> object:
        await queue.build(design.tdd, operator())  # the other tab, between read and save
        return await save(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(meridian_store, "save_queue_entries", rebuilt_first)
    with pytest.raises(MoveRefused, match="^The queue was rebuilt. Reload the page.$"):
        await queue.move(design.tdd, plans[C3], W3, "later")
    after = await queue.view(design.tdd)
    assert after is not None and not [e for e in after.entries if e.moved]


async def test_rebuild_notes_a_move_that_is_no_longer_allowed(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    """A move made when the needs were others (here written to the store): Store's work order
    moved into wave 1, where the Api work order it needs is."""
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    await queue.build(design.tdd, operator())
    row = await meridian_store.queue(design.tdd)
    assert row is not None
    moved = [replace(e, wave=1, moved=True) if e.work_order == W2 else e for e in row.entries]
    await meridian_store.save_queue_entries(design.tdd, moved, row.built_at)
    rebuilt = await queue.build(design.tdd, operator())
    assert rebuilt.notes == (f"{W2} went back to wave 2: {W1} must come first",)
    assert waves(rebuilt) == {W1: 1, W3: 1, W2: 2}
    assert not [e for e in rebuilt.entries if e.moved]


async def test_the_preview_reads_the_latest_ratified_tdd_as_the_build_does(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    """The confirmation's counts: a component added in a draft of the TDD is not counted."""
    await a_plan(service, meridian_store, design.low[C2])
    await add(service, meridian_store, design.tdd, "components",
              {"label": "C4", "name": "Mobile", "op": "add", "responsibility": "Does."})  # fmt: skip
    status, names = await service.queue_preview(design.tdd)
    assert status == {C1: "no-plan", C2: "queued", C3: "no-plan"}
    assert names == {C1: "Api", C2: "Store", C3: "Web"}
    assert status == (await queue.build(design.tdd, operator())).status
    with pytest.raises(ValueError, match="not a TDD"):
        await service.queue_preview(design.low[C1])


def tier_of(view: object, work_order: str) -> tuple[str | None, str | None, bool]:
    [e] = [e for e in view.entries if e.ref[1] == work_order]  # type: ignore[attr-defined]
    return e.tier, e.tier_reason, e.tier_set


async def plan_tier_is(
    service: AuthoringService,  # noqa: F811
    store: MeridianStore,
    plan_id: UUID,
    tier: str,
    reason: str,
) -> None:
    """The plan's one work order gets the tier, in a new ratified revision."""
    await edit(service, store, plan_id, "work-orders", 0, tier=tier, tier_reason=reason)
    await ratify(service, store, plan_id)


async def test_the_owner_sets_a_tier_and_sets_it_back(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    await plan_tier_is(service, meridian_store, plans[C1], "small", "One more refusal.")
    built = await queue.build(design.tdd, operator())
    assert tier_of(built, W1) == ("small", "One more refusal.", False)
    assert tier_of(built, W2) == ("standard", None, False)

    view = await queue.set_tier(design.tdd, plans[C1], W1, "complex")
    assert tier_of(view, W1) == ("complex", None, True)
    others = [e for e in built.entries if e.ref[1] != W1]
    assert [e for e in view.entries if e.ref[1] != W1] == others
    assert (view.built_at, waves(view)) == (built.built_at, waves(built))
    assert await queue.view(design.tdd) == view

    # the plan is changed after the build: "back" is the tier of the entry's own revision
    await plan_tier_is(service, meridian_store, plans[C1], "standard", "Fits in.")
    view = await queue.set_tier(design.tdd, plans[C1], W1, "small")
    assert view.entries == built.entries


async def test_the_owners_tier_survives_a_new_plan_revision(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    """Review Focus 2: the agent's new reason does not stand beside the owner's tier."""
    plan = await a_plan(service, meridian_store, design.low[C3])
    await queue.build(design.tdd, operator())
    await queue.set_tier(design.tdd, plan, W3, "complex")
    await plan_tier_is(service, meridian_store, plan, "small", "One more refusal.")
    rebuilt = await queue.build(design.tdd, operator())
    assert tier_of(rebuilt, W3) == ("complex", None, True)
    assert rebuilt.notes == ()

    await plan_tier_is(service, meridian_store, plan, "complex", "Two writers.")
    rebuilt = await queue.build(design.tdd, operator())
    assert tier_of(rebuilt, W3) == ("complex", "Two writers.", False)


async def test_a_tier_is_refused_as_a_move_is(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = await a_plan(service, meridian_store, design.low[C3])
    with pytest.raises(MoveRefused, match=f"^{W3} is not in the queue$"):
        await queue.set_tier(design.tdd, plan, W3, "small")  # no queue yet
    built = await queue.build(design.tdd, operator())
    for plan_id, work_order in ((plan, "WO-ACME3-09"), (uuid4(), W3)):
        with pytest.raises(MoveRefused, match=f"^{work_order} is not in the queue$"):
            await queue.set_tier(design.tdd, plan_id, work_order, "small")
    with pytest.raises(ValueError, match="^tier must be small, standard or complex, not 'huge'$"):
        await queue.set_tier(design.tdd, plan, W3, "huge")
    assert await queue.view(design.tdd) == built

    save = meridian_store.save_queue_entries

    async def rebuilt_first(*args: object) -> object:
        await queue.build(design.tdd, operator())  # the other tab, between read and save
        return await save(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(meridian_store, "save_queue_entries", rebuilt_first)
    with pytest.raises(MoveRefused, match="^The queue was rebuilt. Reload the page.$"):
        await queue.set_tier(design.tdd, plan, W3, "small")
    after = await queue.view(design.tdd)
    assert after is not None and after.entries == built.entries


@pytest.mark.fresh_schema
async def test_a_queue_stored_before_the_tier_reads_and_moves(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    """Review Focus 1: the rollback of 0038 drops the tier columns, so the rows are old ones."""
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    built = await queue.build(design.tdd, operator())
    for action in ("rollback", "apply"):
        await asyncio.to_thread(run, meridian_store, action, "0038-work-order-tier")
    assert await queue.view(design.tdd) == built
    moved = await queue.move(design.tdd, plans[C3], W3, "later")
    assert waves(moved) == {W1: 1, W3: 2, W2: 2}
    assert {tier_of(moved, w) for w in (W1, W2, W3)} == {("standard", None, False)}


async def test_a_v27_plan_saves_ratifies_and_queues_under_v28(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    """Review Focus 4: a plan with no tier is complete."""
    v27 = AuthoringService(meridian_store, load_declaration(27))
    plan = await a_plan(v27, meridian_store, design.low[C3])
    row = await meridian_store.latest_revision(plan)
    assert row is not None and row.declaration_version == 27
    assert (await service.document_view(plan)).document.state == "ratified"
    assert tier_of(await queue.build(design.tdd, operator()), W3) == (
        "standard",
        None,
        False,
    )

    await edit(service, meridian_store, plan, "work-orders", 0, goal="It serves all.")
    await ratify(service, meridian_store, plan)
    row = await meridian_store.latest_revision(plan)
    assert row is not None and row.declaration_version == 31
    assert "tier" not in (await latest(meridian_store, plan)).structured["work-orders"][0]
    assert tier_of(await queue.build(design.tdd, operator()), W3) == (
        "standard",
        None,
        False,
    )
