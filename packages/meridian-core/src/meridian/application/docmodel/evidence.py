"""The text form of an evidence cite: the `[evidence: <cite>]` marker and what it names."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

_MARKER = re.compile(r"\[evidence:\s*([^\]]*?)\s*\]")
# <host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]; the remote has a `/`, an old-form
# source name does not
_GIT_CITE = re.compile(
    r"([^@\s/]+(?:/[^@\s/]+)+)@([0-9a-f]{7,40}):([^#\s]+)(?:#L([0-9]+)(?:-L([0-9]+))?)?"
)
_BINNACLE_CITE = re.compile(r"binnacle:(\S+)")
_SEXTANT_CITE = re.compile(r"sextant:[^:\s]+:\S+")
_FORM = (
    "is not an evidence cite: use <host>/<owner>/<repo>@<commit>:<path>[#L<a>[-L<b>]]"
    " (the remote in lower case, with no .git), binnacle:<source>:<id> or"
    " sextant:<model id>:<node id>"
)


@dataclass(frozen=True)
class Evidence:
    """One parsed cite of an `[evidence: <cite>]` marker (design-evidence §1.2)."""

    raw: str
    kind: Literal["git", "binnacle", "sextant"]
    remote: str | None
    commit: str | None
    path: str | None
    lines: tuple[int, int] | None
    record_id: str | None


def parse_cite(raw: str) -> Evidence:
    """One cite (the text of a marker, or a bare `evidence` value). Raises ValueError."""
    if match := _BINNACLE_CITE.fullmatch(raw):
        return Evidence(raw, "binnacle", None, None, None, None, match.group(1))
    if _SEXTANT_CITE.fullmatch(raw):
        return Evidence(raw, "sextant", None, None, None, None, None)
    match = _GIT_CITE.fullmatch(raw)
    if match is None:
        raise ValueError(f"{raw} {_FORM}")
    remote, commit, path, first, last = match.groups()
    lines = None if first is None else (int(first), int(last or first))
    # the normalized remote (`normalize_remote`): a cite in another spelling never matches
    if remote != remote.lower() or remote.endswith(".git"):
        raise ValueError(f"{raw} {_FORM}")
    if lines is not None and not 1 <= lines[0] <= lines[1]:
        raise ValueError(f"{raw} {_FORM}")
    return Evidence(raw, "git", remote, commit, path, lines, None)


def parse_evidence(text: str) -> list[Evidence]:
    """The cites of the `[evidence: <cite>]` markers in `text`, in order. Raises ValueError
    for a cite that does not parse."""
    return [parse_cite(raw) for raw in _MARKER.findall(text)]


def without_markers(value: object) -> object:
    """`value` with each `[evidence: …]` marker (and the space before it) taken out, in
    every string it holds: a cite that code attached does not change what a text says."""
    if isinstance(value, str):
        return re.sub(r"\s*" + _MARKER.pattern, "", value)
    if isinstance(value, Mapping):
        return {k: without_markers(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [without_markers(v) for v in value]
    return value


def evidence_in(value: object, field: str | None = None) -> list[str]:
    """The cites in a field value, in order, once each: each marker's cite, and a value of
    Current Architecture's `evidence` field (a bare cite) as a whole."""
    if isinstance(value, str):
        found = _MARKER.findall(value)
        return found or ([value.strip()] if field == "evidence" else [])
    pairs: list[tuple[str | None, object]]
    if isinstance(value, Mapping):
        pairs = [(str(k), v) for k, v in value.items()]
    elif isinstance(value, list | tuple):
        pairs = [(field, v) for v in value]
    else:
        return []
    return list(dict.fromkeys(c for key, v in pairs for c in evidence_in(v, key)))
