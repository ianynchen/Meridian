# ruff: noqa: F811 -- the fixtures of test_decisions are imported and used by name
"""Domains and their proposals over HTTP (MERIDIAN-220): a real Binnacle scratch schema."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
import test_decisions
from binnacle_core import Binnacle
from conftest import FakeEngine
from test_decisions import (  # noqa: F401 -- the fixtures
    CHOSEN,
    SETTLED,
    binnacle,
    deps,
    draft,
    listing,
    ratified_tdd,
)
from test_documents import settle

from meridian.adapters.api import AppDeps, make_app

NEW = "\nNEW DOMAIN: security\nDEFINITION: Who may do what.\nWHY NEW: Nothing fits."
GOOD = {"name": "security", "definition": "Who may do what."}


async def proposed(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, dict[str, Any]]:
    """A ratified TDD whose first record proposes `security`: (the TDD id, the open proposal)."""
    records = draft(CHOSEN) + NEW + "\n\n" + draft(SETTLED)
    monkeypatch.setattr(test_decisions, "RECORDS", {"records": records})
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    shown = (await client.get("/domains")).json()
    assert len(shown["proposals"]) == 1, shown
    return tdd_id, shown["proposals"][0]


async def test_the_list_shows_domains_and_the_open_proposal(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proposal = await proposed(client, engine, deps, monkeypatch)
    assert (proposal["name"], proposal["definition"]) == ("security", GOOD["definition"])
    assert proposal["reason"] == "Nothing fits."
    assert [d["outcome"] for d in proposal["decisions"]] and proposal["decisions"][0]["document"]
    shown = (await client.get("/domains")).json()
    assert shown["domains"] == [
        {"name": "architecture", "definition": "Design decisions", "active": True, "decisions": 2}
    ]


async def test_approve_registers_the_domain_and_settles_the_proposal(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proposal = await proposed(client, engine, deps, monkeypatch)
    done = await client.post(f"/domains/proposals/{proposal['id']}/approve", json=GOOD)
    assert done.status_code == 200, done.text
    assert done.json()["proposals"] == []
    assert {d["name"] for d in done.json()["domains"]} == {"architecture", "security"}


async def test_approve_errors(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proposal = await proposed(client, engine, deps, monkeypatch)
    url = f"/domains/proposals/{proposal['id']}/approve"
    unknown = "/domains/proposals/00000000-0000-0000-0000-000000000000/approve"
    assert (await client.post(unknown, json=GOOD)).status_code == 404
    bad = await client.post(url, json={**GOOD, "name": "Bad Name"})
    assert bad.status_code == 422 and "lowercase" in bad.json()["detail"]
    empty = await client.post(url, json={**GOOD, "definition": " "})
    assert empty.status_code == 422 and empty.json()["detail"] == "Give a definition"
    taken = await client.post(url, json={**GOOD, "name": "architecture"})
    assert taken.status_code == 409 and "exists already" in taken.json()["detail"]
    assert (await client.post(url, json=GOOD)).status_code == 200
    again = await client.post(url, json=GOOD)
    assert again.status_code == 409
    assert again.json()["detail"] == "Only an open proposal can be settled"


async def test_use_existing(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proposal = await proposed(client, engine, deps, monkeypatch)
    url = f"/domains/proposals/{proposal['id']}/use-existing"
    missing = await client.post(url, json={"domain": "nope"})
    assert missing.status_code == 422 and missing.json()["detail"] == "No active domain named nope"
    done = await client.post(url, json={"domain": "architecture"})
    assert done.status_code == 200, done.text
    assert done.json()["proposals"] == []
    assert (await client.post(url, json={"domain": "architecture"})).status_code == 409
    unknown = "/domains/proposals/00000000-0000-0000-0000-000000000000/use-existing"
    assert (await client.post(unknown, json={"domain": "architecture"})).status_code == 404


async def test_redefine(client: httpx.AsyncClient, binnacle: Binnacle) -> None:
    done = await client.put("/domains/architecture", json={"definition": "New words."})
    assert done.status_code == 200, done.text
    assert done.json()["domains"][0]["definition"] == "New words."
    assert (await client.put("/domains/architecture", json={"definition": " "})).status_code == 422
    assert (await client.put("/domains/nope", json={"definition": "x"})).status_code == 404


async def test_promote_waits_for_the_domain(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    tdd_id, proposal = await proposed(client, engine, deps, monkeypatch)
    shown = {d["item"]: d for d in await listing(client, tdd_id)}[CHOSEN]
    assert (shown["domain"], shown["proposed_domain"], shown["domain_open"]) == (
        "architecture",
        "security",
        True,
    )
    refused = await client.post(f"/decisions/{shown['decision_id']}/promote")
    text = "Approve the domain `security` first, in Decisions, Domains."
    assert refused.status_code == 409 and refused.json()["detail"] == text
    declined = await client.post(
        f"/decisions/{shown['decision_id']}/decline", json={"reason": "Not yet."}
    )
    assert declined.status_code == 409 and declined.json()["detail"] == text
    # Review Focus 3: the refusal changed nothing
    domains = (await client.get("/domains")).json()["domains"]
    assert domains[0]["definition"] == "Design decisions"
    await client.post(f"/domains/proposals/{proposal['id']}/approve", json=GOOD)
    assert (await client.post(f"/decisions/{shown['decision_id']}/promote")).status_code == 204


async def test_no_service_is_503(deps: AppDeps) -> None:
    transport = httpx.ASGITransport(app=make_app(replace(deps, domains=None)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        assert (await http.get("/domains")).status_code == 503
