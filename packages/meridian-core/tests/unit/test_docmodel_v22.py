"""Version 22 of the declaration (docs/components/research.md §4.1, §4.2, §4.5): a PRD
and a TDD hold their research as claims, and a decision names the claims it rests on."""

import json

import pytest

from meridian.application.docmodel import (
    format_instructions,
    load_declaration,
    output_schema,
    revise_schema,
)
from meridian.domain.authoring.changes import build_first_draft

D = load_declaration()

#: (type, section) -> where the `research` field of its items points
RESTS_ON = {
    ("prd", "constraints-assumptions"): "research",
    ("tdd", "solution-options"): "research",
    ("tdd", "design-decisions"): "research",
    ("low-level-tdd", "design-decisions"): "tdd.research",
}


def _without_research(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    for doc_type in d["document_types"]:
        doc_type["sections"] = [s for s in doc_type["sections"] if s["id"] != "research"]
        for section in doc_type["sections"]:
            if (doc_type["id"], section["id"]) in RESTS_ON:
                fields = section["item"]["fields"]
                section["item"]["fields"] = [f for f in fields if f["name"] != "research"]
    return d


def test_v22_is_the_default() -> None:
    assert D.version == 22


def test_v22_differs_from_v21_only_by_the_research() -> None:
    assert _without_research(load_declaration(21)) == _without_research(D)


def test_a_prd_and_a_tdd_hold_research_and_the_other_types_do_not() -> None:
    have = {t.id for t in D.document_types if any(s.id == "research" for s in t.sections)}
    assert have == {"prd", "tdd"}


def test_a_claim_says_its_subject_its_status_and_its_use() -> None:
    for doc_type in ("prd", "tdd"):
        section = D.document_type(doc_type).section("research")
        assert (section.holds, section.required) == ("list", False)
        item = section.item
        assert item is not None and item.id_pattern == "RS-{prefix}-NN"
        fields = {f.name: f for f in item.fields}
        assert set(fields) == {
            "subject", "claim", "status", "evidence", "url", "quote", "inference", "use",
        }  # fmt: skip
        assert {n for n, f in fields.items() if f.required} == {"subject", "claim", "status"}
        assert fields["status"].values == ("verified", "cited", "owner", "nothing-found", "skipped")


def test_the_subjects_of_each_type() -> None:
    def subjects(doc_type: str) -> tuple[str, ...]:
        item = D.document_type(doc_type).section("research").item
        assert item is not None
        return next(f for f in item.fields if f.name == "subject").values

    assert subjects("prd") == ("features", "domain", "pitfalls", "existing")
    assert subjects("tdd") == ("existing", "decisions", "libraries", "architecture", "pitfalls")


def test_a_verified_claim_needs_its_evidence_cite_and_no_other_claim_does() -> None:
    item = D.document_type("tdd").section("research").item
    assert item is not None
    evidence = next(f for f in item.fields if f.name == "evidence")
    assert evidence.evidence == "required"
    (when,) = evidence.evidence_when
    assert (when.field, when.values) == ("status", ("verified",))


def test_a_decision_can_name_the_claims_it_rests_on() -> None:
    for (doc_type, section_id), to in RESTS_ON.items():
        item = D.document_type(doc_type).section(section_id).item
        assert item is not None
        field = next(f for f in item.fields if f.name == "research")
        assert (field.type, field.to, field.many, field.required) == ("ref", to, True, False)


# Owner ruling 8: each claim has a cite that code checked. So only code fills the Research
# section; a writing run and the owner's hand cannot add a claim to it.

CLAIM = {"subject": "pitfalls", "claim": "Exports time out.", "status": "cited"}


def test_no_writing_run_gets_the_research_section_in_its_output() -> None:
    for doc_type in ("prd", "tdd"):
        assert D.document_type(doc_type).section("research").populated_by == "code"
        draft = output_schema(D, doc_type)["properties"]["structured"]["properties"]  # type: ignore[index]
        assert "research" not in draft
        assert ("goals" if doc_type == "prd" else "components") in draft
        revise = json.dumps(revise_schema(D, doc_type))
        assert '"section": {"const": "research"}' not in revise
        control = "constraints-assumptions" if doc_type == "prd" else "components"
        assert f'"section": {{"const": "{control}"}}' in revise


def test_a_first_draft_with_a_claim_is_refused() -> None:
    payload = {"structured": {"research": [CLAIM]}, "review_items": []}
    with pytest.raises(ValueError, match="research"):
        build_first_draft(D, "prd", "AB", payload, "agent:x")


def test_a_writing_run_is_told_not_to_write_the_research() -> None:
    assert "- Research (filled in by Meridian; do not write it)" in format_instructions(D, "tdd")


def test_the_research_of_a_prd_is_context_that_a_review_does_not_question() -> None:
    """A claim is checked by code; a reviewer rates the document against it, not the claim."""
    assert D.document_type("prd").section("research").role == "context"
