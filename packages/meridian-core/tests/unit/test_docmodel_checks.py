"""`check_document` and `describe_checks` over the synthetic declaration.

`saga()` and `ballad()` build valid documents; each test changes one thing and
asserts the exact finding tuples. A malformed value is a finding, never a
crash (FR-1.15).
"""

from typing import Any

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import (
    check_document,
    describe_checks,
    load_declaration,
    parse_declaration,
)
from meridian.domain.docmodel import (
    DocFinding,
    DocumentContent,
    ReviewItem,
    UnknownDocumentType,
)

D = parse_declaration(SYNTHETIC)

HERO1 = {"id": "HERO-AB-001", "name": "Ash"}
HERO2 = {"id": "HERO-AB-002", "name": "Brook"}
DEED1 = {
    "id": "DEED-AB-001.1",
    "hero": "HERO-AB-001",
    "proof": {"shape": "ritual", "omen": "a comet", "rite": "a vigil"},
}
DEED2 = {
    "id": "DEED-AB-002.1",
    "hero": "HERO-AB-002",
    "proof": {"shape": "tally", "count": "three"},
}


def saga(**overrides: Any) -> DocumentContent:
    """A valid saga; keyword overrides change one thing each."""
    hero1 = {**HERO1, **overrides.pop("hero_extra", {})}
    deed1 = {**DEED1, **overrides.pop("deed_one_extra", {})}
    deed2 = dict(DEED2)
    if "deed_two_hero" in overrides:
        deed2["hero"] = overrides.pop("deed_two_hero")
    fellowship = {"leader": "HERO-AB-001", "members": overrides.pop("members", ["HERO-AB-002"])}
    riddle_rating = overrides.pop("riddle_rating", "halt")
    review = overrides.pop(
        "review",
        [
            ReviewItem(
                kind="hunch",
                rating=riddle_rating,
                section="riddles",
                item="#1",
                note="the weight is guessed",
            )
        ],
    )
    content: dict[str, Any] = {
        "document_type": "saga",
        "prefix": "AB",
        "narrative": {"preface": ({"markdown": "Why the tale is told."},)},
        "structured": {
            "heroes": [hero1, HERO2],
            "deeds": [deed1, deed2],
            "fellowships": [fellowship],
            "riddles": [{"riddle": "Who sings?", "weight": "HEAVY"}],
        },
        "review_items": review,
    }
    for key in ("heroes", "deeds", "fellowships", "riddles"):
        if key in overrides:
            content["structured"][key] = overrides.pop(key)
    content.update(overrides)
    return DocumentContent(**content)


def ballad(**overrides: Any) -> DocumentContent:
    origin = {"hero": overrides.pop("hero", "HERO-XY-001"), **overrides.pop("origin_extra", {})}
    content: dict[str, Any] = {
        "document_type": "ballad",
        "prefix": "AB",
        "narrative": {},
        "structured": {
            "origin": [origin],
            "verses": [{"id": "VERSE-AB-001", "line": "A line."}],
        },
    }
    for key in ("origin", "verses"):
        if key in overrides:
            content["structured"][key] = overrides.pop(key)
    content.update(overrides)
    return DocumentContent(**content)


def tuples(findings: list[DocFinding]) -> list[tuple[str, str | None, str | None, str | None]]:
    return [(f.code, f.section, f.item, f.field) for f in findings]


def test_a_valid_document_has_no_findings() -> None:
    assert check_document(D, saga()) == []
    assert check_document(D, ballad()) == []


def test_wrong_value_types_are_findings_not_crashes() -> None:  # Review Focus 1
    for bad in (7, None, ["x"], {"a": 1}):
        codes = [
            f.code for f in check_document(D, saga(heroes=[{"id": "HERO-AB-001", "name": bad}]))
        ]
        assert "field-type" in codes or "field-missing" in codes
    findings = check_document(D, saga(heroes=["not a mapping"]))
    assert tuples(findings)[0] == ("item-malformed", "heroes", "#1", None)


