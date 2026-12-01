"""An item id is never given to a second item (MERIDIAN-116): the id of a deleted item
stays a gap, also when it was the highest of its section."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from test_frd import accept_all, latest
from test_low_level_state import C3, Design, design, service  # noqa: F401 (fixtures)
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.identity import agent, operator


async def test_the_id_of_a_deleted_last_item_is_not_given_again(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    low = await latest(meridian_store, design.low[C3])
    flow = str(low.structured["flows"][0]["id"])
    scenario = str(low.structured["integration-scenarios"][0]["id"])
    plan_id = (await service.start_child(design.low[C3], operator())).id
    assert await meridian_store.used_item_ids(plan_id) == frozenset()
    order = {"title": "Serve", "goal": "The web serves a page.", "builds": [flow], "area": ["Web"]}
    await add(service, meridian_store, plan_id, "work-orders", order | {"proof": [scenario]})
    await add(service, meridian_store, plan_id, "work-orders", order | {"no_proof": "Set-up."})
    first, second = (await latest(meridian_store, plan_id)).structured["work-orders"]
    assert (first["id"], second["id"]) == ("WO-ACME3-01", "WO-ACME3-02")

    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    drop = {"section": "work-orders", "action": "delete", "block_id": second["block_id"]}
    await service.submit_suggestions(
        plan_id, [("It goes.", [drop])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan_id)
    assert await meridian_store.used_item_ids(plan_id) == {"WO-ACME3-01", "WO-ACME3-02"}

    # by the owner's hand, and by an agent's suggestion: the two ways to a new item
    await add(service, meridian_store, plan_id, "work-orders", order | {"no_proof": "Set-up."})
    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    new = {"section": "work-orders", "action": "insert", "block_id": None, "after": None,
           "item": order | {"label": "NEW-1", "no_proof": "More set-up."}}  # fmt: skip
    await service.submit_suggestions(
        plan_id, [("One more.", [new])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan_id)
    ids = [o["id"] for o in (await latest(meridian_store, plan_id)).structured["work-orders"]]
    assert ids == ["WO-ACME3-01", "WO-ACME3-03", "WO-ACME3-04"]
