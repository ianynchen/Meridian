"""The GitHub pull request adapter against `httpx.MockTransport`, with bodies shaped as GitHub's
documented REST responses (API version 2022-11-28). Never the real API."""

import json
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from meridian.adapters.integrations.github_pulls import GitHubPulls
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.application.development.ports import (
    CiJob,
    CiRun,
    MergeRefused,
    PullRequest,
    PullState,
    PullText,
)
from meridian.application.tickets.ports import TrackerError
from meridian.application.trackers import TrackerSettings

TOKEN = "github_pat_s3cret-token-value"
SETTINGS = TrackerSettings("github.com", TICKET_SYSTEMS["github"], "https://api.github.com", TOKEN)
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


async def test_pull_reads_state_head_and_mergeable() -> None:
    body = {
        "state": "open", "merged": False, "merged_by": None, "merged_at": None,
        "head": {"sha": "abc"}, "mergeable": None, "mergeable_state": "unknown",
    }  # fmt: skip
    host, _ = _host({("GET", f"{PULLS}/7"): httpx.Response(200, json=body)})

    assert await host.pull("o", "r", 7) == PullState(
        "open", False, None, None, "abc", None, "unknown"
    )

    merged = {
        **body, "state": "closed", "merged": True, "merged_by": {"login": "octo"},
        "merged_at": "2026-12-11T10:00:00Z", "mergeable": True, "mergeable_state": "clean",
    }  # fmt: skip
    host, _ = _host({("GET", f"{PULLS}/7"): httpx.Response(200, json=merged)})
    state = await host.pull("o", "r", 7)
    assert (state.merged, state.merged_by, state.mergeable) == (True, "github:octo", True)
    assert state.merged_at == datetime(2026, 12, 11, 10, tzinfo=UTC)


async def test_ci_runs_asks_by_head_sha() -> None:
    runs = [
        {"id": 1, "name": "ci", "status": "completed", "conclusion": "failure", "html_url": "u1"},
        {"id": 2, "name": "lint", "status": "in_progress", "conclusion": None, "html_url": "u2"},
    ]
    host, seen = _host(
        {("GET", "/repos/o/r/actions/runs"): httpx.Response(200, json={"workflow_runs": runs})}
    )

    assert await host.ci_runs("o", "r", "abc") == [
        CiRun(1, "ci", "completed", "failure", "u1"),
        CiRun(2, "lint", "in_progress", None, "u2"),
    ]
    assert dict(seen[0].url.params) == {"head_sha": "abc", "per_page": "100"}


async def test_failed_jobs_keeps_only_failed_ones() -> None:
    conclusions = ["success", "failure", "timed_out", "cancelled", "skipped"]
    jobs = [
        {"id": i, "name": f"j{i}", "conclusion": c, "html_url": f"u{i}"}
        for i, c in enumerate(conclusions)
    ]
    host, seen = _host(
        {("GET", "/repos/o/r/actions/runs/9/jobs"): httpx.Response(200, json={"jobs": jobs})}
    )

    assert await host.failed_jobs("o", "r", 9) == [
        CiJob(1, "j1", "u1"), CiJob(2, "j2", "u2"), CiJob(3, "j3", "u3"),
    ]  # fmt: skip
    assert seen[0].url.params["filter"] == "latest"


async def test_job_log_follows_the_redirect_without_the_token() -> None:
    redirect = httpx.Response(302, headers={"Location": "https://logs.example/blob"})
    host, seen = _host({
        ("GET", "/repos/o/r/actions/jobs/4/logs"): redirect,
        ("GET", "/blob"): httpx.Response(200, text="line 1\nline 2"),
    })  # fmt: skip

    assert await host.job_log("o", "r", 4) == "line 1\nline 2"
    assert str(seen[1].url) == "https://logs.example/blob"
    assert "Authorization" not in seen[1].headers


async def test_job_log_gone_is_none() -> None:
    path = "/repos/o/r/actions/jobs/4/logs"
    for status in (404, 410):
        host, _ = _host({("GET", path): httpx.Response(status)})
        assert await host.job_log("o", "r", 4) is None
    redirect = httpx.Response(302, headers={"Location": "https://logs.example/blob"})
    host, _ = _host({("GET", path): redirect, ("GET", "/blob"): httpx.Response(410)})
    assert await host.job_log("o", "r", 4) is None


