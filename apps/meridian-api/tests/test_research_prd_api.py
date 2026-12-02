"""A new PRD starts with its research (docs/components/research.md §4.7, §16): the API
creates it, and the detail says what the owner can do next on each path."""

import httpx
from conftest import FakeEngine, good
from test_documents import NEW, settle
from test_slice2 import detail

from meridian.adapters.api import AppDeps


async def test_with_no_research_possible_the_owner_skips_and_drafts(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    # the test app has web access off and no source: no research is possible (§4.7)
    created = await client.post("/documents", json=NEW)
    assert created.status_code == 201, created.text
    doc_id = created.json()["document_id"]
    assert created.json()["run"]["verb"] == "research"
    await settle(deps)

    prd = await detail(client, doc_id)
    assert prd["run"]["state"] == "failed"
    assert prd["run"]["reason"].startswith("No research was possible")
    assert prd["research_wait"].startswith("Run the research or skip it first")
    assert (prd["can_draft"], prd["can_research"], prd["can_skip_research"]) == (
        False,
        True,
        True,
    )
    refused = await client.post(f"/documents/{doc_id}/draft")
    assert refused.status_code == 400

    skip = await client.post(f"/documents/{doc_id}/research/skip", json={"reason": "No web."})
    assert skip.status_code == 204, skip.text
    prd = await detail(client, doc_id)
    assert (prd["research_wait"], prd["can_draft"], prd["can_skip_research"]) == (
        None,
        True,
        False,
    )
    engine.script = [good()]
    started = await client.post(f"/documents/{doc_id}/draft")
    assert started.status_code == 202, started.text
    await settle(deps)
    prd = await detail(client, doc_id)
    assert prd["suggestion"] is not None and prd["can_draft"] is False


async def test_a_refused_start_makes_no_prd(client: httpx.AsyncClient) -> None:
    for body, detail_text in [
        ({"sources": ["nowhere"]}, "unknown source 'nowhere'"),
        ({"skip_research": " "}, "A skip needs the owner's reason"),
        ({"skip_research": "Small.", "sources": ["nowhere"]}, "not both"),
    ]:
        response = await client.post("/documents", json={**NEW, **body})
        assert response.status_code == 400, response.text
        assert detail_text in response.json()["detail"]
    assert (await client.get("/documents")).json() == []
