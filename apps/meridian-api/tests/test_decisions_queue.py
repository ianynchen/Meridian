# ruff: noqa: F811 -- the fixtures of test_decisions are imported and used by name
"""The decisions that wait and their promotion over HTTP (MERIDIAN-231): real Postgres and
Binnacle, as `test_decisions.py`."""

import dataclasses
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import test_decisions
from binnacle_core import Binnacle, NewDecision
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
from test_domains import GOOD, NEW

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.identity import operator
from meridian.application.ports import PlannedModule, ScopeProposal
from meridian.application.systems.service import SystemsService


@pytest.fixture
async def scope(meridian_store: MeridianStore, tmp_path: Path) -> dict[str, str]:
    """One system and one module, registered: {"system": id, "module": id}."""
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    shop = await systems.create_system("Shop", None)
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    api = await meridian_store.insert_module(repo.id, "Api", "api", "library")
    return {"system": str(shop.id), "module": str(api.id)}


async def waiting(client: httpx.AsyncClient, tdd_id: str) -> list[dict[str, Any]]:
    shown = (await client.get("/decisions/waiting")).json()
    return [w for w in shown if w["document_id"] == tdd_id]


def promotion(scope: dict[str, str], **kw: Any) -> dict[str, Any]:
    return {
        "systems": [scope["system"]],
        "modules": [scope["module"]],
        "readers": ["design", "code"],
        "domain": "architecture",
        **kw,
    }


async def long_term(binnacle: Binnacle, outcome: str) -> UUID:
    made = await binnacle.record_long_term(
        NewDecision(
            domain="architecture", scenario="s", outcome=outcome, reasoning="r", source="t"
        ),
        operator(),
    )
    return made.decision_id


async def test_the_four_routes(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    binnacle: Binnacle,
    scope: dict[str, str],
) -> None:
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    old = await long_term(binnacle, "Old rule")
    shown = {w["item"]: w for w in await waiting(client, tdd_id)}
    assert set(shown) == {CHOSEN, SETTLED}
    first = shown[CHOSEN]
    assert first["document"] and first["proposal"] is None
    assert (first["domain"], first["proposed_domain"], first["domain_open"]) == (
        "architecture",
        None,
        False,
    )

    scopes = (await client.get("/decisions/scopes")).json()
    assert scopes[1:] == [
        {"id": scope["system"], "kind": "system", "name": "Shop", "confirmed": True},
        {"id": scope["module"], "kind": "module", "name": "Api", "confirmed": True},
    ]
    targets = (await client.get(f"/decisions/{first['decision_id']}/targets")).json()
    assert [t["decision_id"] for t in targets] == [str(old)]
    assert targets[0]["applies"] == []
    assert (await client.get(f"/decisions/{uuid4()}/targets")).status_code == 404

    done = await client.post(
        f"/decisions/{first['decision_id']}/promotion",
        json=promotion(scope, relation="replaces", target=str(old)),
    )
    assert done.status_code == 200, done.text
    made = (await binnacle.get_many([UUID(done.json()["decision_id"])]))[0]
    assert made.tier == "long_term" and made.domain == "architecture"
    assert {(r.kind, r.identifier) for r in made.refs if r.role == "subject"} == {
        ("system", scope["system"]),
        ("module", scope["module"]),
    }
    assert (await binnacle.get_many([old]))[0].status == "superseded"
    assert [w["item"] for w in await waiting(client, tdd_id)] == [SETTLED]
    assert {d["decision_id"]: d["status"] for d in await listing(client, tdd_id)}[
        first["decision_id"]
    ] == "promoted"


async def test_a_target_superseded_in_the_meantime_is_409_and_nothing_is_stored(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    binnacle: Binnacle,
    scope: dict[str, str],
) -> None:  # Review Focus 5
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    old = await long_term(binnacle, "Old rule")
    await binnacle.supersede(await long_term(binnacle, "Newer"), old, operator())
    first = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    refused = await client.post(
        f"/decisions/{first['decision_id']}/promotion",
        json=promotion(scope, relation="replaces", target=str(old)),
    )
    assert refused.status_code == 409, refused.text
    assert [w["item"] for w in await waiting(client, tdd_id)].count(CHOSEN) == 1
    long = await binnacle.relevant(
        tier="long_term", status=("current",), projection="full", limit=50
    )
    assert sorted(d.outcome for d in long.items) == ["Newer"]  # no copy of the source


