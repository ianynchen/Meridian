"""The decision-lint pipeline: composes the pure checks over a `RecordSource`.

This module never touches the filesystem: records arrive as text through the port, which
is what keeps every check test in-memory. Front matter is split and parsed here because
the port yields raw text; the `domain` layer receives only already-parsed mappings.

Pipeline: discover -> split and parse front matter -> validate -> id pattern -> count
floor -> corpus (duplicates) -> reference resolution -> graph checks -> unregistered
siblings. Every stage reports findings rather than raising, so one bad record never hides
the rest.

Finding codes added here: `no-front-matter`, `unterminated-front-matter`, `invalid-yaml`,
`front-matter-not-mapping`, `duplicate-field`, `id-pattern-mismatch`, `empty-source`.

A `RecursionError` from a pathologically nested record, or an `OSError` from the port,
is not a finding: it propagates, and the caller decides it means "could not run".
A value PyYAML cannot construct (`ValueError`/`KeyError`/`AttributeError`) is one
`invalid-yaml` finding.
Any other exception is a bug here and is deliberately not caught.

Ordering is explicit. Discovered files are sorted by origin before assembly -- the port
promises no order, and `build_corpus` keeps the *first* copy of a repeated id -- and the
final findings are sorted by (severity, code, subject). The sort is stable and every stage is
deterministic, so ties keep pipeline order.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import yaml

from meridian.application.ports import RecordSource
from meridian.application.strict_yaml import DuplicateKeyError, load_unique
from meridian.domain.checks import ALL_GRAPH_CHECKS
from meridian.domain.corpus import Corpus, build_corpus, resolve_references
from meridian.domain.decisions import DecisionRecord, Finding, validate_front_matter
from meridian.domain.registry import (
    Registry,
    Source,
    check_count_floor,
    check_unregistered_siblings,
)

_DELIMITER = "---"
_SEVERITY_RANK = {"error": 0, "review": 1}

SplitKind = Literal["ok", "missing", "unterminated"]


@dataclass(frozen=True)
class LintReport:
    """The outcome of one lint run."""

    findings: tuple[Finding, ...]
    # Record *files discovered* per source, for the count-floor update. Deliberately not
    # the number of valid records: the floor detects vanished or moved files, and counting
    # only valid records would conflate "the path broke" with "someone wrote bad front
    # matter" -- two failures that want different reactions. Bad front matter has its own
    # findings.
    counts: Mapping[str, int]

    def worst_severity(self) -> Literal["error", "review"] | None:
        """`error` if any finding is an error, else `review` if any finding, else `None`."""
        if any(f.severity == "error" for f in self.findings):
            return "error"
        return "review" if self.findings else None


@dataclass(frozen=True)
class LoadedRecord:
    """A record that entered the corpus, with where it came from and its markdown body."""

    record: DecisionRecord
    source: Source
    body: str  # text after the closing '---' line, newlines normalised to "\n"


@dataclass(frozen=True)
class LintRun:
    """The outcome of `run_lint`: the report, the corpus, and each record's body."""

    report: LintReport
    corpus: Corpus
    loaded: Mapping[str, LoadedRecord]  # keyed by str(GlobalId), same keys as corpus.records