def test_whitespace_only_is_missing() -> None:  # Review Focus 3
    findings = check_document(D, saga(heroes=[{"id": "HERO-AB-001", "name": "  \n"}, HERO2]))
    assert ("field-missing", "heroes", "HERO-AB-001", "name") in tuples(findings)


def test_parent_reference_is_checked_for_shape_only() -> None:  # Review Focus 4
    assert check_document(D, ballad(hero="HERO-ZZ-999")) == []
    assert tuples(check_document(D, ballad(hero="HERO-1"))) == [
        ("ref-malformed", "origin", "#1", "hero")
    ]


def test_a_bad_prefix_stops_id_checks() -> None:  # Review Focus 5
    assert [f.code for f in check_document(D, saga(prefix="A.B"))] == ["prefix-malformed"]


def test_unknown_type_raises() -> None:
    with pytest.raises(UnknownDocumentType):
        check_document(D, saga(document_type="epic"))


def test_section_unknown() -> None:
    content = saga().model_copy(
        update={"narrative": {"preface": (), "foreword": ({"markdown": "x"},)}}
    )
    findings = check_document(D, content)
    assert ("section-unknown", "foreword", None, None) in tuples(findings)
    assert ("section-missing", "preface", None, None) in tuples(findings)


def test_section_missing_structured() -> None:
    assert ("section-missing", "heroes", None, None) in tuples(check_document(D, saga(heroes=[])))


def test_record_count() -> None:
    two = [{"hero": "HERO-XY-001"}, {"hero": "HERO-XY-002"}]
    assert ("record-count", "origin", None, None) in tuples(check_document(D, ballad(origin=two)))


def test_field_unknown() -> None:
    findings = check_document(D, saga(hero_extra={"nickname": "x"}))
    assert tuples(findings) == [("field-unknown", "heroes", "HERO-AB-001", "nickname")]


def test_block_id_is_always_allowed() -> None:  # R2
    assert check_document(D, saga(hero_extra={"block_id": "b-1"})) == []


def test_tag_invalid() -> None:
    findings = check_document(D, saga(riddles=[{"riddle": "?", "weight": "MEDIUM"}]))
    assert tuples(findings) == [("tag-invalid", "riddles", "#1", "weight")]


def test_mention_malformed() -> None:
    findings = check_document(D, ballad(origin_extra={"place": "Not A Mention"}))
    assert tuples(findings) == [("mention-malformed", "origin", "#1", "place")]


def test_id_missing_and_malformed() -> None:
    assert tuples(check_document(D, ballad(verses=[{"line": "x"}]))) == [
        ("id-missing", "verses", "#1", "id")
    ]
    assert tuples(check_document(D, ballad(verses=[{"id": "VERSE-XY-001", "line": "x"}]))) == [
        ("id-malformed", "verses", "#1", "id")
    ]


def test_id_duplicate() -> None:
    findings = check_document(D, saga(heroes=[HERO1, {"id": "HERO-AB-001", "name": "Dup"}]))
    assert ("id-duplicate", "heroes", "HERO-AB-001", "id") in tuples(findings)


def test_ref_unresolved() -> None:
    findings = check_document(
        D, saga(fellowships=[{"leader": "HERO-AB-009", "members": ["HERO-AB-002"]}])
    )
    assert tuples(findings) == [("ref-unresolved", "fellowships", "#1", "leader")]


def test_ref_self() -> None:  # R5
    with_rival = SYNTHETIC.replace(
        "- {name: epithets, type: text, required: false, many: true}",
        "- {name: epithets, type: text, required: false, many: true}\n"
        "            - {name: rival, type: ref, to: heroes, required: false}",
    )
    d2 = parse_declaration(with_rival)
    findings = check_document(d2, saga(hero_extra={"rival": "HERO-AB-001"}))
    assert tuples(findings) == [("ref-self", "heroes", "HERO-AB-001", "rival")]


