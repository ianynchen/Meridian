"""The GitHub adapter of the `CodeHost` port (REST API 2022-11-28): find and open a pull
request. The same token, headers and retry as `GitHubTracker`."""

from typing import Any

import httpx

from meridian.adapters.integrations.github import API_VERSION
from meridian.adapters.integrations.http import with_retry
from meridian.application.development.ports import PullRequest
from meridian.application.tickets.model import TrackerSettings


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

    async def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return await with_retry(
            "GitHub",
            self._token,
            lambda: self._client.request(
                method, f"{self._api}{path}", headers=self._headers, **kwargs
            ),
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
