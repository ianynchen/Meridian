"""The consistency fix over REST (consistency-pass §4.4): accepting the fix suggestion starts
the review, and the accept answers as it always does."""

from uuid import UUID

import httpx
import pytest
from conftest import FakeEngine
from test_decisions import add
from test_documents import settle
from test_low_level import COMP, ratified_tdd
from test_slice2 import turn
from test_slice3 import EMPTY_REVIEW

from meridian.adapters.api import AppDeps

SUMMARY_OK = {"group": "summary", "result": "ok", "note": "It agrees."}
STALE = "BLOCK: risks: Disk full.\nTEXT: Page.\nWHY: The queue lags first."


async def test_accept_of_a_fix_suggestion_starts_the_review(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    low_id = UUID(low)
    await add(client, low, "risks", {"risk": "Disk full.", "mitigation": "Page."})
    engine.script = [turn({"questions": []}), turn({**EMPTY_REVIEW, "coherence": [SUMMARY_OK]})]
    assert (await client.post(f"/documents/{low_id}/review")).status_code == 202
    await settle(deps)
    view = await deps.service.document_view(low_id)
    assert view.latest_revision is not None
    block = view.latest_revision.content["structured"]["risks"][0]["block_id"]
    await add(client, low, "risks", {"risk": "Queue lag.", "mitigation": "Alert."})
    fix = {"section": "risks", "action": "replace", "block_id": block, "after": None,
           "item": {"risk": "Disk full.", "mitigation": "Page on queue lag."}}  # fmt: skip
    engine.script = [
        turn({"records": STALE}),
        turn({"suggestions": [{"reason": "It agrees.", "changes": [fix]}], "review_items": []}),
        turn(EMPTY_REVIEW),  # narrow: the open requests are of saves
    ]
    assert (await client.post(f"/documents/{low_id}/review")).status_code == 202
    await settle(deps)
    [suggestion] = await deps.service.suggestions(low_id)

    accepted = await client.post(f"/suggestions/{suggestion.row.id}/accept")
    await settle(deps)

    assert accepted.status_code == 200, accepted.text
    assert set(accepted.json()) == {"revision_seq"}
    review = (await deps.service.runs_for(low_id))[0]
    assert (review.verb, review.state) == ("review", "succeeded")
    assert engine.verbs[-3:] == ["consistency", "revise", "review"]


async def test_accept_still_answers_when_the_review_start_fails(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tdd_id = await ratified_tdd(client, engine, deps)
    low = (await client.post(f"/documents/{tdd_id}/child", json={"item": COMP})).json()["id"]
    low_id = UUID(low)
    await add(client, low, "risks", {"risk": "Disk full.", "mitigation": "Page."})
    engine.script = [turn({"questions": []}), turn({**EMPTY_REVIEW, "coherence": [SUMMARY_OK]})]
    assert (await client.post(f"/documents/{low_id}/review")).status_code == 202
    await settle(deps)
    view = await deps.service.document_view(low_id)
    assert view.latest_revision is not None
    block = view.latest_revision.content["structured"]["risks"][0]["block_id"]
    await add(client, low, "risks", {"risk": "Queue lag.", "mitigation": "Alert."})
    fix = {"section": "risks", "action": "replace", "block_id": block, "after": None,
           "item": {"risk": "Disk full.", "mitigation": "Page on queue lag."}}  # fmt: skip
    engine.script = [
        turn({"records": STALE}),
        turn({"suggestions": [{"reason": "It agrees.", "changes": [fix]}], "review_items": []}),
        turn(EMPTY_REVIEW),  # narrow: the open requests are of saves
    ]
    assert (await client.post(f"/documents/{low_id}/review")).status_code == 202
    await settle(deps)
    [suggestion] = await deps.service.suggestions(low_id)

    async def boom(_id: UUID) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(deps.coordinator.runner, "review_after_fix", boom)
    accepted = await client.post(f"/suggestions/{suggestion.row.id}/accept")

    assert accepted.status_code == 200, accepted.text
    assert set(accepted.json()) == {"revision_seq"}
