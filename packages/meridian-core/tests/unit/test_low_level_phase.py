"""The code gate of a low-level design phase (trial-drive fixes, Task 1): which TDD items
name the component."""

import pytest

from meridian.application.assistants.runner import _phase_missing
from meridian.application.docmodel import load_declaration

COMPONENT = {"id": "COMP-SRCH-01", "name": "Indexer"}
#: Design 1 with every section, and no contract detail.
DESIGN_1 = {
    "design-summary": [{"summary": "S.", "realizes": ["REQ-SRCH-001"]}],
    "internal-structure": [{"module": "M", "responsibility": "R."}],
    "contract-details": [{"contract": "CON-SRCH-09", "detail": "D."}],
    "error-handling": [{"failure": "F.", "handling": "H."}],
}


def missing(parties: str) -> list[str | None]:
    contracts = [{"id": "CON-SRCH-01", "parties": parties}]
    doc_type = load_declaration().document_type("low-level-tdd")
    findings = _phase_missing(
        "low-level-design-1", doc_type, DESIGN_1, COMPONENT, {"contracts": contracts}
    )
    return [f.item for f in findings]


@pytest.mark.parametrize("parties", ["Indexer, Web", "the indexer and the API", "COMP-SRCH-01"])
def test_a_contract_whose_parties_name_the_component_needs_a_detail(parties: str):
    assert missing(parties) == ["CON-SRCH-01"]


@pytest.mark.parametrize("parties", ["Web, Api", "ReIndexer, Web", "Indexers"])
def test_a_contract_whose_parties_do_not_name_the_component_needs_none(parties: str):
    """ "ReIndexer" holds the name inside a longer word: it is another component."""
    assert missing(parties) == []


def test_the_details_phase_comes_from_the_content():
    """Design-review-loop §2: details 1 while Cross-cutting Concerns has no item, details 2
    while Architecture Delta has no item, else none (the details are drafted)."""
    from meridian.application.assistants.runner import _details_phase

    assert _details_phase({"risks": [{}]}) == "details-1"
    assert _details_phase({"cross-cutting-concerns": [{}]}) == "details-2"
    assert _details_phase({"cross-cutting-concerns": [{}], "architecture-delta": [{}]}) is None


def test_a_details_2_rollout_counts_by_its_narrative_blocks():
    doc_type = load_declaration().document_type("tdd")
    delta = {"architecture-delta": [{"op": "add"}]}

    def sections(after: dict[str, list[dict[str, object]]]) -> list[str | None]:
        return [f.section for f in _phase_missing("design-details-2", doc_type, after, {}, {})]

    assert sections(delta) == ["rollout"]
    assert sections({**delta, "rollout": [{"markdown": "Ship x first."}]}) == []
