"""A real agent writes the integration plan of a TDD whose components are in two repos
(MERIDIAN-299): Orders and Billing are in `shop`, the App is in `mobile`. One key flow needs only
`shop`, one needs both. The plan keeps the two kinds apart, so an agent can build the first one.
Add `-s` to see the time, the attempts and the work orders."""

import asyncio
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from test_describe_live import accept_all
from test_frd import change, latest
from test_tdd_ratify import add, add_cross_cutting, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.integration_repos import check_repos, order_components
from meridian.application.identity import agent, operator

PLAN_TIME_CAP_SECONDS = 2100  # the run's own cap is 1800 s
ORDERS, BILLING, APP = "COMP-SHOP-01", "COMP-SHOP-02", "COMP-SHOP-03"
REPOS = {ORDERS: "shop", BILLING: "shop", APP: "mobile"}
BILL, SHOW = "REQ-SHOP-001", "REQ-SHOP-002"
BILL_AC, SHOW_AC = "AC-SHOP-001.1", "AC-SHOP-002.1"
INVOICES, ORDERS_API = "CON-SHOP-01", "CON-SHOP-02"
CREATE, READ = f"{INVOICES}.create_invoice", f"{ORDERS_API}.read_order"

PRD = {
    "narrative": {
        "business-problem": ["The office types each bill by hand, and some amounts are wrong."],
        "product-description": ["The shop bills an order, and the customer sees it in the app."],
    },
    "structured": {
        "personas": [
            {"name": "Office clerk", "description": "Bills the orders of the day."},
            {"name": "Customer", "description": "Looks at an order in the mobile app."},
        ],
        "goals": [
            {"label": "G1", "outcome": "Each bill has the total of its order",
             "success_metric": "0 wrong bills in a month"},
            {"label": "G2", "outcome": "A customer sees the total of an order in the app",
             "success_metric": "100% of the orders"},
        ],
    },
    "review_items": [],
}  # fmt: skip

#: For each goal: the feature, its summary, its requirement and its acceptance criterion.
FEATURES = [
    ("Bill an order", "The office bills an order with one command.",
     "The command `orders bill <order id>` makes one invoice with the total of the order.",
     "the amount of the invoice in Billing is equal to the total of the order in Orders, in cents"),
    ("Show an order", "The app shows an order and its total.",
     "The order screen of the app shows the total of the order.",
     "the total on the order screen is the total that Orders has, in euros with two decimals"),
]  # fmt: skip

COMPONENTS = [
    ("Orders", "shop", ("Keeps the orders and their lines in its own SQLite file. Has the command"
     " `orders bill <order id>` and the HTTP API that reads an order. Runs with `orders serve`.")),
    ("Billing", "shop", ("Keeps the invoices in its own SQLite file. Has the HTTP API that makes an"
     " invoice, and the command `billing show <invoice id>`, which prints the order id and the"
     " cents of an invoice. Runs with `billing serve`.")),
    ("App", "mobile", ("The mobile app (React Native). Its order screen reads an order from the"
     " HTTP API of Orders and shows its total.")),
]  # fmt: skip

CONTRACTS = [
    {"label": "K1", "name": "Invoices API", "kind": "api", "op": "add",
     "parties": [ORDERS, BILLING], "provider": BILLING,
     "description": "Orders asks Billing for the invoice of an order: POST /invoices, JSON.",
     "operations": [{"name": "create_invoice", "input": "order_id (text), cents (integer)",
                     "output": "201 with invoice_id (text) and cents (integer)",
                     "errors": "409 when the order has an invoice"}]},
    {"label": "K2", "name": "Orders API", "kind": "api", "op": "add",
     "parties": [APP, ORDERS], "provider": ORDERS,
     "description": "The App reads an order from Orders: GET /orders/<order id>, JSON.",
     "operations": [{"name": "read_order", "input": "order_id (text)",
                     "output": "200 with order_id (text), lines and total_cents (integer)",
                     "errors": "404 when there is no such order"}]},
]  # fmt: skip

KEY_FLOWS = [
    {"name": "Bill an order", "uses": [CREATE], "realizes": [BILL],
     "steps": "1. The clerk runs `orders bill 17`. 2. Orders adds the lines of order 17 and calls"
     " create_invoice of Billing with the total in cents. 3. Billing stores the invoice and"
     " returns its id. 4. The command prints `invoice <invoice id>: <cents> cents`."},
    {"name": "Show an order in the app", "uses": [READ], "realizes": [SHOW],
     "steps": "1. The customer opens order 17 in the App. 2. The App calls read_order of Orders."
     " 3. Orders returns the lines and the total in cents. 4. The order screen shows the total,"
     " for example `Total: 12.50 EUR` for 1250 cents."},
]  # fmt: skip


