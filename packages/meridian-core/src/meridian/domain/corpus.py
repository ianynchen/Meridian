"""Corpus assembly and reference resolution.

Pure: takes already-validated records. Ids were resolved to `GlobalId` at validation
time; this module checks that each one exists. Output order is deterministic: records
are keyed in sorted order and findings follow record key, then field order.

Reference targets fall into three classes, by the registry's source set and by which
sources actually contributed records:

* source not registered           -> `unknown-source` (error): the name is wrong.
* registered, no records loaded   -> `unloaded-source` (review): unverifiable.
* registered, records loaded      -> `dangling-reference` (error) if the id is absent.

A registered source with no loaded records (a subset load, or sextant and waypoint,
which carry none of their own) cannot tell us whether an id exists. Reporting
`dangling-reference` would assert "this is broken" with no evidence -- a false positive
that trains operators to ignore the code. Suppressing it would be a silent miss: a typo
in a reference into such a source would pass. A distinct `review` finding avoids both:
it makes no claim about breakage, and it still fails the run until a human looks.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from meridian.domain.decisions import DecisionRecord, Finding, GlobalId


@dataclass(frozen=True)
class Corpus:
    """Validated records keyed by `str(GlobalId)`, in sorted key order."""

    records: Mapping[str, DecisionRecord]

    def get(self, gid: GlobalId) -> DecisionRecord | None:
        """Return the record for `gid`, or `None`."""
        return self.records.get(str(gid))


def build_corpus(records: Sequence[DecisionRecord]) -> tuple[Corpus, list[Finding]]:
    """Assemble a corpus. A repeated global id keeps the first and reports the rest.

    Finding codes: `duplicate-id`.
    """
    kept: dict[str, DecisionRecord] = {}
    findings: list[Finding] = []
    for record in records:
        key = str(record.id)
        if key in kept:
            findings.append(
                Finding(
                    "duplicate-id",
                    "error",
                    record.id,
                    f"{key} is already defined in {kept[key].origin}; this copy is ignored",
                    record.origin,
                )
            )
        else:
            kept[key] = record
    return Corpus(dict(sorted(kept.items()))), findings


def _references(record: DecisionRecord) -> list[tuple[str, GlobalId]]:
    refs = [("supersedes", g) for g in record.supersedes]
    refs += [("supersedes", p.target) for p in record.supersedes_partial]
    refs += [("superseded_by", g) for g in record.superseded_by]
    for cite in record.cites:
        refs.append(("cites", cite.target))
        refs += [("reviewed_against", g) for g in cite.reviewed_against]
    return refs


def resolve_references(corpus: Corpus, registered_sources: Collection[str]) -> list[Finding]:
    """Check that every reference of every record names a record in the corpus.

    `registered_sources` is the registry's source names. A source is known if it is
    registered, whether or not any of its records were loaded.

    Finding codes: `unknown-source`, `unloaded-source`, `dangling-reference`.
    """
    registered = set(registered_sources)
    loaded = {record.id.source for record in corpus.records.values()}
    findings: list[Finding] = []
    for record in corpus.records.values():
        for field, target in _references(record):
            severity: Literal["error", "review"] = "error"
            if target.source not in registered:
                code = "unknown-source"
                why = f"source {target.source!r} is not in the registry"
            elif target.source not in loaded:
                code = "unloaded-source"
                severity = "review"
                why = f"source {target.source!r} is registered but no records were loaded"
            elif corpus.get(target) is None:
                code = "dangling-reference"
                why = "no such record"
            else:
                continue
            findings.append(
                Finding(
                    code,
                    severity,
                    record.id,
                    f"{record.id} {field} {target}: {why}",
                    record.origin,
                    target.source,
                )
            )
    return findings
