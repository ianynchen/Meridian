"""The trackers of `meridian.toml` and the issues link of a system or repo (MERIDIAN-145)."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class TicketSystem:
    """What the services know of a ticket system, e.g. GitHub. Its adapters are in the entry of
    `meridian.adapters.integrations.ticket_systems`."""

    kind: str  # the word in meridian.toml
    api_url: Callable[[str], str]  # host -> the default API address
    link: re.Pattern[str]  # the path of an issues link; its groups, joined with "/", are the place
    link_help: str  # the text for a wrong link, with "{host}"
    place_name: Callable[[str, str | None], str]  # (place, number of a ticket made there)
    ticket_name: Callable[[str, str], str]  # (place, number)


@dataclass(frozen=True)
class TrackerSettings:
    """One `[[trackers]]` entry. The token is kept in memory only and is not in the repr."""

    host: str
    system: TicketSystem
    api_url: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class IssuesTarget:
    """Where tickets go. Only the adapter of the host's system splits `place`."""

    host: str
    place: str  # "acme/orders" (GitHub), "acme/<project id>" (Plane)

    @property
    def target(self) -> str:
        """The stored text."""
        return f"{self.host}/{self.place}"


def parse_issues_link(url: str, trackers: Mapping[str, TrackerSettings]) -> IssuesTarget | None:
    """The target of `url`; None when no tracker has its host; `ValueError` (the text of the
    page) when a tracker has the host but the link does not parse."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    tracker = trackers.get(host)
    if tracker is None:
        return None
    found = tracker.system.link.match(parts.path)
    if parts.scheme != "https" or not found:
        raise ValueError(tracker.system.link_help.format(host=host))
    return IssuesTarget(host, "/".join(found.groups()))
