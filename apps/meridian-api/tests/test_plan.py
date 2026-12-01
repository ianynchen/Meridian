"""Write the plan (docs/components/plan.md §4): the flag and the route on a document that
is no plan. The run itself is tested with the runner (meridian-core, test_plan_runner)."""

import httpx
from conftest import FakeEngine
from test_low_level import COMP, ratified_tdd
from test_slice2 import detail

from meridian.adapters.api import AppDeps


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
