"""The slice-3 REST surface: extract, the FRD page's reads, draft details, add an item."""

from typing import Any

import httpx
from conftest import FakeEngine
from test_documents import settle
from test_slice2 import detail, ready, turn

from meridian.adapters.api import AppDeps

GOAL = "GOAL-ACME-001"
EMPTY_REVIEW = {"new_items": [], "replies": [], "answered": [], "judgements": []}


def change(section: str, item: dict[str, Any]) -> dict[str, Any]:
    return {"section": section, "action": "insert", "block_id": None, "after": None, "item": item}


def feature(n: int, goal_block: str) -> dict[str, Any]:
    return {
        "label": f"F{n}",
        "name": f"Feature {n}",
        "summary": "Tracks orders.",
        "goals": [GOAL],
        "derived_from": [goal_block],
    }


async def ratified_prd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    doc_id = await ready(client, engine, deps)
    engine.script = [turn(EMPTY_REVIEW)]
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 202
    await settle(deps)
    assert (
        await client.post(f"/documents/{doc_id}/ratify", json={"revision_seq": 1})
    ).status_code == 200
    return doc_id


async def extracted(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> tuple[str, str]:
    prd_id = await ratified_prd(client, engine, deps)
    shown = await detail(client, prd_id)
    assert shown["can_extract"] is True
    goals = next(s for s in shown["sections"] if s["id"] == "goals")
    block = goals["blocks"][0]["block_id"]
    engine.script = [
        turn(
            {
                "suggestions": [
                    {
                        "reason": f"Per {GOAL} ({n}).",
                        "changes": [change("features", feature(n, block))],
                    }
                    for n in (1, 2)
                ],
                "review_items": [],
            }
        )
    ]
    started = await client.post(f"/documents/{prd_id}/extract")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "extract"
    await settle(deps)
    return prd_id, (await detail(client, prd_id))["children"][0]["id"]


async def test_extract_makes_the_frd_and_a_second_extract_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    prd_id, frd_id = await extracted(client, engine, deps)
    assert frd_id is not None
    prd = await detail(client, prd_id)
    assert prd["can_extract"] is False
    assert (await client.post(f"/documents/{prd_id}/extract")).status_code == 400
    frd = await detail(client, frd_id)
    assert frd["document"]["parent_id"] == frd["parent_id"] == prd_id
    assert len(frd["suggestions"]) == 2
    assert len(frd["items"]) == 1  # the gap report
    assert frd["coverage"] == [
        {
            "target_id": GOAL,
            "target_text": "outcome: No lost orders; success_metric: 0 per week",
            "claimed_by": [],
            "section": "Goals & Success Metrics",
        }
    ]
    listed = {d["id"]: d for d in (await client.get("/documents")).json()}
    assert listed[frd_id]["parent_id"] == prd_id


async def test_the_frd_page_reads_after_the_features_are_accepted(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    _, frd_id = await extracted(client, engine, deps)
    for s in (await detail(client, frd_id))["suggestions"]:
        assert (await client.post(f"/suggestions/{s['id']}/accept")).status_code == 200
    frd = await detail(client, frd_id)
    assert frd["coverage"][0]["claimed_by"] == ["FEAT-ACME-01", "FEAT-ACME-02"]
    assert frd["coverage"][0]["section"] == "Goals & Success Metrics"
    sections = {s["id"]: s for s in frd["sections"]}
    assert sections["acceptance-criteria"]["shape_fields"] == ["criterion"]
    assert sections["features"]["has_details"] is True
    assert sections["features"]["item_fields"] == ["name", "summary", "goals", "derived_from"]
    assert sections["features"]["system_filled"] is False
    assert sections["features"]["record_fields"] == {}  # v15 has no records field yet
    assert sections["parent-prd-link"]["system_filled"] is True
    assert sections["functional-requirements"]["has_details"] is False

    engine.script = [turn({"suggestions": [], "review_items": []})]
    started = await client.post(f"/documents/{frd_id}/features/FEAT-ACME-01/details")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "detail"
    await settle(deps)
    unknown = await client.post(f"/documents/{frd_id}/features/FEAT-NOPE/details")
    assert unknown.status_code == 400


async def test_add_a_feature_by_hand(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    _, frd_id = await extracted(client, engine, deps)
    for s in (await detail(client, frd_id))["suggestions"]:
        await client.post(f"/suggestions/{s['id']}/accept")
    frd = await detail(client, frd_id)
    first = next(s for s in frd["sections"] if s["id"] == "features")["blocks"][0]
    block = first["fields"]["derived_from"][0]  # a PRD block id
    new = feature(3, block)
    path = f"/documents/{frd_id}/sections/features/items"
    stale = await client.post(path, json={"fields": new, "base_seq": 1})
    assert stale.status_code == 409
    seq = frd["revision"]["seq"]
    ok = await client.post(path, json={"fields": new, "base_seq": seq})
    assert ok.status_code == 201, ok.text
    assert ok.json() == {"revision_seq": seq + 1}
    labels = [
        b["label"]
        for b in next(
            s for s in (await detail(client, frd_id))["sections"] if s["id"] == "features"
        )["blocks"]
    ]
    assert "FEAT-ACME-03" in labels


async def test_the_frd_lists_its_prd_passages_and_its_type_title(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    prd_id, frd_id = await extracted(client, engine, deps)
    frd = await detail(client, frd_id)
    passages = frd["parent_passages"]
    assert {
        "block_id": passages[0]["block_id"],
        "section": "Business Problem",
        "text": "Orders get lost.",
    } in passages
    goal = next(p for p in passages if p["section"] == "Goals & Success Metrics")
    assert goal["text"] == f"{GOAL} — outcome: No lost orders; success_metric: 0 per week"
    assert all("mdid" not in p["text"] for p in passages)
    features = next(s for s in frd["sections"] if s["id"] == "features")
    assert features["block_fields"] == ["derived_from"]
    assert frd["document"]["type_title"] == "Feature Requirements Document"
    prd = await detail(client, prd_id)
    assert prd["parent_passages"] == []
    assert prd["document"]["type_title"] == "Product Requirements Document"


async def test_the_research_section_takes_no_item_by_hand(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """Only code fills the Research section (research.md §4.5): the page offers no Add,
    and a claim that a hand sends is refused."""
    prd_id = await ratified_prd(client, engine, deps)
    prd = await detail(client, prd_id)
    sections = {s["id"]: s for s in prd["sections"]}
    assert sections["research"]["system_filled"] is True
    assert sections["goals"]["system_filled"] is False
    claim = {"subject": "pitfalls", "claim": "Exports time out.", "status": "nothing-found"}
    response = await client.post(
        f"/documents/{prd_id}/sections/research/items",
        json={"fields": claim, "base_seq": prd["revision"]["seq"]},
    )
    assert 400 <= response.status_code < 500
    assert "filled by Meridian" in response.text
