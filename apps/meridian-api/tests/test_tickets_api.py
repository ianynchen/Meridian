"""The tickets of a TDD's work queue over HTTP (docs/superpowers/specs/2026-12-07-tickets-design.md,
Part 2, "API"): the real ticket service on the real store, with a fake tracker factory."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from conftest import PORTAL, FakeEngine
from test_component_dependencies_api import put, structured
from test_slice2 import detail
from test_work_queue_api import two_plans

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import (
    BackLinks,
    TicketBody,
    TicketHandle,
    TicketStatus,
    WorkOrderRef,
)
from meridian.application.tickets.service import TicketService
from meridian.application.trackers import IssuesTarget, TrackerSettings

ANY_ID = "00000000-0000-0000-0000-000000000001"
TRACKERS = {
    "github.com": TrackerSettings(
        "github.com", TICKET_SYSTEMS["github"], "https://api.github.com", "t"
    )
}


class Tracker:
    """A fake tracker: `create` waits for `gate` when it is set."""

    def __init__(self, made: dict[str, TicketHandle], target: IssuesTarget, gate: asyncio.Event):
        self._made, self._target, self._gate = made, target, gate

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        await self._gate.wait()
        n = len(self._made) + 1
        url = f"https://{self._target.target}/issues/{n}"
        self._made[dedupe_key] = TicketHandle(self._target.host, self._target.target, f"id-{n}", f"#{n}", url)  # fmt: skip
        return self._made[dedupe_key]

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        return self._made.get(dedupe_key)

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        return True

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        raise NotImplementedError

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        return "not_started"

    async def comment(self, handle: TicketHandle, text: str) -> None:
        pass

    async def close(self, handle: TicketHandle, text: str) -> None:
        pass

    async def complete(self, handle: TicketHandle, text: str) -> None:
        pass


@pytest.fixture
def gate() -> asyncio.Event:
    opened = asyncio.Event()
    opened.set()
    return opened


@pytest.fixture
async def deps(
    deps: AppDeps, meridian_store: MeridianStore, tmp_path: Path, gate: asyncio.Event
) -> AsyncIterator[AppDeps]:
    """The conftest deps with Systems (Shop: api with GitHub issues, store with none) and the
    ticket service."""
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60, TRACKERS)
    shop = await systems.create_system("Shop", None)
    await systems.add_repo(shop.id, "git@github.com:acme/api.git", "main", "https://github.com/acme/api/issues")  # fmt: skip
    await systems.add_repo(shop.id, "git@github.com:acme/store.git", "main", None)
    made: dict[str, TicketHandle] = {}
    tickets = TicketService(
        meridian_store,
        deps.service,
        deps.queue,
        systems,
        TRACKERS,
        lambda target: Tracker(made, target, gate),
        PORTAL,
    )
    yield replace(deps, systems=systems, tickets=tickets)
    gate.set()
    await tickets.aclose()
    await systems.aclose()


async def test_no_queue_yet(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> None:
    tdd_id, _ = await two_plans(client, engine, deps)
    got = await client.get(f"/documents/{tdd_id}/tickets")
    assert got.status_code == 404 and got.json()["detail"] == "No work queue yet"
    pressed = await client.post(f"/documents/{tdd_id}/tickets")
    assert pressed.status_code == 409 and pressed.json()["detail"] == "No work queue yet"


async def test_a_prd_is_a_400(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> None:
    tdd_id, _ = await two_plans(client, engine, deps)
    prd_id = (await detail(client, tdd_id))["parent_id"]
    for call in (client.get(f"/documents/{prd_id}/tickets"), client.post(f"/documents/{prd_id}/tickets")):  # fmt: skip
        refused = await call
        assert refused.status_code == 400 and refused.json()["detail"] == "not a TDD"


async def test_a_press_makes_the_tickets(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, gate: asyncio.Event
) -> None:
    tdd_id, ids = await two_plans(client, engine, deps)
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200
    before = await client.get(f"/documents/{tdd_id}/tickets")
    assert before.status_code == 200, before.text
    view = before.json()
    assert [(t["work_order"], t["target"], t["state"]) for t in view["tickets"]] == [
        (ids["w1"], "GitHub acme/api", None),
        (ids["w1b"], "GitHub acme/api", None),
    ]
    assert [t["ticket_name"] for t in view["tickets"]] == [None, None]
    assert [(s["work_order"], s["reason"]) for s in view["skipped"]] == [
        (ids["w2"], "no issues link for store")
    ]
    assert view["counts"] == [{"name": "GitHub acme/api", "count": 2}]
    assert (view["running"], view["off_reason"]) == (False, None)

    gate.clear()  # the run holds at its first `create`
    pressed = await client.post(f"/documents/{tdd_id}/tickets")
    assert pressed.status_code == 202, pressed.text
    assert pressed.json()["running"] is True
    again = await client.post(f"/documents/{tdd_id}/tickets")
    assert again.status_code == 409 and again.json()["detail"] == "Tickets are being made"
    gate.set()
    assert deps.tickets is not None
    await deps.tickets.wait_idle()
    after = (await client.get(f"/documents/{tdd_id}/tickets")).json()
    assert [(t["state"], t["number"], t["url"]) for t in after["tickets"]] == [
        ("made", "#1", "https://github.com/acme/api/issues/1"),
        ("made", "#2", "https://github.com/acme/api/issues/2"),
    ]
    assert [t["ticket_name"] for t in after["tickets"]] == ["acme/api#1", "acme/api#2"]
    assert (after["running"], after["counts"]) == (False, [])


async def test_no_rebuild_while_tickets_are_made(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, gate: asyncio.Event
) -> None:
    tdd_id, _ = await two_plans(client, engine, deps)
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200
    gate.clear()  # the run holds at its first `create`
    assert (await client.post(f"/documents/{tdd_id}/tickets")).status_code == 202
    refused = await client.post(f"/documents/{tdd_id}/queue")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Tickets are being made: rebuild after the run"
    gate.set()
    assert deps.tickets is not None
    await deps.tickets.wait_idle()
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200


async def test_no_work_order_with_a_target_is_a_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, _ = await two_plans(client, engine, deps)
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200
    assert deps.systems is not None
    found = await deps.systems.system_named("Shop")
    assert found is not None
    shop, repos = found
    api = next(r for r in repos if r.name == "api")
    await deps.systems.update_repo(shop.id, api.id, api.url, api.branch, None)
    refused = await client.post(f"/documents/{tdd_id}/tickets")
    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "No work order can get a ticket",
    )


async def test_an_out_of_date_queue_is_a_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd_id, ids = await two_plans(client, engine, deps)
    assert (await client.post(f"/documents/{tdd_id}/queue")).status_code == 200
    first = (await structured(deps, ids["plan1"]))["work-orders"][0]
    await put(deps, ids["plan1"], "work-orders", {"title": "Late", "goal": "Later.", "builds": first["builds"], "proof": first["proof"]})  # fmt: skip
    refused = await client.post(f"/documents/{tdd_id}/tickets")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "The queue is out of date: rebuild it first"


async def test_no_ticket_service_is_a_503(deps: AppDeps) -> None:
    transport = httpx.ASGITransport(app=make_app(replace(deps, tickets=None)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        for call in (http.get(f"/documents/{ANY_ID}/tickets"), http.post(f"/documents/{ANY_ID}/tickets")):  # fmt: skip
            refused = await call
            assert refused.status_code == 503
            assert refused.json()["detail"] == "Tickets are not set up"
