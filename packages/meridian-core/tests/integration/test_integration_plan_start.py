"""A TDD has two child types: a low-level TDD per component and one integration plan
(integration plan spec, "What code changes": "Child types", "Readers of a TDD's children")."""

from uuid import UUID

import pytest
from test_frd import reviewed
from test_low_level_start import C1, C2, ratified_tdd, service  # noqa: F401
from test_low_level_state import parent_changed
from test_tdd_ratify import add, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, RatificationRefused, WorkQueueService
from meridian.application.identity import operator
from meridian.application.ports import ChildExists


async def two_components(service: AuthoringService, store: MeridianStore) -> UUID:  # noqa: F811
    """A ratified TDD with a low-level TDD for C1 and for C2."""
    _, tdd_id = await ratified_tdd(service, store)
    for component in (C1, C2):
        await service.start_child(tdd_id, operator(), component)
    return tdd_id


async def test_a_tdd_with_low_level_tdds_starts_its_integration_plan(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
):
    tdd_id = await two_components(service, meridian_store)
    tdd = await meridian_store.get_document(tdd_id)
    assert tdd is not None
    plan = await service.start_child(tdd_id, operator(), child_type="integration-plan")
    assert (plan.doc_type, plan.title, plan.prefix, plan.stream, plan.parent_id) == (
        "integration-plan",
        "Integration plan",
        tdd.prefix,
        "design",
        tdd_id,
    )
    assert await service.integration_plan_of(tdd_id) == plan
    with pytest.raises(ChildExists, match="already has its integration plan$"):
        await service.start_child(tdd_id, operator(), child_type="integration-plan")


async def test_the_components_readers_leave_the_integration_plan_out(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
):
    tdd_id = await two_components(service, meridian_store)
    unclaimed = await service.unclaimed(tdd_id)
    await service.start_child(tdd_id, operator(), child_type="integration-plan")
    assert [c.doc_type for c in await service.component_children(tdd_id)] == [
        "low-level-tdd",
        "low-level-tdd",
    ]
    assert [d.component for d in await service.component_documents(tdd_id)] == [C1, C2]
    built = await queue.build(tdd_id, operator())
    assert set(built.status) == {C1, C2}
    assert await service.unclaimed(tdd_id) == unclaimed
    assert C1 not in unclaimed and C2 not in unclaimed


async def test_the_run_lock_and_the_parent_change_rule_include_it(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
):
    tdd_id = await two_components(service, meridian_store)
    plan = await service.start_child(tdd_id, operator(), child_type="integration-plan")
    # the parent-change rule: a new TDD revision ratified sends the integration plan back
    before = await parent_changed(service, plan.id)
    await add(service, meridian_store, tdd_id, "components",
              {"label": "C3", "name": "Web", "op": "add", "responsibility": "Shows.",
               "module": "Web", "module_op": "new", "repo": "web"})  # fmt: skip
    await ratify(service, meridian_store, tdd_id)
    assert await parent_changed(service, plan.id) - before == 1
    # the run lock: a run on the integration plan holds the TDD's Ratify
    await add(service, meridian_store, tdd_id, "risks", {"risk": "Load.", "mitigation": "Cache."})
    await reviewed(service, tdd_id)
    await service.start_run(plan.id, "plan", None)
    latest = await meridian_store.latest_revision(tdd_id)
    assert latest is not None
    with pytest.raises(RatificationRefused) as err:
        await service.ratify(tdd_id, revision_seq=latest.seq, actor=operator())
    assert err.value.reason == "The integration plan has a run working; wait for it to finish"
    assert (await service.gate(tdd_id)).reasons[0] == err.value.reason
