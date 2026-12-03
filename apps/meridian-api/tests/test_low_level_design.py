"""Draft the design of a low-level TDD (low-level TDD slice 2, Task 2): the flag and the route."""

import asyncio

import httpx
from conftest import FakeEngine
from test_design import add
from test_documents import settle
from test_low_level import COMP, ratified_tdd
from test_slice2 import detail, turn

from meridian.adapters.api import AppDeps

ONE_SUGGESTION = {
    "suggestions": [
        {
            "reason": "The design.",
            "changes": [
                {"section": "risks", "action": "insert", "block_id": None, "after": None,
                 "item": {"risk": "Slow reads.", "mitigation": "A cache."}},
            ],
        }
    ],
    "review_items": [],
}  # fmt: skip


async def test_the_route_starts_a_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    assert (await detail(client, low_id))["can_low_level_design"] is True
    engine.gate = asyncio.Event()  # the run works until the gate opens
    engine.script = [turn(ONE_SUGGESTION)]
    started = await client.post(f"/documents/{low_id}/low-level-design")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "low-level-design"
    assert (await detail(client, low_id))["can_low_level_design"] is False  # a run works
    engine.gate.set()
    await settle(deps)
    assert (await detail(client, low_id))["can_low_level_design"] is True


async def test_the_flag_is_true_with_a_design_summary_item(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    await add(client, low_id, "design-summary", {"summary": "One."})
    assert (await detail(client, low_id))["can_low_level_design"] is True  # phase 2 follows


async def test_the_flag_is_false_once_integration_scenarios_has_an_item(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    assert (await detail(client, low_id))["can_low_level_design"] is True
    await add(client, low_id, "design-summary", {"summary": "One."})
    await add(
        client,
        low_id,
        "integration-scenarios",
        {"name": "S.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E."},
    )
    assert (await detail(client, low_id))["can_low_level_design"] is False


async def test_the_route_on_a_tdd_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    assert (await detail(client, tdd_id))["can_low_level_design"] is False
    refused = await client.post(f"/documents/{tdd_id}/low-level-design")
    assert refused.status_code == 400
    assert refused.json()["detail"] == (
        "Only a document that designs one item of its parent can draft this design"
    )


async def test_a_blocking_low_level_item_cannot_be_deferred(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    ask = {"kind": "question", "section": "design-decisions", "note": "Q?"}
    engine.script = [
        turn(
            {
                "suggestions": [],
                "answered": [],
                "replies": [],
                "review_items": [{**ask, "rating": "blocking"}, {**ask, "rating": "advisory"}],
            }
        )
    ]
    assert (await client.post(f"/documents/{low_id}/low-level-design")).status_code == 202
    await settle(deps)
    items = {i["severity"]: i for i in (await detail(client, low_id))["items"]}
    assert (items["blocking"]["can_defer"], items["advisory"]["can_defer"]) == (False, True)
    refused = await client.post(f"/items/{items['blocking']['id']}/defer", json={"reason": "x"})
    assert refused.status_code == 400
    assert "answered or rejected, not deferred" in refused.json()["detail"]
    ok = await client.post(f"/items/{items['advisory']['id']}/defer", json={"reason": "x"})
    assert ok.status_code == 204


async def test_a_finding_on_the_tdd_shows_its_origin_and_cannot_be_deferred(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    child = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()
    finding = {"kind": "finding", "rating": "blocking", "section": "design-decisions",
               "class": "conflict", "note": "The TDD is wrong.", "parent_item": COMP}  # fmt: skip
    engine.script = [turn({"suggestions": [], "answered": [], "replies": [],
                           "review_items": [finding]})]  # fmt: skip
    assert (await client.post(f"/documents/{child['id']}/low-level-design")).status_code == 202
    await settle(deps)
    [item] = [i for i in (await detail(client, tdd_id))["items"] if i["origin"] is not None]
    assert (item["origin"], item["severity"], item["can_defer"]) == (
        child["title"],
        "blocking",
        False,
    )
    assert all(i["origin"] is None for i in (await detail(client, child["id"]))["items"])


async def test_a_finding_on_the_frd_shows_the_grandchild_as_its_origin(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    frd_id = (await detail(client, tdd_id))["parent_id"]
    child = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()
    finding = {"kind": "finding", "rating": "blocking", "section": "design-decisions",
               "class": "conflict", "note": "The FRD is wrong.", "parent_item": "REQ-ACME-001"}  # fmt: skip
    engine.script = [turn({"suggestions": [], "answered": [], "replies": [],
                           "review_items": [finding]})]  # fmt: skip
    assert (await client.post(f"/documents/{child['id']}/low-level-design")).status_code == 202
    await settle(deps)
    # the portal shows "From the … of <title>" and the fix-in-child reject only with an origin
    items = (await detail(client, frd_id))["items"]
    [item] = [i for i in items if i["text"] == "The FRD is wrong."]
    assert item["origin"] == child["title"]


async def test_the_route_is_400_once_integration_scenarios_has_an_item(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    await add(
        client,
        low_id,
        "integration-scenarios",
        {"name": "S.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E."},
    )
    refused = await client.post(f"/documents/{low_id}/low-level-design")
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Integration Scenarios has an item; the design is drafted"
