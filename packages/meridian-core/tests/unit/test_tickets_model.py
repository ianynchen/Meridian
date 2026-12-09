"""Issues-link parsing against the `[[trackers]]` of the config (MERIDIAN-145)."""

import pytest

from meridian.application.tickets.model import TrackerSettings, parse_issues_link

TRACKERS = {
    "github.com": TrackerSettings("github.com", "github", "https://api.github.com", "t1"),
    "app.plane.so": TrackerSettings("app.plane.so", "plane", "https://api.plane.so", "t2"),
}
PROJECT = "0b0a6a56-8d4f-4c36-9a3e-6a1b8c0f2d11"
PLANE_TEXT = "A Plane issues link looks like https://app.plane.so/<workspace>/projects/<id>/issues"
GITHUB_TEXT = "A GitHub issues link looks like https://github.com/<owner>/<repo>/issues"


def test_a_github_link_parses() -> None:
    got = parse_issues_link("https://github.com/acme/orders/issues", TRACKERS)
    assert got is not None
    assert (got.kind, got.host, got.target) == ("github", "github.com", "github.com/acme/orders")
    assert (got.owner, got.repo, got.workspace, got.project) == ("acme", "orders", None, None)
    assert parse_issues_link("https://github.com/acme/orders/issues/", TRACKERS) is not None


@pytest.mark.parametrize("tail", ["issues", "work-items"])
def test_a_plane_link_parses(tail: str) -> None:
    got = parse_issues_link(f"https://app.plane.so/acme/projects/{PROJECT}/{tail}", TRACKERS)
    assert got is not None
    assert got.kind == "plane"
    assert got.target == f"app.plane.so/acme/{PROJECT}"
    assert (got.workspace, got.project, got.owner, got.repo) == ("acme", PROJECT, None, None)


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
