"""The Systems model: what Meridian knows of Sextant and the scanned repositories."""

import re
from dataclasses import dataclass, field
from typing import Literal

from meridian.application.ports import ScanRow


@dataclass(frozen=True)
class SextantSettings:
    """The `[sextant]` table. `auth is None` means `sextant enrich` is skipped."""

    command: tuple[str, ...]
    auth: Literal["subscription", "api-key"] | None
    model: str | None
    api_key: str | None = field(default=None, repr=False)


_URL_USERINFO = re.compile(r"(?<=://)[^/@\s]+@")


def check_repo_url(url: str) -> str:
    """Accept https://, ssh:// and scp-like git@ URLs; never one that Git could read as an option."""
    if url.startswith("-") or any(c.isspace() or c == "\0" for c in url):
        raise ValueError("A repo URL must start with https://, ssh:// or git@")
    if url.startswith("https://"):
        if _URL_USERINFO.match(url, len("https://")):
            raise ValueError(
                "Put no user or password in the URL: use an SSH URL for a private repo"
            )
    elif not url.startswith(("ssh://", "git@")):
        raise ValueError("A repo URL must start with https://, ssh:// or git@")
    return url.rstrip("/")


def check_branch(branch: str) -> str:
    if not branch:
        return "main"
    if branch.startswith("-") or any(c in branch for c in ": \0"):
        raise ValueError("A branch name cannot start with - or hold : or a space")
    return branch


def check_issues_url(url: str | None) -> str | None:
    if url is not None and not url.startswith("https://"):
        raise ValueError("An issues link must start with https://")
    return url


def strip_userinfo(text: str) -> str:
    """Remove a `user:password@` part from every URL in a text (for Git error lines)."""
    return _URL_USERINFO.sub("", text)


def short(commit: str) -> str:
    return commit[:7]


@dataclass(frozen=True)
class Need:
    reason: str


def need_scan(
    last_ok: ScanRow | None, last: ScanRow | None, main_now: str | None, version_now: str | None
) -> Need | None:
    """Why a repo needs a new scan, or None. `main_now is None` means ls-remote failed."""
    if last is None and last_ok is None:
        return Need("never scanned")
    if last is not None and last.state == "failed":
        return Need(f"the last scan failed: {last.error}")
    if last_ok is None:
        return None  # a first scan is queued or running
    if main_now is not None and last_ok.commit is not None and main_now != last_ok.commit:
        return Need(f"main moved from {short(last_ok.commit)} to {short(main_now)}")
    if version_now is not None and last_ok.sextant_version not in (None, version_now):
        return Need(f"Sextant {last_ok.sextant_version} → {version_now}")
    return None
