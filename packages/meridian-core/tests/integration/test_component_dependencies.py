"""The checks across components through the real store
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md, "The graphs", "A provided
operation needs a flow", "Which documents a check reads"): a save reads the latest revisions
of the other low-level TDDs and plans under the same TDD."""

from uuid import UUID

import psycopg
import pytest
from test_frd import latest
from test_low_level_state import C1, C2, C3, READ, Design, design, edit, service  # noqa: F401
from test_tdd_ratify import add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

K2 = "CON-ACME-02"
STOCK = f"{K2}.read_stock"
READ_STOCK = {"name": "read_stock", "input": "An item id.", "output": "The stock.",
              "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip


def a_flow(implements: str | None = None, calls: str | None = None) -> dict[str, object]:
    step = {"step": "s1", "actor": "Api", "action": "asks", "uses": ["request"]}
    return {
        "name": "serve", "inputs": ["request"], **({"implements": implements} if implements else {}),
        "steps": [step | ({"calls": calls} if calls else {})],
        "endings": [{"name": "served", "kind": "success", "after": "s1", "writes": "nothing",
                     "returns": "the page"}],
    }  # fmt: skip


async def old_tdd(meridian_store: MeridianStore) -> UUID:
    """A TDD ratified under v24 (no `provider`): C1 and C2 are parties of K1 and K2."""
    v24 = AuthoringService(meridian_store, load_declaration(24))
    _, _, tdd_id = await chain(v24, meridian_store)
    await complete_tdd(v24, meridian_store, tdd_id)
    await add(v24, meridian_store, tdd_id, "components",
              {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps."})  # fmt: skip
    await edit(v24, meridian_store, tdd_id, "contracts", 0, parties=[C1, C2])
    await add(v24, meridian_store, tdd_id, "contracts",
              {"label": "K2", "name": "Stock API", "kind": "api", "op": "add",
               "parties": [C1, C2], "description": "Reads stock.", "operations": [READ_STOCK]})  # fmt: skip
    await add(v24, meridian_store, tdd_id, "architecture-delta",
              {"label": "X2", "op": "add", "kind": "endpoint", "subject": "Stock",
               "driven_by": ["REQ-ACME-001"], "verification": "review-only", "contract": K2})  # fmt: skip
    await ratify(v24, meridian_store, tdd_id)
    return tdd_id


async def test_a_low_level_save_that_closes_a_flow_cycle_is_refused(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    tdd_id = await old_tdd(meridian_store)
    first = await service.start_child(tdd_id, operator(), C1)
    second = await service.start_child(tdd_id, operator(), C2)
    # C1 serves K1 and asks K2: no flow of C2 yet, so no cycle
    await add(service, meridian_store, first.id, "flows", a_flow(READ, STOCK))
    # C2 serves K2 and asks K1 back: the save closes the cycle
    with pytest.raises(ChecksFailed, match="flow-cycle") as refused:
        await add(service, meridian_store, second.id, "flows", a_flow(STOCK, READ))
    [cycle] = [f for f in refused.value.findings if f.code == "flow-cycle"]
    assert cycle.section == "flows" and f"of {C1}" in cycle.message
    assert not (await latest(meridian_store, second.id)).structured.get("flows")


async def test_the_gate_names_operation_not_built(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await edit(service, meridian_store, tdd_id, "contracts", 0, provider=C1)
    await ratify(service, meridian_store, tdd_id)
    low = await service.start_child(tdd_id, operator(), C1)
    await add(service, meridian_store, low.id, "flows", a_flow())
    reason = f"Flows: {READ} is provided by this component, and no flow builds it"
    assert reason in (await service.gate(low.id)).reasons
    await edit(service, meridian_store, low.id, "flows", 0, implements=READ)
    assert reason not in (await service.gate(low.id)).reasons


async def test_component_documents_skips_a_child_with_no_component(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Design,  # noqa: F811
) -> None:
    plan = await service.start_child(design.low[C3], operator())
    parts = await service.component_documents(design.tdd)
    assert [(p.component, p.plan is not None) for p in parts] == [
        (C1, False),
        (C2, False),
        (C3, True),
    ]
    assert parts[0].low_level == (await latest(meridian_store, design.low[C1])).structured
    with psycopg.connect(meridian_store._dsn) as conn:
        conn.execute(f"SET search_path TO {meridian_store.schema_name}")
        conn.execute("UPDATE document SET component = NULL WHERE id = %s", (design.low[C2],))
    assert [p.component for p in await service.component_documents(design.tdd)] == [C1, C3]
    # a plan reads the others, not its own component
    assert [p.component for p in await service.parts_for(plan.id)] == [C1]
    assert [p.component for p in await service.parts_for(design.low[C1])] == [C3]
    assert await service.parts_for(design.tdd) == []
    await service.gate(plan.id)  # no crash


async def test_an_unrelated_owner_save_of_a_pre_v25_draft_tdd_is_not_refused(
    meridian_store: MeridianStore,
) -> None:
    """A draft TDD of v24 with a two-party contract and no provider: an owner's save of
    another item under v25 is not refused (the save keeps the known failure)."""
    v24 = AuthoringService(meridian_store, load_declaration(24))
    _, _, tdd_id = await chain(v24, meridian_store)
    await complete_tdd(v24, meridian_store, tdd_id)
    await add(v24, meridian_store, tdd_id, "components",
              {"label": "C2", "name": "Store", "op": "add", "responsibility": "Keeps."})  # fmt: skip
    await edit(v24, meridian_store, tdd_id, "contracts", 0, parties=[C1, C2])
    v25 = AuthoringService(meridian_store, load_declaration(25))
    await edit(v25, meridian_store, tdd_id, "design-summary", 0, summary="Two services.")
    row = await meridian_store.latest_revision(tdd_id)
    assert row is not None and row.declaration_version == 25
    assert (await latest(meridian_store, tdd_id)).structured["design-summary"][0]["summary"] == (
        "Two services."
    )
