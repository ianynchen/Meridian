"""The plan of a low-level TDD (docs/components/plan.md): a ratified low-level TDD starts
it, and its gate needs each flow and each scenario of the low-level TDD in a work order."""

from uuid import uuid4

import pytest
from test_frd import latest
from test_low_level_state import C3, Design, design, service, state  # noqa: F401 (fixtures)
from test_tdd_ratify import add, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed, RatificationRefused
from meridian.application.identity import engine, operator
from meridian.application.ports import NewReviewRequest
from meridian.domain.authoring import StoredContent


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

    order = {"title": "Serve a page", "goal": "The web serves a page."}
    with pytest.raises(ChecksFailed, match="work-order-proof"):  # a save refuses check 4
        await add(service, meridian_store, plan.id, "work-orders", order | {"builds": [flow]})
    await add(service, meridian_store, plan.id, "work-orders",
              order | {"builds": [flow], "proof": [scenario]})  # fmt: skip
    await ratify(service, meridian_store, plan.id)
    assert await state(meridian_store, plan.id) == "ratified"


async def test_a_ratified_plan_gives_its_design_clarifications_to_the_low_level_tdd(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Design,  # noqa: F811
) -> None:
    low_id = design.low[C3]
    low = await latest(meridian_store, low_id)
    plan = await service.start_child(low_id, operator())
    flow = str(low.structured["flows"][0]["id"])
    entry = {"about": flow, "question": "Which level?", "answer": "info.", "source": "owner"}
    await add(service, meridian_store, plan.id, "clarifications", entry | {"home": "design"})
    await add(service, meridian_store, plan.id, "clarifications",
              entry | {"question": "One file?", "home": "plan"})  # fmt: skip
    await add(service, meridian_store, plan.id, "plan-summary",
              {"goal": "The web serves a page.", "checks": ["scripts/check.sh"]})  # fmt: skip
    await add(service, meridian_store, plan.id, "work-orders", {
        "title": "Serve a page", "goal": "The web serves a page.", "builds": [flow],
        "proof": [str(low.structured["integration-scenarios"][0]["id"])],
        "keeps": ["PC-ACME3-01"],
    })  # fmt: skip
    # a review of the design is open: nothing is written, and the plan is not ratified
    revision = await meridian_store.latest_revision(low_id)
    assert revision is not None
    request = NewReviewRequest(uuid4(), low_id, revision.id, "requested")
    await meridian_store.add_review_request(request)
    with pytest.raises(RatificationRefused, match="cannot take the clarifications"):
        await ratify(service, meridian_store, plan.id)
    assert not (await latest(meridian_store, low_id)).structured.get("clarifications")
    await service.complete_review(low_id, request.id, actor=engine())
    await ratify(service, meridian_store, plan.id)

    # only the entry with the home `design`, with an id of the design and no `home`
    [copied] = (await latest(meridian_store, low_id)).structured["clarifications"]
    assert (copied["id"], copied["question"]) == ("CL-ACME3-01", "Which level?")
    assert "home" not in copied
    revision = await meridian_store.latest_revision(low_id)
    assert revision is not None and (revision.note or "").startswith("Amendment: 1 clarification")
    # the two stay ratified: the plan pins the new ratification of its design
    assert await state(meridian_store, low_id) == "ratified"
    assert await state(meridian_store, plan.id) == "ratified"
    assert (await service.gate(plan.id)).reasons == ()


async def test_coverage_leaves_out_an_item_of_the_parent_that_has_no_id(
    service: AuthoringService,  # noqa: F811
    design: Design,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A design ratified before v18 has modules with no id (the plan trial of 2026-12-01).
    plan = await service.start_child(design.low[C3], operator())
    real = service.ancestors_of

    async def old_design(doc: object) -> dict[str, StoredContent]:
        found = await real(doc)  # type: ignore[arg-type]
        low = found["low-level-tdd"]
        flows = [{k: v for k, v in i.items() if k != "id"} for i in low.structured["flows"]]
        found["low-level-tdd"] = low.model_copy(
            update={"structured": {**low.structured, "flows": flows}}
        )
        return found

    monkeypatch.setattr(service, "ancestors_of", old_design)
    assert "Flows" not in {c.section for c in await service.coverage(plan.id)}
