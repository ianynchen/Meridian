"""The plan of a low-level TDD (docs/components/plan.md): a ratified low-level TDD starts
it, and its gate needs each flow and each scenario of the low-level TDD in a work order."""

import pytest
from test_frd import latest
from test_low_level_state import C3, Design, design, service, state  # noqa: F401 (fixtures)
from test_tdd_ratify import add, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed, RatificationRefused
from meridian.application.identity import operator


async def test_a_ratified_low_level_tdd_starts_its_plan_and_the_plan_ratifies_when_whole(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Design,  # noqa: F811
) -> None:
    low_id = design.low[C3]
    low = await latest(meridian_store, low_id)
    plan = await service.start_child(low_id, operator())
    assert (plan.doc_type, plan.prefix, plan.parent_id) == ("plan", low.prefix, low_id)
    first = await latest(meridian_store, plan.id)
    assert first.structured["parent-low-level-tdd-link"][0]["low_level_tdd"] == str(low_id)

    await add(service, meridian_store, plan.id, "plan-summary",
              {"goal": "The web serves a page.", "checks": ["scripts/check.sh"]})  # fmt: skip
    flow = str(low.structured["flows"][0]["id"])
    scenario = str(low.structured["integration-scenarios"][0]["id"])
    reasons = (await service.gate(plan.id)).reasons
    assert f"Work Orders: no work-orders.builds names {flow}" in reasons, reasons
    assert f"Work Orders: no work-orders.proof names {scenario}" in reasons, reasons
    with pytest.raises(RatificationRefused):
        await ratify(service, meridian_store, plan.id)

    order = {"title": "Serve a page", "goal": "The web serves a page.", "area": ["Web"]}
    with pytest.raises(ChecksFailed, match="work-order-proof"):  # a save refuses check 4
        await add(service, meridian_store, plan.id, "work-orders", order | {"builds": [flow]})
    await add(service, meridian_store, plan.id, "work-orders",
              order | {"builds": [flow], "proof": [scenario]})  # fmt: skip
    await ratify(service, meridian_store, plan.id)
    assert await state(meridian_store, plan.id) == "ratified"