async def test_statuses_keep_the_newest_state_of_each_context() -> None:
    body = [
        {"context": "ci/x", "state": "success"},
        {"context": "ci/x", "state": "pending"},
        {"context": "meridian/review", "state": "failure"},
    ]
    host, seen = _host({("GET", "/repos/o/r/commits/abc/statuses"): httpx.Response(200, json=body)})

    assert await host.statuses("o", "r", "abc") == {"ci/x": "success", "meridian/review": "failure"}
    assert seen[0].url.params["per_page"] == "100"


async def test_set_status_posts_the_fields() -> None:
    host, seen = _host({("POST", "/repos/o/r/statuses/abc"): httpx.Response(201, json={})})

    await host.set_status("o", "r", "abc", state="failure", description="D", target_url="U")

    assert json.loads(seen[0].content) == {
        "state": "failure", "description": "D", "target_url": "U", "context": "meridian/review",
    }  # fmt: skip


async def test_add_and_edit_comment() -> None:
    comment = "/repos/o/r/issues/comments/5"
    host, seen = _host({
        ("POST", "/repos/o/r/issues/7/comments"): httpx.Response(201, json={"id": 5}),
        ("PATCH", comment): httpx.Response(200, json={"id": 5}),
    })  # fmt: skip

    assert await host.add_comment("o", "r", 7, "B") == 5
    assert json.loads(seen[0].content) == {"body": "B"}
    assert await host.edit_comment("o", "r", 5, "B2") is True
    assert await host.edit_comment("o", "r", 6, "B2") is False  # no route: 404


async def test_errors_never_show_the_token() -> None:
    reply = httpx.Response(500, json={"message": f"boom {TOKEN}"})
    host, _ = _host({("GET", f"{PULLS}/7"): reply})

    with pytest.raises(TrackerError) as error:
        await host.pull("o", "r", 7)
    assert TOKEN not in str(error.value)


async def test_pull_text_reads_the_title_body_and_comments() -> None:
    host, seen = _host({
        ("GET", f"{PULLS}/7"): httpx.Response(200, json={"title": "T", "body": None}),
        ("GET", "/repos/o/r/issues/7/comments"): httpx.Response(
            200, json=[{"body": "one"}, {"body": "two"}]
        ),
    })  # fmt: skip

    assert await host.pull_text("o", "r", 7) == PullText("T", "", ["one", "two"])
    assert seen[1].url.params["per_page"] == "100"

    host, _ = _host({
        ("GET", f"{PULLS}/7"): httpx.Response(200, json={"title": "T", "body": "B"}),
        ("GET", "/repos/o/r/issues/7/comments"): httpx.Response(200, json=[]),
    })  # fmt: skip
    assert await host.pull_text("o", "r", 7) == PullText("T", "B", [])


async def test_pull_text_raises_on_a_host_error() -> None:
    reply = httpx.Response(500, json={"message": f"boom {TOKEN}"})
    host, _ = _host({("GET", f"{PULLS}/7"): reply})

    with pytest.raises(TrackerError) as error:
        await host.pull_text("o", "r", 7)
    assert TOKEN not in str(error.value)


async def test_merge_pull_puts_the_sha_and_squash() -> None:
    host, seen = _host(
        {("PUT", f"{PULLS}/7/merge"): httpx.Response(200, json={"merged": True, "sha": "m"})}
    )

    assert await host.merge_pull("o", "r", 7, sha="abc") is None
    assert json.loads(seen[0].content) == {"sha": "abc", "merge_method": "squash"}


@pytest.mark.parametrize("code", [405, 409, 422])
async def test_a_refused_merge_gives_githubs_message(code: int) -> None:
    message = f'Required status check "ci" is expected. {TOKEN}'
    host, _ = _host({("PUT", f"{PULLS}/7/merge"): httpx.Response(code, json={"message": message})})

    with pytest.raises(MergeRefused) as error:
        await host.merge_pull("o", "r", 7, sha="abc")
    assert str(error.value) == 'Required status check "ci" is expected. ***'
    assert error.value.moved is (code == 409)


async def test_a_lost_merge_answer_is_a_tracker_error() -> None:
    def lost(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    host, _ = _host({("PUT", f"{PULLS}/7/merge"): lost})
    with pytest.raises(TrackerError):
        await host.merge_pull("o", "r", 7, sha="abc")


async def test_close_pull_patches_the_state() -> None:
    host, seen = _host({("PATCH", f"{PULLS}/7"): httpx.Response(200, json=PULL)})

    await host.close_pull("o", "r", 7)

    assert json.loads(seen[0].content) == {"state": "closed"}