def test_stem_mismatch() -> None:  # R5
    findings = check_document(D, saga(deed_two_hero="HERO-AB-001"))
    assert ("ref-stem-mismatch", "deeds", "DEED-AB-002.1", "hero") in tuples(findings)
    assert ("ref-uncovered", "heroes", "HERO-AB-002", None) in tuples(findings)


def test_duplicate_and_overlapping_refs() -> None:  # R6
    overlap = check_document(D, saga(members=["HERO-AB-001"]))
    assert ("ref-overlap", "fellowships", "#1", "members") in tuples(overlap)
    duplicate = check_document(D, saga(members=["HERO-AB-002", "HERO-AB-002"]))
    assert ("ref-duplicate", "fellowships", "#1", "members") in tuples(duplicate)


def test_ref_uncovered() -> None:
    findings = check_document(D, saga(deeds=[DEED1]))
    assert tuples(findings) == [("ref-uncovered", "heroes", "HERO-AB-002", None)]


def test_shape_unknown_and_field_missing_and_type() -> None:
    augury = check_document(D, saga(deed_one_extra={"proof": {"shape": "augury"}}))
    assert ("shape-unknown", "deeds", "DEED-AB-001.1", "proof") in tuples(augury)
    blank = check_document(
        D, saga(deed_one_extra={"proof": {"shape": "ritual", "omen": "a comet", "rite": "  "}})
    )
    assert tuples(blank) == [("shape-field-missing", "deeds", "DEED-AB-001.1", "rite")]
    flat = check_document(D, saga(deed_one_extra={"proof": "ritual"}))
    assert tuples(flat) == [("field-type", "deeds", "DEED-AB-001.1", "proof")]


def test_undeclared_keys_inside_a_shape_are_flagged() -> None:
    """A shape mapping carries its shape's fields and nothing else: an extra key would be
    stored unchecked (and a mixed-key one crashes the content hash)."""
    proof = {"shape": "ritual", "omen": "a comet", "rite": "a vigil", "curse": {1: "a", "b": 2}}
    findings = check_document(D, saga(deed_one_extra={"proof": proof}))
    assert tuples(findings) == [("field-unknown", "deeds", "DEED-AB-001.1", "curse")]


def test_review_item_checks() -> None:  # R2
    def one(
        kind: str = "hunch", rating: str = "halt", section: str = "riddles"
    ) -> list[ReviewItem]:
        return [ReviewItem(kind=kind, rating=rating, section=section, item="#1", note="?")]

    assert [f.code for f in check_document(D, saga(review=one(kind="guess")))] == [
        "review-kind-unknown"
    ]
    assert [f.code for f in check_document(D, saga(review=one(rating="maybe")))] == [
        "review-rating-unknown"
    ]
    unresolved = [ReviewItem(kind="hunch", rating="halt", section="omens", note="?")]
    assert [f.code for f in check_document(D, saga(review=unresolved))] == [
        "review-anchor-unresolved"
    ]
    # the riddle's weight is HEAVY, so the forced rule demands halt:
    findings = check_document(D, saga(riddle_rating="note"))
    assert tuples(findings) == [("rating-forced", "riddles", "#1", "rating")]


def test_non_ascii_digits_are_malformed_ids() -> None:  # review fix 1
    findings = check_document(
        D, saga(heroes=[{"id": "HERO-AB-\uff10\uff10\uff11", "name": "Wide"}, HERO2])
    )
    assert ("id-malformed", "heroes", "#1", "id") in tuples(findings)


def test_a_section_anchor_does_not_dodge_a_forced_rating() -> None:  # review fix 2
    dodge = [ReviewItem(kind="hunch", rating="note", section="riddles", item=None, note="?")]
    assert ("rating-forced", "riddles", None, "rating") in tuples(
        check_document(D, saga(review=dodge))
    )


