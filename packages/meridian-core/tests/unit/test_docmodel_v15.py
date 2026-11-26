"""Version 15 of the declaration: low-level Integration Scenarios, `covers_from` and the
low-level review criteria (low-level TDD slice 3, Task 1)."""

import pytest

from meridian.application.docmodel import (
    check_against_parent,
    describe_checks,
    format_instructions,
    load_declaration,
)
from meridian.application.docmodel.template import empty_content
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocumentContent, Field

D = load_declaration()
META = {"block_id": "b", "authored_by": "agent:x"}
FRD = StoredContent(
    document_type="frd",
    prefix="ACME",
    document_header="h",
    section_headers={},
    narrative={},
    structured={
        "functional-requirements": tuple({**META, "id": i} for i in ("REQ-ACME-01", "REQ-ACME-02")),
        "acceptance-criteria": (
            {**META, "id": "AC-ACME-01.1", "requirement": "REQ-ACME-01"},
            {**META, "id": "AC-ACME-02.1", "requirement": "REQ-ACME-02"},
        ),
    },
)


def test_v15_is_the_default() -> None:
    assert D.version == 15


@pytest.mark.parametrize(
    "field",
    [
        {"type": "text"},
        {"type": "ref", "to": "risks"},
        {"type": "ref", "to": "frd.functional-requirements", "covers": True},
    ],
)
def test_covers_from_is_only_for_a_dotted_ref(field: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="'covers_from'"):
        Field(name="f", required=False, covers_from="design-summary.realizes", **field)  # type: ignore[arg-type]


def _low(realizes: list[str], *scenarios: list[str]) -> DocumentContent:
    base = empty_content(D, "low-level-tdd", "ACME")
    named = [{"requirements": s} for s in scenarios]
    structured = {
        **base.structured,
        "design-summary": [{"summary": "S.", "realizes": realizes}],
        "integration-scenarios": named,
    }
    return base.model_copy(update={"structured": structured})


def _uncovered(content: DocumentContent) -> list[str]:
    return [
        f.message
        for f in check_against_parent(D, content, {"frd": FRD})
        if f.code == "ref-uncovered" and f.section == "integration-scenarios"
    ]


def test_coverage_follows_realizes() -> None:
    assert _uncovered(_low(["REQ-ACME-01"])) == [
        "no integration-scenarios.requirements names AC-ACME-01.1",
        "no integration-scenarios.requirements names REQ-ACME-01",
    ]
    assert _uncovered(_low(["REQ-ACME-01"], ["REQ-ACME-01", "AC-ACME-01.1"])) == []
    assert _uncovered(_low([])) == []


def test_v15_low_level_shape() -> None:
    low = D.document_type("low-level-tdd")
    ids = [s.id for s in low.sections]
    at = ids.index("error-handling")
    assert ids[at : at + 3] == ["error-handling", "integration-scenarios", "design-decisions"]
    assert low.section("integration-scenarios").required
    assert [c.id for c in low.review_criteria] == ["plannable", "fits", "failure", "meets"]
    item = low.section("nfr-conformance").item
    assert item is not None
    verification = {f.name: f for f in item.fields}["verification"]
    assert verification.required and verification.type == "text"


def test_the_instructions_and_checks_say_the_relative_coverage() -> None:
    text = format_instructions(D, "low-level-tdd")
    assert (
        "name each item that the Design Summary's `realizes` names, and each item of the "
        "FRD's Acceptance Criteria that refers to one"
    ) in text
    assert (
        "integration-scenarios: requirements names each id that design-summary.realizes "
        "names, and each item of the FRD's Functional Requirements or of the FRD's "
        "Acceptance Criteria that refers to one of them"
    ) in describe_checks(D, "low-level-tdd")


def test_no_frd_among_the_ancestors_skips_the_relative_coverage() -> None:
    assert check_against_parent(D, _low(["REQ-ACME-01"]), {}) == []


def test_v15_has_two_ratings_and_the_test_question() -> None:
    # Owner ruling (2026-11-26, design-evidence §2a): `major` is removed.
    assert [r.id for r in D.ratings] == ["blocking", "advisory"]
    blocking = D.ratings[0]
    assert blocking.ratification == "refuse"
    assert (
        "If this item stays as it is, would someone who builds from this document build the "
        "wrong thing, or be unable to build it?"
    ) in blocking.meaning


def test_a_major_review_item_is_refused_under_v15() -> None:
    from meridian.application.docmodel import check_document
    from meridian.domain.docmodel import ReviewItem

    item = ReviewItem(kind="finding", rating="major", section="goals", item=None, note="n")
    content = empty_content(D, "prd", "ACME").model_copy(update={"review_items": (item,)})
    codes = [f.code for f in check_document(D, content)]
    assert "review-rating-unknown" in codes
