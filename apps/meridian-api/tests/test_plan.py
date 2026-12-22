"""Write the plan (docs/components/plan.md §4): the flag and the route on a document that
is no plan; the integration plan's start route and its state in the replies. The run itself
is tested with the runner (meridian-core, test_plan_runner)."""

import asyncio
from dataclasses import dataclass
from uuid import UUID

import httpx
from conftest import FakeEngine
from test_component_dependencies_api import (
    C1,
    C2,
    K2,
    a_low_level,
    a_plan,
    a_tdd,
    components,
    put,
    reviewed,
    structured,
)
from test_decisions import ratify_only
from test_low_level import COMP, ratified_tdd
from test_slice2 import detail, turn

from meridian.adapters.api import AppDeps
from meridian.application.identity import agent, operator
from meridian.domain.docmodel import ReviewItem


async def test_only_a_plan_offers_the_plan_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    for document_id in (tdd_id, low_id):
        assert (await detail(client, document_id))["can_plan"] is False
        refused = await client.post(f"/documents/{document_id}/plan")
        assert refused.status_code == 400
        assert refused.json()["detail"] == "Only a plan can be planned"


# The integration plan (integration plan spec, "What code changes": API).

NOT_WRITTEN = "The integration plan is not written."
NOT_RATIFIED = "The integration plan is not ratified."


@dataclass
class Project:
    tdd: str
    low: dict[str, str]  # by component
    plan: dict[str, str]  # the component plans, by component
    wo: dict[str, str]  # the work order of each component plan
    criterion: str  # proven elsewhere by the Store


async def project(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    *,
    ratified: tuple[str, ...] = (C1, C2),
) -> Project:
    """Api (C1) provides K2.read_stock, Store (C2) calls it; the TDD's key flow uses it. Each
    component has a ratified low-level TDD and a plan with one work order; the plans of
    `ratified` are ratified. The Store's low-level TDD says one criterion is proven elsewhere."""
    tdd_id = await a_tdd(client, engine, deps, more=(("C2", "Store"),))
    await put(deps, tdd_id, "key-flows", {"name": "Read stock", "uses": [f"{K2}.read_stock"], "steps": "Store asks Api."})  # fmt: skip
    await reviewed(deps, tdd_id)
    await ratify_only(client, tdd_id)
    frd = (await deps.service.ancestors(UUID(tdd_id)))["frd"].structured
    criterion = str(frd["acceptance-criteria"][0]["id"])
    low, plan, wo = {}, {}, {}
    for component in (C1, C2):
        elsewhere = (criterion,) if component == C2 else ()
        # the Api realizes each requirement and its scenario names each criterion: each
        # criterion has a path to a work order (I8)
        names = tuple(str(i["id"]) for s in ("functional-requirements", "acceptance-criteria") for i in frd[s]) if component == C1 else ()  # fmt: skip
        low[component] = await a_low_level(client, deps, tdd_id, component, ratify=True, proven_elsewhere=elsewhere, names=names)  # fmt: skip
        plan[component] = await a_plan(deps, low[component])
        wo[component] = (await structured(deps, plan[component]))["work-orders"][0]["id"]
        if component in ratified:
            await reviewed(deps, plan[component])
            await ratify_only(client, plan[component])
    return Project(tdd_id, low, plan, wo, criterion)


async def reviewed_all(deps: AppDeps, plan: str) -> None:
    """A succeeded review of all plans with no finding: the integration plan's Ratify needs
    a current one (MERIDIAN-132)."""
    tdd = (await deps.service.document_view(UUID(plan))).document.parent_id
    assert tdd is not None
    sources = await deps.service.plan_review.review_sources(tdd)
    read = {
        "documents": {str(k): str(v) for k, v in sources.items()},
        "dependencies": 0,
        "scenarios": 0,
    }
    run = await deps.service.start_run(
        UUID(plan), "system-review", sources[UUID(plan)], sources=read
    )
    await deps.service.plan_review.store_system_review(run.id, [], agent(), attempts=1, usage=None)


