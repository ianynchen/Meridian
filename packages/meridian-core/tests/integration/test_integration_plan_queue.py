"""The work queue holds the integration work orders (integration plan spec, "The work queue"):
a build reads the integration plan's latest ratified revision, its work orders come after
their waits, and the stored sources and the out-of-date notices cover it."""

import pytest
from test_frd import accept_all, latest
from test_integration_plan_checks import IWO, W1B, Integration, design, reviewed_all  # noqa: F401
from test_low_level_state import C1, C2, edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_work_queue_service import W1, W2, three, waves

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.docmodel.queue import MoveRefused, Waiting
from meridian.application.identity import agent, operator

I = "integration"


async def test_an_integration_plan_that_is_not_ratified_is_not_in_the_queue(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
) -> None:
    view = await queue.build(design.tdd, operator())
    assert view.integration == "the integration plan is not ratified"
    assert [e.ref for e in view.entries if e.ref[0] == I] == []
    assert I not in view.status and I not in view.plan_ids

    other = await three(service, meridian_store)
    view = await queue.build(other.tdd, operator())
    assert view.integration == "no integration plan"


async def test_the_integration_work_order_comes_after_its_waits(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
) -> None:
    await reviewed_all(service, design.plan)
    await ratify(service, meridian_store, design.plan)
    view = await queue.build(design.tdd, operator())
    found = waves(view)
    assert found[IWO] == 1 + max(found[W1], found[W1B], found[W2])
    assert view.entries[-1].ref == (I, IWO)
    assert set(view.entries[-1].needs) == {(C1, W1), (C1, W1B), (C2, W2)}
    assert (view.integration, view.plan_ids[I], view.notices) == (None, design.plan, ())
    assert await queue.view(design.tdd) == view
    with pytest.raises(MoveRefused, match=f"^{IWO} is already last$"):
        await queue.move(design.tdd, design.plan, IWO, "later")
    with pytest.raises(MoveRefused, match="^An integration work order has no tier$"):
        await queue.set_tier(design.tdd, design.plan, IWO, "small")
    assert (view.entries[-1].tier, view.entries[-1].tier_set) == (None, False)
    assert await queue.view(design.tdd) == view


async def test_a_wait_gone_from_a_ratified_plan_is_not_in_the_queue(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
) -> None:
    """Review Focus 3: the Api plan is ratified again after the integration plan, without the
    work order that the integration plan waits for."""
    await reviewed_all(service, design.plan)
    await ratify(service, meridian_store, design.plan)
    await queue.build(design.tdd, operator())
    gone = (await latest(meridian_store, design.api_plan)).structured["work-orders"][1]
    base = await meridian_store.latest_revision(design.api_plan)
    assert base is not None and gone["id"] == W1B
    run = await service.start_run(design.api_plan, "revise", base.id)
    drop = {"section": "work-orders", "action": "delete", "block_id": gone["block_id"]}
    await service.submit_suggestions(
        design.api_plan, [("Set-up is in W1.", [drop])], [], agent(), run_id=run.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await accept_all(service, design.api_plan)
    await ratify(service, meridian_store, design.api_plan)

    rebuilt = await queue.build(design.tdd, operator())
    [entry] = [e for e in rebuilt.entries if e.ref[0] == I]
    assert (entry.wave, entry.waiting) == (None, Waiting("wait-not-queued", W1B, C1))
    assert rebuilt.status[C1] == "queued"  # so: the plan has no such work order now


async def test_a_queue_built_before_this_change_reads(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
) -> None:
    """A queue stored before the integration plan has no key `integration_plan`: a read takes
    it as no integration plan at the build."""
    await queue.build(design.tdd, operator())
    row = await meridian_store.queue(design.tdd)
    assert row is not None and "integration_plan" in row.sources
    old = {k: v for k, v in row.sources.items() if k != "integration_plan"}
    await meridian_store.replace_queue(design.tdd, row.built_by, old, row.entries)
    read = await queue.view(design.tdd)
    assert read is not None
    assert (read.integration, read.notices) == ("no integration plan", ())


async def test_the_integration_plan_ratified_after_the_build_gives_a_notice(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
) -> None:
    await queue.build(design.tdd, operator())
    await reviewed_all(service, design.plan)
    await ratify(service, meridian_store, design.plan)
    read = await queue.view(design.tdd)
    assert read is not None
    assert read.notices == ("The integration plan was ratified after this build.",)
    assert (await queue.build(design.tdd, operator())).notices == ()

    # an edit makes it a draft again
    await edit(service, meridian_store, design.plan, "integration-work-orders", 0,
               title="Read the orders end to end")  # fmt: skip
    read = await queue.view(design.tdd)
    assert read is not None
    assert read.notices == ("The integration plan changed after this build.",)
