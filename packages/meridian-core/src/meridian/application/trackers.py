"""The trackers of `meridian.toml` and the issues link of a system or repo (MERIDIAN-145)."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit


@dataclass(frozen=True)
class TrackerSettings:
    """One `[[trackers]]` entry. The token is kept in memory only and is not in the repr."""

    host: str
    kind: Literal["plane", "github"]
    api_url: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class IssuesTarget:
    """Where tickets go: `target` is `<host>/<owner>/<repo>` (GitHub) or
    `<host>/<workspace>/<project-id>` (Plane)."""

    kind: Literal["plane", "github"]
    host: str
    target: str
    owner: str | None = None
    repo: str | None = None
    workspace: str | None = None
    project: str | None = None


_GITHUB = re.compile(r"^/([^/]+)/([^/]+)/issues/?$")
_PLANE = re.compile(r"^/([^/]+)/projects/([^/]+)/(?:issues|work-items)/?$")


def parse_issues_link(url: str, trackers: Mapping[str, TrackerSettings]) -> IssuesTarget | None:
    """The target of `url`; None when no tracker has its host; `ValueError` (the text of the
    page) when a tracker has the host but the link does not parse."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    tracker = trackers.get(host)
    if tracker is None:
        return None
    if tracker.kind == "github":
        found = _GITHUB.match(parts.path)
        if parts.scheme != "https" or not found:
            raise ValueError(
                f"A GitHub issues link looks like https://{host}/<owner>/<repo>/issues"
            )
        owner, repo = found.groups()
        return IssuesTarget("github", host, f"{host}/{owner}/{repo}", owner=owner, repo=repo)
    found = _PLANE.match(parts.path)
    if parts.scheme != "https" or not found:
        raise ValueError(
            f"A Plane issues link looks like https://{host}/<workspace>/projects/<id>/issues"
        )
    workspace, project = found.groups()
    return IssuesTarget(
        "plane", host, f"{host}/{workspace}/{project}", workspace=workspace, project=project
    )
