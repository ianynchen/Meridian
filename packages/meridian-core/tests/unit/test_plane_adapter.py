"""The Plane adapter against `httpx.MockTransport`, with bodies shaped as Plane's documented
responses (developers.plane.so, API v1). Never the real API."""

import json
from collections.abc import Callable

import httpx
import pytest

from meridian.adapters.integrations import http as tracker_http
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.application.tickets.ports import (
    TicketBody,
    TicketHandle,
    TrackerError,
    WorkOrderRef,
)
from meridian.application.trackers import IssuesTarget, TrackerSettings

TOKEN = "plane_api_s3cret-token-value"
SETTINGS = TrackerSettings("app.plane.so", TICKET_SYSTEMS["plane"], "https://api.plane.so", TOKEN)
TARGET = IssuesTarget("app.plane.so", "acme/proj-1")
BASE = "/api/v1/workspaces/acme/projects/proj-1"
KEY = "tdd-1/plan-1/WO-BIL-01@app.plane.so/acme/proj-1"
WO = WorkOrderRef(tdd_id="tdd-1", plan_id="plan-1", work_order="WO-BIL-01")

PROJECT = {"id": "proj-1", "name": "Billing", "identifier": "BILL"}
WORK_ITEM = {
    "id": "wi-7",
    "name": "Build the invoice store",
    "sequence_id": 7,
    "state": "s-todo",
    "external_id": KEY,
    "external_source": "meridian",
}
STATES = {
    "next_cursor": "20:1:0",
    "next_page_results": False,
    "count": 5,
    "results": [
        {"id": "s-back", "name": "Backlog", "group": "backlog", "sequence": 1},
        {"id": "s-todo", "name": "Todo", "group": "unstarted", "sequence": 2},
        {"id": "s-doing", "name": "In Progress", "group": "started", "sequence": 3},
        {"id": "s-done", "name": "Done", "group": "completed", "sequence": 4},
        {"id": "s-cancel", "name": "Cancelled", "group": "cancelled", "sequence": 5},
    ],
}
NOT_FOUND = httpx.Response(404, json={"error": "The requested resource does not exist."})
HANDLE = TicketHandle(
    host="app.plane.so",
    target="app.plane.so/acme/proj-1",
    external_id="wi-7",
    number="BILL-7",
    url="https://app.plane.so/acme/projects/proj-1/issues/wi-7",
)

type Route = Callable[[httpx.Request], httpx.Response]


def _tracker(
    routes: dict[tuple[str, str], Route | httpx.Response],
) -> tuple[PlaneTracker, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404, json={"detail": "Not found."})
        return route(request) if callable(route) else route

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return PlaneTracker(SETTINGS, TARGET, client), seen


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(tracker_http, "sleep", fake_sleep)
    return waits


async def test_create_sends_the_key_header_the_external_id_and_the_body() -> None:
    tracker, seen = _tracker(
        {
            ("GET", f"{BASE}/"): httpx.Response(200, json=PROJECT),
            ("POST", f"{BASE}/work-items/"): httpx.Response(201, json=WORK_ITEM),
        }
    )
    body = TicketBody(
        title="Build the invoice store", markdown="Goal: <store>\nline two\n\nBuilds: C-1"
    )

    handle = await tracker.create(WO, body, dedupe_key=KEY)

    assert handle == HANDLE
    post = next(r for r in seen if r.method == "POST")
    assert post.headers["X-API-Key"] == TOKEN
    assert json.loads(post.content) == {
        "name": "Build the invoice store",
        "description_html": "<p>Goal: &lt;store&gt;<br>line two</p><p>Builds: C-1</p>",
        "external_source": "meridian",
        "external_id": KEY,
    }


