"""The slice-4 REST surface: the FRD page shows when its PRD changed."""

import httpx
from conftest import FakeEngine
from test_slice2 import BLOCK, detail
from test_slice3 import extracted

from meridian.adapters.api import AppDeps

CHANGED = "The PRD changed (revision 2, not ratified)"


async def test_a_prd_edit_makes_the_frd_draft_with_a_parent_notice(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    prd_id, frd_id = await extracted(client, engine, deps)
    assert (await detail(client, prd_id))["parent_notice"] is None
    for s in (await detail(client, frd_id))["suggestions"]:
        assert (await client.post(f"/suggestions/{s['id']}/accept")).status_code == 200
    frd = await detail(client, frd_id)
    assert frd["parent_notice"] is None
    seq = frd["revision"]["seq"]

    edit = await client.put(
        f"/documents/{prd_id}/blocks/{BLOCK[0]}", json={"markdown": "Edited.", "base_seq": 1}
    )
    assert edit.status_code == 200, edit.text
    frd = await detail(client, frd_id)
    assert frd["state"] == "draft"
    assert frd["parent_notice"] == CHANGED
    refused = await client.post(f"/documents/{frd_id}/ratify", json={"revision_seq": seq})
    assert refused.status_code == 409
    assert CHANGED in refused.text
