"""Meridian assigns every item id of a first draft; the agent writes labels (journey §2).

The agent never writes an item id, as it never writes a block id. It labels its items
("G1", "R1") and refers to them by label; `build_first_draft` numbers each pattern in
document order from 001 (nothing is earlier than a first draft) and rewrites every
same-document reference and review-item anchor. Parent refs stay as written.
"""

import pytest

from meridian.application.docmodel import check_document, load_declaration, output_schema
from meridian.domain.authoring import LabelsInvalid, build_first_draft
from meridian.domain.docmodel import ReviewItem

V4 = load_declaration(4)

PRD: dict[str, object] = {
    "narrative": {
        "business-problem": ["Search is slow."],
        "product-description": ["A faster search."],
    },
    "structured": {
        "personas": [{"name": "Reader", "description": "Looks things up."}],
        "goals": [
            {"label": "G1", "outcome": "Answers come fast", "success_metric": "p95 under 1 s"},
            {"label": "G2", "outcome": "Answers are right", "success_metric": "95% precision"},
        ],
        "grouping-sequencing": [
            {"goal": "G2", "relation": "requires", "related_goals": ["G1"], "why": "speed first"}
        ],
    },
    "review_items": [
        {
            "kind": "recommendation",
            "rating": "blocking",
            "section": "goals",
            "item": "G2",
            "note": "Is 95% realistic?",
        }
    ],
}

FRD: dict[str, object] = {
    "narrative": {"feature-summary": ["Query the index."]},
    "structured": {
        "goals-claimed": [{"goal": "GOAL-SRCH-001"}],
        "functional-requirements": [{"label": "R1", "statement": "Returns matches."}],
        "acceptance-criteria": [
            {
                "label": "C1",
                "requirement": "R1",
                "criterion": {"shape": "invariant", "always": "a match contains the query"},
            }
        ],
    },
    "review_items": [],
}


def test_prd_goals_are_numbered_and_references_rewritten() -> None:
    stored, review = build_first_draft(V4, "prd", "SRCH", PRD, "agent:x")
    assert [g["id"] for g in stored.structured["goals"]] == ["GOAL-SRCH-001", "GOAL-SRCH-002"]
    assert all("label" not in g for g in stored.structured["goals"])
    entry = stored.structured["grouping-sequencing"][0]
    assert (entry["goal"], entry["related_goals"]) == ("GOAL-SRCH-002", ["GOAL-SRCH-001"])
    assert review == (
        ReviewItem(kind="recommendation", rating="blocking", section="goals",
                   item="GOAL-SRCH-002", note="Is 95% realistic?"),
    )  # fmt: skip
    assert check_document(V4, stored.as_document_content()) == []


def test_frd_criterion_is_numbered_under_the_requirement_it_covers() -> None:
    stored, _ = build_first_draft(V4, "frd", "SRCH", FRD, "agent:x")
    assert stored.structured["functional-requirements"][0]["id"] == "REQ-SRCH-001"
    criterion = stored.structured["acceptance-criteria"][0]
    assert (criterion["id"], criterion["requirement"]) == ("AC-SRCH-001.1", "REQ-SRCH-001")
    assert stored.structured["goals-claimed"][0]["goal"] == "GOAL-SRCH-001"  # parent ref as written


def test_criteria_count_within_their_requirement() -> None:
    structured = dict(FRD["structured"])  # type: ignore[call-overload]
    structured["functional-requirements"] = [
        {"label": "R1", "statement": "Returns matches."},
        {"label": "R2", "statement": "Ranks matches."},
    ]
    shape = {"shape": "invariant", "always": "it holds"}
    structured["acceptance-criteria"] = [
        {"label": "C1", "requirement": "R2", "criterion": shape},
        {"label": "C2", "requirement": "R1", "criterion": shape},
        {"label": "C3", "requirement": "R2", "criterion": shape},
    ]
    stored, _ = build_first_draft(V4, "frd", "SRCH", {**FRD, "structured": structured}, "agent:x")
    assert [c["id"] for c in stored.structured["acceptance-criteria"]] == [
        "AC-SRCH-002.1",
        "AC-SRCH-001.1",
        "AC-SRCH-002.2",
    ]


def test_a_reference_to_an_absent_label_is_ref_unresolved() -> None:
    structured = dict(PRD["structured"])  # type: ignore[call-overload]
    structured["grouping-sequencing"] = [
        {"goal": "G9", "relation": "requires", "related_goals": ["G1"], "why": "x"}
    ]
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V4, "prd", "SRCH", {**PRD, "structured": structured}, "agent:x")
    assert [(f.code, f.section, f.item, f.field) for f in err.value.findings] == [
        ("ref-unresolved", "grouping-sequencing", "#1", "goal")
    ]


