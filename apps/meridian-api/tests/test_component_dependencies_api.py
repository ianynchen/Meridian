"""The dependencies between the components, served on read
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md, "API"): a plan's needs in
its detail, and the components of a TDD. Nothing is stored; the real store and the real
declaration, as the other API tests."""

from typing import Any
from uuid import UUID

import httpx
from conftest import FakeEngine
from test_decisions import READ_ORDERS, complete, ratify_only
from test_options import new_tdd
from test_slice2 import detail

from meridian.adapters.api import AppDeps
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.domain.docmodel import ReviewItem

C1, C2, C3 = "COMP-ACME-01", "COMP-ACME-02", "COMP-ACME-03"
K1, K2 = "CON-ACME-01", "CON-ACME-02"
READ_STOCK = {"name": "read_stock", "input": "An item id.", "output": "The stock.", "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip


def svc(deps: AppDeps | AuthoringService) -> AuthoringService:
    return deps if isinstance(deps, AuthoringService) else deps.service


async def put(
    deps: AppDeps | AuthoringService, doc_id: str | UUID, section: str, fields: dict[str, Any]
) -> None:
    doc = UUID(str(doc_id))
    latest = await svc(deps)._store.latest_revision(doc)
    assert latest is not None
    await svc(deps).add_item(doc, section, fields, base_seq=latest.seq, actor=operator())


async def reviewed(deps: AppDeps | AuthoringService, doc_id: str | UUID) -> None:
    for request in await svc(deps).review_requests(UUID(str(doc_id))):
        if request.completed_at is None:
            await svc(deps).complete_review(UUID(str(doc_id)), request.id, actor=engine())


async def structured(deps: AppDeps, doc_id: str | UUID) -> dict[str, Any]:
    latest = await deps.service._store.latest_revision(UUID(str(doc_id)))
    assert latest is not None
    return dict(latest.content["structured"])


def flow(**implements_or_calls: str) -> dict[str, Any]:
    step = {"step": "s1", "actor": "Api", "action": "serves", "uses": ["request"]}
    calls = {"calls": implements_or_calls.pop("calls")} if "calls" in implements_or_calls else {}
    return {
        "name": "serve", "inputs": ["request"], **implements_or_calls,
        "steps": [step | calls],
        "endings": [{"name": "served", "kind": "success", "after": "s1", "writes": "nothing", "returns": "the page"}],
    }  # fmt: skip


async def a_tdd(
    client: httpx.AsyncClient,
    engine_: FakeEngine,
    deps: AppDeps,
    more: tuple[tuple[str, str], ...] = (("C2", "Store"), ("C3", "Web")),
    parties: tuple[str, ...] = (C1, C2),
) -> str:
    """A ratified TDD with the components C1 and `more`; K2 has `parties`, provided by C1."""
    tdd_id = await new_tdd(client, engine_, deps)
    await complete(client, tdd_id)
    for label, name in more:
        await put(deps, tdd_id, "components", {"label": label, "name": name, "op": "add", "responsibility": "Does.", "module": name, "module_op": "new", "repo": name.lower()})  # fmt: skip
    await put(deps, tdd_id, "contracts", {"label": "K2", "name": "Stock API", "kind": "api", "op": "add", "parties": list(parties), "provider": C1, "description": "Reads stock.", "operations": [READ_STOCK]})  # fmt: skip
    await put(deps, tdd_id, "architecture-delta", {"label": "X2", "op": "add", "kind": "endpoint", "subject": "Stock", "driven_by": ["REQ-ACME-001"], "verification": "review-only", "contract": K2})  # fmt: skip
    await reviewed(deps, tdd_id)
    await ratify_only(client, tdd_id)
    return tdd_id


async def a_low_level(
    client: httpx.AsyncClient,
    deps: AppDeps,
    tdd_id: str,
    component: str,
    *,
    ratify: bool = False,
    proven_elsewhere: tuple[str, ...] = (),
    names: tuple[str, ...] = (),
) -> str:
    """The low-level TDD of `component`; C1 builds K2.read_stock, C2 calls it; its summary
    says the criteria `proven_elsewhere` are proven elsewhere. Ratified when `ratify` (a plan
    can start from it). `names`: the FRD requirements it realizes and the criteria of them
    that its scenario names."""
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": component})).json()[
        "id"
    ]
    if not ratify:
        return str(low_id)
    for contract, op in ((K1, READ_ORDERS), (K2, READ_STOCK)):
        if component == C1 or contract == K2:
            await put(deps, low_id, "contract-details", {"contract": contract, "operations": [f"{contract}.{op['name']}"], "detail": "Fields."})  # fmt: skip
    elsewhere = [{"entry": f"e{n}", "criterion": c, "reason": "The system proves it."} for n, c in enumerate(proven_elsewhere, 1)]  # fmt: skip
    await put(deps, low_id, "design-summary", {"summary": "It serves.", **({"proven_elsewhere": elsewhere} if elsewhere else {}), **({"realizes": [n for n in names if n.startswith("REQ-")]} if names else {})})  # fmt: skip
    await put(deps, low_id, "flows", flow(implements=f"{K2}.read_stock") if component == C1 else flow(calls=f"{K2}.read_stock"))  # fmt: skip
    content = await structured(deps, low_id)
    await put(deps, low_id, "integration-scenarios", {"name": "Serves.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E.", "contracts": [i["id"] for i in content["contract-details"]], "errors": [i["id"] for i in content.get("error-handling", ())], **({"requirements": list(names)} if names else {})})  # fmt: skip
    await reviewed(deps, low_id)
    await ratify_only(client, low_id)
    return str(low_id)


