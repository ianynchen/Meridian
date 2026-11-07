"""Corpus assembly and reference resolution.

Pure: takes already-validated records. Ids were resolved to `GlobalId` at validation
time; this module checks that each one exists. Output order is deterministic: records
are keyed in sorted order and findings follow record key, then field order.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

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
    refs += [("superseded_by", g) for g in record.superseded_by]
    for cite in record.cites:
        refs.append(("cites", cite.target))
        if cite.reviewed_against is not None:
            refs.append(("reviewed_against", cite.reviewed_against))
    return refs


def resolve_references(corpus: Corpus) -> list[Finding]:
    """Check that every reference of every record names a record in the corpus.

    A source is known if the corpus holds at least one record from it.

    Finding codes: `unknown-source`, `dangling-reference`.
    """
    sources = {record.id.source for record in corpus.records.values()}
    findings: list[Finding] = []
    for record in corpus.records.values():
        for field, target in _references(record):
            if target.source not in sources:
                code = "unknown-source"
                why = f"source {target.source!r} has no records in the corpus"
            elif corpus.get(target) is None:
                code = "dangling-reference"
                why = "no such record"
            else:
                continue
            findings.append(
                Finding(
                    code,
                    "error",
                    record.id,
                    f"{record.id} {field} {target}: {why}",
                    record.origin,
                )
            )
    return findings
