"""Decisions for Binnacle (TDD slice 4, task 4): ratify starts the run, the list, promote and
decline, the gate's `not_checked`. A real Binnacle scratch schema and the fake engine."""

import asyncio
import dataclasses
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from binnacle_core import Binnacle, BinnacleConfig
from conftest import PORTAL, FakeEngine, require_test_dsn
from psycopg import sql
from test_documents import settle
from test_options import new_tdd
from test_slice2 import detail, turn
from test_slice3 import EMPTY_REVIEW

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.pin_pass import PinPass
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.record import DecisionRecorder
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.decisions.revise import DecisionReviser
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.placement.step import PlacementStep
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, decision_id
from meridian.application.systems.service import SystemsService

CHOSEN, SETTLED = "OPT-ACME-01", "DD-ACME-01"
NOT_CHECKED = [
    "The architecture delta against the code: Sextant is absent (FR-2.1, FR-3.5).",
    "The design against the system model: the node store is absent (FR-2.1).",
]


class Embedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(i + 1) for i in range(8)] for _ in texts]


@pytest.fixture
async def binnacle() -> AsyncIterator[Binnacle]:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    require_test_dsn(dsn)
    schema = f"apib_{uuid4().hex[:12]}"
    client = Binnacle(
        BinnacleConfig(dsn=dsn, schema_name=schema, embedder=Embedder(), embedding_dim=8)
    )
    try:
        await client.migrate()
        await client.add_domain("architecture", "Design decisions", operator())
        yield client
    finally:
        await client.aclose()
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


class Pinning:
    """The proposer of the pin pass in a test: it waits for `go`, and gives no proposal."""

    def __init__(self) -> None:
        self.go = asyncio.Event()
        self.batches: list[int] = []

    async def __call__(
        self, batch: Any, entries: Any, domains: Any, systems_of: Any
    ) -> dict[UUID, Any]:
        self.batches.append(len(batch))
        await self.go.wait()
        return {}


@pytest.fixture
def deps(
    meridian_store: MeridianStore,
    engine: FakeEngine,
    binnacle: Binnacle,
    tmp_path: Path,
) -> AppDeps:
    declaration = load_declaration()
    service = AuthoringService(meridian_store, declaration)
    domains = DomainsService(meridian_store, binnacle)
    sweep = DecisionSweep(binnacle, domains, meridian_store)
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    scopes = DocumentScopes(DocumentReads(meridian_store), systems)
    catalog = ScopeCatalog(systems)
    awaiting = AwaitingDesign(DocumentReads(meridian_store), binnacle, meridian_store)
    return AppDeps(
        service=service,
        coordinator=RunCoordinator(DraftRunner(service, declaration, engine, sweep=sweep)),
        declaration=declaration,
        operator=operator(),
        portal_origin=PORTAL,
        queue=WorkQueueService(service, meridian_store, declaration),
        sweep=sweep,
        domains=domains,
        waiting=WaitingDecisions(
            binnacle, sweep, meridian_store, domains, scopes, catalog, awaiting
        ),
        promoter=Promoter(binnacle, domains, catalog, awaiting),
        catalog=catalog,
        promoted=PromotedDecisions(binnacle, catalog),
        pages=DecisionPages(binnacle, catalog),
        rescope=ScopeChanger(binnacle, catalog),
        reviser=DecisionReviser(binnacle, catalog),
        recorder=DecisionRecorder(binnacle, catalog),
        discarder=Discarder(binnacle),
        deferrals=Deferrals(meridian_store, DecisionLinks(binnacle)),
        pin_pass=PinPass(
            UnpinnedDecisions(binnacle, meridian_store, domains, catalog),
            Pinning(),
            meridian_store,
            domains,
            catalog,
        ),
    )


def draft(item: str) -> str:
    """One record in the output format of decisions-system.md."""
    return (
        f"RECORD: {item}\nSCENARIO: Scenario of {item}.\nDECISION: Decision {item}.\n"
        "RATIONALE: Because.\nALTERNATIVE: Other\nREJECTED BECAUSE: Slower.\nCONSEQUENCES: Some.\nDOMAIN: architecture"
    )


RECORDS = {"records": draft(CHOSEN) + "\n\n" + draft(SETTLED)}


