"""The Plane adapter of the `IssueTracker` port (Plane API v1, a personal access token).

Work items carry `external_source = "meridian"` and `external_id = <dedupe key>`, so
`find` asks Plane for the key. The number shown is `<project identifier>-<sequence id>`.
"""

import html
from collections.abc import Collection
from typing import Any, Final

import httpx

from meridian.adapters.integrations.http import with_retry
from meridian.application.tickets.ports import (
    BackLinks,
    TicketBody,
    TicketHandle,
    TicketStatus,
    TrackerError,
    WorkOrderRef,
)
from meridian.application.trackers import IssuesTarget, TrackerSettings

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
        workspace, project = target.place.split("/")
        self._base = (
            f"{settings.api_url.rstrip('/')}/api/v1/workspaces/{workspace}/projects/{project}"
        )
        self._page = f"https://{target.host}/{workspace}/projects/{project}/issues"
        self._identifier: str | None = None
        self._states: list[dict[str, Any]] | None = None

    async def _call(
        self, method: str, path: str, *, allow: Collection[int] = (), **kwargs: Any
    ) -> httpx.Response:
        return await with_retry(
            "Plane",
            self._token,
            lambda: self._client.request(
                method, f"{self._base}{path}", headers={"X-API-Key": self._token}, **kwargs
            ),
            allow=allow,
        )

    async def _handle(self, item: dict[str, Any]) -> TicketHandle:
        if self._identifier is None:
            self._identifier = (await self._call("GET", "/")).json()["identifier"]
        target = self._target
        return TicketHandle(
            host=target.host,
            target=target.target,
            external_id=item["id"],
            number=f"{self._identifier}-{item['sequence_id']}",
            url=f"{self._page}/{item['id']}",
        )

    async def _all_states(self, *, fresh: bool = False) -> list[dict[str, Any]]:
        # shortcut: reads one page of 100 states, page on when a project has more.
        if self._states is None or fresh:
            reply = await self._call("GET", "/states/", params={"per_page": 100})
            self._states = reply.json()["results"]
        return self._states

    async def _group(self, state_id: str) -> str | None:
        """The group of a state; the states are read again once when the id is new."""
        for fresh in (False, True):
            groups: dict[str, str] = {
                s["id"]: s["group"] for s in await self._all_states(fresh=fresh)
            }
            if state_id in groups:
                return groups[state_id]
        return None

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        reply = await self._call(
            "POST",
            "/work-items/",
            json={
                "name": body.title,
                "description_html": _html(body.markdown),
                "external_source": SOURCE,
                "external_id": dedupe_key,
            },
            allow={409},
        )
        if reply.status_code == 409:  # a work item has the key already: Plane names its id
            reply = await self._call("GET", f"/work-items/{reply.json()['id']}/")
        return await self._handle(reply.json())

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        # With both parameters Plane returns the one matching work item, or 404 when none has
        # the key; without `external_source` it does not filter.
        reply = await self._call(
            "GET",
            "/work-items/",
            params={"external_id": dedupe_key, "external_source": SOURCE},
            allow={404},
        )
        return None if reply.status_code == 404 else await self._handle(reply.json())

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        reply = await self._call(
            "POST",
            f"/work-items/{ticket.external_id}/relations/",
            json={"relation_type": BLOCKED_BY_RELATION, "issues": [blocked_by.external_id]},
        )
        return bool(reply.json())  # Plane answers 201 with [] when it dropped the blocker

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        raise NotImplementedError("link_back is declared and unused (MERIDIAN-145)")

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        state = (await self._call("GET", f"/work-items/{handle.external_id}/")).json()["state"]
        group = state["group"] if isinstance(state, dict) else await self._group(state)
        status = _STATUS.get(group or "")
        if status is None:
            state_id = state["id"] if isinstance(state, dict) else state
            raise TrackerError(f"Plane said: unknown state {state_id}")
        return status

    async def comment(self, handle: TicketHandle, text: str) -> None:
        await self._call(
            "POST",
            f"/work-items/{handle.external_id}/comments/",
            json={"comment_html": _html(text)},
        )

    async def start(self, handle: TicketHandle) -> None:
        state = (await self._call("GET", f"/work-items/{handle.external_id}/")).json()["state"]
        group = state["group"] if isinstance(state, dict) else await self._group(state)
        if group not in ("backlog", "unstarted"):
            return
        started = sorted(
            (s for s in await self._all_states() if s["group"] == "started"),
            key=lambda s: s["sequence"],
        )
        if not started:
            raise TrackerError("The Plane project has no state in the started group")
        await self._call(
            "PATCH", f"/work-items/{handle.external_id}/", json={"state": started[0]["id"]}
        )

    async def close(self, handle: TicketHandle, text: str) -> None:
        await self.comment(handle, text)
        cancelled = [s["id"] for s in await self._all_states() if s["group"] == "cancelled"]
        if not cancelled:
            raise TrackerError("The Plane project has no state in the cancelled group")
        await self._call(
            "PATCH", f"/work-items/{handle.external_id}/", json={"state": cancelled[0]}
        )

    async def complete(self, handle: TicketHandle, text: str) -> None:
        await self.comment(handle, text)
        completed = sorted(
            (s for s in await self._all_states() if s["group"] == "completed"),
            key=lambda s: s["sequence"],
        )
        if not completed:
            raise TrackerError("The Plane project has no state in the completed group")
        await self._call(
            "PATCH", f"/work-items/{handle.external_id}/", json={"state": completed[0]["id"]}
        )
