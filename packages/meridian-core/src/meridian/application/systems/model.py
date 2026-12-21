"""The Systems model: what Meridian knows of Sextant and the scanned repositories."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from meridian.application.ports import (
    ModuleKind,
    ModuleRow,
    ModuleState,
    ScannedModule,
    ScanRow,
)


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


_NAME_BAD = re.compile(r"[^a-z0-9-]+")
_REPO_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def name_from_url(url: str) -> str:
    """The default repo name: the last part of the URL without `.git`, made to fit the shape."""
    last = re.split(r"[/:]", url.rstrip("/").lower())[-1].removesuffix(".git")
    return _NAME_BAD.sub("-", last).strip("-") or "repo"


def check_repo_name(name: str) -> str:
    if not _REPO_NAME.fullmatch(name):
        raise ValueError(
            "A repo name is lower-case letters, digits and -, and starts with a letter or digit"
        )
    return name


def check_module_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("A module needs a name")
    if len(name.splitlines()) != 1:
        raise ValueError("A module name is one line")
    if len(name) > 80:
        raise ValueError("A module name is at most 80 characters")
    return name


def check_module_kind(kind: str | None) -> None:
    if kind not in ("service", "library"):
        raise ValueError("A module is a service or a library")


def check_module_path(path: str) -> str:
    """A path in the repo, '' for the repo itself, in one form: no leading `./`, no trailing
    `/`; no leading `/`, `\\`, drive prefix or `..` part, one line."""
    path = path.strip()
    if (
        path.startswith(("/", "\\"))
        or "\\" in path
        or re.match(r"[A-Za-z]:", path)
        or ".." in path.split("/")
        or len(path.splitlines()) > 1
    ):
        raise ValueError("A path stays inside the repo")
    path = path.removeprefix("./").rstrip("/")
    return "" if path == "." else path


def systems_text(
    systems: Sequence[tuple[str, Sequence[str]]],
    repos: Sequence[tuple[str, str]],
    unplaced: Sequence[str] = (),
) -> str:
    """The Systems list that a run on a TDD gets (MERIDIAN-144, MERIDIAN-219): each system with
    its member texts, the member texts that are in no system, then each repo as `<name> (<url>)`."""
    if not systems and not repos and not unplaced:
        return "No systems in Meridian yet: propose a system name and new repos"
    lines = ["Systems:"]
    lines += [f"{name}: " + (", ".join(members) or "no modules") for name, members in systems]
    if not systems:
        lines.append("No systems in Meridian yet: propose a system name")
    if unplaced:
        lines.append("In no system: " + ", ".join(unplaced))
    lines.append("Repos:")
    lines += [f"{name} ({url})" for name, url in repos]
    return "\n".join(lines)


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


_MARK = re.compile(r"^(fatal|error):\s*", re.IGNORECASE)
_EXCEPTION_CLASS = re.compile(r"^[\w.]+(Error|Exception): ")


def one_line(output: str, hide: Sequence[str] = ()) -> str:
    """R4: the one line a page shows for a command's error output. The first line that starts
    with `fatal:` or `error:` (any case), else the last line (a traceback ends with its
    cause); that word, then an exception class name, removed once. Each text in `hide` (a
    local path) becomes `.`; no `user:password@`; at most 200 characters."""
    for text in hide:
        output = output.replace(text, ".")
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    line = next((x for x in lines if _MARK.match(x)), lines[-1] if lines else "")
    line = _EXCEPTION_CLASS.sub("", _MARK.sub("", line, count=1), count=1)
    return strip_userinfo(line or "failed with no message")[:200]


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
    if not last_ok.facts:
        return Need("the last scan kept no module facts")
    if main_now is not None and last_ok.commit is not None and main_now != last_ok.commit:
        return Need(f"main moved from {short(last_ok.commit)} to {short(main_now)}")
    if version_now is not None and last_ok.sextant_version not in (None, version_now):
        return Need(f"Sextant {last_ok.sextant_version} → {version_now}")
    return None


def scan_kind(inbound: Mapping[str, int]) -> ModuleKind:
    """A module with at least one inbound endpoint is a service."""
    return "service" if any(count > 0 for count in inbound.values()) else "library"


@dataclass(frozen=True)
class ModuleChanges:
    # the stored row, its facts, its new state
    update: tuple[tuple[UUID, ScannedModule, ModuleState], ...]
    insert: tuple[ScannedModule, ...]  # new rows, state "proposed"
    not_found: tuple[UUID, ...]  # confirmed rows that the scan did not return
    delete: tuple[UUID, ...]  # proposed rows that the scan did not return
    # the system note of a stored proposed row (0048's note of the repo's old system), for the
    # inserted rows
    proposed_system_id: UUID | None = None


def is_plan(module: ModuleRow) -> bool:
    """A module that a ratified TDD planned: `planned_by` set, no scan key."""
    return module.planned_by is not None and module.key is None


def merge_modules(stored: Sequence[ModuleRow], scanned: Sequence[ScannedModule]) -> ModuleChanges:
    """How a scan meets a repo's stored modules. A scanned module matches the stored row of its
    key; a stored row with no key (added by hand, or a repo 0048 found unscanned) matches by
    path. A matched `not_found` row comes back `confirmed`; other states stay. An unmatched row:
    `proposed` is deleted; a keyed `confirmed` one becomes `not_found`; the rest stay (a module
    added by hand is never `not_found`). The inserted rows take the system note of any stored
    `proposed` row of the repo (0048 noted the repo's old system on each).

    A plan row is left out of the merge, except in one case: the repo's stored rows are exactly
    that one row, in the state `planned`, and the scan returns exactly one module with the path
    '': the row takes the scan's facts and becomes `confirmed`. Otherwise a person uses Link."""
    if (
        len(stored) == 1
        and is_plan(stored[0])
        and stored[0].state == "planned"
        and len(scanned) == 1
        and scanned[0].path == ""
    ):
        return ModuleChanges(((stored[0].id, scanned[0], "confirmed"),), (), (), ())
    stored = [m for m in stored if not is_plan(m)]
    by_key = {m.key: m for m in stored if m.key is not None}
    by_path = {m.path: m for m in stored if m.key is None}
    update: list[tuple[UUID, ScannedModule, ModuleState]] = []
    insert: list[ScannedModule] = []
    matched: set[UUID] = set()
    for found in scanned:
        row = by_key.get(found.key) or by_path.pop(found.path, None)
        if row is None:
            insert.append(found)
            continue
        matched.add(row.id)
        update.append((row.id, found, "confirmed" if row.state == "not_found" else row.state))
    left = [m for m in stored if m.id not in matched]
    return ModuleChanges(
        tuple(update),
        tuple(insert),
        tuple(m.id for m in left if m.key is not None and m.state == "confirmed"),
        tuple(m.id for m in left if m.state == "proposed"),
        next(
            (
                m.proposed_system_id
                for m in stored
                if m.state == "proposed" and m.proposed_system_id
            ),
            None,
        ),
    )