async def test_create_of_a_key_plane_has_returns_the_existing_work_item() -> None:
    """Plane refuses a second work item with the same external id and source with 409 and
    names the existing one, so a retry after a lost reply heals in one press."""
    tracker, seen = _tracker(
        {
            ("GET", f"{BASE}/"): httpx.Response(200, json=PROJECT),
            ("POST", f"{BASE}/work-items/"): httpx.Response(
                409,
                json={
                    "error": "Issue with the same external id and external source already exists",
                    "id": "wi-7",
                },
            ),
            ("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(200, json=WORK_ITEM),
        }
    )

    assert await tracker.create(WO, TicketBody("t", "b"), dedupe_key=KEY) == HANDLE
    assert [r.method for r in seen].count("POST") == 1


async def test_find_returns_the_handle_by_external_id() -> None:
    """With `external_id` and `external_source` Plane's list returns the one work item."""
    tracker, seen = _tracker(
        {
            ("GET", f"{BASE}/"): httpx.Response(200, json=PROJECT),
            ("GET", f"{BASE}/work-items/"): httpx.Response(200, json=WORK_ITEM),
        }
    )

    assert await tracker.find(KEY) == HANDLE
    listing = next(r for r in seen if r.url.path == f"{BASE}/work-items/")
    assert listing.url.params["external_id"] == KEY
    assert listing.url.params["external_source"] == "meridian"


async def test_find_returns_none_when_no_work_item_has_the_key() -> None:
    """Plane answers 404 when no work item has the key."""
    tracker, _ = _tracker({("GET", f"{BASE}/work-items/"): NOT_FOUND})

    assert await tracker.find(KEY) is None


async def test_block_posts_the_relation_on_the_blocked_ticket_and_returns_true() -> None:
    tracker, seen = _tracker(
        {
            ("POST", f"{BASE}/work-items/wi-7/relations/"): httpx.Response(
                201, json=[{"id": "wi-3", "sequence_id": 3, "relation_type": "blocked_by"}]
            )
        }
    )
    blocker = TicketHandle("app.plane.so", TARGET.target, "wi-3", "BILL-3", "https://x/3")

    assert await tracker.block(HANDLE, blocker) is True
    assert json.loads(seen[0].content) == {"relation_type": "blocked_by", "issues": ["wi-3"]}


@pytest.mark.parametrize(
    ("state", "status"),
    [
        ("s-back", "not_started"),
        ("s-todo", "not_started"),
        ("s-doing", "started"),
        ("s-done", "done"),
        ("s-cancel", "done"),
    ],
)
async def test_read_status_maps_the_state_group(state: str, status: str) -> None:
    tracker, _ = _tracker(
        {
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=STATES),
            ("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(
                200, json={**WORK_ITEM, "state": state}
            ),
        }
    )

    assert await tracker.read_status(HANDLE) == status


async def test_read_status_reads_an_expanded_state_object() -> None:
    expanded = {**WORK_ITEM, "state": {"id": "s-doing", "name": "In Progress", "group": "started"}}
    tracker, _ = _tracker({("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(200, json=expanded)})

    assert await tracker.read_status(HANDLE) == "started"


async def test_close_comments_then_sets_the_first_cancelled_state() -> None:
    tracker, seen = _tracker(
        {
            ("POST", f"{BASE}/work-items/wi-7/comments/"): httpx.Response(201, json={"id": "c-1"}),
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=STATES),
            ("PATCH", f"{BASE}/work-items/wi-7/"): httpx.Response(200, json=WORK_ITEM),
        }
    )

    await tracker.close(HANDLE, "This work order moved to https://github.com/acme/orders/issues/4.")

    writes = [r for r in seen if r.method != "GET"]
    assert [r.method for r in writes] == ["POST", "PATCH"]
    assert json.loads(writes[0].content) == {
        "comment_html": "<p>This work order moved to https://github.com/acme/orders/issues/4.</p>"
    }
    assert json.loads(writes[1].content) == {"state": "s-cancel"}


async def test_complete_sets_the_first_completed_state() -> None:
    states = {
        **STATES,
        "results": [
            {"id": "s-late", "name": "Shipped", "group": "completed", "sequence": 9},
            *STATES["results"],
        ],
    }
    tracker, seen = _tracker(
        {
            ("POST", f"{BASE}/work-items/wi-7/comments/"): httpx.Response(201, json={"id": "c-1"}),
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=states),
            ("PATCH", f"{BASE}/work-items/wi-7/"): httpx.Response(200, json=WORK_ITEM),
        }
    )

    await tracker.complete(HANDLE, "Merged in https://github.com/o/r/pull/7")

    writes = [r for r in seen if r.method != "GET"]
    assert [r.method for r in writes] == ["POST", "PATCH"]
    assert json.loads(writes[1].content) == {"state": "s-done"}


async def test_complete_with_no_completed_state_is_a_tracker_error() -> None:
    states = {**STATES, "results": [s for s in STATES["results"] if s["group"] != "completed"]}
    tracker, _ = _tracker(
        {
            ("POST", f"{BASE}/work-items/wi-7/comments/"): httpx.Response(201, json={"id": "c-1"}),
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=states),
        }
    )

    with pytest.raises(
        TrackerError, match="^The Plane project has no state in the completed group$"
    ):
        await tracker.complete(HANDLE, "Merged in x")


async def test_a_429_then_201_succeeds_after_waiting_retry_after(no_sleep: list[float]) -> None:
    replies = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(201, json=WORK_ITEM)]
    )
    tracker, _ = _tracker(
        {
            ("GET", f"{BASE}/"): httpx.Response(200, json=PROJECT),
            ("POST", f"{BASE}/work-items/"): lambda _: next(replies),
        }
    )

    handle = await tracker.create(WO, TicketBody("t", "b"), dedupe_key=KEY)

    assert handle.number == "BILL-7"
    assert no_sleep == [7.0]


async def test_the_wait_is_at_most_60_seconds_and_gives_up_after_3_retries(
    no_sleep: list[float],
) -> None:
    tracker, seen = _tracker(
        {("GET", f"{BASE}/work-items/"): httpx.Response(429, headers={"Retry-After": "3600"})}
    )

    with pytest.raises(TrackerError, match=r"^Plane said 429"):
        await tracker.find(KEY)
    assert no_sleep == [60.0, 60.0, 60.0]
    assert len(seen) == 4


