"""Version 10 of the declaration: the low-level TDD and the `claims` key."""

from importlib import resources

import pytest

from meridian.application.docmodel import (
    DeclarationError,
    check_document,
    load_declaration,
    parse_declaration,
)
from meridian.domain.docmodel.content import DocumentContent

D = load_declaration(10)


def test_v10_is_the_default() -> None:
    assert D.version == 10


def test_v10_differs_from_v9_only_by_the_low_level_tdd() -> None:
    v9, v10 = load_declaration(9).model_dump(mode="json"), D.model_dump(mode="json")
    assert (v9.pop("version"), v10.pop("version")) == (9, 10)
    new = v10["document_types"].pop()
    assert new["id"] == "low-level-tdd"
    rating = v10["forced_ratings"].pop()
    assert (rating["document_type"], rating["section"], rating["rating"]) == (
        "low-level-tdd", "open-questions", "blocking"
    )  # fmt: skip
    tdd = next(t for t in v10["document_types"] if t["id"] == "tdd")
    line = next(x for x in tdd["lane"]["does_not_belong"] if x["goes_to"] == "low-level-tdd")
    line["goes_to"] = "tdd"
    assert v9 == v10


def test_the_low_level_tdd_sections() -> None:
    t = D.document_type("low-level-tdd")
    assert t.parent == "tdd"
    assert [s.id for s in t.sections] == [
        "parent-tdd-link", "design-summary", "internal-structure", "contract-details",
        "data-model", "error-handling", "design-decisions", "nfr-conformance", "risks",
        "open-questions", "architecture-delta",
    ]  # fmt: skip
    fields = [(s.id, f) for s in t.sections if s.item for f in s.item.fields]
    assert not any(f.covers for _, f in fields)
    assert {f"{s}.{f.name}" for s, f in fields if f.claims} == {
        "parent-tdd-link.component",
        "contract-details.contract",
        "architecture-delta.parent_entry",
        "architecture-delta.contract",
    }


def test_claims_needs_the_parent() -> None:
    text = (resources.files("meridian.domain.docmodel") / "v10.yaml").read_text()
    bad = text.replace(
        "to: [prd.nfrs, frd.feature-nfrs], required: true}",
        "to: [prd.nfrs, frd.feature-nfrs], required: true, claims: true}",
    )
    assert bad != text
    with pytest.raises(DeclarationError, match="'claims' needs every target in the parent"):
        parse_declaration(bad)


def test_a_dotted_ref_may_equal_the_item_id() -> None:
    item = {
        "id": "DELTA-ACME-001", "parent_entry": "DELTA-ACME-001", "op": "add",
        "kind": "component", "subject": "s", "driven_by": ["REQ-ACME-001"],
        "verification": "observable",
    }  # fmt: skip
    content = DocumentContent(
        document_type="low-level-tdd",
        prefix="ACME",
        narrative={},
        structured={"architecture-delta": (item,)},
    )
    assert [f for f in check_document(D, content) if f.code == "ref-self"] == []
