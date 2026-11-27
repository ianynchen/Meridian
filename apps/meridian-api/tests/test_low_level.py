"""Low-level TDD slice 1 REST surface: Start per component, the children, the unclaimed list."""

import httpx
from conftest import FakeEngine
from test_decisions import add, complete, ratify_only
from test_documents import settle
from test_options import new_tdd
from test_slice2 import detail, turn
from test_slice3 import EMPTY_REVIEW

from meridian.adapters.api import AppDeps

COMP, CON, DELTA = "COMP-ACME-01", "CON-ACME-01", "DELTA-ACME-001"


async def ratified_tdd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    """A ratified TDD with COMP-ACME-01, CON-ACME-01 and DELTA-ACME-001."""
    tdd_id = await new_tdd(client, engine, deps)
    await complete(client, tdd_id)
    engine.script = [turn(EMPTY_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    await ratify_only(client, tdd_id)
    return tdd_id


async def test_start_per_component_and_the_unclaimed_list(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    tdd = await detail(client, tdd_id)
    assert tdd["child_item_section"] == "components"
    assert tdd["can_start_items"] is True
    assert tdd["can_start_child"] is False
    assert tdd["children"] == []
    assert tdd["unclaimed"] == [COMP, CON, DELTA]

    started = await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})
    assert started.status_code == 201, started.text
    low_id = started.json()["id"]
    tdd = await detail(client, tdd_id)
    [child] = tdd["children"]
    assert (child["id"], child["item"], child["title"]) == (low_id, COMP, "Api")
    assert tdd["unclaimed"] == [CON, DELTA]

    await add(
        client,
        low_id,
        "contract-details",
        {"contract": CON, "operations": [f"{CON}.read_orders"], "detail": "Fields."},
    )
    assert (await detail(client, tdd_id))["unclaimed"] == [DELTA]

    again = await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})
    assert again.status_code == 400
    assert COMP in again.json()["detail"]


async def test_start_with_no_item_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    refused = await client.post(f"/documents/{tdd_id}/child")
    assert refused.status_code == 400
    assert refused.json()["detail"] == (
        "Start the LOW-LEVEL-TDD needs an item of the TDD's New & Changed Components"
    )
    assert (await detail(client, tdd_id))["children"] == []


async def test_low_level_detail_does_not_offer_design_details(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low_id = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    await add(client, low_id, "design-summary", {"summary": "One."})
    assert (await detail(client, low_id))["can_design_details"] is False


async def test_start_items_stays_true_when_the_frd_is_edited_after_the_tdd_ratified(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    frd_id = (await detail(client, tdd_id))["parent_id"]
    await add(
        client,
        frd_id,
        "functional-requirements",
        {"statement": "Track more.", "feature": "FEAT-ACME-01"},
    )
    tdd = await detail(client, tdd_id)
    assert tdd["state"] != "ratified"
    assert tdd["can_start_items"] is True
