"""The GitHub adapter of the `CodeHost` port (REST API 2022-11-28): find, open and read a pull
request; read its CI runs, jobs, logs and statuses; write a status and a comment; merge and close
a pull request. The same token, headers and retry as `GitHubTracker`."""

from collections.abc import Collection
from datetime import datetime
from typing import Any, Literal, cast

import httpx

from meridian.adapters.integrations.github import API_VERSION
from meridian.adapters.integrations.http import with_retry
from meridian.application.development.ports import (
    CiJob,
    CiRun,
    MergeRefused,
    PullRequest,
    PullState,
    PullText,
)
from meridian.application.trackers import TrackerSettings


class GitHubPulls:
    def __init__(self, settings: TrackerSettings, client: httpx.AsyncClient) -> None:
        self._token = settings.token
        self._client = client
        self._api = settings.api_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {settings.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }

    async def _call(
        self, method: str, path: str, *, allow: Collection[int] = (), **kwargs: Any
    ) -> httpx.Response:
        return await with_retry(
            "GitHub",
            self._token,
            lambda: self._client.request(
                method, f"{self._api}{path}", headers=self._headers, **kwargs
            ),
            allow=allow,
        )

    async def find_pull(self, owner: str, repo: str, branch: str) -> PullRequest | None:
        reply = await self._call(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={"head": f"{owner}:{branch}", "state": "open"},
        )
        pulls = reply.json()
        return PullRequest(pulls[0]["number"], pulls[0]["html_url"]) if pulls else None

    async def open_pull(
        self, owner: str, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        reply = await self._call(
            "POST",
            f"/repos/{owner}/{repo}/pulls",
            json={"title": title, "head": head, "base": base, "body": body},
        )
        pull = reply.json()
        return PullRequest(pull["number"], pull["html_url"])

    async def pull(self, owner: str, repo: str, number: int) -> PullState:
        pull = (await self._call("GET", f"/repos/{owner}/{repo}/pulls/{number}")).json()
        merged_at = pull.get("merged_at")
        merged_by = (pull.get("merged_by") or {}).get("login")
        return PullState(
            state=cast(Literal["open", "closed"], pull["state"]),
            merged=bool(pull.get("merged")),
            merged_by=f"github:{merged_by}" if merged_by else None,
            merged_at=datetime.fromisoformat(merged_at) if merged_at else None,
            head_sha=pull["head"]["sha"],
            mergeable=pull.get("mergeable"),
            mergeable_state=pull.get("mergeable_state") or "unknown",
        )

    async def pull_text(self, owner: str, repo: str, number: int) -> PullText:
        pull = (await self._call("GET", f"/repos/{owner}/{repo}/pulls/{number}")).json()
        comments = await self._call(
            "GET", f"/repos/{owner}/{repo}/issues/{number}/comments", params={"per_page": "100"}
        )
        return PullText(pull["title"], pull.get("body") or "", [c["body"] for c in comments.json()])

    async def ci_runs(self, owner: str, repo: str, sha: str) -> list[CiRun]:
        reply = await self._call(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs",
            params={"head_sha": sha, "per_page": "100"},
        )
        return [
            CiRun(r["id"], r["name"], r["status"], r["conclusion"], r["html_url"])
            for r in reply.json()["workflow_runs"]
        ]

    async def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[CiJob]:
        reply = await self._call(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs",
            params={"filter": "latest", "per_page": "100"},
        )
        return [
            CiJob(j["id"], j["name"], j["html_url"])
            for j in reply.json()["jobs"]
            if j["conclusion"] in ("failure", "timed_out", "cancelled")
        ]

    async def job_log(self, owner: str, repo: str, job_id: int) -> str | None:
        reply = await self._call(
            "GET",
            f"/repos/{owner}/{repo}/actions/jobs/{job_id}/logs",
            follow_redirects=False,
            allow=(302, 404, 410),
        )
        if reply.status_code in (404, 410):
            return None
        # Not via `_call`: the token must not reach the host of the redirect.
        blob = await with_retry(
            "GitHub",
            self._token,
            lambda: self._client.get(reply.headers["Location"], follow_redirects=False),
            allow=(404, 410),
        )
        return None if blob.status_code in (404, 410) else blob.text

    async def statuses(self, owner: str, repo: str, sha: str) -> dict[str, str]:
        reply = await self._call(
            "GET", f"/repos/{owner}/{repo}/commits/{sha}/statuses", params={"per_page": "100"}
        )
        newest: dict[str, str] = {}
        for status in reply.json():  # newest first
            newest.setdefault(status["context"], status["state"])
        return newest

    async def set_status(
        self, owner: str, repo: str, sha: str, *, state: str, description: str, target_url: str
    ) -> None:
        await self._call(
            "POST",
            f"/repos/{owner}/{repo}/statuses/{sha}",
            json={
                "state": state, "description": description, "target_url": target_url,
                "context": "meridian/review",
            },
        )  # fmt: skip

    async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int:
        reply = await self._call(
            "POST", f"/repos/{owner}/{repo}/issues/{number}/comments", json={"body": body}
        )
        return int(reply.json()["id"])

    async def edit_comment(self, owner: str, repo: str, comment_id: int, body: str) -> bool:
        reply = await self._call(
            "PATCH",
            f"/repos/{owner}/{repo}/issues/comments/{comment_id}",
            json={"body": body},
            allow=(404,),
        )
        return reply.status_code != 404

    async def merge_pull(self, owner: str, repo: str, number: int, *, sha: str) -> None:
        reply = await self._call(
            "PUT",
            f"/repos/{owner}/{repo}/pulls/{number}/merge",
            json={"sha": sha, "merge_method": "squash"},
            allow=(405, 409, 422),
        )
        if not reply.is_success:
            message = str(reply.json().get("message") or reply.reason_phrase)
            raise MergeRefused(message.replace(self._token, "***"), moved=reply.status_code == 409)

    async def close_pull(self, owner: str, repo: str, number: int) -> None:
        await self._call("PATCH", f"/repos/{owner}/{repo}/pulls/{number}", json={"state": "closed"})
