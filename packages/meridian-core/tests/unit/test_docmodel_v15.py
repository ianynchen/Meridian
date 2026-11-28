"""Version 15 of the declaration: low-level Integration Scenarios, `covers_from` and the
low-level review criteria (low-level TDD slice 3, Task 1)."""

import pytest

from meridian.application.docmodel import (
    check_against_parent,
    describe_checks,
    format_instructions,
    load_declaration,
    review_schema,
)
from meridian.application.docmodel.template import empty_content
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocumentContent, Field

D = load_declaration(15)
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


def test_v15_is_version_15() -> None:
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
    assert [c.id for c in low.review_criteria] == [
        "plannable",
        "fits",
        "failure",
        "meets",
        "verified",
    ]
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


VERIFIED = (
    "For each statement about how the existing system works today: does it cite its evidence?"
    " Read each cited place. Does it say what the statement says? A statement with no cite, or a"
    " cite that does not match, is a finding. When two sources disagree, raise one finding with"
    " both cites; do not pick one."
)


@pytest.mark.parametrize("type_id", ["tdd", "low-level-tdd"])
def test_the_verified_criterion_and_its_answer(type_id: str) -> None:
    [verified] = [c for c in D.document_type(type_id).review_criteria if c.id == "verified"]
    assert verified.question == VERIFIED
    assert "evidence_checks" in review_schema(D, type_id)["properties"]  # type: ignore[operator]


def test_a_type_without_verified_has_no_evidence_answer() -> None:
    assert "evidence_checks" not in review_schema(D, "frd")["properties"]  # type: ignore[operator]


def _fields(type_id: str, section: str) -> dict[str, Field]:
    item = D.document_type(type_id).section(section).item
    assert item is not None
    return {f.name: f for f in item.fields}


def test_v15_structured_contracts_and_flows() -> None:  # design-review-loop §2a
    contracts = _fields("tdd", "contracts")
    assert list(contracts) == ["name", "kind", "op", "parties", "others", "description",
                               "operations"]  # fmt: skip
    assert contracts["op"].values == ("add", "change") and contracts["op"].required
    assert (contracts["parties"].type, contracts["parties"].to) == ("ref", "components")
    assert contracts["parties"].many and contracts["parties"].required
    assert (contracts["others"].type, contracts["others"].required) == ("mention", False)
    operations = contracts["operations"]
    assert (operations.type, operations.key, operations.required) == ("records", "name", True)
    subs = {f.name: f for f in operations.fields}
    assert list(subs) == ["name", "input", "output", "errors", "writes", "outside_flows"]
    assert all(subs[n].required for n in ("name", "input", "output", "errors"))
    assert (subs["writes"].to, subs["writes"].many, subs["writes"].required) == (
        "components",
        True,
        False,
    )
    assert subs["outside_flows"].required is False
    flows = D.document_type("tdd").section("key-flows")
    assert flows.item is not None and flows.item.id_pattern == "FLOW-{prefix}-NN"
    uses = _fields("tdd", "key-flows")["uses"]
    assert (uses.to, uses.many, uses.required) == ("contracts.operations", True, True)
    detail = _fields("low-level-tdd", "contract-details")["operations"]
    assert (detail.to, detail.many, detail.required) == ("tdd.contracts.operations", True, True)


def test_a_ref_target_tells_a_records_field_from_an_ancestor_section() -> None:  # D4
    tdd, low = D.document_type("tdd"), D.document_type("low-level-tdd")
    assert tdd.ref_target("contracts.operations") == (None, "contracts", "operations")
    assert tdd.ref_target("frd.functional-requirements") == ("frd", "functional-requirements", None)
    assert tdd.ref_target("components") == (None, "components", None)
    assert low.ref_target("tdd.contracts.operations") == ("tdd", "contracts", "operations")


def test_the_instructions_and_checks_say_the_operation_reference() -> None:
    text = format_instructions(D, "tdd")
    assert (
        "an operation of an item in Contracts: the item's label or id, a dot, then the name of"
        " one record of its operations, such as CON-LIB-02.loan_closed"
    ) in text
    assert any(
        line.startswith("key-flows: uses names an operation of an item in contracts")
        for line in describe_checks(D, "tdd")
    )
    low = format_instructions(D, "low-level-tdd")
    assert "an operation of an item in the parent's Contracts: the item's id, a dot," in low
    assert any(
        line.startswith(
            "contract-details: operations names an operation of an item in the parent's"
        )
        for line in describe_checks(D, "low-level-tdd")
    )


def test_a_records_replace_can_list_the_keys_it_removes() -> None:  # owner ruling B
    from meridian.application.docmodel import revise_schema

    variants = revise_schema(D, "tdd")["properties"]["suggestions"]["items"]["properties"][  # type: ignore[index]
        "changes"
    ]["items"]["anyOf"]
    by_section = {v["properties"]["section"]["const"]: v for v in variants}
    assert by_section["contracts"]["properties"]["remove"] == {
        "type": ["array", "null"],
        "items": {"type": "string"},
    }
    assert "remove" not in by_section["components"]["properties"]
