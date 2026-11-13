"""Mapping one loaded record to a `NewDecision` (spec §3, §4).

Every rule here protects the store's content: a gap or a malformed subject yields no
record at all, so nothing half-mapped can be written.
"""

import hashlib
from datetime import UTC, date, datetime
from uuid import uuid5

from binnacle_core import Ref

from meridian.application.decision_lint import LoadedRecord
from meridian.application.ingestion import NAMESPACE, decision_uuid
from meridian.application.ingestion.mapping import map_record
from meridian.domain.decisions import Actor, Citation, DecisionRecord, GlobalId, Status
from meridian.domain.registry import Source

FULL_BODY = "## Scenario\nS\n\n## Outcome\nO\n\n## Reasoning\nR\n"


def loaded(
    body: str = FULL_BODY,
    *,
    domain: str | None = "governance",
    subjects: tuple[str, ...] = (),
    cites: tuple[Citation, ...] = (),
    status: Status = Status.ACCEPTED,
) -> LoadedRecord:
    record = DecisionRecord(
        id=GlobalId("meridian", "DEC-0001"),
        title="A title",
        status=status,
        date=date(2026, 11, 6),
        deciders=(Actor("human", "yining"),),
        domain=domain,
        subjects=subjects,
        supersedes=(),
        superseded_by=(),
        cites=cites,
        origin="meridian/docs/decisions/DEC-0001-x.md",
    )
    return LoadedRecord(record, Source("meridian", "meridian/docs/decisions", r"DEC-\d{4}"), body)


def mapped(**kwargs):  # type: ignore[no-untyped-def]
    result, findings = map_record(loaded(**kwargs), b"bytes")
    assert findings == []
    assert result is not None
    return result


def test_uuid_is_stable() -> None:
    assert decision_uuid("meridian:DEC-0001") == uuid5(NAMESPACE, "meridian:DEC-0001")
    assert decision_uuid("meridian:DEC-0001") != decision_uuid("portolan:0001")


def test_missing_reasoning_is_a_gap_not_an_empty_string() -> None:
    result, findings = map_record(loaded("## Scenario\nS\n\n## Outcome\nO\n"), b"")
    assert result is None
    assert [f.code for f in findings] == ["mapping-gap"]
    assert "reasoning" in findings[0].message
    assert findings[0].severity == "error"
    assert findings[0].subject == GlobalId("meridian", "DEC-0001")


def test_three_missing_fields_give_three_findings() -> None:
    result, findings = map_record(loaded("just prose\n"), b"")
    assert result is None
    assert [f.code for f in findings] == ["mapping-gap"] * 3


def test_absent_domain_defaults_and_is_flagged() -> None:
    result = mapped(domain=None)
    assert result.new.domain == "architecture"
    assert result.domain_defaulted is True
    assert result.new.metadata["domain_defaulted"] is True


def test_present_domain_is_not_flagged() -> None:
    result = mapped()
    assert result.new.domain == "governance"
    assert result.domain_defaulted is False
    assert "domain_defaulted" not in result.new.metadata


def test_dates_are_the_record_date_utc() -> None:
    new = mapped().new
    expected = datetime(2026, 11, 6, tzinfo=UTC)
    assert new.decided_at == expected
    assert new.valid_from == expected


def test_status_is_metadata_only() -> None:
    result = mapped(status=Status.SUPERSEDED)
    assert result.new.metadata["status"] == "superseded"
    assert result.new.valid_until is None


def test_subjects_and_cites_become_refs() -> None:
    cite = Citation(GlobalId("portolan", "0003"), ())
    result = mapped(subjects=("component:meridian-core", "url:https://x.test/a"), cites=(cite,))
    assert result.new.refs == [
        Ref(role="subject", kind="component", identifier="meridian-core"),
        Ref(role="subject", kind="url", identifier="https://x.test/a"),
        Ref(role="evidence", kind="decision", identifier="portolan:0003"),
    ]


