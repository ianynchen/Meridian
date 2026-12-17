"""The ticket systems that Meridian knows: one entry for each (MERIDIAN-201)."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx

from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.application.tickets.ports import IssueTracker
from meridian.application.trackers import IssuesTarget, TicketSystem, TrackerSettings


@dataclass(frozen=True)
class TicketSystemEntry(TicketSystem):
    """A ticket system with the adapter that the application layer must not import."""

    tracker: Callable[[TrackerSettings, IssuesTarget, httpx.AsyncClient], IssueTracker]


def _plane_place(place: str, number: str | None) -> str:
    """ "Plane BILL" from a ticket's number ("BILL-7"), else "Plane <workspace>/<first 8
    characters of the project id>"."""
    if number is not None:
        return f"Plane {number.rsplit('-', 1)[0]}"
    workspace, project = place.split("/")
    return f"Plane {workspace}/{project[:8]}"


_PLANE = TicketSystemEntry(
    kind="plane",
    api_url=lambda host: "https://api.plane.so" if host == "app.plane.so" else f"https://{host}",
    link=re.compile(r"^/([^/]+)/projects/([^/]+)/(?:issues|work-items)/?$"),
    link_help="A Plane issues link looks like https://{host}/<workspace>/projects/<id>/issues",
    place_name=_plane_place,
    ticket_name=lambda place, number: f"Plane {number}",
    tracker=PlaneTracker,
)
_GITHUB = TicketSystemEntry(
    kind="github",
    api_url=lambda host: "https://api.github.com",
    link=re.compile(r"^/([^/]+)/([^/]+)/issues/?$"),
    link_help="A GitHub issues link looks like https://{host}/<owner>/<repo>/issues",
    place_name=lambda place, number: f"GitHub {place}",
    ticket_name=lambda place, number: f"{place}{number}",
    tracker=GitHubTracker,
)

#: By the `kind` of `[[trackers]]`, in the order that the settings error names them.
TICKET_SYSTEMS: dict[str, TicketSystemEntry] = {s.kind: s for s in (_PLANE, _GITHUB)}


def tracker_factory(
    trackers: Mapping[str, TrackerSettings], client: httpx.AsyncClient
) -> Callable[[IssuesTarget], IssueTracker]:
    """Makes the ticket adapter of a target. `KeyError` when no tracker has its host."""

    def make(target: IssuesTarget) -> IssueTracker:
        settings = trackers[target.host]
        return TICKET_SYSTEMS[settings.system.kind].tracker(settings, target, client)

    return make