@pytest.mark.parametrize("change", [{"systems": [], "modules": []}, {"systems": [str(uuid4())]}])
async def test_no_scope_or_an_unregistered_one_is_422_and_nothing_is_stored(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    binnacle: Binnacle,
    scope: dict[str, str],
    change: dict[str, Any],
) -> None:  # Review Focus 6
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    first = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    refused = await client.post(
        f"/decisions/{first['decision_id']}/promotion", json={**promotion(scope), **change}
    )
    assert refused.status_code == 422 and refused.json()["detail"], refused.text
    assert len(await waiting(client, tdd_id)) == 2
    assert (await binnacle.relevant(tier="long_term", limit=50)).items == []


async def test_an_open_domain_proposal_is_409_and_an_approved_one_lands_in_its_domain(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    binnacle: Binnacle,
    scope: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # Review Focus 7
    records = draft(CHOSEN) + NEW + "\n\n" + draft(SETTLED)
    monkeypatch.setattr(test_decisions, "RECORDS", {"records": records})
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    first = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    assert first["domain_open"] is True
    url = f"/decisions/{first['decision_id']}/promotion"
    refused = await client.post(url, json=promotion(scope))
    text = "Approve the domain `security` first, in Decisions, Domains."
    assert refused.status_code == 409 and refused.json()["detail"] == text
    (proposal,) = (await client.get("/domains")).json()["proposals"]
    await client.post(f"/domains/proposals/{proposal['id']}/approve", json=GOOD)
    first = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    assert (first["domain"], first["domain_open"]) == ("security", False)
    done = await client.post(url, json=promotion(scope, domain=first["domain"]))
    assert done.status_code == 200, done.text
    made = (await binnacle.get_many([UUID(done.json()["decision_id"])]))[0]
    assert made.domain == "security"


async def test_unknown_domain_is_422_and_unknown_decision_is_404(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, scope: dict[str, str]
) -> None:
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    first = (await waiting(client, tdd_id))[0]
    url = f"/decisions/{first['decision_id']}/promotion"
    unknown = await client.post(url, json=promotion(scope, domain="no-such-domain"))
    assert unknown.status_code == 422, unknown.text
    missing = await client.post(f"/decisions/{uuid4()}/promotion", json=promotion(scope))
    assert missing.status_code == 404, missing.text


async def test_the_old_promote_route_is_gone(client: httpx.AsyncClient) -> None:
    gone = await client.post(f"/decisions/{uuid4()}/promote")
    assert gone.status_code in (404, 405)


async def test_no_service_is_503(deps: AppDeps) -> None:
    bare = dataclasses.replace(deps, waiting=None, promoter=None, catalog=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=make_app(bare)), base_url="http://test"
    ) as http:
        assert (await http.get("/decisions/waiting")).status_code == 503
        assert (await http.get("/decisions/scopes")).status_code == 503
        assert (await http.get(f"/decisions/{uuid4()}/targets")).status_code == 503
        body = {"readers": ["design"], "domain": "architecture"}
        assert (await http.post(f"/decisions/{uuid4()}/promotion", json=body)).status_code == 503


async def test_an_unconfirmed_module_shows_as_such_and_its_promotion_is_422(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    meridian_store: MeridianStore,
    scope: dict[str, str],
) -> None:
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    await meridian_store.record_plan(
        uuid4(), UUID(tdd_id), None, "Shop", (PlannedModule("Web", None, "web"),)
    )
    web = next(m for m in await meridian_store.plan_rows() if m.name == "Web")
    first = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    did = UUID(first["decision_id"])
    await meridian_store.put_decision_proposal(
        did, ScopeProposal(systems=(), modules=(UUID(scope["module"]), web.id))
    )
    shown = next(w for w in await waiting(client, tdd_id) if w["item"] == CHOSEN)
    assert [(e["name"], e["confirmed"]) for e in shown["proposal"]["applies"]] == [
        ("Api", True),
        ("Web", False),
    ]
    refused = await client.post(
        f"/decisions/{did}/promotion",
        json=promotion(scope, systems=[], modules=[str(web.id)]),
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == "Confirm Web in Systems first."
    assert len(await waiting(client, tdd_id)) == 2