def test_a_review_anchor_naming_no_label_is_ref_unresolved() -> None:
    item = {"kind": "recommendation", "rating": "blocking", "section": "goals", "item": "G7",
            "note": "n"}  # fmt: skip
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V4, "prd", "SRCH", {**PRD, "review_items": [item]}, "agent:x")
    assert [(f.code, f.section, f.item) for f in err.value.findings] == [
        ("ref-unresolved", "goals", "G7")
    ]


def test_a_label_used_twice_is_id_duplicate() -> None:
    structured = dict(PRD["structured"])  # type: ignore[call-overload]
    structured["goals"] = [
        {"label": "G1", "outcome": "a", "success_metric": "b"},
        {"label": "G1", "outcome": "c", "success_metric": "d"},
    ]
    structured.pop("grouping-sequencing")
    payload = {**PRD, "structured": structured, "review_items": []}
    with pytest.raises(LabelsInvalid) as err:
        build_first_draft(V4, "prd", "SRCH", payload, "agent:x")
    assert [(f.code, f.section, f.field) for f in err.value.findings] == [
        ("id-duplicate", "goals", "label")
    ]


def test_the_same_label_in_two_sections_is_two_items() -> None:
    structured = dict(FRD["structured"])  # type: ignore[call-overload]
    structured["functional-requirements"] = [{"label": "1", "statement": "Returns matches."}]
    shape = {"shape": "invariant", "always": "it holds"}
    structured["acceptance-criteria"] = [{"label": "1", "requirement": "1", "criterion": shape}]
    stored, _ = build_first_draft(V4, "frd", "SRCH", {**FRD, "structured": structured}, "agent:x")
    criterion = stored.structured["acceptance-criteria"][0]
    assert (criterion["id"], criterion["requirement"]) == ("AC-SRCH-001.1", "REQ-SRCH-001")


def test_the_prd_schema_asks_for_a_label_not_an_id() -> None:
    structured = output_schema(V4, "prd")["properties"]["structured"]  # type: ignore[index]
    goals = structured["properties"]["goals"]["items"]
    assert goals["properties"]["label"] == {"type": "string"}
    assert "id" not in goals["properties"]
    assert "id" not in goals["required"]


def test_nfrs_are_numbered_under_what_they_tighten() -> None:
    v6 = load_declaration()
    frd, _ = build_first_draft(v6, "frd", "ACME", {
        "narrative": {},
        "structured": {
            "feature-nfrs": [
                {"label": "N1", "statement": "s", "target": "t", "feature": "F1",
                 "tightens": "NFR-ACME-002"},
                {"label": "N2", "statement": "s", "target": "t", "feature": "F1"},
            ],
            "features": [{"label": "F1", "name": "n", "summary": "s", "goals": [],
                          "derived_from": []}],
        },
        "review_items": [],
    }, "agent:x")  # fmt: skip
    assert [i["id"] for i in frd.structured["feature-nfrs"]] == ["NFR-ACME-002.1", "NFR-ACME-000.1"]


def test_labels_inside_records_become_ids() -> None:  # R2
    from docmodel_fixtures import RECORDS

    from meridian.application.docmodel import parse_declaration

    decl = parse_declaration(RECORDS)
    payload: dict[str, object] = {
        "narrative": {"preface": ["Why."]},
        "structured": {
            "heroes": [{"label": "NEW-1", "name": "Ash", "epithets": None}],
            "oaths": [
                {
                    "label": "NEW-2",
                    "title": "t",
                    "terms": [
                        {"name": "hold", "price": "see NEW-1", "witnesses": ["NEW-1"], "seal": None}
                    ],
                }
            ],
        },
        "review_items": [],
    }
    content, _ = build_first_draft(decl, "saga", "AB", payload, "agent:x")
    term = content.structured["oaths"][0]["terms"][0]  # type: ignore[index]
    assert term["witnesses"] == ["HERO-AB-001"]
    assert term["price"] == "see HERO-AB-001"
    found = check_document(decl, content.as_document_content())
    assert not [f for f in found if f.code == "ref-unresolved"]


def test_a_record_that_names_its_own_item_is_ref_self() -> None:  # R2
    from docmodel_fixtures import RECORDS

    from meridian.application.docmodel import parse_declaration

    decl = parse_declaration(
        RECORDS.replace("to: heroes, required: false, many", "to: oaths, required: false, many")
    )
    from meridian.domain.docmodel import DocumentContent

    content = check_document(
        decl,
        DocumentContent(
            document_type="saga",
            prefix="AB",
            narrative={"preface": ({"markdown": "x"},)},
            structured={
                "heroes": [{"id": "HERO-AB-001", "name": "A"}],
                "oaths": [
                    {
                        "id": "OATH-AB-001",
                        "title": "t",
                        "terms": [{"name": "a", "price": "p", "witnesses": ["OATH-AB-001"]}],
                    }
                ],
            },
        ),
    )
    assert [(f.code, f.field) for f in content if f.section == "oaths"] == [
        ("ref-self", "terms[1].witnesses")
    ]