def test_an_id_in_the_wrong_section_names_its_section() -> None:
    review = [
        ReviewItem(kind="hunch", rating="halt", section="deeds", item="HERO-AB-001", note="?")
    ]
    (finding,) = [f for f in check_document(D, saga(review=review)) if f.item == "HERO-AB-001"]
    assert finding.code == "review-anchor-unresolved"
    assert finding.message.endswith("; HERO-AB-001 is in heroes")
    unknown = [
        ReviewItem(kind="hunch", rating="halt", section="deeds", item="HERO-AB-009", note="?")
    ]
    (finding,) = [f for f in check_document(D, saga(review=unknown)) if f.item == "HERO-AB-009"]
    assert finding.message == "deeds has no item HERO-AB-009"
    nowhere = [ReviewItem(kind="hunch", rating="halt", section="nowhere", item=None, note="?")]
    (finding,) = [f for f in check_document(D, saga(review=nowhere)) if f.section == "nowhere"]
    assert finding.code == "review-anchor-unresolved"
    assert finding.message == "nowhere is not a section of this document"
    prose = [ReviewItem(kind="hunch", rating="halt", section="preface", item="#1", note="?")]
    (finding,) = [f for f in check_document(D, saga(review=prose)) if f.section == "preface"]
    assert finding.message == "preface holds no items; give item null to anchor on it"


def test_a_malformed_mention_states_the_form() -> None:
    (finding,) = check_document(D, ballad(origin_extra={"place": "#Search-API"}))
    assert finding.message == (
        "'#Search-API' is not a #mention: # then a lowercase letter or digit, then lowercase "
        "letters, digits and hyphens, such as #search-api"
    )


def test_anchor_index_form_is_strict() -> None:  # review fix 8
    for item_ref in ("# 1", "#+1", "#1_0", "#0", "#"):
        review = [
            ReviewItem(kind="hunch", rating="halt", section="riddles", item=item_ref, note="?")
        ]
        codes = [f.code for f in check_document(D, saga(review=review))]
        assert "review-anchor-unresolved" in codes, item_ref


def test_block_id_must_be_a_string() -> None:  # review fix 11
    findings = check_document(D, saga(hero_extra={"block_id": 42}))
    assert tuples(findings) == [("field-type", "heroes", "HERO-AB-001", "block_id")]


def test_checks_allow_authored_by_and_type_check_it() -> None:
    assert check_document(D, saga(hero_extra={"authored_by": "agent:x"})) == []
    findings = check_document(D, saga(hero_extra={"authored_by": 7}))
    assert tuples(findings) == [("field-type", "heroes", "HERO-AB-001", "authored_by")]


def test_duplicate_ids_report_uncovered_once() -> None:  # review fix 12
    findings = check_document(
        D,
        saga(
            heroes=[HERO1, {"id": "HERO-AB-001", "name": "Dup"}],
            deeds=[],
            fellowships=[],
        ),
    )
    uncovered = [f for f in findings if f.code == "ref-uncovered"]
    assert len(uncovered) == 1


def test_an_added_required_field_adds_a_check_and_a_finding() -> None:  # the spec's "done" line
    d2 = parse_declaration(
        SYNTHETIC.replace(
            "- {name: name, type: text, required: true}",
            "- {name: name, type: text, required: true}\n"
            "            - {name: origin, type: text, required: true}",
        )
    )
    assert "heroes: origin is required" in describe_checks(d2, "saga")
    assert ("field-missing", "heroes", "HERO-AB-001", "origin") in tuples(
        check_document(d2, saga())
    )


def test_findings_are_in_declaration_order() -> None:
    findings = tuples(
        check_document(
            D,
            saga(
                heroes=[{"id": "HERO-AB-001", "name": " "}, HERO2],
                riddles=[{"riddle": "?", "weight": "MEDIUM"}],
            ),
        )
    )
    assert findings.index(("field-missing", "heroes", "HERO-AB-001", "name")) < findings.index(
        ("tag-invalid", "riddles", "#1", "weight")
    )


