"""The code checks of the low-level Flows section (low-level-flows §3.3): a flow's form on
every save, its coverage of Error Handling and Contracts (detail) at the Ratify gate only.

The example is a library loan: `renew` holds the loan's row lock from s1 on, and each of its
endings must release it, or say why it keeps it."""

import copy

from docmodel_fixtures import _stored

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    check_flows,
    flow_coverage,
    load_declaration,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
LOW = D.document_type("low-level-tdd")
LOCK = "loan_row_lock"
RENEW = {
    "id": "LF-LIB3-01",
    "name": "renew",
    "implements": "CON-LIB-02.renew",
    "inputs": ["loan_id"],
    "steps": [
        {"step": "s1", "actor": "LoanService", "action": "locks the loan row",
         "uses": ["loan_id"], "gives": ["due_date"], "takes": [LOCK]},
        {"step": "s2", "actor": "LoanService", "action": "asks the catalog for holds",
         "calls": "CON-LIB-05.holds_of", "uses": ["loan_id"], "reads": ["book_id"],
         "gives": ["holds"]},
        {"step": "s3", "actor": "LoanService", "action": "moves the due date",
         "uses": ["due_date", "holds"]},
    ],
    "endings": [
        {"name": "renewed", "kind": "success", "after": "s3", "writes": "the new due date",
         "releases": [LOCK], "returns": "due_date"},
        {"name": "on_hold", "kind": "error", "after": "s2", "handles": "EH-LIB3-01",
         "writes": "nothing", "releases": [LOCK], "returns": "OnHold"},
    ],
}  # fmt: skip
ERRORS = [{"id": "EH-LIB3-01", "failure": "the book is on hold", "handling": "refuse"}]
DETAILS = [{"id": "CD-LIB3-01", "contract": "CON-LIB-02", "operations": ["CON-LIB-02.renew"],
            "detail": "The fields."}]  # fmt: skip


def low(
    flows: list[dict[str, object]],
    errors: list[dict[str, object]] = ERRORS,
    details: list[dict[str, object]] = DETAILS,
) -> DocumentContent:
    return DocumentContent(
        document_type="low-level-tdd",
        prefix="LIB3",
        narrative={},
        structured={"flows": tuple(flows), "error-handling": tuple(errors),
                    "contract-details": tuple(details)},
    )  # fmt: skip


def renew(**change: object) -> dict[str, object]:
    flow = copy.deepcopy(RENEW)
    flow.update(change)
    return flow


def found(findings: list[DocFinding]) -> list[tuple[str, str | None, str | None]]:
    return [(f.code, f.item, f.field) for f in findings]


def test_a_whole_flow_has_no_flow_finding() -> None:
    assert check_flows(D, low([RENEW])) == []
    assert [f for f in check_document(D, low([RENEW])) if f.section == "flows"] == []


def test_an_ending_that_leaves_a_taken_lock_is_found() -> None:
    """Seed 4 of the design: the lock is taken, and one ending does not release it."""
    flow = renew()
    flow["endings"][1]["releases"] = []  # type: ignore[index]
    [finding] = check_flows(D, low([flow]))
    assert found([finding]) == [("flow-release-missing", "LF-LIB3-01", "endings[2].releases")]
    assert finding.message == (
        f"the ending on_hold does not release {LOCK}, which a step up to s2 takes: add it to"
        " releases, or say in keeps why it is kept"
    )


def test_keeps_says_why_a_taken_resource_stays() -> None:
    flow = renew()
    flow["endings"][1].update(releases=[], keeps="the next step of the desk releases it")  # type: ignore[index]
    assert check_flows(D, low([flow])) == []


def test_only_what_the_steps_up_to_after_take_needs_a_release() -> None:
    flow = renew()
    flow["steps"][2]["takes"] = ["receipt_printer"]  # type: ignore[index]
    # on_hold ends after s2: the printer that s3 takes is not its to release
    assert found(check_flows(D, low([flow]))) == [
        ("flow-release-missing", "LF-LIB3-01", "endings[1].releases")
    ]


def test_an_error_ending_names_its_error_handling_entry() -> None:
    flow = renew()
    del flow["endings"][1]["handles"]  # type: ignore[attr-defined]
    findings = check_flows(D, low([flow], errors=[{**ERRORS[0], "outside_flows": "the desk"}]))
    assert found(findings) == [("flow-error-ending", "LF-LIB3-01", "endings[2].handles")]