async def a_plan(deps: AppDeps, low_id: str) -> str:
    """A plan with one work order that builds the flow of the low-level TDD."""
    plan = await deps.service.start_child(UUID(low_id), operator())
    content = await structured(deps, low_id)
    await put(deps, plan.id, "plan-summary", {"goal": "It serves.", "checks": ["scripts/check.sh"]})
    await put(deps, plan.id, "work-orders", {"title": "Serve", "goal": "It serves.", "builds": [content["flows"][0]["id"], *(i["id"] for i in content["contract-details"])], "proof": [content["integration-scenarios"][0]["id"]]})  # fmt: skip
    return str(plan.id)


async def components(client: httpx.AsyncClient, tdd_id: str) -> dict[str, Any]:
    shown = await client.get(f"/documents/{tdd_id}/components")
    assert shown.status_code == 200, shown.text
    return dict(shown.json())


async def test_components_gives_steps_edges_and_problems(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    low1 = await a_low_level(client, deps, tdd_id, C1, ratify=True)
    low2 = await a_low_level(client, deps, tdd_id, C2)  # C2 calls K2: it needs C1
    await put(deps, low2, "flows", flow(calls=f"{K2}.read_stock"))
    plan1 = await a_plan(deps, low1)
    shown = await components(client, tdd_id)
    by_id = {c["id"]: c for c in shown["components"]}
    assert [c["id"] for c in shown["components"]] == [C1, C2, C3]
    assert [c["name"] for c in shown["components"]] == ["Api", "Store", "Web"]
    assert (by_id[C1]["step"], by_id[C2]["step"], by_id[C3]["step"]) == (1, 2, 1)
    assert by_id[C1]["low_level_id"] == low1 and by_id[C1]["plan_id"] == plan1
    assert by_id[C1]["plan_state"] == "draft" and by_id[C1]["work_order_count"] == 1
    assert by_id[C2]["low_level_id"] == low2 and by_id[C2]["plan_id"] is None
    assert by_id[C3]["low_level_id"] is None and by_id[C3]["low_level_state"] is None
    assert by_id[C2]["needs"] == [C1] and by_id[C1]["needed_by"] == [C2]
    assert shown["edges"] == [[C2, C1]] and shown["cycles"] == []
    problems = {(p["kind"], p["document_id"]) for p in shown["problems"]}
    assert ("no-low-level", tdd_id) in problems  # C3
    assert ("no-plan", low2) in problems
    assert ("plan-not-ratified", plan1) in problems
    texts = {p["text"] for p in shown["problems"]}
    assert {"Web: no low-level TDD", "Store: no plan", "Api: the plan is not ratified"} <= texts
    assert (by_id[C1]["waiting"], by_id[C2]["waiting"]) == (0, 0)
    await deps.service.raise_items(UUID(low2), [ReviewItem(kind="question", rating="advisory", section="design-summary", item=None, note="Why?")], agent())  # fmt: skip
    assert [c["waiting"] for c in (await components(client, tdd_id))["components"]] == [0, 1, 0]
    assert not any(p["kind"] in ("cycle", "not-built") for p in shown["problems"])


async def a_v24_tdd(
    client: httpx.AsyncClient,
    engine_: FakeEngine,
    deps: AppDeps,
    contracts: dict[str, str],
    parties: tuple[str, ...] = (C1, C2),
) -> tuple[str, AuthoringService]:
    """A TDD ratified before v25 (no `provider`): C1, C2 (and C3 when in `parties`), and a
    contract with `parties` for each K -> operation of `contracts` (a save refuses a cycle
    under v25)."""
    tdd_id = await new_tdd(client, engine_, deps)
    await complete(client, tdd_id)
    v24 = AuthoringService(deps.service._store, load_declaration(24))
    for label, name in (("C2", "Store"), ("C3", "Web"))[: len(parties) - 1]:
        await put(v24, tdd_id, "components", {"label": label, "name": name, "op": "add", "responsibility": "Does."})  # fmt: skip
    for label, op in contracts.items():
        await put(v24, tdd_id, "contracts", {"label": label, "name": f"{label} API", "kind": "api", "op": "add", "parties": list(parties), "description": "Reads.", "operations": [READ_STOCK | {"name": o} for o in op.split()]})  # fmt: skip
        await put(v24, tdd_id, "architecture-delta", {"label": f"X{label[1]}", "op": "add", "kind": "endpoint", "subject": label, "driven_by": ["REQ-ACME-001"], "verification": "review-only", "contract": f"CON-ACME-0{label[1]}"})  # fmt: skip
    await reviewed(v24, tdd_id)
    seq = (await deps.service._store.latest_revision(UUID(tdd_id))).seq  # type: ignore[union-attr]
    await v24.ratify(UUID(tdd_id), revision_seq=seq, actor=operator())
    return tdd_id, v24


async def test_components_of_a_cycle_are_listed_first_in_problems(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """K2 and K3 each have C1 and C2 as parties, and the flows make C1 the provider of K2 and
    C2 the provider of K3: a cycle by inference."""
    tdd_id, v24 = await a_v24_tdd(client, engine, deps, {"K2": "read_stock", "K3": "read_back"})
    for component, flow_op in ((C1, f"{K2}.read_stock"), (C2, "CON-ACME-03.read_back")):
        low_id = await a_low_level(client, deps, tdd_id, component)
        await put(v24, low_id, "flows", flow(implements=flow_op))
    shown = await components(client, tdd_id)
    assert shown["cycles"] == [[C1, C2]]
    assert [c["step"] for c in shown["components"]] == [None, None]
    assert shown["problems"][0] == {"kind": "cycle", "text": "Cycle: Api → Store → Api. Fix it in the TDD.", "document_id": tdd_id}  # fmt: skip


async def test_a_tdd_with_no_provider_shows_the_inferred_one_in_the_problems(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """K2 has two operations; C1's flow builds one, so C1 is its provider and misses the other.
    K3 has no flow at all: its provider is not known. The blocking check keeps reading the
    `provider` field only, so the low-level TDD has no finding."""
    tdd_id, v24 = await a_v24_tdd(client, engine, deps, {"K2": "read_stock read_more", "K3": "read_back"})  # fmt: skip
    low1 = await a_low_level(client, deps, tdd_id, C1)
    await put(v24, low1, "flows", flow(implements=f"{K2}.read_stock"))
    shown = await components(client, tdd_id)
    problems = [(p["kind"], p["text"], p["document_id"]) for p in shown["problems"]]
    assert ("not-built", f"Api: no flow builds {K2}.read_more", low1) in problems
    assert ("provider-unknown", "CON-ACME-03: provider not known: set it in the TDD", tdd_id) in problems  # fmt: skip
    assert not [r for r in (await deps.service.gate(UUID(low1))).reasons if "no flow builds" in r]


async def test_a_plan_detail_has_its_needs(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    low1 = await a_low_level(client, deps, tdd_id, C1, ratify=True)
    low2 = await a_low_level(client, deps, tdd_id, C2, ratify=True)
    plan1, plan2 = await a_plan(deps, low1), await a_plan(deps, low2)
    wo1 = (await structured(deps, plan1))["work-orders"][0]["id"]
    wo2 = (await structured(deps, plan2))["work-orders"][0]["id"]
    needs = (await detail(client, plan2))["needs"]
    [need] = needs["work_orders"][wo2]
    assert need == {"component": C1, "component_name": "Api", "work_orders": [wo1], "operations": [f"{K2}.read_stock"], "gap": None, "plan_id": plan1, "plan_state": "draft"}  # fmt: skip
    assert needs["components"] == [need]
    assert needs["needed_by"] == []
    provider = (await detail(client, plan1))["needs"]
    assert provider["work_orders"][wo1] == [] and provider["components"] == []
    assert provider["needed_by"] == [{"id": C2, "name": "Store", "plan_id": plan2, "plan_state": "draft"}]  # fmt: skip


async def test_a_document_that_is_not_a_plan_has_no_needs(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    low1 = await a_low_level(client, deps, tdd_id, C1)
    assert (await detail(client, tdd_id))["needs"] is None
    assert (await detail(client, low1))["needs"] is None


async def test_components_of_a_prd_is_a_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    prd_id = (await detail(client, tdd_id))["parent_id"]
    refused = await client.get(f"/documents/{prd_id}/components")
    assert refused.status_code == 400 and refused.json()["detail"] == "not a TDD"
    missing = await client.get("/documents/00000000-0000-0000-0000-000000000000/components")
    assert missing.status_code == 404


async def test_an_operation_that_no_flow_builds_is_a_problem_of_the_provider(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    low1 = await a_low_level(client, deps, tdd_id, C1)  # C1 provides K2 and has no flow
    shown = await components(client, tdd_id)
    assert {"kind": "not-built", "text": f"Api: no flow builds {K2}.read_stock", "document_id": low1} in shown["problems"]  # fmt: skip


async def test_a_plan_needing_a_component_with_no_plan_has_a_gap_row(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    await a_low_level(client, deps, tdd_id, C1, ratify=True)  # no plan for C1
    plan2 = await a_plan(deps, await a_low_level(client, deps, tdd_id, C2, ratify=True))
    wo2 = (await structured(deps, plan2))["work-orders"][0]["id"]
    needs = (await detail(client, plan2))["needs"]
    [gap] = needs["work_orders"][wo2]
    assert (gap["component"], gap["work_orders"], gap["gap"], gap["plan_id"]) == (C1, [], "no plan", None)  # fmt: skip
    assert needs["components"] == [gap]


async def test_a_complete_project_has_no_problem(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """Every component has a ratified plan, there is no cycle and every provided operation is
    built: the Plans page shows the Ready line (no false problem stays)."""
    tdd_id = await a_tdd(client, engine, deps, more=(("C2", "Store"),))
    for component in (C1, C2):
        plan = await a_plan(deps, await a_low_level(client, deps, tdd_id, component, ratify=True))
        await reviewed(deps, plan)
        await ratify_only(client, plan)
    shown = await components(client, tdd_id)
    assert [(c["id"], c["step"], c["plan_state"]) for c in shown["components"]] == [(C1, 1, "ratified"), (C2, 2, "ratified")]  # fmt: skip
    assert shown["cycles"] == []
    # the integration plan is not written: the one line left before the work can start
    assert [p["kind"] for p in shown["problems"]] == ["no-integration-plan"]


async def test_the_needs_of_a_plan_follow_the_tdd_order_and_an_unknown_provider_comes_last(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """K2 and K3 have three parties; C1 builds K2, no flow builds K3 (its provider is not
    known). C2's work order uses both: the row of C1 comes first, the unknown one last."""
    tdd_id, v24 = await a_v24_tdd(client, engine, deps, {"K2": "read_stock", "K3": "read_back"}, (C1, C2, C3))  # fmt: skip
    await put(v24, await a_low_level(client, deps, tdd_id, C1), "flows", flow(implements=f"{K2}.read_stock"))  # fmt: skip
    low2 = await a_low_level(client, deps, tdd_id, C2)
    await put(deps, low2, "contract-details", {"contract": K2, "operations": [f"{K2}.read_stock"], "detail": "Fields."})  # fmt: skip
    await put(deps, low2, "design-summary", {"summary": "It serves."})
    await put(deps, low2, "flows", flow(calls=f"{K2}.read_stock") | {"steps": [{"step": "s1", "actor": "Api", "action": "serves", "uses": ["request"], "calls": f"{K2}.read_stock"}, {"step": "s2", "actor": "Api", "action": "reads", "uses": ["request"], "calls": "CON-ACME-03.read_back"}]})  # fmt: skip
    content = await structured(deps, low2)
    await put(deps, low2, "integration-scenarios", {"name": "Serves.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E.", "contracts": [i["id"] for i in content["contract-details"]], "errors": []})  # fmt: skip
    await reviewed(deps, low2)
    await ratify_only(client, low2)
    plan2 = await a_plan(deps, low2)
    needs = (await detail(client, plan2))["needs"]
    assert [(n["component"], n["gap"]) for n in needs["components"]] == [(C1, "no plan"), ("", "provider not known: set it in the TDD")]  # fmt: skip
