"""Propose options on a TDD (TDD slice 2, task 3): `can_options` and the options route."""

import asyncio

import httpx
from conftest import FakeEngine
from test_documents import settle
from test_slice2 import detail, turn
from test_tdd_slice1 import ratified_frd

from meridian.adapters.api import AppDeps

NO_OPTIONS = {"suggestions": [], "review_items": []}


def chosen() -> dict[str, object]:
    return {
        "name": "B",
        "summary": "A new service.",
        "components": "search-api",
        "decisions": "Own table.",
        "nfr_fit": "Fits.",
        "risks": "Queue outage.",
        "current_cost": "None.",
        "state": "chosen",
    }


async def new_tdd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    frd_id = await ratified_frd(client, engine, deps)
    tdd_id = str((await client.post(f"/documents/{frd_id}/child")).json()["id"])
    # the options wait for the research or the owner's skip (research.md §4.5)
    tdd = await detail(client, tdd_id)
    assert tdd["can_options"] is False
    assert tdd["research_wait"].startswith("Run the research or skip it first")
    refused = await client.post(f"/documents/{tdd_id}/options")
    assert refused.status_code == 400 and "Run the research" in refused.json()["detail"]
    skipped = await client.post(
        f"/documents/{tdd_id}/research/skip", json={"reason": "Not what this test checks."}
    )
    assert skipped.status_code == 204, skipped.text
    assert (await detail(client, tdd_id))["research_wait"] is None
    return tdd_id


async def test_can_options_true_on_a_new_tdd_false_after_a_choice(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    tdd = await detail(client, tdd_id)
    assert tdd["can_options"] is True
    added = await client.post(
        f"/documents/{tdd_id}/sections/solution-options/items",
        json={"fields": chosen(), "base_seq": tdd["revision"]["seq"]},
    )
    assert added.status_code == 201, added.text
    assert (await detail(client, tdd_id))["can_options"] is False
    refused = await client.post(f"/documents/{tdd_id}/options")
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Solution Options has a chosen item; options are closed"


async def test_options_route_starts_a_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    engine.gate = asyncio.Event()  # the run works until the gate opens
    engine.script = [turn(NO_OPTIONS)]
    started = await client.post(f"/documents/{tdd_id}/options")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "options"
    assert (await detail(client, tdd_id))["can_options"] is False  # a run works
    engine.gate.set()
    await settle(deps)
    assert (await detail(client, tdd_id))["run"]["state"] == "succeeded"


async def test_options_on_an_frd_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd_id = await ratified_frd(client, engine, deps)
    assert (await detail(client, frd_id))["can_options"] is False
    refused = await client.post(f"/documents/{frd_id}/options")
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Only a document with a choice section can have options"


async def test_only_the_choice_section_carries_choice(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd = await detail(client, await new_tdd(client, engine, deps))
    sections = {s["id"]: s for s in tdd["sections"]}
    assert sections["solution-options"]["choice"] == {
        "field": "state",
        "chosen": "chosen",
        "rejected": "rejected",
        "reason": "why_rejected",
    }
    assert [s["id"] for s in tdd["sections"] if s["choice"] is not None] == ["solution-options"]


async def test_the_design_summary_offers_no_draft_details_and_the_frd_features_do(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd = await detail(client, await new_tdd(client, engine, deps))
    assert {s["id"]: s["has_details"] for s in tdd["sections"]}["design-summary"] is False
    frd = await detail(client, tdd["parent_id"])
    assert {s["id"]: s["has_details"] for s in frd["sections"]}["features"] is True


async def test_the_skip_refuses_a_blank_reason_and_a_second_skip(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)  # it skipped each subject
    assert (await detail(client, tdd_id))["can_skip_research"] is False
    again = await client.post(f"/documents/{tdd_id}/research/skip", json={"reason": "Again."})
    assert again.status_code == 400 and "nothing is left to skip" in again.json()["detail"]
    blank = await client.post(f"/documents/{tdd_id}/research/skip", json={"reason": " "})
    assert blank.status_code == 400


async def test_an_frd_has_no_research_wait(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd_id = await ratified_frd(client, engine, deps)
    frd = await detail(client, frd_id)
    assert (frd["research_wait"], frd["can_research"], frd["can_skip_research"]) == (
        None,
        False,
        False,
    )
