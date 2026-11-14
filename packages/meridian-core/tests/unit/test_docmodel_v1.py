"""Version 1 of the declaration, and loading by version.

The section-title tests read the tables in docs/REQUIREMENTS.md (FR-1.10,
FR-1.11): those tables stay the home of each section's reason, and this test
stops the declaration and the requirements from disagreeing about what the
sections are.
"""

from pathlib import Path

import pytest

from meridian.application.docmodel import (
    DeclarationError,
    available_versions,
    check_document,
    load_declaration,
)
from meridian.domain.docmodel import DocumentContent, ReviewItem

REQUIREMENTS = Path(__file__).parents[4] / "docs" / "REQUIREMENTS.md"


def table_titles(marker: str) -> list[str]:
    """First column of the first table after the line containing `marker`."""
    lines = REQUIREMENTS.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if marker in line)
    titles = []
    in_table = False
    for line in lines[start:]:
        stripped = line.strip()
        if stripped.startswith("|"):
            in_table = True
            first = stripped.strip("|").split("|")[0].strip()
            if first and set(first) != {"-"} and first != "Section":
                titles.append(first)
        elif in_table:
            break
    return titles


def test_latest_is_version_one() -> None:
    assert available_versions() == (1,)
    assert load_declaration().version == 1
    assert load_declaration(1).version == 1


def test_prd_sections_match_fr_1_10() -> None:
    titles = [s.title for s in load_declaration().document_type("prd").sections]
    assert titles == table_titles("**FR-1.10 PRD template.**")


def test_frd_sections_match_fr_1_11() -> None:
    titles = [s.title for s in load_declaration().document_type("frd").sections]
    assert titles == table_titles("**FR-1.11 FRD template.**")


def test_required_sections() -> None:  # D2
    d = load_declaration()
    assert [s.id for s in d.document_type("prd").sections if s.required] == [
        "business-problem",
        "product-description",
        "personas",
        "goals",
    ]
    assert [s.id for s in d.document_type("frd").sections if s.required] == [
        "feature-summary",
        "goals-claimed",
        "parent-prd-link",
        "functional-requirements",
        "acceptance-criteria",
    ]


def test_only_the_parent_link_is_system_populated() -> None:  # R6
    d = load_declaration()
    system = [s.id for t in d.document_types for s in t.sections if s.populated_by == "system"]
    assert system == ["parent-prd-link"]


def test_grouping_is_directional() -> None:  # R6
    section = load_declaration().document_type("prd").section("grouping-sequencing")
    assert section.item is not None
    fields = {f.name: f for f in section.item.fields}
    assert fields["goal"].type == "ref" and not fields["goal"].many
    assert fields["related_goals"].type == "ref" and fields["related_goals"].many
    assert fields["goal"].to == "goals" and fields["related_goals"].to == "goals"


def test_shapes_ratings_and_kinds() -> None:
    d = load_declaration()
    assert {s.id: s.fields for s in d.criterion_shapes} == {
        "behavioural": ("given", "when", "then"),
        "threshold": ("metric", "operator", "value", "conditions"),
        "invariant": ("always",),
    }
    assert [(r.id, r.ratification) for r in d.ratings] == [
        ("blocking", "refuse"),
        ("major", "acknowledge"),
        ("advisory", "none"),
    ]
    assert [k.id for k in d.item_kinds] == [
        "recommendation",
        "question",
        "assumption",
        "confirmation",
    ]


def test_an_arch_determining_question_is_forced_blocking() -> None:
    rules = {
        (f.document_type, f.kind, f.equals, f.rating) for f in load_declaration().forced_ratings
    }
    assert rules == {
        ("prd", "question", "ARCH-DETERMINING", "blocking"),
        ("frd", "question", "ARCH-DETERMINING", "blocking"),
    }


def test_every_ac_belongs_to_a_requirement_and_every_requirement_is_covered() -> None:  # D3
    section = load_declaration().document_type("frd").section("acceptance-criteria")
    assert section.item is not None
    field = next(f for f in section.item.fields if f.name == "requirement")
    assert (field.type, field.to, field.covers, field.required) == (
        "ref",
        "functional-requirements",
        True,
        True,
    )


def test_an_absent_version_is_an_error() -> None:
    with pytest.raises(DeclarationError, match="version 9: not found; available: 1"):
        load_declaration(9)


def _minimal_prd(**overrides: object) -> DocumentContent:
    content: dict[str, object] = {
        "document_type": "prd",
        "prefix": "AB",
        "narrative": {
            "business-problem": ({"markdown": "Writing documents by hand drifts."},),
            "product-description": ({"markdown": "A portal that drafts and checks them."},),
        },
        "structured": {
            "personas": [{"name": "Operator", "description": "Directs the pipeline."}],
            "goals": [
                {
                    "id": "GOAL-AB-001",
                    "outcome": "Documents stay consistent.",
                    "success_metric": "No contradiction survives a gate.",
                }
            ],
        },
    }
    content.update(overrides)
    return DocumentContent(**content)  # type: ignore[arg-type]


def _minimal_frd(**overrides: object) -> DocumentContent:
    content: dict[str, object] = {
        "document_type": "frd",
        "prefix": "AB",
        "narrative": {"feature-summary": ({"markdown": "Drafting a PRD from a brief."},)},
        "structured": {
            "goals-claimed": [{"goal": "GOAL-XY-001"}],
            "parent-prd-link": [{"prd": "the parent PRD", "feature_node": "node-1"}],
            "functional-requirements": [{"id": "REQ-AB-001", "statement": "Drafts from a brief."}],
            "acceptance-criteria": [
                {
                    "id": "AC-AB-001.1",
                    "requirement": "REQ-AB-001",
                    "criterion": {
                        "shape": "behavioural",
                        "given": "a brief",
                        "when": "a draft is requested",
                        "then": "a complete draft returns",
                    },
                }
            ],
        },
    }
    content.update(overrides)
    return DocumentContent(**content)  # type: ignore[arg-type]


def test_v1_accepts_a_minimal_prd_and_frd() -> None:
    d = load_declaration()
    assert check_document(d, _minimal_prd()) == []
    assert check_document(d, _minimal_frd()) == []


def test_v1_an_uncovered_requirement_is_a_finding() -> None:
    d = load_declaration()
    requirements = [
        {"id": "REQ-AB-001", "statement": "Drafts from a brief."},
        {"id": "REQ-AB-002", "statement": "Checks the draft."},
    ]
    findings = check_document(
        d,
        _minimal_frd(
            structured={
                **dict(_minimal_frd().structured),
                "functional-requirements": requirements,
            }
        ),
    )
    assert ("ref-uncovered", "functional-requirements", "REQ-AB-002", None) in [
        (f.code, f.section, f.item, f.field) for f in findings
    ]


def test_v1_forces_blocking_on_an_arch_determining_question() -> None:
    d = load_declaration()
    content = _minimal_prd(
        review_items=(
            ReviewItem(
                kind="question",
                rating="advisory",
                section="open-questions",
                item="#1",
                note="single operator or a team?",
            ),
        )
    )
    content = content.model_copy(
        update={
            "structured": {
                **dict(content.structured),
                "open-questions": (
                    {"question": "One operator or a team?", "class": "ARCH-DETERMINING"},
                ),
            }
        }
    )
    codes = [f.code for f in check_document(d, content)]
    assert codes == ["rating-forced"]