async def ratified_frd(service: AuthoringService, store: MeridianStore) -> UUID:
    doc = await service.create_document(
        doc_type="prd", title="Shop", prefix="SHOP",
        brief_problem=PRD["narrative"]["business-problem"][0],  # type: ignore[index]
        brief_proposal=PRD["narrative"]["product-description"][0],  # type: ignore[index]
        actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(doc.id, PRD, agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await ratify(service, store, doc.id)
    base = await store.latest_revision(doc.id)
    assert base is not None
    goals = (await latest(store, doc.id)).structured["goals"]
    run = await service.start_run(doc.id, "extract", base.id)
    frd = await service.submit_extraction(
        doc.id,
        [(f"Per {g['id']}.", [change("features", {
            "label": f"F{n}", "name": name, "summary": summary, "goals": [g["id"]],
            "derived_from": [g["block_id"]]})])
         for n, (g, (name, summary, *_)) in enumerate(zip(goals, FEATURES, strict=True), 1)],
        [], agent(), operator=operator(), run_id=run.id, attempts=1, usage=None,
    )  # fmt: skip
    await accept_all(service, frd.id)
    base = await store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)
    await service.submit_suggestions(
        frd.id,
        [(f"Details of {name}.", [
            change("functional-requirements",
                   {"label": "R1", "statement": requirement, "feature": f"FEAT-SHOP-0{n}"}),
            change("acceptance-criteria",
                   {"requirement": "R1", "criterion": {"shape": "invariant", "always": always}}),
        ]) for n, (name, _, requirement, always) in enumerate(FEATURES, 1)],
        [], agent(), run_id=run.id, attempts=1, usage=None,
    )  # fmt: skip
    await accept_all(service, frd.id)
    await ratify(service, store, frd.id)
    return frd.id


async def ratified_tdd(service: AuthoringService, store: MeridianStore) -> UUID:
    tdd = (await service.start_child(await ratified_frd(service, store), operator())).id

    async def put(section: str, item: Mapping[str, object]) -> None:
        await add(service, store, tdd, section, dict(item))

    option = {"decisions": "HTTP between the parts.", "nfr_fit": "No NFR.", "risks": "None.",
              "current_cost": "None."}  # fmt: skip
    await put("solution-options", {
        "label": "A", "name": "Two services and an app", "summary": "Orders calls Billing.",
        "components": "Orders, Billing, App", **option, "state": "chosen"})  # fmt: skip
    await put("solution-options", {
        "label": "B", "name": "One service and an app", "summary": "Orders keeps the invoices.",
        "components": "Orders, App", **option, "state": "rejected",
        "why_rejected": "The office changes Billing on its own schedule."})  # fmt: skip
    await put("design-summary", {
        "summary": "Orders bills an order through Billing. The App reads an order from Orders.",
        "realizes": [BILL, SHOW], "system": "Shop"})  # fmt: skip
    for n, (name, repo, does) in enumerate(COMPONENTS, 1):
        await put("components", {
            "label": f"C{n}", "name": name, "op": "add", "responsibility": does,
            "module": name, "module_op": "new", "repo": repo})  # fmt: skip
    for contract in CONTRACTS:
        await put("contracts", contract)
    for flow in KEY_FLOWS:
        await put("key-flows", flow)
    await add_cross_cutting(service, store, tdd)
    for contract, driver in ((INVOICES, BILL), (ORDERS_API, SHOW)):
        await put("architecture-delta", {
            "label": "X1", "op": "add", "kind": "endpoint", "subject": f"The API of {contract}",
            "driven_by": [driver], "contract": contract, "verification": "review-only"})  # fmt: skip
    await ratify(service, store, tdd)
    return tdd


#: For each component: its goal, the operations that its flow implements and calls, the
#: requirement it realizes, and the criterion that only the system shows, with the reason.
PARTS = {
    ORDERS: ("Orders bills an order and gives an order to the App.", READ, CREATE, BILL,
             (BILL_AC, "Only Orders together with the real Billing shows that the cents agree.")),
    BILLING: ("Billing stores the invoice of an order.", CREATE, None, None, None),
    APP: ("The order screen shows the total of an order.", None, READ, SHOW,
          (SHOW_AC, "Only the App together with the real Orders shows the total of Orders.")),
}  # fmt: skip


async def ratified_plan(
    service: AuthoringService, store: MeridianStore, tdd: UUID, component: str
) -> None:
    """The ratified low-level TDD of `component` and its ratified plan with one work order."""
    goal, implements, calls, realizes, elsewhere = PARTS[component]
    name = COMPONENTS[list(PARTS).index(component)][0]
    low = (await service.start_child(tdd, operator(), component)).id
    summary: dict[str, object] = {"summary": goal, "realizes": [realizes] if realizes else []}
    if elsewhere:
        criterion, reason = elsewhere
        summary["proven_elsewhere"] = [{"entry": "e1", "criterion": criterion, "reason": reason}]
    await add(service, store, low, "design-summary", summary)
    used = [op for op in (implements, calls) if op]
    for op in used:
        await add(service, store, low, "contract-details", {
            "contract": op.split(".")[0], "operations": [op],
            "detail": "JSON over HTTP, with the fields that the contract names."})  # fmt: skip
    for op, way in ((implements, "implements"), (calls, "calls")):
        if op is None:
            continue
        operation = op.split(".")[1]
        step = {"step": "s1", "actor": name, "action": f"{way} {operation}", "uses": ["order id"]}
        await add(service, store, low, "flows", {
            "name": f"{way} {operation}", "inputs": ["order id"],
            **({"implements": op} if way == "implements" else {}),
            "steps": [step | ({"calls": op} if way == "calls" else {})],
            "endings": [{"name": "done", "kind": "success", "after": "s1",
                         "writes": "the invoice" if component == BILLING else "nothing",
                         "returns": f"the output of {operation}"}]})  # fmt: skip
    content = (await latest(store, low)).structured
    details = [str(i["id"]) for i in content["contract-details"]]
    await add(service, store, low, "integration-scenarios", {
        "name": f"{name} alone", "kind": "positive", "given": "Order 17 with a total of 1250 cents.",
        "input": "Order id 17.", "expected": "1250 cents.", "contracts": details,
        **({"requirements": [realizes]} if realizes else {})})  # fmt: skip
    await ratify(service, store, low)

    plan = (await service.start_child(low, operator())).id
    await add(service, store, plan, "plan-summary", {"goal": goal, "checks": ["make check"]})
    content = (await latest(store, low)).structured
    await add(service, store, plan, "work-orders", {
        "title": f"Build {name}", "goal": goal,
        "builds": [str(i["id"]) for s in ("flows", "contract-details") for i in content[s]],
        "proof": [str(i["id"]) for i in content["integration-scenarios"]]})  # fmt: skip
    await ratify(service, store, plan)


async def test_a_real_plan_keeps_the_tests_of_one_repo_apart(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async def component_repos(_: UUID) -> Mapping[str, str]:
        return REPOS

    async with asyncio.timeout(PLAN_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine, component_repos=component_repos)
        tdd = await ratified_tdd(service, live_store)
        for component in PARTS:
            await ratified_plan(service, live_store, tdd, component)

        began = time.monotonic()
        run = await runner.start_integration_plan(tdd, operator())
        await runner.wait_idle()
        done = await service.get_run(run.id)
        print(f"\n{done.state}, attempts: {done.attempts}, {time.monotonic() - began:.0f} s")
        for message in await service.thread_messages(tdd):
            print("on the TDD:", message.body)
        assert done.state == "succeeded", done.reason

        await accept_all(service, run.document_id)
        content = await latest(live_store, run.document_id)
        plan = content.structured
        needs = {
            order: sorted({REPOS[c] for c in components})
            for order, components in order_components(declaration, plan).items()
        }
        for scenario in plan.get("system-scenarios", ()):
            print(scenario["id"], scenario["name"], scenario["components"])
        for order in plan.get("integration-work-orders", ()):
            print(order["id"], order["title"], order["proof"], needs[str(order["id"])],
                  "waits", order["waits"], "depends on", order.get("depends_on"))  # fmt: skip
        assert check_repos(declaration, content.as_document_content(), REPOS) == []
        assert ["shop"] in needs.values()  # an agent can build this one
        assert ["mobile", "shop"] in needs.values()  # and a person this one
        [summary] = plan["integration-summary"]
        assert summary["checks"] == ["not given"]
