"""Per-record front-matter validation: one test per rule."""

from datetime import date, datetime

import pytest

from meridian.domain.decisions import (
    Actor,
    Citation,
    DecisionRecord,
    Finding,
    GlobalId,
    PartialReplacement,
    Status,
    _finalise,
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


def assert_rejected(raw: dict[str, object], *codes: str) -> None:
    record, findings = run(raw)
    assert record is None
    assert {f.code for f in findings} == set(codes)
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
        Citation(GlobalId("portolan", "0002"), (GlobalId("meridian", "DEC-0003"),)),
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


def test_null_required_scalar_is_a_finding() -> None:
    raw = valid()
    raw["title"] = None
    assert_rejected(raw, "invalid-field-type")


def test_null_optional_lists_mean_empty() -> None:
    raw = valid()
    for key in ("subjects", "supersedes", "superseded_by", "cites", "domain"):
        raw[key] = None
    record, findings = run(raw)
    assert findings == []
    assert record is not None
    assert record.cites == ()
    assert record.supersedes == ()
    assert record.subjects == ()
    assert record.domain is None


def test_iso_week_date_rejected() -> None:
    raw = valid()
    raw["date"] = "2026-W01-1"
    assert_rejected(raw, "invalid-date")


def test_datetime_is_not_a_date() -> None:
    raw = valid()
    raw["date"] = datetime(2026, 11, 6, 12, 0)
    assert_rejected(raw, "invalid-date")


def test_findings_carry_subject_when_id_parses() -> None:
    raw = valid()
    del raw["title"]
    raw["bogus"] = 1
    _, findings = run(raw)
    assert {f.code for f in findings} == {"missing-field", "unknown-field"}
    assert all(f.subject == GlobalId("meridian", "DEC-0003") for f in findings)


@pytest.mark.parametrize("bad", [7, "", "meridian:", ":DEC-1", "portolan:DEC-1"])
def test_invalid_id(bad: object) -> None:
    raw = valid()
    raw["id"] = bad
    assert_rejected(raw, "invalid-id")


def test_prefixed_own_source_id_is_accepted() -> None:
    raw = valid()
    raw["id"] = "meridian:DEC-0003"
    record, findings = run(raw)
    assert findings == []
    assert record is not None


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("cites", "DEC-1"),
        ("subjects", ["ok", 3]),
        ("subjects", "component:x"),
        ("supersedes", "DEC-1"),
        ("superseded_by", {"a": 1}),
        ("title", ""),
        ("title", 5),
        ("domain", 5),
        ("deciders", "human:yining"),
    ],
)
def test_invalid_field_type(key: str, bad: object) -> None:
    raw = valid()
    raw[key] = bad
    assert_rejected(raw, "invalid-field-type")


def test_empty_deciders_rejected() -> None:
    raw = valid()
    raw["deciders"] = []
    assert_rejected(raw, "invalid-field-type")


def test_unknown_field_inside_cites_entry() -> None:
    raw = valid()
    raw["cites"] = [{"id": "portolan:0002", "reviewd_against": "meridian:DEC-0003"}]
    assert_rejected(raw, "unknown-field")


def test_cites_entry_missing_id() -> None:
    raw = valid()
    raw["cites"] = [{"reviewed_against": "meridian:DEC-0003"}]
    assert_rejected(raw, "missing-field")


def cite_reviewed(value: object) -> tuple[DecisionRecord | None, list[Finding]]:
    raw = valid()
    raw["cites"] = [{"id": "portolan:0002", "reviewed_against": value}]
    return run(raw)


def test_reviewed_against_scalar_coerces_to_one_element_tuple() -> None:
    record, findings = cite_reviewed("meridian:DEC-0003")
    assert findings == []
    assert record is not None
    assert [c.reviewed_against for c in record.cites] == [(GlobalId("meridian", "DEC-0003"),)]


def test_reviewed_against_list_form() -> None:
    record, findings = cite_reviewed(["meridian:DEC-0003", "DEC-0004"])
    assert findings == []
    assert record is not None
    assert [c.reviewed_against for c in record.cites] == [
        (GlobalId("meridian", "DEC-0003"), GlobalId("meridian", "DEC-0004"))
    ]


def test_reviewed_against_null_and_absent_and_empty_list_mean_empty() -> None:
    for value in (None, []):
        record, findings = cite_reviewed(value)
        assert findings == []
        assert record is not None
        assert [c.reviewed_against for c in record.cites] == [()]
    raw = valid()
    raw["cites"] = [{"id": "portolan:0002"}]
    record, findings = run(raw)
    assert findings == []
    assert record is not None
    assert [c.reviewed_against for c in record.cites] == [()]


