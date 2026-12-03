"""The `assisted` research mode at the API (research-skip spec): the start of a PRD and of a
TDD runs the research-skip check, not the research."""

from uuid import UUID

import httpx
import pytest
from conftest import PORTAL, FakeEngine
from test_documents import NEW, settle
from test_slice2 import turn
from test_tdd_slice1 import ratified_frd

from meridian.adapters.api import AppDeps
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def deps(meridian_store: MeridianStore, engine: FakeEngine) -> AppDeps:
    declaration = load_declaration()
    service = AuthoringService(meridian_store, declaration)
    return AppDeps(
        service=service,
        runner=DraftRunner(
            service, declaration, engine, web_lookups=True, research_skip="assisted"
        ),
        declaration=declaration,
        operator=operator(),
        portal_origin=PORTAL,
    )


def check(*subjects: str) -> object:
    return turn(
        {"verdicts": [{"subject": s, "verdict": "research", "reason": "Why."} for s in subjects]}
    )


async def test_assisted_starts_the_check_at_the_prd_and_the_tdd(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    engine.script = [check("features", "domain", "pitfalls")]  # type: ignore[list-item]
    created = await client.post("/documents", json=NEW)
    assert created.status_code == 201, created.text
    assert created.json()["run"]["verb"] == "research-skip"
    await settle(deps)
    prd = UUID(created.json()["document_id"])
    assert [r.verb for r in await deps.service.runs_for(prd)] == ["research-skip"]

    frd_id = await ratified_frd(client, engine, deps)
    engine.script = [check("libraries", "architecture", "pitfalls")]  # type: ignore[list-item]
    started = await client.post(f"/documents/{frd_id}/child")
    assert started.status_code == 201, started.text
    assert started.json()["running_run"]["verb"] == "research-skip"
    await settle(deps)
    found = await deps.service.research_check(UUID(started.json()["id"]))
    assert found is not None and found.state == "succeeded"