async def written(deps: AppDeps, p: Project, plan: str | None = None) -> str:
    """The integration plan of `p` (`plan`, or a new one with its summary), written without a
    run: one scenario of the key flow and one work order that waits for both component work
    orders. No check of it fails."""
    if plan is None:
        plan = str((await deps.service.start_child(UUID(p.tdd), operator(), child_type="integration-plan")).id)  # fmt: skip
        await put(deps, plan, "integration-summary", {"goal": "The system reads stock.", "environment": "Local.", "checks": ["make e2e"]})  # fmt: skip
    flow_id = (await structured(deps, p.tdd))["key-flows"][0]["id"]
    await put(deps, plan, "system-scenarios", {"name": "Read stock", "flows": [flow_id], "criteria": [p.criterion], "components": [C1, C2], "given": "Stock.", "steps": "Store asks Api.", "expected": "The stock."})  # fmt: skip
    sys_id = (await structured(deps, plan))["system-scenarios"][0]["id"]
    await put(deps, plan, "integration-work-orders", {"title": "Read stock end to end", "goal": "Store reads stock from Api.", "proof": [sys_id], "waits": [p.wo[C1], p.wo[C2]]})  # fmt: skip
    return plan


async def question(deps: AppDeps, doc_id: str, section: str) -> None:
    await deps.service.raise_items(UUID(doc_id), [ReviewItem(kind="question", rating="advisory", section=section, item=None, note="Why?")], agent())  # fmt: skip


async def test_the_integration_plan_start_waits_for_each_ratified_plan(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps, ratified=(C1,))
    shown = await components(client, p.tdd)
    assert [c["id"] for c in shown["components"]] == [C1, C2]  # no row "Integration plan"
    assert shown["integration_plan"] is None
    said = (
        "The integration plan needs a ratified plan of each component. Not ready: Store: the"
        " plan is not ratified"
    )
    assert shown["integration_ready"] == {"ready": False, "not_ready": [{"component": C2, "name": "Store", "reason": "the plan is not ratified"}], "reason": said}  # fmt: skip
    assert shown["problems"][-1] == {"kind": "no-integration-plan", "text": NOT_WRITTEN, "document_id": None}  # fmt: skip
    refused = await client.post(f"/documents/{p.tdd}/integration-plan")
    assert refused.status_code == 400
    assert refused.json()["detail"] == said
    assert await deps.service.integration_plan_of(UUID(p.tdd)) is None
    not_tdd = await client.post(f"/documents/{p.plan[C1]}/integration-plan")
    assert not_tdd.status_code == 400 and not_tdd.json()["detail"] == "not a TDD"


async def test_the_route_starts_the_integration_plan_and_its_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    shown = await components(client, p.tdd)
    assert shown["integration_ready"] == {"ready": True, "not_ready": [], "reason": None}
    engine.gate = asyncio.Event()  # the run works until the gate opens
    started = await client.post(f"/documents/{p.tdd}/integration-plan")
    assert started.status_code == 202, started.text
    assert set(started.json()) == {"run"} and started.json()["run"]["verb"] == "plan"
    doc = await deps.service.integration_plan_of(UUID(p.tdd))
    assert doc is not None
    shown = await components(client, p.tdd)
    assert [c["id"] for c in shown["components"]] == [C1, C2]
    assert shown["integration_plan"] == {"id": str(doc.id), "state": "draft", "scenario_count": 0, "work_order_count": 0, "waiting_items": 0, "waiting_suggestions": 0, "running": True}  # fmt: skip
    assert shown["problems"] == [{"kind": "integration-plan-not-ratified", "text": NOT_RATIFIED, "document_id": str(doc.id)}]  # fmt: skip
    # the TDD's children are its components: the components table has no "Integration plan"
    assert [c["item"] for c in (await detail(client, p.tdd))["children"]] == [C1, C2]
    engine.gate.set()


WAITS = "The integration plan has a suggestion that waits on you: accept or reject it first"