@pytest.mark.parametrize("code", [401, 403])
async def test_a_refused_token_gives_the_exact_text(code: int) -> None:
    tracker, _ = _tracker(
        {("GET", f"{BASE}/work-items/"): httpx.Response(code, json={"detail": f"bad key {TOKEN}"})}
    )

    with pytest.raises(TrackerError) as raised:
        await tracker.find(KEY)
    assert str(raised.value) == f"Plane refused the token ({code})"


async def test_another_error_gives_its_first_line_and_never_the_token() -> None:
    tracker, _ = _tracker(
        {
            ("POST", f"{BASE}/work-items/wi-7/comments/"): httpx.Response(
                400, text=f"invalid header X-API-Key: {TOKEN}\nmore detail"
            )
        }
    )

    with pytest.raises(TrackerError) as raised:
        await tracker.comment(HANDLE, "hello")
    assert TOKEN not in str(raised.value)
    assert str(raised.value) == "Plane said 400: invalid header X-API-Key: ***"


async def test_a_transport_failure_is_a_tracker_error() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    tracker, _ = _tracker({("GET", f"{BASE}/work-items/"): fail})

    with pytest.raises(TrackerError) as raised:
        await tracker.find(KEY)
    assert str(raised.value) == "Plane could not be reached (ConnectTimeout)"


async def test_without_retry_after_the_wait_runs_to_the_reset_header(
    no_sleep: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tracker_http.time, "time", lambda: 1_000.0)
    replies = iter(
        [
            httpx.Response(429, headers={"X-RateLimit-Reset": "1012"}),
            NOT_FOUND,
        ]
    )
    tracker, _ = _tracker({("GET", f"{BASE}/work-items/"): lambda _: next(replies)})

    assert await tracker.find(KEY) is None
    assert no_sleep == [12.0]


async def test_block_returns_false_when_plane_dropped_the_blocker() -> None:
    tracker, _ = _tracker(
        {("POST", f"{BASE}/work-items/wi-7/relations/"): httpx.Response(201, json=[])}
    )
    blocker = TicketHandle("app.plane.so", TARGET.target, "wi-3", "BILL-3", "https://x/3")

    assert await tracker.block(HANDLE, blocker) is False


async def test_a_new_state_reads_the_states_again() -> None:
    added = {"id": "s-review", "name": "Review", "group": "started", "sequence": 6}
    replies = iter(
        [
            httpx.Response(200, json=STATES),
            httpx.Response(200, json={**STATES, "results": [*STATES["results"], added]}),
        ]
    )
    item = {**WORK_ITEM, "state": "s-todo"}
    tracker, _ = _tracker(
        {
            ("GET", f"{BASE}/states/"): lambda _: next(replies),
            ("GET", f"{BASE}/work-items/wi-7/"): lambda _: httpx.Response(200, json=item),
        }
    )
    assert await tracker.read_status(HANDLE) == "not_started"  # the states are now cached

    item["state"] = "s-review"  # a state added in Plane after the first read
    assert await tracker.read_status(HANDLE) == "started"


@pytest.mark.parametrize(
    "state", ["s-gone", {"id": "s-odd", "name": "Odd", "group": "triage"}], ids=["id", "group"]
)
async def test_an_unknown_state_is_a_tracker_error(state: object) -> None:
    tracker, seen = _tracker(
        {
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=STATES),
            ("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(
                200, json={**WORK_ITEM, "state": state}
            ),
        }
    )

    with pytest.raises(TrackerError) as raised:
        await tracker.read_status(HANDLE)
    state_id = state["id"] if isinstance(state, dict) else state
    assert str(raised.value) == f"Plane said: unknown state {state_id}"
    if isinstance(state, str):
        assert [r.url.path for r in seen].count(f"{BASE}/states/") == 2


async def test_start_moves_a_backlog_work_item_to_the_first_started_state() -> None:
    patched: list[dict[str, object]] = []

    def patch(request: httpx.Request) -> httpx.Response:
        patched.append(json.loads(request.content))
        return httpx.Response(200, json={})

    tracker, _ = _tracker(
        {
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=STATES),
            ("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(
                200, json={**WORK_ITEM, "state": "s-back"}
            ),
            ("PATCH", f"{BASE}/work-items/wi-7/"): patch,
        }
    )

    await tracker.start(HANDLE)

    assert patched == [{"state": "s-doing"}]


async def test_start_leaves_a_completed_work_item_alone() -> None:
    tracker, seen = _tracker(
        {
            ("GET", f"{BASE}/states/"): httpx.Response(200, json=STATES),
            ("GET", f"{BASE}/work-items/wi-7/"): httpx.Response(
                200, json={**WORK_ITEM, "state": "s-done"}
            ),
        }
    )

    await tracker.start(HANDLE)

    assert [r.method for r in seen if r.url.path.endswith("wi-7/")] == ["GET"]
