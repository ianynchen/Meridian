"""Make tickets against a real Plane project and real GitHub test repos (MERIDIAN-145).

The owner runs it (docs/RUNBOOK.md, "Tickets", "The live test of tickets"). It builds the
ticket fixture of the integration tests (5 work orders in 3 waves; Api, Web and Store; the
integration work order), makes the tickets, presses again, moves one work order and closes
the test tickets at the end. The trackers are real unless `MERIDIAN_LIVE_FAKE_TRACKERS=1`:
then the fake trackers of the integration tests stand in, and no real API is called (a quick
local check that the script itself runs).

Real run, the environment (besides `MERIDIAN_RUN_AGENT_LIVE=1` and `MERIDIAN_TEST_DSN`):
  MERIDIAN_LIVE_PLANE_ISSUES      the issues link of a Plane test project
  MERIDIAN_LIVE_PLANE_TOKEN_FILE  a file with a Plane personal access token
  MERIDIAN_LIVE_GITHUB_API_ISSUES the issues link of a private GitHub test repo (the Api repo)
  MERIDIAN_LIVE_GITHUB_WEB_ISSUES the issues link of a second private test repo (the Web repo)
  MERIDIAN_LIVE_GITHUB_TOKEN_FILE a file with a GitHub token (else `gh auth token`)
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import pytest
from conftest import TIME_CAP_SECONDS

# shortcut: borrows the fixtures of the integration tests by path; move them to a shared module
# when a second live test needs them.
sys.path.insert(0, str(Path(__file__).parent.parent / "integration"))

from test_integration_plan_checks import IWO, W1B, Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import (
    TRACKERS as FAKE_TRACKERS,
)
from test_ticket_service import Hub, press, queued, urls  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.model import (
    IssuesTarget,
    TrackerSettings,
    parse_issues_link,
)
from meridian.application.tickets.ports import IssueTracker, TicketHandle
from meridian.application.tickets.service import TicketService

FAKE = os.environ.get("MERIDIAN_LIVE_FAKE_TRACKERS") == "1"
ORIGIN = "https://meridian.test"
FAKE_LINKS = {
    "PLANE": "https://app.plane.so/acme/projects/p1/issues",
    "GITHUB_API": "https://github.com/acme/api/issues",
    "GITHUB_WEB": "https://github.com/acme/web/issues",
}


@dataclass
class Setup:
    """The trackers of the run, the issues links, and the calls the tickets service made."""

    trackers: dict[str, TrackerSettings]
    links: dict[str, str]  # PLANE, GITHUB_API, GITHUB_WEB
    tracker_for: Callable[[IssuesTarget], IssueTracker]
    calls: list[tuple[str, str]]  # (method, ticket url), in order


class Recording:
    """Passes each call to the real tracker, and records the calls that change a tracker."""

    def __init__(self, inner: IssueTracker, calls: list[tuple[str, str]]) -> None:
        self._inner, self._calls = inner, calls

    def __getattr__(self, name: str) -> Any:
        method = getattr(self._inner, name)
        if name not in ("create", "block", "comment", "close"):
            return method

        async def call(*args: Any, **kwargs: Any) -> Any:
            reply = await method(*args, **kwargs)
            ticket = reply if name == "create" else args[0]
            self._calls.append((name, ticket.url))
            return reply

        return call


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:  # a skip would look like a pass
        pytest.fail(f"{name} is not set (see the top of test_tickets_live.py)")
    return value


def _token(file_var: str, command: list[str] | None = None) -> str:
    path = os.environ.get(file_var)
    if path:
        return Path(path).expanduser().read_text(encoding="utf-8").strip()
    if command is None:
        return _env(file_var)
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
async def setup() -> AsyncIterator[Setup]:
    calls: list[tuple[str, str]] = []
    if FAKE:
        hub = Hub()
        yield Setup(FAKE_TRACKERS, FAKE_LINKS, lambda t: Recording(hub(t), calls), calls)  # type: ignore[arg-type,return-value]
        return
    links = {
        "PLANE": _env("MERIDIAN_LIVE_PLANE_ISSUES"),
        "GITHUB_API": _env("MERIDIAN_LIVE_GITHUB_API_ISSUES"),
        "GITHUB_WEB": _env("MERIDIAN_LIVE_GITHUB_WEB_ISSUES"),
    }
    plane_host = urlsplit(links["PLANE"]).hostname or ""
    trackers = {
        "github.com": TrackerSettings(
            "github.com",
            "github",
            "https://api.github.com",
            _token("MERIDIAN_LIVE_GITHUB_TOKEN_FILE", ["gh", "auth", "token"]),
        ),
        plane_host: TrackerSettings(
            plane_host,
            "plane",
            "https://api.plane.so" if plane_host == "app.plane.so" else f"https://{plane_host}",
            _token("MERIDIAN_LIVE_PLANE_TOKEN_FILE"),
        ),
    }
    async with httpx.AsyncClient() as client:

        def tracker_for(target: IssuesTarget) -> IssueTracker:
            kind = GitHubTracker if target.kind == "github" else PlaneTracker
            return Recording(kind(trackers[target.host], target, client), calls)  # type: ignore[return-value]

        yield Setup(trackers, links, tracker_for, calls)


@pytest.fixture
async def meridian_store(live_store: MeridianStore) -> MeridianStore:
    return live_store


@pytest.fixture
async def systems(
    meridian_store: MeridianStore, tmp_path: Path, setup: Setup
) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60, setup.trackers)
    yield made
    await made.aclose()


@pytest.fixture
async def shop(systems: SystemsService, setup: Setup) -> UUID:
    """Shop: its issues in Plane; api in the first GitHub repo; web in the second; store has
    no issues link of its own."""
    shop = await systems.create_system("Shop", setup.links["PLANE"])
    for name, link in (("api", "GITHUB_API"), ("store", None), ("web", "GITHUB_WEB")):
        await systems.add_repo(
            shop.id, f"git@github.com:acme/{name}.git", "main", setup.links[link] if link else None
        )
    return shop.id


@pytest.fixture
async def tickets(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    systems: SystemsService,
    setup: Setup,
) -> AsyncIterator[TicketService]:
    made = TicketService(
        meridian_store, service, systems, setup.trackers, setup.tracker_for, ORIGIN
    )
    yield made
    await made.aclose()


def _target(row_target: str, setup: Setup) -> IssuesTarget:
    """The target of a stored row, through its issues link."""
    host, first, second = row_target.split("/")
    path = (
        f"{first}/{second}/issues" if host == "github.com" else f"{first}/projects/{second}/issues"
    )
    target = parse_issues_link(f"https://{host}/{path}", setup.trackers)
    assert target is not None
    return target


async def test_make_tickets_against_real_trackers(
    tickets: TicketService,
    queued: Integration,  # noqa: F811
    setup: Setup,
    meridian_store: MeridianStore,
    systems: SystemsService,
    shop: UUID,
) -> None:
    async def links() -> list[Any]:
        return await meridian_store.ticket_links(queued.tdd)

    async def made_handles() -> list[tuple[str, TicketHandle]]:
        return [
            (
                r.target,
                TicketHandle(
                    r.tracker_host, r.target, r.external_id or "", r.number or "", r.url or ""
                ),
            )
            for r in await links()
            if r.external_id
        ]

    try:
        async with asyncio.timeout(TIME_CAP_SECONDS):
            # 1. the first press: a ticket for each wave work order
            view = await press(tickets, queued.tdd)
            assert [(t.state, t.error) for t in view.tickets] == [("made", None)] * 5
            url = urls(view)
            assert len(set(url.values())) == 5
            for row in await links():  # the ticket is in its tracker, and not started
                to = setup.tracker_for(_target(row.target, setup))
                found = await to.find(row.dedupe_key)
                assert found is not None and found.url == row.url
                assert await to.read_status(found) == "not_started"
            assert {r.work_order: len(r.blocked_by_done) for r in await links()} == {
                W1: 0,
                W1B: 0,
                W3: 0,
                W2: 2,
                IWO: 3,
            }
            # IWO waits for W2 in the same tracker (Plane): a native link; every other need
            # crosses a tracker: the text "Blocked by <url>" (no call shows which: look in
            # the trackers, see the RUNBOOK)
            assert ("block", url[IWO]) in setup.calls
            assert sum(1 for c in setup.calls if c[0] == "block") == 1
            print("\nTickets made:", url)  # for the look in the trackers

            # 2. the second press: nothing new
            setup.calls.clear()
            assert await press(tickets, queued.tdd) == view
            assert setup.calls == []

            # 3. move W3 (not started): its repo's issues go to the Api repo
            web = next(r for r in await meridian_store.repos(shop) if r.name == "web")
            await systems.update_repo(shop, web.id, web.url, web.branch, setup.links["GITHUB_API"])
            old = url[W3]
            moved = await press(tickets, queued.tdd)
            [w3] = [t for t in moved.tickets if t.work_order == W3]
            assert w3.state == "made" and w3.url != old and not w3.left_open
            assert [c[0] for c in setup.calls] == ["create", "close"]
            assert setup.calls[1] == ("close", old)  # a ticket not started is closed
            [(target, handle)] = [(t, h) for t, h in await made_handles() if h.url == old]
            if not FAKE:  # the fake keeps no state
                assert await setup.tracker_for(_target(target, setup)).read_status(handle) == "done"
    finally:
        # 4. close the test tickets (a ticket already closed is left)
        for target, handle in await made_handles():
            to = setup.tracker_for(_target(target, setup))
            if await to.read_status(handle) != "done":
                await to.close(handle, "The live test of Meridian tickets ended.")
