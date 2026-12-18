"""The `assisted` research mode at the API (research-skip spec): the start of a PRD and of a
TDD runs the research-skip check, not the research."""

from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import PORTAL, FakeEngine
from test_documents import NEW, settle
from test_slice2 import detail, turn
from test_tdd_slice1 import ratified_frd

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineCapabilities
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def deps(meridian_store: MeridianStore, engine: FakeEngine) -> AppDeps:
    declaration = load_declaration()
    service = AuthoringService(meridian_store, declaration)
    return AppDeps(
        service=service,
        coordinator=RunCoordinator(
            DraftRunner(
                service,
                declaration,
                engine,
                settings=RunnerSettings(web_lookups=True, research_skip="assisted"),
            )
        ),
        declaration=declaration,
        operator=operator(),
        portal_origin=PORTAL,
        queue=WorkQueueService(service, meridian_store, declaration),
    )


def check(*subjects: str) -> object:
    return turn(
        {"verdicts": [{"subject": s, "verdict": "research", "reason": "Why."} for s in subjects]}
    )


NO_SERVICE = "The parent names no outside service."
LOOKED = {"claim": "Looked for queue libraries.", "status": "nothing-found", "evidence": [],
          "url": "", "quote": "", "inference": "", "use": ""}  # fmt: skip


async def checked_tdd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    """A TDD whose check says research libraries and architecture, and skip pitfalls."""
    frd_id = await ratified_frd(client, engine, deps)
    engine.script = [  # type: ignore[list-item]
        turn(
            {
                "verdicts": [
                    {"subject": "libraries", "verdict": "research", "reason": "A new queue."},
                    {"subject": "architecture", "verdict": "research", "reason": "A new service."},
                    {"subject": "pitfalls", "verdict": "skip", "reason": NO_SERVICE},
                ]
            }
        )
    ]
    started = await client.post(f"/documents/{frd_id}/child")
    assert started.status_code == 201, started.text
    await settle(deps)
    return str(started.json()["id"])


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
    found = await deps.service.research.research_check(UUID(started.json()["id"]))
    assert found is not None and found.state == "succeeded"


async def test_assisted_detail_has_the_check_and_choice_runs_research(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    tdd_id = await checked_tdd(client, engine, deps)

    found: Any = (await detail(client, tdd_id))["research_check"]
    assert found["state"] == "succeeded" and found["reason"] is None
    assert found["verdicts"] == [
        {"subject": "libraries", "verdict": "research", "reason": "A new queue."},
        {"subject": "architecture", "verdict": "research", "reason": "A new service."},
        {"subject": "pitfalls", "verdict": "skip", "reason": NO_SERVICE},
    ]
    assert (found["always"], found["sources"]) == ([], [])  # no source: no local subject

    engine.script = [turn({"questions": [], "claims": [LOOKED], "open_questions": []})]
    engine.caps = EngineCapabilities(web_search="observed", fetch_url="observed")
    engine.web_calls = ["search: queue library"]
    chosen = await client.post(
        f"/documents/{tdd_id}/research/choice",
        json={"subjects": ["libraries"], "sources": [], "reason": "The parent fixes it."},
    )
    assert chosen.status_code == 202, chosen.text
    assert chosen.json()["run"]["verb"] == "research"
    await settle(deps)

    tdd = await detail(client, tdd_id)
    assert (tdd["run"]["verb"], tdd["run"]["state"]) == ("research", "succeeded")
    assert tdd["research_check"] is None  # the research step is done
    research = str({s["id"]: s for s in tdd["sections"]}["research"])
    for text in (
        "Looked for queue libraries.",
        "Skipped by the owner: The parent fixes it.",
        f"Skipped by the rule: {NO_SERVICE}",
    ):
        assert text in research


async def test_choice_without_a_needed_reason_is_400(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    tdd_id = await checked_tdd(client, engine, deps)

    refused = await client.post(
        f"/documents/{tdd_id}/research/choice",
        json={"subjects": ["libraries"], "sources": [], "reason": None},
    )

    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("Skipping architecture, which the agent said")
    assert [r.verb for r in await deps.service.runs_for(UUID(tdd_id))] == ["research-skip"]


async def test_choice_of_no_subject_records_the_skip(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    tdd_id = await checked_tdd(client, engine, deps)

    skipped = await client.post(
        f"/documents/{tdd_id}/research/choice",
        json={"subjects": [], "sources": [], "reason": "A small change."},
    )

    assert skipped.status_code == 204, skipped.text
    assert (await detail(client, tdd_id))["research_check"] is None


async def test_ask_mode_detail_has_no_check(
    client: httpx.AsyncClient, deps: AppDeps, engine: FakeEngine
) -> None:
    """Review Focus 2: the mode went back to `ask` after a check ran; the detail shows no
    check, so the portal shows no dialog."""
    ask = AppDeps(
        service=deps.service,
        coordinator=RunCoordinator(
            DraftRunner(
                deps.service, deps.declaration, engine, settings=RunnerSettings(web_lookups=True)
            )
        ),
        declaration=deps.declaration,
        operator=deps.operator,
        portal_origin=PORTAL,
        queue=deps.queue,
    )
    tdd_id = await checked_tdd(client, engine, deps)
    assert await deps.service.research.research_check(UUID(tdd_id)) is not None

    transport = httpx.ASGITransport(app=make_app(ask))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        assert (await detail(http, tdd_id))["research_check"] is None
