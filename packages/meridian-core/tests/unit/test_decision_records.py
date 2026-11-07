"""Per-record front-matter validation: one test per rule."""

from datetime import date

import pytest

from meridian.domain.decisions import (
    Actor,
    Citation,
    DecisionRecord,
    Finding,
    GlobalId,
    Status,
    validate_front_matter,
)


def valid() -> dict[str, object]:
    return {
        "id": "DEC-0003",
        "title": "A decision",
        "status": "accepted",
        "date": "2026-11-06",
        "deciders": ["human:yining"],
        "domain": "architecture",
        "subjects": ["component:binnacle"],
        "supersedes": ["DEC-0001"],
        "superseded_by": [],
        "cites": [{"id": "portolan:0002", "reviewed_against": "meridian:DEC-0003"}],
    }


def run(raw: dict[str, object]) -> tuple[DecisionRecord | None, list[Finding]]:
    return validate_front_matter(raw, source="meridian", origin="DEC-0003.md")


def assert_rejected(raw: dict[str, object], code: str) -> None:
    record, findings = run(raw)
    assert record is None
    assert code in {f.code for f in findings}
    assert all(f.origin == "DEC-0003.md" for f in findings)


def test_valid_record_round_trips() -> None:
    record, findings = run(valid())
    assert findings == []
    assert record is not None
    assert record.id == GlobalId("meridian", "DEC-0003")
    assert record.status is Status.ACCEPTED
    assert record.date == date(2026, 11, 6)
    assert record.deciders == (Actor("human", "yining"),)
    assert record.supersedes == (GlobalId("meridian", "DEC-0001"),)
    assert record.cites == (
        Citation(GlobalId("portolan", "0002"), GlobalId("meridian", "DEC-0003")),
    )


def test_yaml_native_date_is_accepted() -> None:
    raw = valid()
    raw["date"] = date(2026, 11, 6)
    record, findings = run(raw)
    assert findings == []
    assert record is not None


def test_optional_fields_may_be_absent() -> None:
    raw = {k: v for k, v in valid().items() if k in {"id", "title", "status", "date", "deciders"}}
    record, findings = run(raw)
    assert findings == []
    assert record is not None
    assert record.domain is None
    assert record.cites == ()


@pytest.mark.parametrize("field", ["id", "title", "status", "date", "deciders"])
def test_missing_required_field(field: str) -> None:
    raw = valid()
    del raw[field]
    assert_rejected(raw, "missing-field")


def test_unknown_top_level_key_catches_misspelling() -> None:
    raw = valid()
    raw["supercedes"] = ["DEC-0001"]
    assert_rejected(raw, "unknown-field")


def test_status_outside_the_set() -> None:
    raw = valid()
    raw["status"] = "approved"
    assert_rejected(raw, "invalid-status")


@pytest.mark.parametrize("bad", ["06/11/2026", "2026-13-01", "20261106", 20261106])
def test_non_iso_date(bad: object) -> None:
    raw = valid()
    raw["date"] = bad
    assert_rejected(raw, "invalid-date")


def test_decider_not_kind_colon_id() -> None:
    raw = valid()
    raw["deciders"] = ["yining"]
    assert_rejected(raw, "invalid-decider")


def test_decider_with_unknown_kind() -> None:
    raw = valid()
    raw["deciders"] = ["robot:r2"]
    assert_rejected(raw, "unknown-decider-kind")


@pytest.mark.parametrize("key", ["supersedes", "superseded_by"])
def test_reference_list_with_non_string(key: str) -> None:
    raw = valid()
    raw[key] = ["DEC-0001", 7]
    assert_rejected(raw, "invalid-reference")


def test_cites_entry_with_non_string_id() -> None:
    raw = valid()
    raw["cites"] = [{"id": 7}]
    assert_rejected(raw, "invalid-reference")


def test_all_problems_reported_together() -> None:
    raw = valid()
    raw["status"] = "nope"
    raw["date"] = "x"
    _, findings = run(raw)
    assert {f.code for f in findings} == {"invalid-status", "invalid-date"}


def test_bad_input_never_raises() -> None:
    record, findings = run({"id": 5, "title": [], "status": {}, "date": None, "deciders": 3})
    assert record is None
    assert findings


def test_global_id_parse() -> None:
    assert str(GlobalId.parse("DEC-1", default_source="m")) == "m:DEC-1"
    assert GlobalId.parse("p:0002", default_source="m") == GlobalId("p", "0002")
    with pytest.raises(ValueError, match="Invalid decision id"):
        GlobalId.parse("p:", default_source="m")


def test_actor_round_trip_splits_on_first_colon() -> None:
    actor = Actor.from_str("agent:meridian/s1:x")
    assert actor == Actor("agent", "meridian/s1:x")
    assert actor.as_str() == "agent:meridian/s1:x"
