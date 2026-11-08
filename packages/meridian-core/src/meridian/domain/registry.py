"""The source registry and its two detectors.

Pure: the registry is a model, not a reader. `fleet_root` is resolved relative to the
registry file's own directory (default `..`) by the loader (an adapter); this module
only carries the string. The registry is an allowlist, never a glob.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from meridian.domain.decisions import Finding


@dataclass(frozen=True)
class Source:
    """One registered location of decision records."""

    name: str
    path: str  # relative to the fleet root
    id_pattern: str  # regex, e.g. r"DEC-\d{4}" or r"\d{4}"


@dataclass(frozen=True)
class Registry:
    """The allowlist of sources. `known_empty` names repos deliberately carrying no
    decisions."""

    fleet_root: str
    sources: tuple[Source, ...]
    known_empty: tuple[str, ...]


def check_count_floor(source: Source, found: int, last_count: int | None) -> list[Finding]:
    """Report a source that now yields fewer records than last run.

    `last_count` is state, not configuration: it comes from the counts file, never the
    registry. `None` means no count is recorded yet (first run), which passes.

    Finding codes: `source-shrunk`.
    """
    if last_count is None or found >= last_count:
        return []
    return [
        Finding(
            "source-shrunk",
            "error",
            None,
            f"source {source.name!r} yielded {found} records, fewer than the {last_count} "
            "found last run",
            source.path,
            source.name,
        )
    ]


def check_unregistered_siblings(registry: Registry, seen: Sequence[str]) -> list[Finding]:
    """Report sibling repos carrying decisions that the registry does not register.

    `seen` is the repos the `RecordSource` port found with a **top-level**
    `docs/decisions` or `docs/adr`. Top-level only is deliberate: it keeps sextant's
    `examples/*/docs/adr` fixtures out without an exclusion list.

    Registration is matched on the first segment of each source's `path` (the repo
    directory), not on `Source.name`, which is a label and may differ.

    A `known_empty` repo that appears in `seen` has acquired decisions, so its
    declaration is false and it is reported like any other. Output is sorted by name
    and each name is reported once.

    Finding codes: `unregistered-source`.
    """
    registered = {source.path.split("/")[0] for source in registry.sources}
    known_empty = set(registry.known_empty)
    findings: list[Finding] = []
    for name in sorted(set(seen) - registered):
        reason = (
            "it is listed in known_empty, which says it has none"
            if name in known_empty
            else "it is not registered"
        )
        findings.append(
            Finding(
                "unregistered-source",
                "error",
                None,
                f"repository {name!r} has decisions but {reason}",
                name,
                source=name,
            )
        )
    return findings
