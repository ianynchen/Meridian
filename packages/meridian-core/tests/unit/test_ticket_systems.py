"""The entry of each ticket system, and the factory that picks its adapter (MERIDIAN-201)."""

import httpx
import pytest

from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS, tracker_factory
from meridian.application.trackers import IssuesTarget, TrackerSettings

GITHUB, PLANE = TICKET_SYSTEMS["github"], TICKET_SYSTEMS["plane"]
PROJECT = "0b6f3c2a-5d1e-4f7a-9c3b-2e8d1a4f6b90"


def test_the_names_of_a_place_and_a_ticket() -> None:
    assert GITHUB.place_name("acme/orders", None) == "GitHub acme/orders"
    assert GITHUB.place_name("acme/orders", "#41") == "GitHub acme/orders"
    assert GITHUB.ticket_name("acme/orders", "#41") == "acme/orders#41"
    assert PLANE.place_name(f"acme/{PROJECT}", None) == "Plane acme/0b6f3c2a"
    assert PLANE.place_name(f"acme/{PROJECT}", "BILL-7") == "Plane BILL"
    assert PLANE.ticket_name(f"acme/{PROJECT}", "BILL-7") == "Plane BILL-7"


def test_the_default_api_addresses() -> None:
    assert GITHUB.api_url("ghe.corp.example") == "https://api.github.com"  # as before
    assert PLANE.api_url("app.plane.so") == "https://api.plane.so"
    assert PLANE.api_url("plane.corp.example") == "https://plane.corp.example"


async def test_each_host_gets_the_adapter_and_the_token_of_its_own_entry() -> None:
    trackers = {
        h: TrackerSettings(h, s, f"https://{h}", f"t-{h}")
        for h, s in (("github.com", GITHUB), ("ghe.example", GITHUB), ("app.plane.so", PLANE))
    }
    async with httpx.AsyncClient() as client:
        make = tracker_factory(trackers, client)
        made = {h: make(IssuesTarget(h, "acme/x")) for h in trackers}
        with pytest.raises(KeyError):
            make(IssuesTarget("gone.example", "acme/x"))
    assert [type(made[h]) for h in trackers] == [GitHubTracker, GitHubTracker, PlaneTracker]
    assert [made[h]._token for h in trackers] == [f"t-{h}" for h in trackers]
