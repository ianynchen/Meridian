"""The code gate of a low-level design phase (trial-drive fixes, Task 1): which TDD items
name the component."""

from meridian.application.assistants.actions.low_level import component_missing as _phase_missing
from meridian.application.docmodel import load_declaration

COMPONENT = {"id": "COMP-SRCH-01", "name": "Indexer"}
#: Design 1 with every section, and no contract detail.
DESIGN_1 = {
    "design-summary": [{"summary": "S.", "realizes": ["REQ-SRCH-001"]}],
    "internal-structure": [{"module": "M", "responsibility": "R."}],
    "contract-details": [{"contract": "CON-SRCH-09", "detail": "D."}],
    "error-handling": [{"failure": "F.", "handling": "H."}],
    "flows": [{"name": "index a page"}],
}


def missing(parties: list[str], description: str = "D.") -> list[str | None]:
    contracts = [{"id": "CON-SRCH-01", "parties": parties, "description": description}]
    doc_type = load_declaration().document_type("low-level-tdd")
    findings = _phase_missing(
        "low-level-design-1", doc_type, DESIGN_1, COMPONENT, {"contracts": contracts}
    )
    return [f.item for f in findings]


def test_a_contract_whose_parties_name_the_component_needs_a_detail():
    assert missing(["COMP-SRCH-02", "COMP-SRCH-01"]) == ["CON-SRCH-01"]


def test_low_level_takes_a_contract_by_parties_ref_not_by_name():
    """Design-review-loop §2a: the `parties` ref, not a whole-word name match."""
    assert missing(["COMP-SRCH-02"], description="Indexer (COMP-SRCH-01) calls it.") == []


def test_design_1_needs_each_operation_named_by_a_detail():
    ops = [{"name": n, "input": "i", "output": "o", "errors": "none"} for n in ("put", "drop")]
    contracts = [{"id": "CON-SRCH-09", "parties": ["COMP-SRCH-01"], "operations": ops}]
    detail = {"contract": "CON-SRCH-09", "operations": ["CON-SRCH-09.put"], "detail": "D."}
    doc_type = load_declaration().document_type("low-level-tdd")
    findings = _phase_missing(
        "low-level-design-1",
        doc_type,
        {**DESIGN_1, "contract-details": [detail]},
        COMPONENT,
        {"contracts": contracts},
    )
    assert [(f.section, f.item, f.field, f.message) for f in findings] == [
        (
            "contract-details",
            "CON-SRCH-09",
            "operations",
            "name CON-SRCH-09.drop in the operations of a Contracts (detail) item",
        )
    ]


def test_the_details_phase_comes_from_the_content():
    """Design-review-loop §2: details 1 while Cross-cutting Concerns has no item, details 2
    while Architecture Delta has no item, else none (the details are drafted)."""
    from meridian.application.assistants.actions.details import details_phase as _details_phase

    assert _details_phase({"risks": [{}]}) == "details-1"
    assert _details_phase({"cross-cutting-concerns": [{}]}) == "details-2"
    assert _details_phase({"cross-cutting-concerns": [{}], "architecture-delta": [{}]}) is None


def test_a_details_2_rollout_counts_by_its_narrative_blocks():
    from meridian.application.assistants.actions.details import details_missing

    doc_type = load_declaration().document_type("tdd")
    delta = {"architecture-delta": [{"op": "add"}]}

    def sections(after: dict[str, list[dict[str, object]]]) -> list[str | None]:
        return [f.section for f in details_missing("design-details-2", doc_type, after)]

    assert sections(delta) == ["rollout"]
    assert sections({**delta, "rollout": [{"markdown": "Ship x first."}]}) == []


def test_an_operation_counts_only_in_a_detail_of_its_own_contract():  # fix ruling b
    put = [{"name": "put", "input": "i", "output": "o", "errors": "none"}]
    contracts = [
        {"id": c, "parties": ["COMP-SRCH-01"], "operations": put}
        for c in ("CON-SRCH-07", "CON-SRCH-08")
    ]
    details = [
        {"contract": "CON-SRCH-07", "operations": ["CON-SRCH-07.put", "CON-SRCH-08.put"]},
        {"contract": "CON-SRCH-08", "operations": ["CON-SRCH-07.put"]},
    ]
    doc_type = load_declaration().document_type("low-level-tdd")
    findings = _phase_missing(
        "low-level-design-1",
        doc_type,
        {**DESIGN_1, "contract-details": details},
        COMPONENT,
        {"contracts": contracts},
    )
    assert [(f.item, f.message) for f in findings] == [
        ("CON-SRCH-08", "name CON-SRCH-08.put in the operations of a Contracts (detail) item")
    ]


