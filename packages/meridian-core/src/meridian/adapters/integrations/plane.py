"""The Plane adapter of the `IssueTracker` port (Plane API v1, a personal access token).

Work items carry `external_source = "meridian"` and `external_id = <dedupe key>`, so
`find` asks Plane for the key. The number shown is `<project identifier>-<sequence id>`.
"""

import html
from typing import Any, Final

import httpx

from meridian.adapters.integrations.http import with_retry
from meridian.application.tickets.model import IssuesTarget, TrackerSettings
from meridian.application.tickets.ports import (
    BackLinks,
    TicketBody,
    TicketHandle,
    TicketStatus,
    TrackerError,
    WorkOrderRef,
)

SOURCE: Final = "meridian"
# Posted on the blocked work item with the blocker in `issues`: "this one waits on those".
# Plane's docs do not state the direction of v1 relations; the live test confirms it.
BLOCKED_BY_RELATION: Final = "blocked_by"
_STATUS: Final[dict[str, TicketStatus]] = {
    "backlog": "not_started",
    "unstarted": "not_started",
    "started": "started",
    "completed": "done",
    "cancelled": "done",
}


def _html(text: str) -> str:
    """Plain text as HTML paragraphs: blank lines split paragraphs, newlines become `<br>`."""
    paragraphs = (p for p in text.split("\n\n") if p.strip())
    return "".join(f"<p>{html.escape(p.strip()).replace(chr(10), '<br>')}</p>" for p in paragraphs)


class PlaneTracker:
    """One Plane project, as named by its issues link."""

    def __init__(
        self, settings: TrackerSettings, target: IssuesTarget, client: httpx.AsyncClient
    ) -> None:
        self._token = settings.token
        self._target = target
        self._client = client
        self._base = (
            f"{settings.api_url.rstrip('/')}/api/v1/workspaces/{target.workspace}"
            f"/projects/{target.project}"
        )
        self._identifier: str | None = None
        self._states: list[dict[str, Any]] | None = None

    async def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        reply = await with_retry(
            "Plane",
            self._token,
            lambda: self._client.request(
                method, f"{self._base}{path}", headers={"X-API-Key": self._token}, **kwargs
            ),
        )
        return reply.json()

    async def _handle(self, item: dict[str, Any]) -> TicketHandle:
        if self._identifier is None:
            self._identifier = (await self._call("GET", "/"))["identifier"]
        target = self._target
        return TicketHandle(
            host=target.host,
            target=target.target,
            external_id=item["id"],
            number=f"{self._identifier}-{item['sequence_id']}",
            url=f"https://{target.host}/{target.workspace}/projects/{target.project}/issues/{item['id']}",
        )

    async def _all_states(self) -> list[dict[str, Any]]:
        # shortcut: reads one page of 100 states, page on when a project has more.
        if self._states is None:
            self._states = (await self._call("GET", "/states/", params={"per_page": 100}))[
                "results"
            ]
        return self._states

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        item = await self._call(
            "POST",
            "/work-items/",
            json={
                "name": body.title,
                "description_html": _html(body.markdown),
                "external_source": SOURCE,
                "external_id": dedupe_key,
            },
        )
        return await self._handle(item)

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        page = await self._call(
            "GET", "/work-items/", params={"external_id": dedupe_key, "external_source": SOURCE}
        )
        # Plane filters by the key; the check guards against a server that ignores the filter.
        found = [
            item for item in page["results"] if item.get("external_id", dedupe_key) == dedupe_key
        ]
        return await self._handle(found[0]) if found else None

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        await self._call(
            "POST",
            f"/work-items/{ticket.external_id}/relations/",
            json={"relation_type": BLOCKED_BY_RELATION, "issues": [blocked_by.external_id]},
        )
        return True

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        raise NotImplementedError("link_back is declared and unused (MERIDIAN-145)")

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        state = (await self._call("GET", f"/work-items/{handle.external_id}/"))["state"]
        if isinstance(state, dict):
            return _STATUS[state["group"]]
        groups = {s["id"]: s["group"] for s in await self._all_states()}
        return _STATUS[groups[state]]

    async def comment(self, handle: TicketHandle, text: str) -> None:
        await self._call(
            "POST",
            f"/work-items/{handle.external_id}/comments/",
            json={"comment_html": _html(text)},
        )

    async def close(self, handle: TicketHandle, text: str) -> None:
        await self.comment(handle, text)
        cancelled = [s["id"] for s in await self._all_states() if s["group"] == "cancelled"]
        if not cancelled:
            raise TrackerError("The Plane project has no state in the cancelled group")
        await self._call(
            "PATCH", f"/work-items/{handle.external_id}/", json={"state": cancelled[0]}
        )
