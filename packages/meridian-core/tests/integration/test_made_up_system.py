"""One entry is all that a new ticket system needs (MERIDIAN-201), the half of the services: the
made-up system Desk is put in the table, and nothing else is told about it. The services and the
database are the real ones; only Desk's ticket adapter is a fake. The half of the settings and of
the pull requests is in `apps/meridian-cli/tests/test_made_up_system.py`."""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import ORIGIN, press, queued  # noqa: F401

from meridian.adapters.integrations.ticket_systems import (
    TICKET_SYSTEMS,
    TicketSystemEntry,
    tracker_factory,
)
from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import TicketBody, TicketHandle, TicketStatus, WorkOrderRef
from meridian.application.tickets.service import TicketService
from meridian.application.trackers import IssuesTarget, TrackerSettings

HOST = "desk.example"
PLACE = "acme/ops/orders"  # three parts
LINK = f"https://{HOST}/{PLACE}/board"


@dataclass
class Desk:
    """What the made-up system holds: its tickets by key, and the status of each place."""

    tickets: dict[str, TicketHandle] = field(default_factory=dict)
    status: dict[str, TicketStatus] = field(default_factory=dict)


class DeskTracker:
    """Desk's ticket adapter for one place: what a first press and a read of the status call."""

    def __init__(self, desk: Desk, target: IssuesTarget) -> None:
        self._desk, self._target = desk, target

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        number = str(len(self._desk.tickets) + 1)
        made = TicketHandle(HOST, self._target.target, f"id-{number}", number, f"{LINK}/{number}")
        self._desk.tickets[dedupe_key] = made
        return made

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        return self._desk.tickets.get(dedupe_key)

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        return True

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        return self._desk.status[self._target.place]


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> Desk:
    desk = Desk()
    entry = TicketSystemEntry(
        kind="desk",
        api_url=lambda host: f"https://{host}/api",
        link=re.compile(r"^/(.+)/board/?$"),
        link_help="A Desk link looks like https://{host}/<team>/<group>/<list>/board",
        place_name=lambda place, number: f"Desk {place}",
        ticket_name=lambda place, number: f"{place}!{number}",
        tracker=lambda settings, target, client: DeskTracker(desk, target),  # type: ignore[arg-type,return-value]
    )
    monkeypatch.setitem(TICKET_SYSTEMS, "desk", entry)
    return desk


@pytest.fixture
def trackers(desk: Desk) -> dict[str, TrackerSettings]:
    system = TICKET_SYSTEMS["desk"]
    return {HOST: TrackerSettings(HOST, system, system.api_url(HOST), "t")}


@pytest.fixture
async def systems(
    meridian_store: MeridianStore, tmp_path: Path, trackers: dict[str, TrackerSettings]
) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60, trackers)
    yield made
    await made.aclose()


@pytest.fixture
async def shop(systems: SystemsService) -> UUID:
    """Shop, as `queued` needs it: its issues in Desk, and no repo with its own issues link."""
    shop = await systems.create_system("Shop", LINK)
    for name in ("api", "store", "web"):
        await systems.add_repo(shop.id, f"git@{HOST}:acme/{name}.git", "main", None)
    return shop.id


@pytest.fixture
async def tickets(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    systems: SystemsService,
    trackers: dict[str, TrackerSettings],
) -> AsyncIterator[TicketService]:
    async with httpx.AsyncClient() as client:
        make = tracker_factory(trackers, client)
        made = TicketService(meridian_store, service, queue, systems, trackers, make, ORIGIN)
        yield made
        await made.aclose()


async def test_a_made_up_system_works_from_its_entry_alone(
    tickets: TicketService,
    queued: Integration,  # noqa: F811
    desk: Desk,
    meridian_store: MeridianStore,
) -> None:
    view = await press(tickets, queued.tdd)

    assert len(view.tickets) == len(desk.tickets) == 5 and view.skipped == ()
    for ticket in view.tickets:
        assert (ticket.state, ticket.error, ticket.target) == ("made", None, f"Desk {PLACE}")
        assert ticket.number and ticket.ticket_name == f"{PLACE}!{ticket.number}"
    rows = await meridian_store.ticket_links(queued.tdd)
    assert [r.target for r in rows] == [f"{HOST}/{PLACE}"] * 5
    desk.status[PLACE] = "started"
    assert {await tickets.read_status(row) for row in rows} == {"started"}


async def test_a_wrong_link_gets_the_help_text_of_the_made_up_system(
    systems: SystemsService, shop: UUID
) -> None:
    with pytest.raises(ValueError) as error:
        await systems.add_repo(shop, f"git@{HOST}:acme/new.git", "main", f"https://{HOST}/x")
    assert str(error.value) == (
        "A Desk link looks like https://desk.example/<team>/<group>/<list>/board"
    )
