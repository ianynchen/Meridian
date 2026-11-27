"""Draft the design and the details on a TDD (TDD slice 3, task 5): the flags and the routes."""

import asyncio
from typing import Any

import httpx
from conftest import FakeEngine
from test_decisions import READ_ORDERS
from test_documents import settle
from test_options import NO_OPTIONS, chosen, new_tdd
from test_slice2 import detail, turn

from meridian.adapters.api import AppDeps


async def add(client: httpx.AsyncClient, tdd_id: str, section: str, fields: dict[str, Any]) -> None:
    seq = (await detail(client, tdd_id))["revision"]["seq"]
    added = await client.post(
        f"/documents/{tdd_id}/sections/{section}/items", json={"fields": fields, "base_seq": seq}
    )
    assert added.status_code == 201, added.text


DECISION = {"question": "Which queue?", "state": "pending", "alternatives": "Kafka: too big."}


async def test_can_design_after_a_choice_only(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    assert (await detail(client, tdd_id))["can_design"] is False
    refused = await client.post(f"/documents/{tdd_id}/design")
    assert refused.status_code == 400
    await add(client, tdd_id, "solution-options", chosen())
    assert (await detail(client, tdd_id))["can_design"] is True
    await add(
        client, tdd_id, "design-summary", {"summary": "A queue.", "realizes": ["REQ-ACME-001"]}
    )
    assert (await detail(client, tdd_id))["can_design"] is False


async def test_can_design_details_after_the_decisions_only(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    await add(client, tdd_id, "solution-options", chosen())
    await add(
        client, tdd_id, "design-summary", {"summary": "A queue.", "realizes": ["REQ-ACME-001"]}
    )
    await add(client, tdd_id, "design-decisions", DECISION)
    await add(client, tdd_id, "components", {"label": "C1", "name": "Api", "op": "add", "responsibility": "Serves."})  # fmt: skip
    await add(client, tdd_id, "contracts", {"label": "K1", "name": "Orders API", "kind": "api", "op": "add", "parties": ["COMP-ACME-01"], "description": "Reads.", "operations": [READ_ORDERS]})  # fmt: skip
    await add(client, tdd_id, "key-flows", {"name": "Order", "steps": "1. Queue it.", "uses": ["CON-ACME-01.read_orders"]})  # fmt: skip
    assert (await detail(client, tdd_id))["can_design_details"] is False
    refused = await client.post(f"/documents/{tdd_id}/design-details")
    assert refused.status_code == 400
    item = next(
        i for i in (await detail(client, tdd_id))["sections"] if i["id"] == "design-decisions"
    )
    block = item["blocks"][0]
    decided = {**block["fields"], "state": "decided", "choice": "SQS", "rationale": "Managed."}
    saved = await client.put(
        f"/documents/{tdd_id}/blocks/{block['block_id']}",
        json={"fields": decided, "base_seq": (await detail(client, tdd_id))["revision"]["seq"]},
    )
    assert saved.status_code == 200, saved.text
    assert (await detail(client, tdd_id))["can_design_details"] is True
    engine.gate = asyncio.Event()  # the run works until the gate opens
    engine.script = [turn(NO_OPTIONS)]
    started = await client.post(f"/documents/{tdd_id}/design-details")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "design-details"
    engine.gate.set()
    await settle(deps)


async def test_design_route_starts_a_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    await add(client, tdd_id, "solution-options", chosen())
    engine.gate = asyncio.Event()  # the run works until the gate opens
    engine.script = [turn(NO_OPTIONS)]
    started = await client.post(f"/documents/{tdd_id}/design")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "design"
    assert (await detail(client, tdd_id))["can_design"] is False  # a run works
    engine.gate.set()
    await settle(deps)


async def test_design_on_an_frd_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    frd_id = (await detail(client, tdd_id))["parent_id"]
    assert (await detail(client, frd_id))["can_design"] is False
    refused = await client.post(f"/documents/{frd_id}/design")
    assert refused.status_code == 400
    assert (await client.post(f"/documents/{frd_id}/design-details")).status_code == 400
