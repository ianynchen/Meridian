"""The ordered ingest plan, re-run classification and post-ingestion checks (spec §5, §7).

Pure: no store, no filesystem beyond the `read_bytes` the caller passes. The runner calls
these against a real store and does no logic of its own beyond sequencing.
"""

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from binnacle_core import Decision

from meridian.application.decision_lint import LintRun
from meridian.application.ingestion import INGESTED_STATUSES, decision_uuid
from meridian.application.ingestion.mapping import MappedRecord, map_record
from meridian.domain.decisions import Finding, GlobalId

LinkKey = tuple[str, UUID, UUID, str | None]  # (kind, from_id, to_id, part)
RecordState = Literal["new", "unchanged", "moved", "drifted"]
_LINK_KINDS = frozenset({"SUPERSEDES", "PARTIALLY_SUPERSEDES"})


@dataclass(frozen=True)
class PlannedLink:
    """One supersession link to write. `part` is stripped, as Binnacle stores it."""

    kind: Literal["SUPERSEDES", "PARTIALLY_SUPERSEDES"]
    new: str  # replacer global id
    old: str  # replaced global id
    part: str | None  # None for SUPERSEDES

    def key(self) -> LinkKey:
        """The link as the store reports it: `(kind, from_id, to_id, part)`."""
        return (self.kind, decision_uuid(self.new), decision_uuid(self.old), self.part)


@dataclass(frozen=True)
class IngestPlan:
    """What one run would write, in a fixed order, and what stops it."""

    records: tuple[MappedRecord, ...]  # sorted by global_id
    links: tuple[PlannedLink, ...]  # sorted by (new, old)
    domains: tuple[str, ...]  # sorted, distinct
    findings: tuple[
        Finding, ...
    ]  # skipped-status, mapping-gap, invalid-subject, link-end-not-ingested

    def blocked(self) -> bool:
        """True when any finding other than `skipped-status` stops the write phase."""
        return any(f.code != "skipped-status" for f in self.findings)


def build_plan(run: LintRun, read_bytes: Callable[[str], bytes]) -> IngestPlan:
    """Build the plan for `run`.

    Only records whose status is in `INGESTED_STATUSES` are mapped; any other gives one
    `skipped-status` finding. A record whose mapping fails (`mapping-gap`,
    `invalid-subject`) is not in `records` but is still a valid link end: its own finding
    blocks the plan, and its links get no second one. A link whose end is not ingestable
    by status (or is not in the run) gives `link-end-not-ingested` and is not planned.

    Args:
        run: a lint run that carries each record's body.
        read_bytes: reads the bytes on disk of a record's origin (for the file hash).

    Raises:
        ValueError / OSError: from `read_bytes` (a file outside its root, or unreadable).
    """
    findings: list[Finding] = []
    records: list[MappedRecord] = []
    links: set[PlannedLink] = set()
    ingestable = {
        key for key, item in run.loaded.items() if item.record.status in INGESTED_STATUSES
    }
    for key in sorted(run.loaded):
        item = run.loaded[key]
        record = item.record
        if key not in ingestable:
            findings.append(
                Finding(
                    "skipped-status",
                    "error",
                    record.id,
                    f"{key} has status '{record.status.value}' and is not ingested",
                    record.origin,
                )
            )
            continue
        mapped, mapping_findings = map_record(item, read_bytes(record.origin))
        findings.extend(mapping_findings)
        if mapped is not None:
            records.append(mapped)
        candidates: list[tuple[Literal["SUPERSEDES", "PARTIALLY_SUPERSEDES"], GlobalId, str | None]]
        candidates = [("SUPERSEDES", target, None) for target in record.supersedes]
        candidates += [
            ("PARTIALLY_SUPERSEDES", p.target, p.part.strip()) for p in record.supersedes_partial
        ]
        for kind, target, part in candidates:
            if str(target) not in ingestable:
                findings.append(
                    Finding(
                        "link-end-not-ingested",
                        "error",
                        record.id,
                        f"{key} replaces {target}, which is not ingested in this run",
                        record.origin,
                    )
                )
            else:
                links.add(PlannedLink(kind, key, str(target), part))
    return IngestPlan(
        records=tuple(records),
        links=tuple(
            sorted(links, key=lambda link: (link.new, link.old, link.kind, link.part or ""))
        ),
        domains=tuple(sorted({r.new.domain for r in records})),
        findings=tuple(findings),
    )


