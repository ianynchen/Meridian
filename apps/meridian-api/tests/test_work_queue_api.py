"""The work queue of a TDD over HTTP (docs/superpowers/specs/2026-12-06-work-queue-design.md):
build, read and move, on the real store. Each entry carries its precomputed refusal."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import FakeEngine
from test_component_dependencies_api import (
    C1,
    C2,
    C3,
    a_low_level,
    a_plan,
    a_tdd,
    put,
    reviewed,
    structured,
)
from test_decisions import ratify_only
from test_slice2 import detail

from meridian.adapters.api import AppDeps
from meridian.application.authoring import QueueView
from meridian.application.docmodel.queue import QueueCycle, Waiting, refusal
from meridian.application.placement.step import PlacementStep


async def two_plans(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    *,
    ratified: tuple[str, ...] = (C1, C2),
) -> tuple[str, dict[str, Any]]:
    """Api (C1) has two work orders, W1 (with no tier) and W1b (`complex`); Store (C2) has W2, which needs both; Web has
    no low-level TDD. The plans of `ratified` are ratified; no queue is built."""
    tdd_id = await a_tdd(client, engine, deps)
    low1 = await a_low_level(client, deps, tdd_id, C1, ratify=True)
    low2 = await a_low_level(client, deps, tdd_id, C2, ratify=True)
    plan1 = await a_plan(deps, low1)
    first = (await structured(deps, plan1))["work-orders"][0]
    await put(deps, plan1, "work-orders", {"title": "Extra", "goal": "More.", "builds": first["builds"], "proof": first["proof"], "tier": "complex", "tier_reason": "Two writers."})  # fmt: skip
    if C1 in ratified:
        await reviewed(deps, plan1)
        await ratify_only(client, plan1)
    plan2 = await a_plan(deps, low2)
    w2 = (await structured(deps, plan2))["work-orders"][0]["id"]
    if C2 in ratified:
        await reviewed(deps, plan2)
        await ratify_only(client, plan2)
    w1, w1b = (i["id"] for i in (await structured(deps, plan1))["work-orders"])
    if deps.systems is not None:  # state B: the entries of the TDD are made in Systems
        await PlacementStep(deps.service, deps.systems).try_now(UUID(tdd_id))
    return tdd_id, {"low1": low1, "plan1": plan1, "plan2": plan2, "w1": w1, "w1b": w1b, "w2": w2}


def entries(queue: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["work_order"]: e for w in queue["waves"] for e in w["entries"]}


def waves_of(queue: dict[str, Any]) -> list[list[str]]:
    return [[e["work_order"] for e in w["entries"]] for w in queue["waves"]]


async def test_no_queue_is_a_404(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    missing = await client.get(f"/documents/{tdd_id}/queue")
    assert missing.status_code == 404 and missing.json()["detail"] == "No work queue yet"


async def test_a_prd_is_a_400(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> None:
    tdd_id = await a_tdd(client, engine, deps)
    prd_id = (await detail(client, tdd_id))["parent_id"]
    for call in (client.get(f"/documents/{prd_id}/queue"), client.post(f"/documents/{prd_id}/queue"), client.get(f"/documents/{prd_id}/queue/preview")):  # fmt: skip
        refused = await call
        assert refused.status_code == 400 and refused.json()["detail"] == "not a TDD"


async def test_build_then_get(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> None:
    tdd_id, ids = await two_plans(client, engine, deps)
    built = await client.post(f"/documents/{tdd_id}/queue")
    assert built.status_code == 200, built.text
    queue = built.json()
    assert waves_of(queue) == [[ids["w1"], ids["w1b"]], [ids["w2"]]]
    assert [w["wave"] for w in queue["waves"]] == [1, 2]
    w2 = entries(queue)[ids["w2"]]
    assert (w2["plan_id"], w2["component"], w2["component_name"]) == (ids["plan2"], C2, "Store")
    assert (w2["needs"], w2["moved"]) == ([f"{C1}/{ids['w1']}", f"{C1}/{ids['w1b']}"], False)
    assert entries(queue)[ids["w1"]]["needs"] == []
    assert [p["id"] for p in queue["plans"]] == [C1, C2]
    assert queue["not_in_queue"] == [
        {"component": C3, "name": "Web", "reason": "no-low-level", "document_id": tdd_id},
        {"component": "integration", "name": "Integration plan", "reason": "no integration plan", "document_id": None},
    ]  # fmt: skip
    assert queue["built_by"] == deps.operator.as_str()
    assert (queue["waiting"], queue["notices"], queue["notes"]) == ([], [], [])
    assert (await client.get(f"/documents/{tdd_id}/queue")).json() == queue


async def test_move_and_its_refusal(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, ids = await two_plans(client, engine, deps, ratified=(C1,))
    queue = (await client.post(f"/documents/{tdd_id}/queue")).json()
    assert queue["not_in_queue"][0]["reason"] == "plan-not-ratified"
    assert queue["not_in_queue"][0]["document_id"] == ids["plan2"]
    got = entries(queue)
    assert (got[ids["w1b"]]["earlier"], got[ids["w1b"]]["later"]) == (f"{ids['w1b']} is in the first wave", None)  # fmt: skip
    body = {"plan_id": ids["plan1"], "work_order": ids["w1"], "direction": "earlier"}
    refused = await client.post(f"/documents/{tdd_id}/queue/move", json=body)
    assert refused.status_code == 400 and refused.json()["detail"] == f"{ids['w1']} is in the first wave"  # fmt: skip

    moved = await client.post(f"/documents/{tdd_id}/queue/move", json={**body, "work_order": ids["w1b"], "direction": "later"})  # fmt: skip
    assert moved.status_code == 200, moved.text
    assert waves_of(moved.json()) == [[ids["w1"]], [ids["w1b"]]]
    assert entries(moved.json())[ids["w1b"]]["moved"] is True
    assert (await client.get(f"/documents/{tdd_id}/queue")).json() == moved.json()

    # every entry carries what `refusal` says of it
    view = await deps.queue.view(UUID(tdd_id))
    assert view is not None
    for e in view.entries:
        out = entries(moved.json())[e.ref[1]]
        assert (out["earlier"], out["later"]) == (refusal(view.entries, e.ref, "earlier"), refusal(view.entries, e.ref, "later"))  # fmt: skip


async def test_work_orders_that_wait_are_grouped_by_cause(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, ids = await two_plans(client, engine, deps, ratified=(C2,))
    queue = (await client.post(f"/documents/{tdd_id}/queue")).json()
    assert queue["waves"] == []
    assert queue["waiting"] == [{"component": C2, "component_name": "Store", "kind": "plan-not-ratified", "subject": C1, "subject_name": "Api", "provider_name": "", "document_id": ids["plan1"], "work_orders": [ids["w2"]]}]  # fmt: skip


async def test_a_stale_move_is_a_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, ids = await two_plans(client, engine, deps)
    await client.post(f"/documents/{tdd_id}/queue")
    gone = await client.post(f"/documents/{tdd_id}/queue/move", json={"plan_id": ids["plan1"], "work_order": "WO-GONE-01", "direction": "later"})  # fmt: skip
    assert gone.status_code == 400 and gone.json()["detail"] == "WO-GONE-01 is not in the queue"


async def test_the_owner_sets_a_tier(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    def tier(queue: dict[str, Any], work_order: str) -> tuple[str | None, str | None, bool]:
        e = entries(queue)[work_order]
        return e["tier"], e["tier_reason"], e["tier_set"]

    tdd_id, ids = await two_plans(client, engine, deps)
    queue = (await client.post(f"/documents/{tdd_id}/queue")).json()
    assert tier(queue, ids["w1"]) == ("standard", None, False)
    assert tier(queue, ids["w1b"]) == ("complex", "Two writers.", False)

    url = f"/documents/{tdd_id}/queue/tier"
    body = {"plan_id": ids["plan1"], "work_order": ids["w1b"], "tier": "small"}
    changed = await client.post(url, json=body)
    assert changed.status_code == 200, changed.text
    assert tier(changed.json(), ids["w1b"]) == ("small", None, True)
    assert waves_of(changed.json()) == waves_of(queue)
    assert (await client.get(f"/documents/{tdd_id}/queue")).json() == changed.json()

    assert (await client.post(url, json=body | {"tier": "huge"})).status_code == 422
    gone = await client.post(url, json=body | {"work_order": "WO-GONE-01"})
    assert gone.status_code == 400 and gone.json()["detail"] == "WO-GONE-01 is not in the queue"

    back = await client.post(url, json=body | {"tier": "complex"})
    assert back.json() == queue


async def test_a_cycle_is_a_400_with_its_text(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cycle itself is built from old data in the core's tests; here the text reaches the
    caller as a 400."""
    tdd_id = await a_tdd(client, engine, deps)

    async def cycle(*_: object) -> None:
        raise QueueCycle("Cycle: Api → Store → Api. Fix it in the TDD.")

    monkeypatch.setattr(deps.queue, "build", cycle)
    refused = await client.post(f"/documents/{tdd_id}/queue")
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Cycle: Api → Store → Api. Fix it in the TDD."