def test_realizes_finding_names_the_ids():
    doc_type = load_declaration().document_type("low-level-tdd")
    summary = {"design-summary": [{"summary": "S.", "realizes": []}]}
    component = {**COMPONENT, "realizes": ["REQ-SRCH-001", "REQ-SRCH-004"]}
    findings = _phase_missing(
        "low-level-design-1", doc_type, {**DESIGN_1, **summary}, component, {}
    )
    assert [(f.field, f.message) for f in findings] == [
        (
            "realizes",
            "name in realizes the REQs that the TDD's item of this component realizes: "
            + "REQ-SRCH-001, REQ-SRCH-004",
        )
    ]


#: Design 2 of COMPONENT: a positive and a negative scenario of REQ-SRCH-001, each with a ref.
SUMMARY_2 = {"design-summary": [{"summary": "S.", "realizes": ["REQ-SRCH-001"]}]}
POSITIVE = {"id": "IS-SRCH1-01", "kind": "positive", "requirements": ["REQ-SRCH-001"],
            "contracts": ["CD-SRCH1-01"]}  # fmt: skip
NEGATIVE = {"id": "IS-SRCH1-02", "kind": "negative", "requirements": ["REQ-SRCH-001"],
            "errors": ["EH-SRCH1-01"]}  # fmt: skip
DESIGN_2 = {
    **SUMMARY_2,
    "integration-scenarios": [POSITIVE, NEGATIVE],
    "risks": [{"risk": "R.", "mitigation": "M."}],
    "architecture-delta": [{"op": "add"}],
}
ACS = [{"id": "AC-SRCH-001.1", "requirement": "REQ-SRCH-001"}]


def design_2(
    after: dict[str, object], parent: dict[str, object] | None = None
) -> list[tuple[str, str | None, str | None, str]]:
    doc_type = load_declaration().document_type("low-level-tdd")
    findings = _phase_missing(
        "low-level-design-2", doc_type, {**DESIGN_2, **after}, COMPONENT, parent or {}, acs=ACS
    )
    return [(f.code, f.section, f.item, f.message) for f in findings]


def test_design_2_with_both_scenarios_passes():
    assert design_2({}) == []


def test_fr_without_a_negative_scenario_is_missing():
    assert design_2({"integration-scenarios": [POSITIVE]}) == [
        (
            "low-level-design-2-missing",
            "integration-scenarios",
            "REQ-SRCH-001",
            "add a negative Integration Scenario whose requirements name REQ-SRCH-001"
            + " or one of its ACs",
        )
    ]


def test_a_rule_scenario_does_not_replace_the_positive_and_the_negative_one():
    rule = {**POSITIVE, "id": "IS-SRCH1-03", "kind": "rule"}
    assert design_2({"integration-scenarios": [POSITIVE, NEGATIVE, rule]}) == []
    assert [f[3].split(" Integration")[0] for f in design_2({"integration-scenarios": [rule]})] == [
        "add a positive",
        "add a negative",
    ]


def test_an_ac_of_the_fr_counts_for_the_fr():
    negative = {**NEGATIVE, "requirements": ["AC-SRCH-001.1"]}
    assert design_2({"integration-scenarios": [POSITIVE, negative]}) == []
    other = {**NEGATIVE, "requirements": ["AC-SRCH-002.1"]}
    assert [f[2] for f in design_2({"integration-scenarios": [POSITIVE, other]})] == [
        "REQ-SRCH-001"
    ]


def test_scenario_with_no_contract_or_error_is_refused():
    bare = {**NEGATIVE, "errors": []}
    assert design_2({"integration-scenarios": [POSITIVE, bare]}) == [
        (
            "low-level-design-2-scenario",
            "integration-scenarios",
            "IS-SRCH1-02",
            "name a contract detail in contracts or an error item in errors of IS-SRCH1-02",
        )
    ]


def test_tdd_delta_of_the_component_needs_a_parent_entry():
    contracts = [
        {"id": "CON-SRCH-01", "parties": ["COMP-SRCH-02", "COMP-SRCH-01"]},
        {"id": "CON-SRCH-02", "parties": ["COMP-SRCH-02"]},
    ]
    deltas = [
        {"id": "DELTA-SRCH-001", "subject": "Queue", "contract": "CON-SRCH-01"},  # by parties
        {"id": "DELTA-SRCH-002", "subject": "The Indexer cache"},  # by the subject
        {"id": "DELTA-SRCH-003", "subject": "Queue", "contract": "CON-SRCH-02"},  # not ours
    ]
    parent = {"contracts": contracts, "architecture-delta": deltas}
    message = "add one Architecture Delta item with parent_entry {0}: the TDD entry {0} is of"
    assert design_2({}, parent) == [
        (
            "low-level-design-2-missing",
            "architecture-delta",
            d,
            message.format(d) + " this component",
        )
        for d in ("DELTA-SRCH-001", "DELTA-SRCH-002")
    ]
    taken = [{"op": "add", "parent_entry": "DELTA-SRCH-001"}]
    assert [f[2] for f in design_2({"architecture-delta": taken}, parent)] == ["DELTA-SRCH-002"]