def classify(mapped: MappedRecord, stored: Decision | None) -> RecordState:
    """Compare a mapped record with the row stored under its id.

    `new` when nothing is stored; `unchanged` when the file hash and path both match;
    `moved` when only the path differs; `drifted` when the hash differs or the row has no
    `file_sha256` (a row something else wrote under this id: reported, never overwritten).
    """
    if stored is None:
        return "new"
    if stored.metadata.get("file_sha256") != mapped.file_sha256:
        return "drifted"
    return "unchanged" if stored.metadata.get("path") == mapped.path else "moved"


def missing_links(
    planned: Sequence[PlannedLink], present: Collection[LinkKey]
) -> list[PlannedLink]:
    """The planned links that are not yet in the store, in plan order.

    A link is present when the store has one with the same `(kind, from_id, to_id)`,
    whatever its part: Binnacle keeps one link per triple and never changes its part, so
    writing it again would only append transitions (spec §5: links are reconciled, not
    re-fired). A part that differs is reported by `verify` (`verify-link-missing` and
    `verify-link-extra`), never written.
    """
    stored = {(kind, from_id, to_id) for kind, from_id, to_id, _part in present}
    return [link for link in planned if link.key()[:3] not in stored]


def verify(
    plan: IngestPlan,
    statuses: Mapping[UUID, str],
    links: Collection[LinkKey],
    store_counts: Mapping[str, int],
) -> list[Finding]:
    """Check the store against the plan after ingestion (§7, D10).

    Args:
        plan: what this run planned.
        statuses: stored status by decision id.
        links: every link in the store as `(kind, from_id, to_id, part)`; kinds other
            than the two supersession kinds are ignored. Parts are compared stripped.
        store_counts: the store's decision count per source.

    Returns:
        `verify-status` for a planned record whose status is wrong (`superseded` for the
        target of a whole replacement, `current` otherwise; absent counts as wrong),
        `verify-link-missing` / `verify-link-extra` for a planned link absent from the
        store or a stored supersession link that is not planned, and `verify-count` for a
        source whose stored count differs from its planned record count.
    """
    findings: list[Finding] = []
    by_uuid = {r.decision_id: r for r in plan.records}
    replaced = {link.old for link in plan.links if link.kind == "SUPERSEDES"}

    def subject_of(decision_id: UUID) -> tuple[GlobalId | None, str]:
        record = by_uuid.get(decision_id)
        if record is None:
            return None, ""
        source, _, local = record.global_id.partition(":")
        return GlobalId(source, local), record.path

    for record in plan.records:
        expected = "superseded" if record.global_id in replaced else "current"
        actual = statuses.get(record.decision_id)
        if actual != expected:
            subject, path = subject_of(record.decision_id)
            findings.append(
                Finding(
                    "verify-status",
                    "error",
                    subject,
                    f"{record.global_id} should be '{expected}' in the store, found {actual!r}",
                    path,
                )
            )
    stored = {
        (kind, from_id, to_id, part.strip() if part is not None else None)
        for kind, from_id, to_id, part in links
        if kind in _LINK_KINDS
    }
    planned_keys = {link.key() for link in plan.links}
    for link in plan.links:
        if link.key() not in stored:
            subject, path = subject_of(decision_uuid(link.new))
            findings.append(
                Finding(
                    "verify-link-missing",
                    "error",
                    subject,
                    f"{link.kind} link {link.new} -> {link.old} is not in the store",
                    path,
                )
            )

    def name_of(decision_id: UUID) -> str:
        record = by_uuid.get(decision_id)
        return str(decision_id) if record is None else record.global_id

    for kind, from_id, to_id, part in sorted(stored - planned_keys, key=str):
        # `links` comes from the history of planned ids, so one end at least is planned.
        subject, path = subject_of(from_id if from_id in by_uuid else to_id)
        findings.append(
            Finding(
                "verify-link-extra",
                "error",
                subject,
                f"the store has a {kind} link {name_of(from_id)} -> {name_of(to_id)}"
                + (f" ({part})" if part else "")
                + " that this run did not plan",
                path,
            )
        )
    planned_counts = Counter(r.global_id.partition(":")[0] for r in plan.records)
    for source in sorted(planned_counts):
        if store_counts.get(source, 0) != planned_counts[source]:
            findings.append(
                Finding(
                    "verify-count",
                    "error",
                    None,
                    f"source {source!r} has {store_counts.get(source, 0)} decisions in the store "
                    f"but this run planned {planned_counts[source]}",
                    source,
                    source=source,
                )
            )
    return findings