async def test_a_waits_on_group_names_the_work_order_in_words(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No fixture makes a work order of Api wait, so the stored queue is read with Store's
    work order marked as waiting on it."""
    tdd_id, ids = await two_plans(client, engine, deps)
    await client.post(f"/documents/{tdd_id}/queue")
    view = await deps.queue.view(UUID(tdd_id))
    assert view is not None
    waiting = Waiting("waits-on", f"{C1}/{ids['w1']}")
    marked = tuple(
        replace(e, wave=None, waiting=waiting) if e.ref[1] == ids["w2"] else e for e in view.entries
    )

    async def read(_: UUID) -> QueueView:
        return replace(view, entries=marked)

    monkeypatch.setattr(deps.queue, "view", read)
    [group] = (await client.get(f"/documents/{tdd_id}/queue")).json()["waiting"]
    assert group["subject"] == f"{C1}/{ids['w1']}"
    assert group["subject_name"] == f"{ids['w1']} of the Api"
    assert (group["kind"], group["document_id"], group["work_orders"]) == ("waits-on", None, [ids["w2"]])  # fmt: skip


async def test_a_gap_links_the_low_level_tdd_of_its_provider_or_the_tdd(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flow is missing in the provider's low-level TDD; with no provider, the TDD must name
    one. No fixture makes a gap, so the stored queue is read with two work orders marked."""
    tdd_id, ids = await two_plans(client, engine, deps)
    await client.post(f"/documents/{tdd_id}/queue")
    view = await deps.queue.view(UUID(tdd_id))
    assert view is not None
    gaps = {
        ids["w2"]: Waiting("gap", "no flow builds CON-ACME-02.read_stock", C1),
        ids["w1b"]: Waiting("gap", "no flow builds CON-ACME-09.send: provider not known"),
    }
    marked = tuple(
        replace(e, wave=None, waiting=gaps[e.ref[1]]) if e.ref[1] in gaps else e
        for e in view.entries
    )

    async def read(_: UUID) -> QueueView:
        return replace(view, entries=marked)

    monkeypatch.setattr(deps.queue, "view", read)
    waiting = (await client.get(f"/documents/{tdd_id}/queue")).json()["waiting"]
    got = {
        g["component"]: (g["provider_name"], g["document_id"], g["work_orders"]) for g in waiting
    }
    assert got == {
        C2: ("Api", ids["low1"], [ids["w2"]]),
        C1: ("", tdd_id, [ids["w1b"]]),
    }


async def test_the_preview_counts_from_the_latest_ratified_tdd(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """The confirmation reads what the build will read: Mobile, added in a draft of the TDD, is
    not counted."""
    tdd_id, ids = await two_plans(client, engine, deps, ratified=(C1,))
    await put(deps, tdd_id, "components", {"label": "C4", "name": "Mobile", "op": "add", "responsibility": "Does."})  # fmt: skip
    preview = await client.get(f"/documents/{tdd_id}/queue/preview")
    assert preview.status_code == 200, preview.text
    assert preview.json() == {
        "components": 3,
        "not_in_queue": [
            {"component": C2, "name": "Store", "reason": "plan-not-ratified", "document_id": ids["plan2"]},
            {"component": C3, "name": "Web", "reason": "no-low-level", "document_id": tdd_id},
        ],
    }  # fmt: skip
