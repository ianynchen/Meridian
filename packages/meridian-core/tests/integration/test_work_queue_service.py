"""The work queue of a TDD through the real store
(docs/superpowers/specs/2026-12-06-work-queue-design.md, "What enters the queue", "Out of
date", "Rebuild", "A cycle"): the build reads each component's plan at its latest ratified
revision, a read adds only the out-of-date notices, and a move changes one wave."""

from dataclasses import dataclass, replace
from uuid import UUID, uuid4

import pytest
from test_component_dependencies import K2, STOCK, a_flow, old_tdd
from test_frd import latest
from test_low_level_state import C1, C2, C3, K1, READ, add_scenarios, edit, service  # noqa: F401
from test_tdd_ratify import add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring import service as authoring_service
from meridian.application.docmodel.queue import MoveRefused, QueueCycle, Waiting
from meridian.application.identity import operator

#: The work order of each component's plan (one each, the plan's prefix is the low-level's).
W1, W2, W3 = "WO-ACME1-01", "WO-ACME2-01", "WO-ACME3-01"


@dataclass
class Queue:
    tdd: UUID
    low: dict[str, UUID]  # by component


@pytest.fixture
async def design(service: AuthoringService, meridian_store: MeridianStore) -> Queue:  # noqa: F811
    """A ratified TDD with Api (C1, provides K1), Store (C2, calls K1) and Web (C3), and a
    ratified low-level TDD per component; no plan yet."""
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    for label, name in (("C2", "Store"), ("C3", "Web")):
        await add(service, meridian_store, tdd_id, "components",
                  {"label": label, "name": name, "op": "add", "responsibility": "Does."})  # fmt: skip
    await add(service, meridian_store, tdd_id, "risks", {"risk": "Load.", "mitigation": "Cache."})
    await edit(service, meridian_store, tdd_id, "contracts", 0, parties=[C1, C2], provider=C1)
    await ratify(service, meridian_store, tdd_id)
    low: dict[str, UUID] = {}
    flows = {C1: a_flow(implements=READ), C2: a_flow(calls=READ), C3: a_flow()}
    for component in (C1, C2, C3):
        doc = await service.start_child(tdd_id, operator(), component)
        if component != C3:
            await add(service, meridian_store, doc.id, "contract-details",
                      {"contract": K1, "operations": [READ], "detail": "Fields."})  # fmt: skip
        await add(service, meridian_store, doc.id, "design-summary", {"summary": "It serves."})
        await add(service, meridian_store, doc.id, "flows", flows[component])
        await add_scenarios(service, meridian_store, doc.id)
        await ratify(service, meridian_store, doc.id)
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
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    assert await service.queue_view(design.tdd) is None
    with pytest.raises(ValueError, match="not a TDD"):
        await service.build_queue(design.low[C1], operator())
    store_plan = await a_plan(service, meridian_store, design.low[C2])
    web_plan = await a_plan(service, meridian_store, design.low[C3])

    view = await service.build_queue(design.tdd, operator())
    assert view.status == {C1: "no-plan", C2: "queued", C3: "queued"}
    assert view.names == {C1: "Api", C2: "Store", C3: "Web"}
    assert view.plan_ids == {C2: store_plan, C3: web_plan}
    assert waves(view) == {W3: 1, W2: None}
    [store] = [e for e in view.entries if e.ref == (C2, W2)]
    assert store.waiting == Waiting("no-plan", C1)
    assert (view.built_by, view.notices, view.notes) == (operator().as_str(), (), ())
    assert await service.queue_view(design.tdd) == view

    # Api's plan is a draft: Api stays out, and Store's work order waits on it
    await a_plan(service, meridian_store, design.low[C1], ratified=False)
    assert await service.queue_view(design.tdd) == view  # the queue does not change by itself
    view = await service.build_queue(design.tdd, operator())
    assert view.status == {C1: "plan-not-ratified", C2: "queued", C3: "queued"}
    [store] = [e for e in view.entries if e.ref == (C2, W2)]
    assert store.waiting == Waiting("plan-not-ratified", C1)
    assert waves(view) == {W3: 1, W2: None}