def test_subject_without_a_colon_is_a_finding_and_no_record() -> None:
    result, findings = map_record(loaded(subjects=("meridian-core",)), b"")
    assert result is None
    assert [f.code for f in findings] == ["invalid-subject"]
    assert "meridian-core" in findings[0].message


def test_subject_with_an_empty_part_is_a_finding() -> None:
    result, findings = map_record(loaded(subjects=(":x", "kind:")), b"")
    assert result is None
    assert [f.code for f in findings] == ["invalid-subject"] * 2


def test_reviewed_against_is_kept() -> None:
    cite = Citation(GlobalId("portolan", "0003"), (GlobalId("meridian", "DEC-0009"),))
    assert mapped(cites=(cite,)).new.metadata["reviewed_against"] == {
        "portolan:0003": ["meridian:DEC-0009"]
    }


def test_reviewed_against_is_empty_without_cites() -> None:
    assert mapped().new.metadata["reviewed_against"] == {}


def test_options_section_is_kept_as_text() -> None:
    result = mapped(body=FULL_BODY + "\n## Options considered\nX or Y\n")
    assert result.new.options_considered == []
    assert result.new.metadata["options_considered_markdown"] == "X or Y"


def test_consequences_and_revisit_trigger_are_mapped() -> None:
    result = mapped(body=FULL_BODY + "\n## Consequences\nC\n\n## Revisit when\nV\n")
    assert result.new.consequences == "C"
    assert result.new.metadata["revisit_trigger"] == "V"


def test_optional_keys_are_absent_when_not_applicable() -> None:
    new = mapped().new
    assert new.consequences is None
    assert "revisit_trigger" not in new.metadata
    assert "options_considered_markdown" not in new.metadata


def test_body_markdown_is_the_whole_body() -> None:
    assert mapped().new.metadata["body_markdown"] == FULL_BODY


def test_metadata_identity_fields() -> None:
    metadata = mapped().new.metadata
    assert metadata["global_id"] == "meridian:DEC-0001"
    assert metadata["id"] == "DEC-0001"
    assert metadata["title"] == "A title"
    assert metadata["deciders"] == ["human:yining"]
    assert metadata["subjects"] == []


BASE_KEYS = {
    "global_id",
    "path",
    "file_sha256",
    "id",
    "title",
    "status",
    "deciders",
    "subjects",
    "reviewed_against",
    "body_markdown",
}


def test_metadata_has_exactly_the_ten_base_keys() -> None:
    # Stored content is permanent from the first ingest: a key added or dropped later
    # cannot be written back to records already in the store.
    assert set(mapped().new.metadata) == BASE_KEYS


def test_metadata_with_every_optional_key() -> None:
    body = FULL_BODY + "\n## Options considered\nX or Y\n\n## Revisit when\nV\n"
    metadata = mapped(body=body, domain=None).new.metadata
    assert set(metadata) == BASE_KEYS | {
        "domain_defaulted",
        "revisit_trigger",
        "options_considered_markdown",
    }


def test_path_drops_the_repository_segment() -> None:
    result = mapped()
    assert result.path == "docs/decisions/DEC-0001-x.md"
    assert result.new.metadata["path"] == result.path


def test_hash_is_of_the_bytes() -> None:
    result, _ = map_record(loaded(), b"\xef\xbb\xbfraw\r\nbytes")
    assert result is not None
    assert result.file_sha256 == hashlib.sha256(b"\xef\xbb\xbfraw\r\nbytes").hexdigest()
    assert result.new.metadata["file_sha256"] == result.file_sha256


def test_supersedes_is_left_empty() -> None:
    new = mapped().new
    assert new.supersedes == []
    assert new.supplements == []


def test_source_and_ids() -> None:
    result = mapped()
    assert result.new.source == "meridian"
    assert result.decision_id == decision_uuid("meridian:DEC-0001")
    assert result.new.decision_id == result.decision_id
    assert result.global_id == "meridian:DEC-0001"
