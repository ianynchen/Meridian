"""The GitHub pull request adapter against `httpx.MockTransport`, with bodies shaped as GitHub's
documented REST responses (API version 2022-11-28). Never the real API."""

import json
from collections.abc import Callable

import httpx
import pytest

from meridian.adapters.integrations.github_pulls import GitHubPulls
from meridian.application.development.ports import PullRequest
from meridian.application.tickets.model import TrackerSettings
from meridian.application.tickets.ports import TrackerError

TOKEN = "github_pat_s3cret-token-value"
SETTINGS = TrackerSettings("github.com", "github", "https://api.github.com", TOKEN)
PULLS = "/repos/o/r/pulls"
PULL = {"number": 7, "html_url": "https://github.com/o/r/pull/7", "state": "open"}

type Route = Callable[[httpx.Request], httpx.Response]


def _host(routes: dict[tuple[str, str], Route | httpx.Response]) -> tuple[GitHubPulls, list]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return route(request) if callable(route) else route

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return GitHubPulls(SETTINGS, client), seen


async def test_open_pull_posts_the_fields_and_reads_the_number_and_url() -> None:
    host, seen = _host({("POST", PULLS): httpx.Response(201, json=PULL)})

    pull = await host.open_pull("o", "r", head="meridian/w1", base="main", title="T", body="B")

    assert pull == PullRequest(7, "https://github.com/o/r/pull/7")
    post = seen[0]
    assert post.headers["Authorization"] == f"Bearer {TOKEN}"
    assert post.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert json.loads(post.content) == {
        "title": "T", "head": "meridian/w1", "base": "main", "body": "B",
    }  # fmt: skip


async def test_find_pull_reads_the_first_open_pull_of_the_branch() -> None:
    host, seen = _host({("GET", PULLS): httpx.Response(200, json=[PULL, {**PULL, "number": 8}])})

    assert await host.find_pull("o", "r", "meridian/w1") == PullRequest(7, PULL["html_url"])
    assert dict(seen[0].url.params) == {"head": "o:meridian/w1", "state": "open"}


async def test_find_pull_gives_none_when_no_pull_is_open() -> None:
    host, _ = _host({("GET", PULLS): httpx.Response(200, json=[])})

    assert await host.find_pull("o", "r", "meridian/w1") is None


async def test_the_token_is_never_in_an_error_text() -> None:
    reply = httpx.Response(422, json={"message": f"Validation Failed {TOKEN}"})
    host, _ = _host({("POST", PULLS): reply})

    with pytest.raises(TrackerError) as error:
        await host.open_pull("o", "r", head="h", base="main", title="T", body="B")
    assert TOKEN not in str(error.value)
