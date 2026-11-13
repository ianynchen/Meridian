"""Filesystem adapter for decision records, and the YAML registry loader.

`FilesystemRecordSource` implements the `RecordSource` port over a fleet checkout.
`load_registry` is the registry's YAML boundary: the domain `Registry` is a plain model,
so reading the file is an adapter concern. The registry is purely declarative and is
never rewritten, so its comments survive. `load_counts` / `render_counts` are the
boundary of the counts file, which the tool owns outright (state, not configuration).

Registry file shape (`fleet_root` resolves relative to the registry file's own
directory, default `..`; see `resolve_fleet_root`):

    fleet_root: ..
    sources:
      - {name: meridian, path: meridian/docs/decisions, id_pattern: 'DEC-\\d{4}'}
    known_empty: [sextant, waypoint]

Finding codes: `invalid-registry`, `invalid-counts`.
"""

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path, PurePosixPath

import yaml

from meridian.application.strict_yaml import load_unique
from meridian.domain.decisions import Finding
from meridian.domain.registry import Registry, Source

_TOP_KEYS = ("fleet_root", "sources", "known_empty")
_SOURCE_KEYS = ("name", "path", "id_pattern")
_DECISION_DIRS = ("docs/decisions", "docs/adr")


class FilesystemRecordSource:
    """Reads decision records from a fleet checkout rooted at `fleet_root`.

    `fleet_root` is the already-resolved directory (see `resolve_fleet_root`).
    """

    def __init__(self, fleet_root: Path) -> None:
        self._root = fleet_root

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        """Yield `(origin, text)` for each `*.md` under the source's directory, sorted by
        origin. `origin` is relative to the fleet root, with forward slashes."""
        directory = self._root / source.path
        if not directory.is_dir():
            return

        def unreadable(error: OSError) -> None:
            # A directory that exists but cannot be read leaves the corpus unknown. The
            # default (and `rglob`) swallows this and reports zero records, which would
            # read as "empty" rather than "could not run".
            raise error

        found = [
            Path(here) / name
            for here, _, names in os.walk(directory, onerror=unreadable)
            for name in names
            if name.endswith(".md")
        ]
        for path in sorted(p for p in found if p.is_file()):
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            yield path.relative_to(self._root).as_posix(), text

    def read_bytes(self, origin: str) -> bytes:
        """Return the raw bytes of the file at `origin` (as yielded by `discover`).

        Unlike `discover`, nothing is decoded or normalised, so a BOM or CRLF line ends
        are kept. Raises `ValueError` when `origin` resolves outside the fleet root, and
        `OSError` when the file cannot be read.
        """
        root = self._root.resolve()
        path = (root / origin).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"record origin {origin!r} is outside the fleet root")
        return path.read_bytes()

    def siblings_with_decisions(self) -> Iterable[str]:
        """Yield, sorted, each repo directory with a top-level `docs/decisions` or `docs/adr`."""
        if not self._root.is_dir():
            return
        for child in sorted(self._root.iterdir()):
            if child.is_dir() and any((child / d).is_dir() for d in _DECISION_DIRS):
                yield child.name


def resolve_fleet_root(registry: Registry, registry_file: Path) -> tuple[Path, list[Finding]]:
    """The registry's `fleet_root`, resolved relative to the registry file's directory.

    Returns the resolved path plus an `invalid-registry` finding if it is not a directory.
    """
    root = (registry_file.parent / registry.fleet_root).resolve()
    if root.is_dir():
        return root, []
    message = f"fleet_root {registry.fleet_root!r} resolves to {str(root)!r}, not a directory"
    return root, [Finding("invalid-registry", "error", None, message, "registry")]


