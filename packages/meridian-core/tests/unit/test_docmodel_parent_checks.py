"""The parent check: references into the parent resolve; parent goals are covered."""

from meridian.application.docmodel import check_against_parent, load_declaration
from meridian.domain.authoring import StoredContent, build_first_draft
from meridian.domain.docmodel import DocumentContent, NarrativeBlock

D = load_declaration()

PRD_PAYLOAD: dict[str, object] = {
    "narrative": {"business-problem": ["Search is slow."], "product-description": ["Faster."]},
    "structured": {
        "personas": [{"name": "Reader", "description": "Looks things up."}],
        "goals": [
            {"label": "G1", "outcome": "Fast", "success_metric": "p95 under 1 s"},
            {"label": "G2", "outcome": "Right", "success_metric": "95% precision"},
        ],
    },
    "review_items": [],
}
PRD, _ = build_first_draft(D, "prd", "ACME", PRD_PAYLOAD, "agent:x")
FIRST_BLOCK = PRD.narrative["business-problem"][0].block_id
assert FIRST_BLOCK


def _frd(goal: str = "GOAL-ACME-001", cite: str = FIRST_BLOCK) -> DocumentContent:
    feature = {
        "id": "FEAT-ACME-01",
        "name": "Search",
        "summary": "s",
        "goals": [goal],
        "derived_from": [cite],
    }
    return DocumentContent(
        document_type="frd",
        prefix="ACME",
        narrative={"user-stories": (NarrativeBlock(markdown="x"),)},
        structured={"features": (feature,)},
    )


def _pairs(parent: StoredContent | None, content: DocumentContent) -> list[tuple[str, str]]:
    return [
        (f.code, f.message)
        for f in check_against_parent(D, content, {} if parent is None else {"prd": parent})
    ]


def test_an_unclaimed_parent_goal_is_uncovered() -> None:
    assert _pairs(PRD, _frd()) == [("ref-uncovered", "no features.goals names GOAL-ACME-002")]


def test_a_claimed_goal_the_parent_lacks_is_unresolved() -> None:
    found = check_against_parent(D, _frd(goal="GOAL-ACME-009"), {"prd": PRD})
    unresolved = [f for f in found if f.code == "ref-unresolved"]
    assert [(f.section, f.item, f.field) for f in unresolved] == [
        ("features", "FEAT-ACME-01", "goals")
    ]
    assert (
        unresolved[0].message
        == "GOAL-ACME-009 names no item in the parent's Goals & Success Metrics"
    )


def test_a_cited_block_the_parent_lacks_is_unresolved() -> None:
    found = check_against_parent(D, _frd(cite="deadbeef"), {"prd": PRD})
    unresolved = [f for f in found if f.code == "ref-unresolved"]
    assert [(f.field, f.message) for f in unresolved] == [
        ("derived_from", "deadbeef names no block of the parent")
    ]


def test_a_section_header_is_a_block_of_the_parent() -> None:
    header = next(iter(PRD.section_headers.values()))
    assert not [f for f in check_against_parent(D, _frd(cite=header), {"prd": PRD}) if f.field]


def test_no_parent_gives_nothing() -> None:
    assert check_against_parent(D, _frd(), {}) == []


def test_a_type_without_parent_refs_gives_nothing() -> None:
    assert check_against_parent(D, PRD.as_document_content(), {"prd": PRD}) == []


def test_the_document_header_is_a_block_of_the_parent() -> None:
    assert not [
        f for f in check_against_parent(D, _frd(cite=PRD.document_header), {"prd": PRD}) if f.field
    ]