def test_describe_checks_for_the_synthetic_type() -> None:
    assert describe_checks(D, "saga") == [
        "preface: required section",
        "heroes: required section",
        "heroes: every item has an id like HERO-{prefix}-NNN",
        "heroes: name is required",
        "heroes: each epithets entry is one line",
        "deeds: every item has an id like DEED-{prefix}-NNN.N",
        "deeds: hero is required",
        "deeds: hero names an item in heroes",
        "deeds: hero shares the stem of the item's own id",
        "deeds: proof is required",
        "deeds: proof names a shape (ritual, tally) and carries that shape's fields",
        "deeds: each proof value is one line",
        "fellowships: leader is required",
        "fellowships: leader names an item in heroes",
        "fellowships: members is required",
        "fellowships: each members entry is one line",
        "fellowships: members names an item in heroes",
        "fellowships: members repeats no id and never names leader",
        "riddles: riddle is required",
        "riddles: weight is required",
        "riddles: weight is one of HEAVY, LIGHT",
        "heroes: every item is named by a deeds.hero",
        "review items: kind is one of hunch",
        "review items: rating is one of halt, nod, note",
        "review items: anchor to a declared section and item",
        "review items: a hunch in riddles whose weight is HEAVY is rated halt",
    ]
    assert describe_checks(D, "ballad") == [
        "origin: required section",
        "origin: exactly one item",
        "origin: hero is required",
        "origin: hero names an item in the parent's Heroes",
        "origin: place is a #mention",
        "verses: required section",
        "verses: every item has an id like VERSE-{prefix}-NNN",
        "verses: line is required",
        "review items: kind is one of hunch",
        "review items: rating is one of halt, nod, note",
        "review items: anchor to a declared section and item",
    ]


def test_describe_checks_states_the_cross_document_stem_rule() -> None:
    lines = describe_checks(load_declaration(), "frd")
    assert "feature-nfrs: tightens shares the stem of the item's own id" in lines


def test_describe_checks_unknown_type_raises() -> None:
    with pytest.raises(UnknownDocumentType):
        describe_checks(D, "epic")


def test_describe_checks_names_every_target_of_a_covering_list_ref() -> None:
    lines = describe_checks(load_declaration(), "tdd")
    assert (
        "nfr-conformance: every item of the parent's Feature-specific NFRs and of the PRD's "
        "Product-wide NFRs is named by nfr" in lines
    )
    assert "contracts: every item is named by an architecture-delta.contract" in lines


_COVERING = (
    SYNTHETIC.replace("equals: HEAVY", "equals: cost")
    .replace(
        "document_types:\n",
        (
            "quality_areas:\n"
            "  - {id: cost, title: Cost, types: [saga], question: q}\n"
            "  - {id: speed, title: Speed, types: [saga], question: q}\n"
            "document_types:\n"
        ),
        1,
    )
    .replace(
        "type: tag, values: [HEAVY, LIGHT], required: true",
        "type: tag, values_from: quality_areas, required: true, covers: true",
    )
)
C = parse_declaration(_COVERING)


def _riddles(*weights: str) -> DocumentContent:
    return saga(riddles=[{"riddle": "Who?", "weight": w} for w in weights])


def test_tag_uncovered() -> None:
    findings = check_document(C, _riddles("cost"))
    assert tuples(findings) == [("tag-uncovered", "riddles", None, None)]
    assert findings[0].message == "weight 'speed' has no entry"
    assert check_document(C, _riddles("cost", "speed")) == []


def test_tag_uncovered_is_a_completeness_finding_and_runs_without_a_prefix() -> None:
    from meridian.application.docmodel.checks import COMPLETENESS_CODES

    assert "tag-uncovered" in COMPLETENESS_CODES
    assert "tag-duplicate" not in COMPLETENESS_CODES
    findings = check_document(C, saga(prefix="bad", riddles=[{"riddle": "Who?", "weight": "cost"}]))
    assert ("tag-uncovered", "riddles", None, None) in tuples(findings)