async def test_a_cycle_in_old_data_refuses_and_keeps_the_queue(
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
    before = await service.build_queue(tdd_id, operator())
    assert waves(before) == {W2: None}  # it needs Api, which has no plan

    with monkeypatch.context() as pre_140:  # the save and the gate before the check existed
        pre_140.setattr(authoring_service, "check_across_components", lambda *_: [])
        await a_plan(service, meridian_store, lows[C1])
    with pytest.raises(QueueCycle, match="^Cycle: Api → Store → Api. Fix it in the TDD.$"):
        await service.build_queue(tdd_id, operator())
    after = await service.queue_view(tdd_id)  # the stored queue is the one before
    assert after is not None and after.notices == ("Api has a ratified plan now.",)
    assert replace(after, notices=()) == before


async def test_a_plan_back_to_draft_gives_a_notice_and_rebuild_drops_it(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    built = await service.build_queue(design.tdd, operator())
    assert waves(built) == {W1: 1, W3: 1, W2: 2}

    # the flow the Api plan builds changes: the plan goes back to draft
    await edit(service, meridian_store, design.low[C1], "flows", 0, name="serve all")
    read = await service.queue_view(design.tdd)
    assert read is not None and read.notices == ("The Api plan changed after this build.",)
    assert read.entries == built.entries

    rebuilt = await service.build_queue(design.tdd, operator())
    assert rebuilt.status[C1] == "plan-not-ratified"
    assert waves(rebuilt) == {W3: 1, W2: None}
    assert rebuilt.notices == ()


async def test_a_component_that_got_a_ratified_plan_gives_a_notice(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2):
        await a_plan(service, meridian_store, design.low[component])
    built = await service.build_queue(design.tdd, operator())
    await a_plan(service, meridian_store, design.low[C3])
    read = await service.queue_view(design.tdd)
    assert read is not None and read.notices == ("Web has a ratified plan now.",)
    assert read.entries == built.entries and read.status == built.status


async def test_the_tdd_and_a_low_level_tdd_ratified_again_give_notices(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, meridian_store, design.low[component])
    await service.build_queue(design.tdd, operator())
    await edit(service, meridian_store, design.tdd, "risks", 0, mitigation="Shed load.")
    await ratify(service, meridian_store, design.tdd)
    await edit(service, meridian_store, design.low[C2], "design-summary", 0, summary="It keeps.")
    await ratify(service, meridian_store, design.low[C2])
    read = await service.queue_view(design.tdd)
    # the change of its low-level TDD makes the Store plan a draft too
    assert read is not None and read.notices == (
        "The TDD changed after this build.",
        "The Store low-level TDD changed after this build.",
        "The Store plan changed after this build.",
    )


async def test_move_and_refusal_through_the_service(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    built = await service.build_queue(design.tdd, operator())
    with pytest.raises(MoveRefused, match=f"^{W2} needs it$"):
        await service.move_queue_entry(design.tdd, plans[C1], W1, "later")
    with pytest.raises(MoveRefused, match=f"^{W1} must come first$"):
        await service.move_queue_entry(design.tdd, plans[C2], W2, "earlier")
    for plan_id, work_order in ((plans[C3], "WO-ACME3-09"), (uuid4(), W3)):
        with pytest.raises(MoveRefused, match=f"^{work_order} is not in the queue$"):
            await service.move_queue_entry(design.tdd, plan_id, work_order, "later")
    assert await service.queue_view(design.tdd) == built

    moved = await service.move_queue_entry(design.tdd, plans[C3], W3, "later")
    assert waves(moved) == {W1: 1, W3: 2, W2: 2}
    assert [e.ref[1] for e in moved.entries if e.moved] == [W3]
    assert (moved.built_at, moved.built_by) == (built.built_at, built.built_by)
    assert await service.queue_view(design.tdd) == moved


async def test_rebuild_keeps_a_valid_move(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Queue,
) -> None:
    plans = {c: await a_plan(service, meridian_store, design.low[c]) for c in (C1, C2, C3)}
    await service.build_queue(design.tdd, operator())
    await service.move_queue_entry(design.tdd, plans[C3], W3, "later")
    rebuilt = await service.build_queue(design.tdd, operator())
    assert waves(rebuilt) == {W1: 1, W3: 2, W2: 2}
    assert [e.ref[1] for e in rebuilt.entries if e.moved] == [W3]
    assert rebuilt.notes == ()
