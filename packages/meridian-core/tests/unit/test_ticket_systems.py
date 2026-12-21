"""The entry of each ticket system, and the factory that picks its adapter (MERIDIAN-201)."""

import httpx
import pytest

from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.github_pulls import GitHubPulls
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.adapters.integrations.ticket_systems import (
    TICKET_SYSTEMS,
    code_hosts,
    tracker_factory,
)
from meridian.application.docmodel.placement import Component, Placement
from meridian.application.tickets.service import ticket_target
from meridian.application.trackers import IssuesTarget, TrackerSettings

GITHUB, PLANE = TICKET_SYSTEMS["github"], TICKET_SYSTEMS["plane"]
PROJECT = "0b6f3c2a-5d1e-4f7a-9c3b-2e8d1a4f6b90"
TRACKERS = {
    h: TrackerSettings(h, s, f"https://{h}", f"t-{h}")
    for h, s in (("github.com", GITHUB), ("ghe.example", GITHUB), ("app.plane.so", PLANE))
}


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
    async with httpx.AsyncClient() as client:
        make = tracker_factory(TRACKERS, client)
        made = {h: make(IssuesTarget(h, "acme/x")) for h in TRACKERS}
        with pytest.raises(KeyError):
            make(IssuesTarget("gone.example", "acme/x"))
    assert [type(made[h]) for h in TRACKERS] == [GitHubTracker, GitHubTracker, PlaneTracker]
    assert [made[h]._token for h in TRACKERS] == [f"t-{h}" for h in TRACKERS]
    assert [made[h]._api for h in ("github.com", "ghe.example")] == [
        "https://github.com",
        "https://ghe.example",
    ]
    assert made["app.plane.so"]._base.startswith("https://app.plane.so/")


async def test_only_a_host_with_pull_requests_gets_its_own_pull_request_adapter() -> None:
    async with httpx.AsyncClient() as client:
        hosts = code_hosts(TRACKERS, client)
    assert {h: (type(p), p._token, p._api) for h, p in hosts.items()} == {
        "github.com": (GitHubPulls, "t-github.com", "https://github.com"),
        "ghe.example": (GitHubPulls, "t-ghe.example", "https://ghe.example"),
    }


def _placed(why: str) -> Placement:
    return Placement(
        "Shop", "new", [Component("C1", "Cart", "Checkout", "new", "shop", "new", why)], True
    )


def test_no_ticket_before_the_entries_are_made() -> None:
    place = _placed("Systems entries are not made yet")
    assert ticket_target("C1", place, None, TRACKERS) == "Systems entries are not made yet"


def test_no_ticket_for_a_planned_module_with_no_repo() -> None:
    why = "Give the repo of the module Checkout in Systems"
    assert ticket_target("C1", _placed(why), None, TRACKERS) == why


def test_no_ticket_for_a_module_that_is_not_in_systems() -> None:
    why = "No module named Checkout in Systems"
    assert ticket_target("C1", _placed(why), None, TRACKERS) == why