def test_reviewed_against_bad_element_rejected() -> None:
    for value in ([3], ["meridian:DEC-0003", ""], 7, {"a": 1}):
        record, findings = cite_reviewed(value)
        assert record is None
        assert {f.code for f in findings} == {"invalid-reference"}, value


def test_non_mapping_cites_entry() -> None:
    raw = valid()
    raw["cites"] = ["portolan:0002"]
    assert_rejected(raw, "invalid-reference")


def test_finalise_adds_finding_to_findingless_rejection() -> None:
    record, findings = _finalise(None, [], origin="x")
    assert record is None
    assert [(f.code, f.origin) for f in findings] == [("invalid-record", "x")]


def test_finalise_passes_valid_pair_through() -> None:
    record, _ = run(valid())
    assert record is not None
    assert _finalise(record, [], origin="x") == (record, [])


def test_integer_id_message_names_the_yaml_cause_and_the_fix() -> None:
    raw = valid()
    raw["id"] = 1
    _, findings = run(raw)
    (message,) = [f.message for f in findings if f.code == "invalid-id"]
    assert "YAML" in message
    assert "integer" in message
    assert "quote it" in message
    assert 'id: "0001"' in message


# --- whole and partial replacement (binnacle ADR 0002) ----------------------


def test_supersedes_accepts_bare_ids_and_part_mappings_together() -> None:
    raw = valid()
    raw["supersedes"] = [
        "DEC-0001",
        {"id": "DEC-0002", "part": "the retry threshold"},
        {"id": "portolan:0001", "part": "the Claim inclusion"},
    ]
    record, findings = run(raw)
    assert findings == []
    assert record is not None
    assert record.supersedes == (GlobalId("meridian", "DEC-0001"),)
    assert record.supersedes_partial == (
        PartialReplacement(GlobalId("meridian", "DEC-0002"), "the retry threshold"),
        PartialReplacement(GlobalId("portolan", "0001"), "the Claim inclusion"),
    )


def test_supersedes_with_only_bare_ids_has_no_partial_replacements() -> None:
    record, findings = run(valid())
    assert findings == []
    assert record is not None
    assert record.supersedes_partial == ()


@pytest.mark.parametrize(
    "entry",
    [
        {"id": "DEC-0002"},  # a partial claim must name its part
        {"id": "DEC-0002", "part": 7},
        {"id": "DEC-0002", "part": None},
        {"id": "DEC-0002", "part": ""},
        {"id": "DEC-0002", "part": "   "},
        {"id": "DEC-0002", "part": ["the retry threshold"]},
        {"id": "DEC-0002", "part": "x", "reviewed_against": "DEC-0003"},  # unknown key
        {"part": "the retry threshold"},  # no target
        {"id": 7, "part": "the retry threshold"},
        {"id": "", "part": "the retry threshold"},
        {},
    ],
)
def test_malformed_partial_replacement_is_one_invalid_reference(entry: dict[str, object]) -> None:
    raw = valid()
    raw["supersedes"] = [entry]
    record, findings = run(raw)
    assert record is None
    assert [f.code for f in findings] == ["invalid-reference"]


def test_each_malformed_supersedes_entry_is_reported_separately() -> None:
    raw = valid()
    raw["supersedes"] = [{"id": "DEC-0002"}, 7, {"id": "DEC-0004", "part": "ok"}]
    record, findings = run(raw)
    assert record is None
    assert [f.code for f in findings] == ["invalid-reference", "invalid-reference"]


def test_part_mapping_is_not_accepted_in_superseded_by() -> None:
    # superseded_by mirrors whole replacements only; there is no partial form.
    raw = valid()
    raw["superseded_by"] = [{"id": "DEC-0009", "part": "the retry threshold"}]
    assert_rejected(raw, "invalid-reference")


def test_part_text_is_kept_verbatim() -> None:
    raw = valid()
    raw["supersedes"] = [{"id": "DEC-0002", "part": "  the retry: threshold  "}]
    record, _ = run(raw)
    assert record is not None
    assert [p.part for p in record.supersedes_partial] == ["  the retry: threshold  "]


def test_null_supersedes_is_still_empty_in_both_forms() -> None:
    raw = valid()
    raw["supersedes"] = None
    record, findings = run(raw)
    assert findings == []
    assert record is not None
    assert (record.supersedes, record.supersedes_partial) == ((), ())


def test_a_record_cannot_partially_replace_itself() -> None:
    raw = valid()
    raw["supersedes"] = [{"id": "DEC-0003", "part": "a part of itself"}]
    record, findings = run(raw)
    assert record is None
    assert [f.code for f in findings] == ["invalid-reference"]
    assert "itself" in findings[0].message


def test_a_record_cannot_partially_replace_itself_by_qualified_id() -> None:
    raw = valid()
    raw["supersedes"] = [{"id": "meridian:DEC-0003", "part": "a part of itself"}]
    assert_rejected(raw, "invalid-reference")