def test_design_1_writes_flows_and_needs_an_item():
    """low-level-flows §3.2: design 1 writes Flows with the sections it depends on."""
    from meridian.application.assistants.actions.low_level import PHASES

    assert "flows" in PHASES["low-level-design-1"].may_change
    assert "flows" in PHASES["low-level-design-1"].must_have
    assert "flows" not in PHASES["low-level-design-2"].may_change
    doc_type = load_declaration().document_type("low-level-tdd")
    no_flows = {k: v for k, v in DESIGN_1.items() if k != "flows"}
    findings = _phase_missing("low-level-design-1", doc_type, no_flows, COMPONENT, {})
    assert [(f.code, f.section) for f in findings] == [("low-level-design-1-missing", "flows")]


def test_design_1_checks_the_flow_coverage_of_its_output():
    """The gate's coverage runs on the run's output (a new item's label is its id there)."""
    doc_type = load_declaration().document_type("low-level-tdd")
    errors = [{"id": "E1", "failure": "F.", "handling": "H."},
              {"id": "E2", "failure": "G.", "handling": "H."}]  # fmt: skip
    flow = {"id": "F1", "name": "index a page", "implements": "CON-SRCH-09.drop",
            "endings": [{"name": "full", "kind": "error", "handles": "E1"}]}  # fmt: skip
    after = {**DESIGN_1, "error-handling": errors, "flows": [flow]}
    findings = _phase_missing("low-level-design-1", doc_type, after, COMPONENT, {})
    assert [(f.code, f.item) for f in findings] == [
        ("flow-error-unhandled", "E2"),
        ("flow-implements-unknown", "F1"),
    ]


def test_design_2_does_not_check_the_flow_coverage():
    """Design 2 cannot write Flows or Error Handling: a draft from before v16, whose design 1
    is done, must not fail each retry on an error item that no flow handles."""
    doc_type = load_declaration().document_type("low-level-tdd")
    after = {"error-handling": [{"id": "EH-SRCH1-01", "failure": "F.", "handling": "H."}],
             "contract-details": [], "integration-scenarios": [{"name": "S."}]}  # fmt: skip
    findings = _phase_missing("low-level-design-2", doc_type, after, COMPONENT, {})
    assert not [f for f in findings if f.code.startswith("flow-")]


def test_an_fr_whose_every_ac_is_proven_elsewhere_needs_no_scenario():
    entry = {"entry": "e1", "criterion": "AC-SRCH-001.1", "reason": "The search service."}
    summary = {"design-summary": [{**SUMMARY_2["design-summary"][0], "proven_elsewhere": [entry]}]}
    assert design_2({**summary, "integration-scenarios": []}) == [
        # the section still needs an item; the FR asks for none
        (
            "low-level-design-2-missing",
            "integration-scenarios",
            None,
            "a low-level-design-2 run writes Integration Scenarios: it has no item",
        )
    ]
    # one of two ACs elsewhere: the FR keeps its positive and its negative scenario
    doc_type = load_declaration().document_type("low-level-tdd")
    acs = [*ACS, {"id": "AC-SRCH-001.2", "requirement": "REQ-SRCH-001"}]
    after = {**DESIGN_2, **summary, "integration-scenarios": [POSITIVE]}
    found = _phase_missing("low-level-design-2", doc_type, after, COMPONENT, {}, acs=acs)
    assert [f.message for f in found] == [
        "add a negative Integration Scenario whose requirements name REQ-SRCH-001 or one of its ACs"
    ]


def test_design_2_cannot_drop_realizes_when_it_replaces_the_summary():
    doc_type = load_declaration().document_type("low-level-tdd")
    component = {**COMPONENT, "realizes": ["REQ-SRCH-001"]}
    dropped = {"design-summary": [{"summary": "S."}]}
    found = _phase_missing("low-level-design-2", doc_type, {**DESIGN_2, **dropped}, component, {})
    assert [(f.section, f.field) for f in found] == [("design-summary", "realizes")]