def test_tag_duplicate() -> None:
    findings = check_document(C, _riddles("cost", "speed", "cost"))
    assert tuples(findings) == [("tag-duplicate", "riddles", "#3", "weight")]


# -- records (R2) -------------------------------------------------------------

from docmodel_fixtures import OATH, RECORDS

DR = parse_declaration(RECORDS)


def with_oath(**changes: Any) -> DocumentContent:
    """A valid saga under RECORDS with OATH; `terms` replaces the records."""
    oath = {**OATH, **changes}
    c = saga()
    return c.model_copy(update={"structured": {**c.structured, "oaths": (oath,)}})


def test_a_valid_records_field_has_no_findings() -> None:
    assert check_document(DR, with_oath()) == []


def test_a_record_missing_a_required_sub_field() -> None:
    terms = [OATH["terms"][0], {"name": "pay_toll", "price": "  "}]
    assert tuples(check_document(DR, with_oath(terms=terms))) == [
        ("record-missing-field", "oaths", "OATH-AB-001", "terms[2].price")
    ]


def test_a_repeated_key() -> None:
    terms = [OATH["terms"][0], {**OATH["terms"][1], "name": "hold_bridge"}]
    assert tuples(check_document(DR, with_oath(terms=terms))) == [
        ("record-key-repeated", "oaths", "OATH-AB-001", "terms[2].name")
    ]


def test_a_key_with_a_dot_is_refused() -> None:
    terms = [{**OATH["terms"][0], "name": "hold.bridge"}, OATH["terms"][1]]
    assert tuples(check_document(DR, with_oath(terms=terms))) == [
        ("record-key-form", "oaths", "OATH-AB-001", "terms[1].name")
    ]


def test_a_record_sub_field_is_checked_as_a_field() -> None:
    terms = [{"name": "a", "price": "p", "witnesses": ["HERO-AB-009"], "seal": "GOLD", "oath": "x"}]
    assert tuples(check_document(DR, with_oath(terms=terms))) == [
        ("field-unknown", "oaths", "OATH-AB-001", "terms[1].oath"),
        ("ref-unresolved", "oaths", "OATH-AB-001", "terms[1].witnesses"),
        ("tag-invalid", "oaths", "OATH-AB-001", "terms[1].seal"),
    ]


def test_records_of_the_wrong_shape_and_empty() -> None:
    assert tuples(check_document(DR, with_oath(terms=["x"]))) == [
        ("field-type", "oaths", "OATH-AB-001", "terms")
    ]
    assert tuples(check_document(DR, with_oath(terms=[]))) == [
        ("field-missing", "oaths", "OATH-AB-001", "terms")
    ]


def test_describe_checks_states_the_records_rules() -> None:
    lines = describe_checks(DR, "saga")
    assert (
        "oaths: terms is a list of records; each name is unique and like [a-z][a-z0-9_]*" in lines
    )
    assert "oaths: terms.price is required" in lines
    assert "oaths: terms.witnesses names an item in heroes" in lines


def test_a_non_string_covers_value_is_a_finding_not_a_crash() -> None:
    for bad in (5, {"cost": True}):
        codes = [
            f.code for f in check_document(C, saga(riddles=[{"riddle": "Who?", "weight": bad}]))
        ]
        assert "field-type" in codes
        assert "tag-duplicate" not in codes


def test_a_newline_in_a_list_entry_is_a_finding() -> None:
    findings = check_document(D, saga(heroes=[{**HERO1, "epithets": ["bold\nbrave"]}, HERO2]))
    assert ("field-newline", "heroes", "HERO-AB-001", "epithets") in tuples(findings)


def test_a_newline_in_a_shape_value_is_a_finding() -> None:
    proof = {"shape": "ritual", "omen": "a\ncomet", "rite": "a vigil"}
    findings = check_document(D, saga(deed_one_extra={"proof": proof}))
    assert ("field-newline", "deeds", "DEED-AB-001.1", "omen") in tuples(findings)