def load_registry(text: str) -> tuple[Registry, list[Finding]]:
    """Parse registry YAML. Bad input yields findings, never exceptions; sources that are
    individually valid are kept beside invalid ones."""
    findings: list[Finding] = []

    def bad(message: str) -> None:
        findings.append(Finding("invalid-registry", "error", None, message, "registry"))

    empty = Registry("..", (), ())
    try:
        raw = load_unique(text)
    except (yaml.YAMLError, RecursionError, ValueError, KeyError, AttributeError) as error:
        bad(f"registry is not valid YAML: {error}")
        return empty, findings
    if not isinstance(raw, Mapping):
        bad("registry must be a mapping with a 'sources' list")
        return empty, findings

    for key in raw:
        if key not in _TOP_KEYS:
            bad(f"unknown registry field {key!r}")

    fleet_root = raw.get("fleet_root", "..")
    if not isinstance(fleet_root, str) or not fleet_root:
        bad("'fleet_root' must be a non-empty string")
        fleet_root = ".."

    known_empty: tuple[str, ...] = ()
    raw_empty = raw.get("known_empty")
    if raw_empty is not None:
        if isinstance(raw_empty, list) and all(isinstance(n, str) for n in raw_empty):
            known_empty = tuple(raw_empty)
        else:
            bad("'known_empty' must be a list of repository names")

    sources: list[Source] = []
    raw_sources = raw.get("sources")
    if not isinstance(raw_sources, list):
        bad("'sources' must be a list")
        raw_sources = []
    seen: set[str] = set()
    for index, entry in enumerate(raw_sources):
        source = _load_source(entry, index, bad)
        if source is None:
            continue
        if source.name in seen:
            bad(f"source #{index} repeats the name {source.name!r}")
            continue
        seen.add(source.name)
        sources.append(source)
    return Registry(fleet_root, tuple(sources), known_empty), findings


def _load_source(entry: object, index: int, bad: Callable[[str], None]) -> Source | None:
    where = f"source #{index}"
    if not isinstance(entry, Mapping):
        bad(f"{where} must be a mapping")
        return None
    ok = True
    for key in entry:
        if key not in _SOURCE_KEYS:
            bad(f"{where} has unknown field {key!r}")
            ok = False
    values: dict[str, str] = {}
    for key in ("name", "path", "id_pattern"):
        value = entry.get(key)
        if not isinstance(value, str) or not value:
            bad(f"{where} needs a non-empty string {key!r}")
            ok = False
        else:
            values[key] = value
    if not ok:
        return None
    path = PurePosixPath(values["path"])
    if path.is_absolute() or ".." in path.parts:
        bad(f"{where} path must stay inside the fleet root, got {values['path']!r}")
        return None
    try:
        re.compile(values["id_pattern"])
    except re.error as error:
        bad(f"{where} id_pattern is not a valid regex: {error}")
        return None
    return Source(values["name"], values["path"], values["id_pattern"])


COUNTS_FILENAME = "decisions-counts.json"


def counts_finding(message: str) -> Finding:
    """An `invalid-counts` finding: the counts file, not the registry, is unusable."""
    return Finding("invalid-counts", "error", None, message, COUNTS_FILENAME, COUNTS_FILENAME)


def load_counts(text: str | None) -> tuple[dict[str, int], list[Finding]]:
    """Parse the counts file: a JSON object mapping source name to last successful count.

    `None` (no file yet) is the first run and yields no counts and no findings. Bad input
    yields an `invalid-counts` finding, never an exception: the counts file is input to
    the run just as the registry is.
    """
    if text is None:
        return {}, []

    def bad(message: str) -> tuple[dict[str, int], list[Finding]]:
        return {}, [counts_finding(message)]

    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as error:
        return bad(f"counts file is not valid JSON ({type(error).__name__}): {error}")
    if not isinstance(data, dict):
        return bad("counts file must be a JSON object mapping source name to count")
    counts: dict[str, int] = {}
    for name, value in data.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            return bad(f"count for {name!r} must be a non-negative integer")
        counts[name] = value
    return counts, []


def render_counts(counts: Mapping[str, int]) -> str:
    """Render the counts file: sorted keys, indented, trailing newline, stable."""
    return json.dumps(dict(counts), indent=2, sort_keys=True) + "\n"
