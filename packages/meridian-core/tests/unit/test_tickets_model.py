"""Issues-link parsing against the `[[trackers]]` of the config (MERIDIAN-145)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.application.ports import RepoRow, SystemRow
from meridian.application.tickets.service import repo_target
from meridian.application.trackers import IssuesTarget, TrackerSettings, parse_issues_link

TRACKERS = {
    "github.com": TrackerSettings(
        "github.com", TICKET_SYSTEMS["github"], "https://api.github.com", "t1"
    ),
    "app.plane.so": TrackerSettings(
        "app.plane.so", TICKET_SYSTEMS["plane"], "https://api.plane.so", "t2"
    ),
}
PROJECT = "0b0a6a56-8d4f-4c36-9a3e-6a1b8c0f2d11"
PLANE_TEXT = "A Plane issues link looks like https://app.plane.so/<workspace>/projects/<id>/issues"
GITHUB_TEXT = "A GitHub issues link looks like https://github.com/<owner>/<repo>/issues"


def test_a_github_link_parses() -> None:
    got = parse_issues_link("https://github.com/acme/orders/issues", TRACKERS)
    assert got is not None
    assert (got.host, got.target) == ("github.com", "github.com/acme/orders")
    assert got.place == "acme/orders"
    assert parse_issues_link("https://github.com/acme/orders/issues/", TRACKERS) is not None


@pytest.mark.parametrize("tail", ["issues", "work-items"])
def test_a_plane_link_parses(tail: str) -> None:
    got = parse_issues_link(f"https://app.plane.so/acme/projects/{PROJECT}/{tail}", TRACKERS)
    assert got is not None
    assert got.target == f"app.plane.so/acme/{PROJECT}"
    assert got.place == f"acme/{PROJECT}"


def test_an_unknown_host_is_none() -> None:
    assert parse_issues_link("https://jira.example.com/anything", TRACKERS) is None
    assert parse_issues_link("https://github.com/acme/orders/issues", {}) is None


@pytest.mark.parametrize(
    "url", ["https://github.com/acme/issues", "https://github.com/acme/orders/pulls"]
)
def test_a_bad_github_link_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match=f"^{GITHUB_TEXT}$"):
        parse_issues_link(url, TRACKERS)


@pytest.mark.parametrize(
    "url",
    ["https://app.plane.so/acme/issues", f"https://app.plane.so/acme/projects/{PROJECT}/cycles"],
)
def test_a_bad_plane_link_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match=f"^{PLANE_TEXT}$"):
        parse_issues_link(url, TRACKERS)


def test_the_token_is_not_in_the_repr() -> None:
    assert "t1" not in repr(TRACKERS["github.com"])


def test_the_target_of_a_repo_is_its_own_link_else_that_of_its_system() -> None:
    plane = f"https://app.plane.so/acme/projects/{PROJECT}/issues"
    shop = SystemRow(uuid4(), "Shop", plane, datetime.now(UTC))
    linked = RepoRow(uuid4(), "api", "u", "main", "https://github.com/acme/api/issues")
    bare = RepoRow(uuid4(), "billing", "u", "main", None)
    assert repo_target(linked, shop, TRACKERS) == IssuesTarget("github.com", "acme/api")
    assert repo_target(linked, None, TRACKERS) == IssuesTarget("github.com", "acme/api")
    assert repo_target(bare, shop, TRACKERS) == IssuesTarget("app.plane.so", f"acme/{PROJECT}")
    assert repo_target(bare, None, TRACKERS) == "no issues link for billing"
    no_link = SystemRow(uuid4(), "Shop", None, datetime.now(UTC))
    assert repo_target(bare, no_link, TRACKERS) == "no issues link for billing"
    assert repo_target(linked, None, {}) == "no tracker for github.com in meridian.toml"