async def test_a_waiting_suggestion_holds_the_start(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """Final review 1: the run's result is a suggestion, so the plan's counts are 0 while it
    waits; /components says it waits and gives the start rule's text, and a start refuses."""
    p = await project(client, engine, deps)
    flow_id = (await structured(deps, p.tdd))["key-flows"][0]["id"]
    changes = [
        {"section": section, "action": "insert", "block_id": None, "after": None, "item": item}
        for section, item in (
            ("integration-summary", {"goal": "G.", "environment": "Local.", "checks": ["make e2e"]}),
            ("system-scenarios", {"label": "S1", "name": "Read stock", "flows": [flow_id], "criteria": [p.criterion], "components": [C1, C2], "given": "Stock.", "steps": "Store asks Api.", "expected": "The stock."}),
            ("integration-work-orders", {"label": "I1", "title": "Read stock", "goal": "G.", "proof": ["S1"], "waits": [p.wo[C1], p.wo[C2]]}),
        )
    ]  # fmt: skip
    engine.script = [turn({"suggestions": [{"reason": "The plan.", "changes": changes}], "review_items": []})]  # fmt: skip
    assert (await client.post(f"/documents/{p.tdd}/integration-plan")).status_code == 202
    await deps.coordinator.wait_idle()
    shown = await components(client, p.tdd)
    plan = shown["integration_plan"]
    assert (plan["work_order_count"], plan["waiting_suggestions"], plan["running"]) == (0, 1, False)
    assert shown["integration_ready"] == {"ready": False, "not_ready": [], "reason": WAITS}
    refused = await client.post(f"/documents/{p.tdd}/integration-plan")
    assert refused.status_code == 400 and refused.json()["detail"] == WAITS


async def test_an_integration_work_order_that_waits_on_another_names_the_plan(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """Final review 6: the "waits-on" line of an integration work order that waits on one of
    its own plan names the plan, not an empty component."""
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    first = (await structured(deps, plan))["integration-work-orders"][0]["id"]
    sys_id = (await structured(deps, plan))["system-scenarios"][0]["id"]
    await put(deps, plan, "integration-work-orders", {"title": "After", "goal": "More.", "proof": [sys_id], "waits": [p.wo[C1]], "depends_on": [first]})  # fmt: skip
    await reviewed(deps, plan)
    await reviewed_all(deps, plan)
    await ratify_only(client, plan)
    # the Store plan goes back to draft: the first waits for it, the second for the first
    one = (await structured(deps, p.plan[C2]))["work-orders"][0]
    await put(deps, p.plan[C2], "work-orders", {"title": "Extra", "goal": "More.", "builds": one["builds"], "proof": one["proof"]})  # fmt: skip
    queue = (await client.post(f"/documents/{p.tdd}/queue")).json()
    [line] = [w for w in queue["waiting"] if w["kind"] == "waits-on" and w["component"] == "integration"]  # fmt: skip
    assert line["subject_name"] == f"{first} of the Integration plan"


async def test_components_counts_the_integration_plan(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    await question(deps, plan, "integration-summary")
    shown = (await components(client, p.tdd))["integration_plan"]
    assert (shown["scenario_count"], shown["work_order_count"], shown["waiting_items"]) == (1, 1, 1)


async def test_an_integration_plan_places_the_items_of_the_frd(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    frd_id = (await detail(client, p.tdd))["parent_id"]
    place = (await detail(client, plan))["item_places"][p.criterion]
    assert place["document_id"] == frd_id


async def test_can_plan_on_an_integration_plan(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """An open question does not hold an integration plan (it has no owner question); its
    integration work orders hide the button."""
    p = await project(client, engine, deps)
    plan = str((await deps.service.start_child(UUID(p.tdd), operator(), child_type="integration-plan")).id)  # fmt: skip
    await put(deps, plan, "integration-summary", {"goal": "G.", "environment": "Local.", "checks": ["make e2e"]})  # fmt: skip
    await question(deps, plan, "integration-summary")
    assert (await detail(client, plan))["can_plan"] is True
    await written(deps, p, plan)
    assert (await detail(client, plan))["can_plan"] is False


async def test_can_plan_on_a_component_plan_waits_for_its_questions(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps, more=(("C2", "Store"),))
    low = await a_low_level(client, deps, tdd_id, C1, ratify=True)
    plan = str((await deps.service.start_child(UUID(low), operator())).id)
    await put(deps, plan, "plan-summary", {"goal": "It serves.", "checks": ["scripts/check.sh"]})
    assert (await detail(client, plan))["can_plan"] is True
    await question(deps, plan, "plan-summary")
    assert (await detail(client, plan))["can_plan"] is False


async def test_can_plan_on_a_component_plan_waits_for_its_suggestion(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """MERIDIAN-134: the run's plan is a suggestion; while it waits, the Work Orders section
    is empty but "Write the plan" is not offered."""
    tdd_id = await a_tdd(client, engine, deps, more=(("C2", "Store"),))
    low = await a_low_level(client, deps, tdd_id, C1, ratify=True)
    plan = str((await deps.service.start_child(UUID(low), operator())).id)
    await put(deps, plan, "plan-summary", {"goal": "It serves.", "checks": ["scripts/check.sh"]})
    content = await structured(deps, low)
    order = {"label": "W1", "title": "Serve", "goal": "It serves.", "builds": [content["flows"][0]["id"], *(i["id"] for i in content["contract-details"])], "proof": [content["integration-scenarios"][0]["id"]]}  # fmt: skip
    change = {"section": "work-orders", "action": "insert", "block_id": None, "after": None, "item": order}  # fmt: skip
    engine.script = [turn({"suggestions": [{"reason": "The plan.", "changes": [change]}], "review_items": []})]  # fmt: skip
    assert (await client.post(f"/documents/{plan}/plan")).status_code == 202
    await deps.coordinator.wait_idle()
    shown = await detail(client, plan)
    assert len(shown["suggestions"]) == 1
    assert shown["can_plan"] is False


async def test_the_integration_plan_reply_groups_its_waits(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    got = (await detail(client, plan))["integration"]
    iwo = (await structured(deps, plan))["integration-work-orders"][0]["id"]
    assert got["waits"] == {
        iwo: [
            {"component": C1, "name": "Api", "work_orders": [{"id": p.wo[C1], "plan_id": p.plan[C1]}]},
            {"component": C2, "name": "Store", "work_orders": [{"id": p.wo[C2], "plan_id": p.plan[C2]}]},
        ]
    }  # fmt: skip
    assert got["proven_elsewhere"] == {p.criterion: "Store"}
    assert (await detail(client, p.plan[C1]))["integration"] is None


async def test_the_queue_shows_the_integration_plan(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    queue = (await client.post(f"/documents/{p.tdd}/queue")).json()
    assert queue["not_in_queue"] == [{"component": "integration", "name": "Integration plan", "reason": "no integration plan", "document_id": None}]  # fmt: skip

    plan = await written(deps, p)
    queue = (await client.post(f"/documents/{p.tdd}/queue")).json()
    assert queue["not_in_queue"] == [{"component": "integration", "name": "Integration plan", "reason": "the integration plan is not ratified", "document_id": plan}]  # fmt: skip

    await reviewed(deps, plan)
    await reviewed_all(deps, plan)
    await ratify_only(client, plan)
    queue = (await client.post(f"/documents/{p.tdd}/queue")).json()
    assert queue["not_in_queue"] == []
    assert [c["id"] for c in queue["plans"]] == [C1, C2]  # no row "Integration plan"
    last = queue["waves"][-1]["entries"]
    iwo = (await structured(deps, plan))["integration-work-orders"][0]["id"]
    assert [(e["work_order"], e["plan_id"], e["component"], e["component_name"]) for e in last] == [(iwo, plan, "integration", "Integration plan")]  # fmt: skip
    assert last[0]["needs"] == [f"{C1}/{p.wo[C1]}", f"{C2}/{p.wo[C2]}"]

    # the Store plan goes back to draft: the integration work order waits for its wait
    first = (await structured(deps, p.plan[C2]))["work-orders"][0]
    await put(deps, p.plan[C2], "work-orders", {"title": "Extra", "goal": "More.", "builds": first["builds"], "proof": first["proof"]})  # fmt: skip
    queue = (await client.post(f"/documents/{p.tdd}/queue")).json()
    assert queue["waiting"][-1] == {
        "component": "integration", "component_name": "Integration plan",
        "kind": "wait-not-queued", "subject": p.wo[C2],
        "subject_name": f"{p.wo[C2]} of the Store, which is not in the queue (the plan is not ratified)",
        "provider_name": "Store", "document_id": p.plan[C2], "work_orders": [iwo],
    }  # fmt: skip


async def test_the_integration_plan_reply_names_the_tdd_items(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """MERIDIAN-136: the page shows a key flow and a component by name, then its id."""
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    flow_id = (await structured(deps, p.tdd))["key-flows"][0]["id"]
    names = (await detail(client, plan))["integration"]["names"]
    assert (names[flow_id], names[C1], names[C2]) == ("Read stock", "Api", "Store")
