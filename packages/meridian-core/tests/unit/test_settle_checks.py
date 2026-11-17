"""The checks of the TDD across ancestors, list refs and the `settle` rule (v9)."""

from collections.abc import Mapping

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    describe_checks,
    load_declaration,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.template import empty_content
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocumentContent

D = load_declaration()
META = {"block_id": "b", "authored_by": "agent:x"}


def _stored(type_id: str, **sections: list[dict[str, object]]) -> StoredContent:
    return StoredContent(
        document_type=type_id,
        prefix="ACME",
        document_header="h",
        section_headers={},
        narrative={},
        structured={k: tuple({**META, **i} for i in v) for k, v in sections.items()},
    )


PRD = _stored("prd", nfrs=[{"id": "NFR-ACME-001"}])
FRD = _stored(
    "frd",
    **{
        "functional-requirements": [{"id": "REQ-ACME-001"}],
        "feature-nfrs": [{"id": "NFR-ACME-001.1"}],
    },
)
BOTH = {"frd": FRD, "prd": PRD}


def _tdd(**sections: list[dict[str, object]]) -> DocumentContent:
    base = empty_content(D, "tdd", "ACME")
    return base.model_copy(update={"structured": {**base.structured, **sections}})


def _conformance(*nfrs: str) -> DocumentContent:
    return _tdd(
        **{
            "nfr-conformance": [{"nfr": n} for n in nfrs],
            "design-summary": [{"realizes": ["REQ-ACME-001"]}],
        }
    )


def _found(
    content: DocumentContent, ancestors: Mapping[str, StoredContent], section: str, code: str
):
    return [
        f
        for f in check_against_parent(D, content, ancestors)
        if f.section == section and f.code == code
    ]


def test_conformance_names_every_nfr_of_both_ancestors() -> None:
    content = _conformance("NFR-ACME-001.1", "NFR-ACME-001")
    assert check_against_parent(D, content, BOTH) == []


def test_conformance_names_an_unknown_nfr() -> None:
    found = _found(
        _conformance("NFR-ACME-001.1", "NFR-ACME-001", "NFR-ACME-009"),
        BOTH,
        "nfr-conformance",
        "ref-unresolved",
    )
    assert [f.message for f in found] == [
        "NFR-ACME-009 names no item in the parent's Feature-specific NFRs or the PRD's Product-wide NFRs"
    ]


def test_each_unnamed_nfr_is_uncovered_once() -> None:
    found = _found(_conformance(), BOTH, "nfr-conformance", "ref-uncovered")
    assert sorted(f.message for f in found) == [
        "no nfr-conformance.nfr names NFR-ACME-001",
        "no nfr-conformance.nfr names NFR-ACME-001.1",
    ]


def test_a_req_no_design_summary_realizes_is_uncovered() -> None:
    found = _found(_tdd(), BOTH, "design-summary", "ref-uncovered")
    assert [f.message for f in found] == ["no design-summary.realizes names REQ-ACME-001"]
    assert "ref-uncovered" in COMPLETENESS_CODES


def test_driven_by_resolves_in_either_ancestor() -> None:
    delta = {"driven_by": ["REQ-ACME-001", "NFR-ACME-001.1", "NFR-ACME-001"]}
    content = _tdd(**{"architecture-delta": [delta]})
    assert not _found(content, BOTH, "architecture-delta", "ref-unresolved")
    bad = _tdd(**{"architecture-delta": [{"driven_by": ["REQ-ACME-009"]}]})
    assert _found(bad, BOTH, "architecture-delta", "ref-unresolved")


def test_a_contract_no_delta_entry_names_is_uncovered() -> None:
    contracts = {"contracts": [{"id": "CON-ACME-01"}, {"id": "CON-ACME-02"}]}
    named = {"architecture-delta": [{"contract": "CON-ACME-01"}]}
    found = [f for f in check_document(D, _tdd(**contracts, **named)) if f.code == "ref-uncovered"]
    assert [(f.section, f.item) for f in found] == [("contracts", "CON-ACME-02")]


def test_a_field_needing_a_missing_ancestor_is_skipped() -> None:
    content = _conformance("NFR-ACME-009")
    content = content.model_copy(
        update={
            "structured": {
                **content.structured,
                "architecture-delta": ({"driven_by": ["REQ-ACME-009"]},),
            }
        }
    )
    found = check_against_parent(D, content, {"frd": FRD})
    assert not [f for f in found if f.section in ("nfr-conformance",)]
    assert [(f.section, f.code) for f in found if f.section == "architecture-delta"] == []
    assert _found(_tdd(), {"frd": FRD}, "design-summary", "ref-uncovered")


def test_a_list_ref_malformed_names_every_target() -> None:
    found = [f for f in check_document(D, _conformance("junk")) if f.code == "ref-malformed"]
    assert [f.message for f in found] == [
        "'junk' does not look like an id from the parent's nfrs or the parent's feature-nfrs"
    ]


def _decision(state: str, **fields: str) -> DocumentContent:
    item = {"id": "DD-ACME-01", "state": state, **fields}
    return _tdd(**{"design-decisions": [item]})


def _settle(content: DocumentContent) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in check_document(D, content):
        if f.code.startswith("settle-"):
            out.setdefault(f.code, []).append(f.message)
    return out


def test_an_open_decision_is_open() -> None:
    assert _settle(_decision("open")) == {"settle-open": ["DD-ACME-01 is open"]}
    assert "settle-open" in COMPLETENESS_CODES


def test_a_decided_decision_needs_choice_and_rationale() -> None:
    assert _settle(_decision("decided", choice="A")) == {
        "settle-needs": ["DD-ACME-01 is decided and needs rationale"]
    }


def test_a_decided_decision_with_both_is_clean() -> None:
    assert _settle(_decision("decided", choice="A", rationale="r")) == {}


def test_describe_states_the_settle_rule() -> None:
    line = next(x for x in describe_checks(D, "tdd") if x.startswith("design-decisions: each item"))
    assert "decided" in line
    assert "choice" in line
    assert "rationale" in line
    assert "Ratify" in line