def test_a_value_used_before_it_is_given_is_found() -> None:
    flow = renew()
    flow["steps"][0]["uses"] = ["loan_id", "holds"]  # type: ignore[index]
    [finding] = check_flows(D, low([flow]))
    assert found([finding]) == [("flow-value-unknown", "LF-LIB3-01", "steps[1].uses")]
    assert finding.message == (
        "step s1 uses holds: name it in inputs, in the step's reads, or in the gives of an"
        " earlier step"
    )


def test_a_value_from_inputs_reads_or_earlier_gives_is_known() -> None:
    flow = renew()
    flow["steps"][2]["uses"] = ["loan_id", "due_date", "holds", "today"]  # type: ignore[index]
    assert found(check_flows(D, low([flow]))) == [
        ("flow-value-unknown", "LF-LIB3-01", "steps[3].uses")
    ]
    flow["steps"][2]["reads"] = ["today"]  # type: ignore[index]
    assert check_flows(D, low([flow])) == []


def test_an_ending_after_no_step_is_found() -> None:
    flow = renew()
    flow["endings"][1]["after"] = "s9"  # type: ignore[index]
    [finding] = check_flows(D, low([flow]))
    assert found([finding]) == [("flow-step-after", "LF-LIB3-01", "endings[2].after")]
    assert finding.message == "the ending on_hold is after s9, which is not a step of the flow"


def test_an_error_handling_entry_no_ending_handles_is_found() -> None:
    """Seed 2 of the design: an ending is removed, so its EH entry is named by no ending."""
    flow = renew()
    flow["endings"] = flow["endings"][:1]  # type: ignore[index]
    [finding] = flow_coverage(LOW, low([flow]).structured)
    assert found([finding]) == [("flow-error-unhandled", "EH-LIB3-01", None)]
    assert finding.section == "error-handling"
    assert finding.message == (
        "no flow ending handles EH-LIB3-01: name it in the handles of an ending, or say in"
        " outside_flows why no flow handles it"
    )


def test_outside_flows_says_why_no_ending_handles_an_entry() -> None:
    errors = [*ERRORS, {"id": "EH-LIB3-02", "failure": "the log is full", "handling": "drop",
                        "outside_flows": "the logger handles it in every flow"}]  # fmt: skip
    assert flow_coverage(LOW, low([RENEW], errors=errors).structured) == []


def test_a_flow_implements_an_operation_that_a_contract_detail_names() -> None:
    findings = flow_coverage(LOW, low([renew(implements="CON-LIB-02.return_book")]).structured)
    assert found(findings) == [("flow-implements-unknown", "LF-LIB3-01", "implements")]
    assert flow_coverage(LOW, low([renew(implements=None)]).structured) == []  # an internal flow


def test_the_coverage_codes_gate_ratify_and_never_refuse_a_save() -> None:
    """A design 1 save may write Error Handling before the flows that handle it."""
    assert {"flow-error-unhandled", "flow-implements-unknown"} <= COMPLETENESS_CODES
    form = {"flow-release-missing", "flow-error-ending", "flow-value-unknown", "flow-step-after"}
    assert not form & COMPLETENESS_CODES
    no_flows = [f.code for f in check_document(D, low([], details=[]))]
    assert "flow-error-unhandled" in no_flows


def test_a_type_without_flows_has_no_flow_check() -> None:
    assert check_flows(load_declaration(15), low([renew(steps=[])])) == []


def test_a_bad_call_or_implements_is_found_against_the_parent() -> None:
    contract = {"id": "CON-LIB-02", "name": "loans", "kind": "api", "op": "add",
                "parties": ["COMP-LIB-03"], "description": "Loans.",
                "operations": [{"name": "renew", "input": "loan id", "output": "due date",
                                "errors": "OnHold"}]}  # fmt: skip
    parent = _stored("tdd", "LIB", {"contracts": [contract]})
    findings = [
        f for f in check_against_parent(D, low([RENEW]), {"tdd": parent}) if f.section == "flows"
    ]
    # CON-LIB-05 is not in the parent: its operation is unknown; `renew` resolves
    assert found(findings) == [("op-ref-unknown", "LF-LIB3-01", "steps[2].calls")]
