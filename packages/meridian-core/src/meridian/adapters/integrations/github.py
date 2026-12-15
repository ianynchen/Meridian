"""The GitHub adapter of the `IssueTracker` port (REST API 2022-11-28, a fine-grained token).

The ticket body ends with a `meridian-key: <dedupe key>` line, so `find` reads the token
user's issues, newest first, and matches that line. The handle keeps the REST `id` (the
blocked-by call takes it) and the number shown, `#<n>`; later calls take the issue number
from that text, so the port needs no new field.
"""

from collections.abc import Collection
from typing import Any, Final

import httpx

from meridian.adapters.integrations.http import with_retry
from meridian.application.tickets.model import IssuesTarget, TrackerSettings
from meridian.application.tickets.ports import (
    KEY_LINE,
    BackLinks,
    TicketBody,
    TicketHandle,
    TicketStatus,
    WorkOrderRef,
)

API_VERSION: Final = "2022-11-28"


def _n(handle: TicketHandle) -> str:
    return handle.number.removeprefix("#")


class GitHubTracker:
    """One GitHub repo, as named by its issues link."""

    def __init__(
        self, settings: TrackerSettings, target: IssuesTarget, client: httpx.AsyncClient
    ) -> None:
        self._token = settings.token
        self._target = target
        self._client = client
        self._api = settings.api_url.rstrip("/")
        self._repo = f"/repos/{target.owner}/{target.repo}"
        self._headers = {
            "Authorization": f"Bearer {settings.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        self._login: str | None = None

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

    def _handle(self, issue: dict[str, Any]) -> TicketHandle:
        return TicketHandle(
            host=self._target.host,
            target=self._target.target,
            external_id=str(issue["id"]),
            number=f"#{issue['number']}",
            url=issue["html_url"],
        )

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        reply = await self._call(
            "POST", f"{self._repo}/issues", json={"title": body.title, "body": body.markdown}
        )
        return self._handle(reply.json())

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        if self._login is None:
            self._login = (await self._call("GET", "/user")).json()["login"]
        # The newest 100 issues the user made (the plan's bound): a lost create is among them.
        reply = await self._call(
            "GET",
            f"{self._repo}/issues",
            params={
                "creator": self._login,
                "state": "all",
                "sort": "created",
                "direction": "desc",
                "per_page": 100,
            },
        )
        line = KEY_LINE + dedupe_key
        for issue in reply.json():
            # The list holds pull requests too.
            if "pull_request" not in issue and line in (issue["body"] or "").splitlines():
                return self._handle(issue)
        return None

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        reply = await self._call(
            "POST",
            f"{self._repo}/issues/{_n(ticket)}/dependencies/blocked_by",
            json={"issue_id": int(blocked_by.external_id)},
            allow={404, 422},  # e.g. a blocker GitHub cannot link to: the caller writes text
        )
        return reply.is_success

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        raise NotImplementedError("link_back is declared and unused (MERIDIAN-145)")

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        issue = (await self._call("GET", f"{self._repo}/issues/{_n(handle)}")).json()
        if issue["state"] == "closed":
            return "done"
        if issue["assignees"]:
            return "started"
        # shortcut: reads the first 100 timeline events; page on when issues run longer.
        events = (
            await self._call(
                "GET", f"{self._repo}/issues/{_n(handle)}/timeline", params={"per_page": 100}
            )
        ).json()
        for event in events:
            if event.get("event") == "connected" or (
                event.get("event") == "cross-referenced"
                and "pull_request" in event.get("source", {}).get("issue", {})
            ):
                return "started"
        return "not_started"

    async def comment(self, handle: TicketHandle, text: str) -> None:
        await self._call("POST", f"{self._repo}/issues/{_n(handle)}/comments", json={"body": text})

    async def start(self, handle: TicketHandle) -> None:
        """GitHub has no started state: the PR link on the ticket is the signal."""

    async def close(self, handle: TicketHandle, text: str) -> None:
        await self.comment(handle, text)
        await self._call(
            "PATCH",
            f"{self._repo}/issues/{_n(handle)}",
            json={"state": "closed", "state_reason": "not_planned"},
        )

    async def complete(self, handle: TicketHandle, text: str) -> None:
        await self.comment(handle, text)
        await self._call(
            "PATCH",
            f"{self._repo}/issues/{_n(handle)}",
            json={"state": "closed", "state_reason": "completed"},
        )
