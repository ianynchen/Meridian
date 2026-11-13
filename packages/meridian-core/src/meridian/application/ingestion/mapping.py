"""Map one loaded decision record to a `binnacle_core.NewDecision` (spec §3, §4)."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from binnacle_core import NewDecision, Ref

from meridian.application.decision_lint import LoadedRecord
from meridian.application.ingestion import DEFAULT_DOMAIN, decision_uuid
from meridian.application.ingestion.sections import (
    FIELD_HEADINGS,
    REQUIRED_FIELDS,
    field_text,
    split_sections,
)
from meridian.domain.decisions import Finding


@dataclass(frozen=True)
class MappedRecord:
    """A record ready to write: the decision, and what the plan and the CLI report about it."""

    global_id: str
    decision_id: UUID
    new: NewDecision
    file_sha256: str  # SHA-256 of the file bytes on disk, for drift detection
    path: str  # repository-relative
    domain_defaulted: bool  # the file named no domain, so DEFAULT_DOMAIN was used


def map_record(
    loaded: LoadedRecord, file_bytes: bytes
) -> tuple[MappedRecord | None, list[Finding]]:
    """Map `loaded` to a `NewDecision`, or report why it cannot be.

    Args:
        loaded: the record, its source and its body.
        file_bytes: the file as read from disk; only its hash is used.

    Returns:
        `(mapped, [])` when the record maps, else `(None, findings)`: one `mapping-gap`
        per missing required section and one `invalid-subject` per subject that is not
        `kind:identifier`. Never raises on record content.
    """
    record = loaded.record
    sections = split_sections(loaded.body)
    findings: list[Finding] = []
    texts: dict[str, str] = {}
    for field in REQUIRED_FIELDS:
        text = field_text(sections, field)
        if text is None:
            accepted = ", ".join(f"'{h}'" for h in FIELD_HEADINGS[field])
            findings.append(
                Finding(
                    "mapping-gap",
                    "error",
                    record.id,
                    f"{record.id} has no '{field}' section; accepted headings: {accepted}",
                    record.origin,
                )
            )
        else:
            texts[field] = text
    subject_refs: list[Ref] = []
    for subject in record.subjects:
        kind, _, identifier = subject.partition(":")
        if not kind or not identifier:
            findings.append(
                Finding(
                    "invalid-subject",
                    "error",
                    record.id,
                    f"subject {subject!r} of {record.id} is not 'kind:identifier'",
                    record.origin,
                )
            )
        else:
            subject_refs.append(Ref(role="subject", kind=kind, identifier=identifier))
    if findings:
        return None, findings

    global_id = str(record.id)
    decision_id = decision_uuid(global_id)
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()
    path = record.origin.partition("/")[2]
    decided = datetime(record.date.year, record.date.month, record.date.day, tzinfo=UTC)
    domain_defaulted = record.domain is None
    metadata: dict[str, object] = {
        "global_id": global_id,
        "path": path,
        "file_sha256": file_sha256,
        "id": record.id.local,
        "title": record.title,
        "status": record.status.value,
        "deciders": [actor.as_str() for actor in record.deciders],
        "subjects": list(record.subjects),
        "reviewed_against": {
            str(cite.target): [str(item) for item in cite.reviewed_against] for cite in record.cites
        },
        "body_markdown": loaded.body,
    }
    if domain_defaulted:
        metadata["domain_defaulted"] = True
    revisit = field_text(sections, "revisit_trigger")
    if revisit is not None:
        metadata["revisit_trigger"] = revisit
    options = field_text(sections, "options_considered")
    if options is not None:
        metadata["options_considered_markdown"] = options
    new = NewDecision(
        decision_id=decision_id,
        source=loaded.source.name,
        domain=record.domain or DEFAULT_DOMAIN,
        scenario=texts["scenario"],
        outcome=texts["outcome"],
        reasoning=texts["reasoning"],
        consequences=field_text(sections, "consequences"),
        options_considered=[],
        decided_at=decided,
        valid_from=decided,
        supersedes=[],
        supplements=[],
        refs=subject_refs
        + [Ref(role="evidence", kind="decision", identifier=str(c.target)) for c in record.cites],
        metadata=metadata,
    )
    return (
        MappedRecord(global_id, decision_id, new, file_sha256, path, domain_defaulted),
        [],
    )