#: The one operation of CON-ACME-01 (design-review-loop §2a); no key flow uses it.
READ_ORDERS = {"name": "read_orders", "input": "A customer id.", "output": "The orders.", "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip


#: A review of the TDD of `complete`: it answers each coherence group (design-review-loop §3).
TDD_REVIEW = {
    **EMPTY_REVIEW,
    "coherence": [
        {"group": g, "result": "ok", "note": "It agrees."}
        for g in ("COMP-ACME-01", "CON-ACME-01", "choice")
    ],
}


async def add(client: httpx.AsyncClient, tdd_id: str, section: str, fields: dict[str, Any]) -> None:
    seq = (await detail(client, tdd_id))["revision"]["seq"]
    added = await client.post(
        f"/documents/{tdd_id}/sections/{section}/items", json={"fields": fields, "base_seq": seq}
    )
    assert added.status_code == 201, added.text


async def add_cross_cutting(client: httpx.AsyncClient, tdd_id: str) -> None:
    """One entry for each quality area, as a complete TDD needs."""
    for area in load_declaration().quality_areas:
        await add(client, tdd_id, "cross-cutting-concerns", {"area": area.id, "entry": "Not affected: test fixture"})  # fmt: skip


async def complete(client: httpx.AsyncClient, tdd_id: str) -> None:
    option = {"summary": "S.", "components": "C.", "decisions": "D.", "nfr_fit": "F.",
              "risks": "R.", "current_cost": "None."}  # fmt: skip
    reqs = ["REQ-ACME-001", "REQ-ACME-002"]
    await add(client, tdd_id, "solution-options", {"label": "A", "name": "A", **option, "state": "chosen"})  # fmt: skip
    await add(client, tdd_id, "solution-options", {"label": "B", "name": "B", **option, "state": "rejected", "why_rejected": "Slower."})  # fmt: skip
    await add(client, tdd_id, "design-summary", {"summary": "One.", "realizes": reqs, "system": "Shop"})  # fmt: skip
    await add(client, tdd_id, "components", {"label": "C1", "name": "Api", "op": "add", "responsibility": "Serves.", "module": "Api", "module_op": "new", "repo": "api"})  # fmt: skip
    await add(client, tdd_id, "contracts", {"label": "K1", "name": "Orders API", "kind": "api", "op": "add", "parties": ["COMP-ACME-01"], "description": "Reads.", "operations": [READ_ORDERS]})  # fmt: skip
    await add(client, tdd_id, "design-decisions", {"label": "D1", "question": "Which queue?", "state": "decided", "alternatives": "None.", "choice": "SQS", "rationale": "Managed."})  # fmt: skip
    await add_cross_cutting(client, tdd_id)
    await add(client, tdd_id, "architecture-delta", {"label": "X1", "op": "add", "kind": "component", "subject": "Api", "driven_by": reqs[:1], "verification": "review-only", "contract": "CON-ACME-01"})  # fmt: skip


async def ratified_tdd(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> tuple[str, dict[str, Any]]:
    tdd_id = await new_tdd(client, engine, deps)
    await complete(client, tdd_id)
    engine.script = [turn(TDD_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    engine.script = [turn(RECORDS)]
    return tdd_id, await ratify_only(client, tdd_id)


async def ratify_only(client: httpx.AsyncClient, tdd_id: str) -> dict[str, Any]:
    seq = (await detail(client, tdd_id))["revision"]["seq"]
    done = await client.post(f"/documents/{tdd_id}/ratify", json={"revision_seq": seq})
    assert done.status_code == 200, done.text
    return done.json()


async def listing(client: httpx.AsyncClient, tdd_id: str) -> list[dict[str, Any]]:
    return (await client.get(f"/documents/{tdd_id}/decisions")).json()


async def test_ratify_starts_the_run_and_the_list_shows_two_waiting(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, ratified = await ratified_tdd(client, engine, deps)
    assert ratified["decisions_run_id"] is not None
    await settle(deps)
    shown = await listing(client, tdd_id)
    assert sorted((d["item"], d["status"]) for d in shown) == [
        (SETTLED, "waiting"),
        (CHOSEN, "waiting"),
    ]
    assert {(d["domain"], d["proposed_domain"], d["domain_open"]) for d in shown} == {
        ("architecture", None, False)
    }
    tdd = await detail(client, tdd_id)
    assert tdd["can_record_decisions"] is False
    assert tdd["gate"]["not_checked"] == NOT_CHECKED


async def test_ratify_an_frd_starts_no_decisions_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    frd_id = (await detail(client, tdd_id))["parent_id"]
    frd = await detail(client, frd_id)
    assert frd["gate"]["not_checked"] == []
    assert frd["can_record_decisions"] is False
    assert await listing(client, frd_id) == []
    assert (await ratify_only(client, frd_id))["decisions_run_id"] is None


async def test_an_frd_decision_waits_for_a_design_and_is_not_promoted(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    frd_id = UUID((await detail(client, tdd_id))["parent_id"])
    item = SweepItem("PD-1", "blk-1", {"name": "PD-1"}, ())
    await deps.sweep.record(
        document_id=frd_id,
        title="The FRD",
        run_id=uuid4(),
        items=[item],
        drafts=[Draft("PD-1", "s", "o", "r", (), "c", "architecture")],
    )
    (row,) = (await client.get("/decisions/waiting")).json()
    assert row["waits_for_design"] is True
    body = {"readers": ["design", "code"], "domain": "architecture"}
    got = await client.post(f"/decisions/{row['decision_id']}/promotion", json=body)
    assert got.status_code == 422
    assert got.json()["detail"] == "This decision waits for a design."


async def test_decline_answers_422_204_then_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    _, second = await listing(client, tdd_id)
    url = f"/decisions/{second['decision_id']}/decline"
    assert (await client.post(url, json={"reason": ""})).status_code == 422
    assert (await client.post(url, json={"reason": "Not yet."})).status_code == 204
    again = await client.post(url, json={"reason": "Not yet."})
    assert again.status_code == 409
    assert again.json()["detail"] == "This decision has no open promotion request"
    assert {d["decision_id"]: d["status"] for d in await listing(client, tdd_id)}[
        second["decision_id"]
    ] == "declined"


async def test_record_with_nothing_left_is_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, _ = await ratified_tdd(client, engine, deps)
    await settle(deps)
    refused = await client.post(f"/documents/{tdd_id}/decisions")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Nothing left to record"


async def test_record_while_a_run_works_is_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    await complete(client, tdd_id)
    engine.script = [turn(TDD_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    engine.gate = asyncio.Event()
    engine.script = [turn(RECORDS)]
    ratified = await ratify_only(client, tdd_id)
    assert ratified["decisions_run_id"] is not None  # the run works, held at the gate
    refused = await client.post(f"/documents/{tdd_id}/decisions")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "A run is already working on this document"
    engine.gate.set()
    await settle(deps)


async def test_a_failing_start_leaves_the_ratification_standing(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(_: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(deps.coordinator.runner, "start_decisions", boom)
    tdd_id = await new_tdd(client, engine, deps)
    await complete(client, tdd_id)
    engine.script = [turn(TDD_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    assert (await ratify_only(client, tdd_id))["decisions_run_id"] is None
    assert (await detail(client, tdd_id))["state"] == "ratified"


UNFINISHED = "Ratify is not finished: the decisions are not recorded"


async def test_a_failed_decisions_run_shows_the_notice_and_blocks_the_child_until_a_retry(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id = await new_tdd(client, engine, deps)
    await complete(client, tdd_id)
    engine.script = [turn(TDD_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    engine.script = [turn({"records": "No records."})] * 3  # three bad turns: the run fails
    await ratify_only(client, tdd_id)
    await settle(deps)
    shown = await detail(client, tdd_id)
    assert shown["decisions_notice"] == UNFINISHED
    assert shown["can_record_decisions"] is True  # the retry
    refused = await client.post(f"/documents/{tdd_id}/child", json={"item": "COMP-ACME-01"})
    assert refused.status_code == 400 and refused.json()["detail"] == UNFINISHED
    engine.script = [turn(RECORDS)]
    assert (await client.post(f"/documents/{tdd_id}/decisions")).status_code == 202
    await settle(deps)
    assert (await detail(client, tdd_id))["decisions_notice"] is None
    started = await client.post(f"/documents/{tdd_id}/child", json={"item": "COMP-ACME-01"})
    assert started.status_code == 201, started.text


async def test_ratify_runs_the_placement_before_the_decisions_run(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    meridian_store: MeridianStore,
    binnacle: Binnacle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scope of a new system and module exists only after the placement's first try, so
    the run of the project's first TDD must start after it (MERIDIAN-233)."""
    systems = SystemsService(meridian_store, None, tmp_path / "scratch2", 60)
    real_plan = systems.plan

    async def slow_plan(
        *args: Any, **kwargs: Any
    ) -> Any:  # the first try is slower than the run start
        await asyncio.sleep(0.3)
        return await real_plan(*args, **kwargs)

    monkeypatch.setattr(systems, "plan", slow_plan)
    placement = PlacementStep(deps.service, systems)
    deps.service.on_ratified(placement.ratified)
    runner = DraftRunner(
        deps.service,
        load_declaration(),
        engine,
        sweep=deps.sweep,
        scopes=DocumentScopes(DocumentReads(meridian_store), systems),
        awaiting=AwaitingDesign(DocumentReads(meridian_store), binnacle, meridian_store),
    )
    wired = dataclasses.replace(deps, coordinator=RunCoordinator(runner), placement=placement)
    tdd_id = await new_tdd(client, engine, deps)
    prd = UUID((await detail(client, (await detail(client, tdd_id))["parent_id"]))["parent_id"])
    item = SweepItem("PD-1", "blk-1", {"name": "PD-1"}, ())
    await deps.sweep.record(
        document_id=prd,
        title="The PRD",
        run_id=uuid4(),
        items=[item],
        drafts=[Draft("PD-1", "s", "o", "r", (), "c")],
    )
    waiting_id = decision_id(prd, item)
    await complete(client, tdd_id)
    engine.script = [turn(TDD_REVIEW)]
    assert (await client.post(f"/documents/{tdd_id}/review")).status_code == 202
    await settle(deps)
    scoped = "\nAPPLIES TO: Api\nRELATION: new"
    engine.script = [
        turn(
            {
                "records": draft(CHOSEN)
                + scoped
                + "\n\n"
                + draft(SETTLED)
                + scoped
                + f"\n\nWAITING: {waiting_id}\nAPPLIES TO: Api\nRELATION: new"
            }
        )
    ]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=make_app(wired)), base_url="http://test"
    ) as http:
        await ratify_only(http, tdd_id)
        await wired.coordinator.wait_idle()
    await placement.aclose()
    assert waiting_id in await meridian_store.decision_proposals_of([waiting_id])
    assert [d["status"] for d in await listing(client, tdd_id)] == ["waiting", "waiting"]