def split_record(text: str) -> tuple[SplitKind, str, str]:
    """Split a record file into front matter and body.

    Front matter opens with a `---` line as the very first line and closes at the next
    `---` line. CRLF line endings are accepted and the body is returned with `\n` line
    ends. Returns `("ok", front_matter, body)`, `("missing", "", "")` when the file does
    not open with a delimiter, or `("unterminated", "", "")` when it opens but never
    closes. The body is `""` unless the kind is `"ok"`.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0] != _DELIMITER:
        return "missing", "", ""
    for index in range(1, len(lines)):
        if lines[index] == _DELIMITER:
            return "ok", "\n".join(lines[1:index]), "\n".join(lines[index + 1 :])
    return "unterminated", "", ""


def split_front_matter(text: str) -> tuple[SplitKind, str]:
    """Split the YAML front matter off a record file: the first two items of `split_record`."""
    kind, front, _ = split_record(text)
    return kind, front


def _parse_record(
    source: Source, origin: str, text: str
) -> tuple[DecisionRecord | None, list[Finding], str]:
    def fail(code: str, message: str) -> tuple[None, list[Finding], str]:
        return None, [Finding(code, "error", None, message, origin)], ""

    kind, front, body = split_record(text)
    if kind == "missing":
        return fail("no-front-matter", "file does not begin with a '---' front-matter block")
    if kind == "unterminated":
        return fail("unterminated-front-matter", "front matter is opened but never closed by '---'")
    try:
        raw = load_unique(front)
    except DuplicateKeyError as error:
        return fail(
            "duplicate-field",
            f"front matter repeats the field {error.key!r} in {origin}; a repeated key "
            "silently discards all but the last, so remove one",
        )
    except yaml.YAMLError as error:
        return fail("invalid-yaml", f"front matter is not valid YAML: {error}")
    except (ValueError, KeyError, AttributeError) as error:
        # PyYAML resolves `2026-13-01` to a timestamp and then fails to construct it with a
        # plain ValueError (likewise `!!int 0x`; `!!bool maybe` is a KeyError, and an
        # explicit `!!timestamp nope` an AttributeError, off an unguarded regex match).
        # One bad record is one finding; the rest of the corpus must still be checked.
        # Deliberately narrow: anything else is a bug in this tool and must propagate.
        return fail(
            "invalid-yaml",
            f"front matter has a value that cannot be constructed ({type(error).__name__}: {error})",
        )
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        return fail("front-matter-not-mapping", "front matter must be a mapping of fields")
    record, findings = validate_front_matter(raw, source=source.name, origin=origin)
    if record is not None and re.fullmatch(source.id_pattern, record.id.local) is None:
        findings.append(
            Finding(
                "id-pattern-mismatch",
                "error",
                record.id,
                f"id {record.id.local!r} does not match source {source.name!r} "
                f"pattern {source.id_pattern!r}",
                origin,
            )
        )
    return record, findings, body


def _is_unloaded_noise(finding: Finding, shrunk: set[str]) -> bool:
    """An `unloaded-source` finding about a source that also tripped `source-shrunk`.

    Compares the finding's structured `source`; message text is never read.
    """
    return finding.code == "unloaded-source" and finding.source in shrunk


def _sort_key(finding: Finding) -> tuple[int, str, str]:
    subject = "" if finding.subject is None else str(finding.subject)
    return (_SEVERITY_RANK[finding.severity], finding.code, subject)


def lint_corpus(
    registry: Registry,
    source: RecordSource,
    last_counts: Mapping[str, int] | None = None,
) -> LintReport:
    """Run every check over the records `source` yields; the report of `run_lint`."""
    return run_lint(registry, source, last_counts).report


def run_lint(
    registry: Registry,
    source: RecordSource,
    last_counts: Mapping[str, int] | None = None,
) -> LintRun:
    """Run every check over the records `source` yields for each registered source.

    `last_counts` maps source name to the last successful count (the counts file); a
    source with no entry has no floor yet. Besides the report, returns the corpus and the
    body of every record in it, so ingestion needs no second parser. For a repeated id the
    body is that of the copy the corpus kept.
    """
    last_counts = last_counts or {}
    findings: list[Finding] = []
    records: list[DecisionRecord] = []
    parsed: list[LoadedRecord] = []
    counts: dict[str, int] = {}
    shrunk: set[str] = set()  # sources already reported as quiet, so unloaded-source is noise
    known_empty = set(registry.known_empty)

    for entry in registry.sources:
        discovered = sorted(source.discover(entry), key=lambda pair: pair[0])
        counts[entry.name] = len(discovered)
        for origin, text in discovered:
            record, record_findings, body = _parse_record(entry, origin, text)
            findings += record_findings
            if record is not None:  # an id-pattern mismatch is reported but the record stays
                records.append(record)
                parsed.append(LoadedRecord(record, entry, body))
        floor = check_count_floor(entry, counts[entry.name], last_counts.get(entry.name))
        if floor:
            shrunk.add(entry.name)
            findings += floor
        elif not discovered and entry.name not in known_empty:
            # No floor yet (first run) or a floor of zero: silence would be indistinguishable
            # from "checked and clean", and a mistyped path is likeliest on a new source.
            shrunk.add(entry.name)
            findings.append(
                Finding(
                    "empty-source",
                    "review",
                    None,
                    f"source {entry.name!r} yielded no records from {entry.path!r}; check the "
                    "path, or list the repository in known_empty if it has no decisions",
                    entry.path,
                    entry.name,
                )
            )

    corpus, duplicates = build_corpus(records)
    findings += duplicates
    resolution = resolve_references(corpus, [s.name for s in registry.sources])
    findings += [f for f in resolution if not _is_unloaded_noise(f, shrunk)]
    for check in ALL_GRAPH_CHECKS:
        findings += check(corpus)
    findings += check_unregistered_siblings(registry, list(source.siblings_with_decisions()))
    report = LintReport(tuple(sorted(findings, key=_sort_key)), counts)
    loaded: dict[str, LoadedRecord] = {}
    for item in parsed:
        key = str(item.record.id)
        if corpus.records.get(key) is item.record:  # not an ignored duplicate
            loaded[key] = item
    return LintRun(report, corpus, loaded)
