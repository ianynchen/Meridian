"""The GitHub adapter against `httpx.MockTransport`, with bodies shaped as GitHub's documented
REST responses (docs.github.com/en/rest, API version 2022-11-28). Never the real API."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from meridian.adapters.integrations import http as tracker_http
from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.application.tickets.ports import (
    TicketBody,
    TicketHandle,
    TrackerError,
    WorkOrderRef,
)
from meridian.application.trackers import IssuesTarget, TrackerSettings

TOKEN = "github_pat_s3cret-token-value"
SETTINGS = TrackerSettings("github.com", TICKET_SYSTEMS["github"], "https://api.github.com", TOKEN)
TARGET = IssuesTarget("github.com", "acme/orders")
REPO = "/repos/acme/orders"
KEY = "tdd-1/plan-1/WO-BIL-01@github.com/acme/orders"
WO = WorkOrderRef(tdd_id="tdd-1", plan_id="plan-1", work_order="WO-BIL-01")
BODY = TicketBody(
    title="Build the invoice store", markdown=f"Goal: the store\n\nmeridian-key: {KEY}"
)
USER = {"login": "meridian-bot", "id": 501}


def _issue(number: int, body: str | None, **extra: Any) -> dict[str, Any]:
    return {
        "id": 9000 + number,
        "number": number,
        "html_url": f"https://github.com/acme/orders/issues/{number}",
        "title": "t",
        "body": body,
        "state": "open",
        "assignees": [],
        **extra,
    }


ISSUE = _issue(12, BODY.markdown)
HANDLE = TicketHandle(
    host="github.com",
    target="github.com/acme/orders",
    external_id="9012",
    number="#12",
    url="https://github.com/acme/orders/issues/12",
)
BLOCKER = TicketHandle("github.com", TARGET.target, "9003", "#3", "https://x/3")

type Route = Callable[[httpx.Request], httpx.Response]


def _tracker(
    routes: dict[tuple[str, str], Route | httpx.Response],
) -> tuple[GitHubTracker, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return route(request) if callable(route) else route

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return GitHubTracker(SETTINGS, TARGET, client), seen


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(tracker_http, "sleep", fake_sleep)
    return waits


async def test_create_sends_the_headers_and_the_body_and_returns_the_handle() -> None:
    tracker, seen = _tracker({("POST", f"{REPO}/issues"): httpx.Response(201, json=ISSUE)})

    assert await tracker.create(WO, BODY, dedupe_key=KEY) == HANDLE
    post = seen[0]
    assert str(post.url) == "https://api.github.com/repos/acme/orders/issues"
    assert post.headers["Authorization"] == f"Bearer {TOKEN}"
    assert post.headers["Accept"] == "application/vnd.github+json"
    assert post.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert json.loads(post.content) == {"title": BODY.title, "body": BODY.markdown}


async def test_find_matches_the_key_line_of_the_token_users_issues() -> None:
    listing = [
        _issue(14, f"meridian-key: {KEY}", pull_request={"url": "https://x/pulls/14"}),
        _issue(13, f"Goal\n\nmeridian-key: {KEY}-2"),
        _issue(11, None),
        ISSUE,
    ]
    tracker, seen = _tracker(
        {
            ("GET", "/user"): httpx.Response(200, json=USER),
            ("GET", f"{REPO}/issues"): httpx.Response(200, json=listing),
        }
    )

    assert await tracker.find(KEY) == HANDLE
    params = next(r for r in seen if r.url.path == f"{REPO}/issues").url.params
    assert dict(params) == {
        "creator": "meridian-bot",
        "state": "all",
        "sort": "created",
        "direction": "desc",
        "per_page": "100",
    }


async def test_find_returns_none_when_no_issue_has_the_key_and_reads_the_user_once() -> None:
    tracker, seen = _tracker(
        {
            ("GET", "/user"): httpx.Response(200, json=USER),
            ("GET", f"{REPO}/issues"): httpx.Response(200, json=[_issue(13, "other")]),
        }
    )

    assert await tracker.find(KEY) is None
    assert await tracker.find(KEY) is None
    assert [r.url.path for r in seen].count("/user") == 1


async def test_a_lost_create_reply_is_found_and_not_made_twice() -> None:
    """GitHub made the issue but the reply was lost: `find` returns it (Review Focus 1)."""
    made: list[dict[str, Any]] = []

    def create(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        made.append(_issue(12, sent["body"]))
        raise httpx.ReadTimeout("reply lost", request=request)

    tracker, seen = _tracker(
        {
            ("POST", f"{REPO}/issues"): create,
            ("GET", "/user"): httpx.Response(200, json=USER),
            ("GET", f"{REPO}/issues"): lambda _: httpx.Response(200, json=made),
        }
    )

    with pytest.raises(TrackerError, match=r"^GitHub could not be reached \(ReadTimeout\)$"):
        await tracker.create(WO, BODY, dedupe_key=KEY)
    assert await tracker.find(KEY) == HANDLE
    assert [r.method for r in seen].count("POST") == 1


async def test_block_sends_the_blockers_rest_id_and_returns_true() -> None:
    tracker, seen = _tracker(
        {("POST", f"{REPO}/issues/12/dependencies/blocked_by"): httpx.Response(201, json=ISSUE)}
    )

    assert await tracker.block(HANDLE, BLOCKER) is True
    assert json.loads(seen[0].content) == {"issue_id": 9003}


@pytest.mark.parametrize("code", [404, 422])
async def test_block_returns_false_when_github_refuses_the_link(code: int) -> None:
    tracker, _ = _tracker(
        {
            ("POST", f"{REPO}/issues/12/dependencies/blocked_by"): httpx.Response(
                code, json={"message": "Validation Failed"}
            )
        }
    )

    assert await tracker.block(HANDLE, BLOCKER) is False


@pytest.mark.parametrize(
    ("issue", "timeline", "status"),
    [
        ({"state": "closed"}, [], "done"),
        ({"assignees": [{"login": "dev"}]}, [], "started"),
        ({}, [{"event": "connected"}], "started"),
        (
            {},
            [{"event": "cross-referenced", "source": {"issue": {"pull_request": {"url": "u"}}}}],
            "started",
        ),
        ({}, [{"event": "cross-referenced", "source": {"issue": {"number": 4}}}], "not_started"),
        ({}, [{"event": "labeled"}], "not_started"),
    ],
    ids=["closed", "assignee", "connected", "pr-reference", "issue-reference", "neither"],
)
async def test_read_status(issue: dict[str, Any], timeline: list[Any], status: str) -> None:
    tracker, _ = _tracker(
        {
            ("GET", f"{REPO}/issues/12"): httpx.Response(200, json={**ISSUE, **issue}),
            ("GET", f"{REPO}/issues/12/timeline"): httpx.Response(200, json=timeline),
        }
    )

    assert await tracker.read_status(HANDLE) == status


async def test_close_comments_then_closes_as_not_planned() -> None:
    tracker, seen = _tracker(
        {
            ("POST", f"{REPO}/issues/12/comments"): httpx.Response(201, json={"id": 1}),
            ("PATCH", f"{REPO}/issues/12"): httpx.Response(200, json=ISSUE),
        }
    )

    await tracker.close(HANDLE, "This work order moved to BILL-4.")

    assert [r.method for r in seen] == ["POST", "PATCH"]
    assert json.loads(seen[0].content) == {"body": "This work order moved to BILL-4."}
    assert json.loads(seen[1].content) == {"state": "closed", "state_reason": "not_planned"}


async def test_complete_comments_then_closes_as_completed() -> None:
    tracker, seen = _tracker(
        {
            ("POST", f"{REPO}/issues/12/comments"): httpx.Response(201, json={"id": 1}),
            ("PATCH", f"{REPO}/issues/12"): httpx.Response(200, json=ISSUE),
        }
    )

    await tracker.complete(HANDLE, "Merged in https://github.com/o/r/pull/7")

    assert [r.method for r in seen] == ["POST", "PATCH"]
    assert json.loads(seen[0].content) == {"body": "Merged in https://github.com/o/r/pull/7"}
    assert json.loads(seen[1].content) == {"state": "closed", "state_reason": "completed"}


@pytest.mark.parametrize(
    "headers",
    [{"Retry-After": "5"}, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1005"}],
    ids=["retry-after", "reset"],
)
async def test_a_secondary_limit_403_waits_and_tries_again(
    headers: dict[str, str], no_sleep: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tracker_http.time, "time", lambda: 1_000.0)
    replies = iter(
        [
            httpx.Response(403, headers=headers, json={"message": "secondary rate limit"}),
            httpx.Response(201, json={"id": 1}),
        ]
    )
    tracker, _ = _tracker({("POST", f"{REPO}/issues/12/comments"): lambda _: next(replies)})

    await tracker.comment(HANDLE, "hello")

    assert no_sleep == [5.0]


@pytest.mark.parametrize("code", [401, 403])
async def test_a_refused_token_gives_the_exact_text(code: int) -> None:
    tracker, _ = _tracker(
        {("GET", "/user"): httpx.Response(code, json={"message": f"Bad credentials {TOKEN}"})}
    )

    with pytest.raises(TrackerError) as raised:
        await tracker.find(KEY)
    assert str(raised.value) == f"GitHub refused the token ({code})"
