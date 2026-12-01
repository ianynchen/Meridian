"""The code checks of a plan's work orders (docs/components/plan.md §5.1, checks 4 to 7).

The example is the library loan of the flow tests: `renew` handles "the book is on hold",
and `remind` is a second flow that the first work order does not build."""

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    describe_checks,
    load_declaration,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
META = {"block_id": "b", "authored_by": "agent:x"}


def _flow(flow_id: str, op: str, handles: str) -> dict[str, object]:
    return {
        **META, "id": flow_id, "name": op, "implements": f"CON-LIB-02.{op}", "inputs": [],
        "steps": [{"step": "s1", "actor": "LoanService", "action": "acts"}],
        "endings": [{"name": "refused", "kind": "error", "after": "s1", "handles": handles,
                     "writes": "nothing", "returns": "an error"}],
    }  # fmt: skip


LOW = StoredContent(
    document_type="low-level-tdd",
    prefix="LIB3",
    document_header="h",
    section_headers={},
    narrative={},
    structured={
        "internal-structure": (
            {**META, "module": "Loan service", "responsibility": "renews"},
            {**META, "module": "Reminder job", "responsibility": "reminds"},
        ),
        "contract-details": (
            {**META, "id": "CD-LIB3-01", "contract": "CON-LIB-02",
             "operations": ["CON-LIB-02.renew"], "detail": "d"},
            {**META, "id": "CD-LIB3-02", "contract": "CON-LIB-02",
             "operations": ["CON-LIB-02.remind"], "detail": "d"},
        ),
        "error-handling": (
            {**META, "id": "EH-LIB3-01", "failure": "the book is on hold", "handling": "refuse"},
            {**META, "id": "EH-LIB3-02", "failure": "no address", "handling": "skip"},
        ),
        "flows": (
            _flow("LF-LIB3-01", "renew", "EH-LIB3-01"),
            _flow("LF-LIB3-02", "remind", "EH-LIB3-02"),
        ),
        "integration-scenarios": (
            {**META, "id": "IS-LIB3-01", "name": "renew", "contracts": ["CD-LIB3-01"],
             "errors": ["EH-LIB3-01"]},
            {**META, "id": "IS-LIB3-02", "name": "remind", "contracts": ["CD-LIB3-02"],
             "errors": ["EH-LIB3-02"]},
        ),
    },
)  # fmt: skip
RENEW = {
    "id": "WO-LIB3-01", "title": "Renew a loan", "goal": "A reader can renew a loan.",
    "builds": ["LF-LIB3-01", "CD-LIB3-01"], "proof": ["IS-LIB3-01"], "area": ["Loan service"],
}  # fmt: skip
REMIND = {
    "id": "WO-LIB3-02", "title": "Remind", "goal": "A reader gets a reminder.",
    "builds": ["LF-LIB3-02", "CD-LIB3-02"], "proof": ["IS-LIB3-02"],
    "depends_on": ["WO-LIB3-01"], "area": ["Reminder job"],
}  # fmt: skip


def plan(*orders: dict[str, object]) -> DocumentContent:
    return DocumentContent(
        document_type="plan",
        prefix="LIB3",
        narrative={},
        structured={
            "parent-low-level-tdd-link": ({"low_level_tdd": "x"},),
            "plan-summary": ({"goal": "Loans renew.", "checks": ["scripts/check.sh"]},),
            "work-orders": tuple(orders),
        },
    )


def codes(findings: list[DocFinding]) -> list[str]:
    return [f.code for f in findings if f.code.startswith("work-order-")]


def own(*orders: dict[str, object]) -> list[DocFinding]:
    return [f for f in check_document(D, plan(*orders)) if f.code.startswith("work-order-")]


def against(*orders: dict[str, object]) -> list[DocFinding]:
    found = check_against_parent(D, plan(*orders), {"low-level-tdd": LOW})
    return [f for f in found if f.code.startswith("work-order-")]


def test_a_good_plan_has_no_finding() -> None:
    assert check_document(D, plan(RENEW, REMIND)) == []
    assert check_against_parent(D, plan(RENEW, REMIND), {"low-level-tdd": LOW}) == []


def test_a_work_order_needs_a_proof_or_a_reason() -> None:
    neither = {k: v for k, v in RENEW.items() if k != "proof"}
    [finding] = own(neither)
    assert (finding.code, finding.item, finding.field) == (
        "work-order-proof", "WO-LIB3-01", "proof",
    )  # fmt: skip
    assert "no_proof" in finding.message
    assert own(neither | {"no_proof": "It makes the table only; the migration runs."}) == []
    assert own(neither | {"no_proof": "  "}) != []


def test_a_work_order_has_not_both() -> None:
    [finding] = own(RENEW | {"no_proof": "none"})
    assert finding.code == "work-order-proof" and "keep one" in finding.message


def test_a_cycle_through_other_work_orders() -> None:
    first = RENEW | {"depends_on": ["WO-LIB3-02"]}
    assert [(f.code, f.item) for f in own(first, REMIND)] == [
        ("work-order-cycle", "WO-LIB3-01"),
        ("work-order-cycle", "WO-LIB3-02"),
    ]


def test_a_work_order_that_names_itself_is_ref_self_only() -> None:
    found = check_document(D, plan(RENEW | {"depends_on": ["WO-LIB3-01"]}))
    assert [f.code for f in found] == ["ref-self"]


def test_an_area_is_a_module_of_the_parent_whatever_its_case() -> None:
    assert against(RENEW | {"area": ["  loan SERVICE "]}, REMIND) == []
    [finding] = against(
        RENEW | {"area": ["Loans"]}, REMIND | {"area": ["Loan service", "Reminder job"]}
    )
    assert (finding.code, finding.item) == ("work-order-area-unknown", "WO-LIB3-01")
    assert "Loan service, Reminder job" in finding.message


def test_a_module_in_no_area_stops_ratify_and_not_a_save() -> None:
    [finding] = against(RENEW, REMIND | {"area": ["Loan service"]})
    assert finding.code == "work-order-module-unused" and "'Reminder job'" in finding.message
    assert finding.code in COMPLETENESS_CODES


def test_a_scenario_needs_the_flow_that_handles_its_error() -> None:
    # IS-LIB3-02 tests EH-LIB3-02, which only LF-LIB3-02 handles; WO-LIB3-01 does not build it.
    first = RENEW | {
        "proof": ["IS-LIB3-01", "IS-LIB3-02"],
        "builds": ["LF-LIB3-01", "CD-LIB3-01", "CD-LIB3-02"],
    }
    second = REMIND | {"proof": [], "no_proof": "The scenario is in the first work order."}
    found = against(first, second | {"builds": ["LF-LIB3-02"]})
    assert codes(found) == ["work-order-proof-unbuilt"] * 2
    assert all(f.item == "WO-LIB3-01" and "IS-LIB3-02" in f.message for f in found)
    assert "implements or calls an operation of CD-LIB3-02 (LF-LIB3-02)" in found[0].message
    assert "a flow that handles EH-LIB3-02 (LF-LIB3-02)" in found[1].message


def test_a_scenario_needs_its_contract_detail() -> None:
    [finding] = against(
        RENEW | {"builds": ["LF-LIB3-01"]},
        REMIND | {"builds": ["LF-LIB3-02", "CD-LIB3-02", "CD-LIB3-01"]},
    )
    assert finding.code == "work-order-proof-unbuilt" and "needs CD-LIB3-01" in finding.message


def test_what_a_work_order_depends_on_counts_as_built() -> None:
    # WO-LIB3-02 proves the renew scenario; the flow is in WO-LIB3-01, which it depends on.
    first = RENEW | {"proof": [], "no_proof": "Proved by the second work order."}
    second = REMIND | {"proof": ["IS-LIB3-01", "IS-LIB3-02"]}
    assert against(first, second) == []
    assert codes(against(first, second | {"depends_on": []})) == ["work-order-proof-unbuilt"] * 3


def test_a_dependency_through_a_second_work_order_counts() -> None:
    # WO-03 proves the renew scenario; WO-03 -> WO-02 -> WO-01, and WO-01 builds the flow.
    first = RENEW | {"proof": [], "no_proof": "Proved by the third work order."}
    third = {
        "id": "WO-LIB3-03", "title": "Prove", "goal": "The renew scenario passes.",
        "builds": ["CD-LIB3-01"], "proof": ["IS-LIB3-01"], "depends_on": ["WO-LIB3-02"],
        "area": ["Loan service"],
    }  # fmt: skip
    assert against(first | {"builds": ["LF-LIB3-01"]}, REMIND, third) == []
    assert (
        codes(against(first, REMIND | {"depends_on": []}, third))
        == ["work-order-proof-unbuilt"] * 2
    )  # the flow of the detail, and the flow that handles the error


def test_one_flow_of_two_that_use_an_operation_is_sufficient() -> None:
    # A second flow calls CON-LIB-02.renew; the renew scenario does not need it built.
    caller = _flow("LF-LIB3-03", "bulk", "EH-LIB3-02") | {
        "steps": [
            {"step": "s1", "actor": "LoanService", "action": "renews", "calls": "CON-LIB-02.renew"}
        ]
    }
    structured = LOW.structured | {"flows": (*LOW.structured["flows"], caller)}
    low = LOW.model_copy(update={"structured": structured})
    remind = REMIND | {"builds": ["LF-LIB3-02", "CD-LIB3-02", "LF-LIB3-03"]}
    found = check_against_parent(D, plan(RENEW, remind), {"low-level-tdd": low})
    assert codes(found) == []


def test_a_scenario_that_cites_nothing_and_text_that_is_an_id_need_nothing() -> None:
    quiet = {**META, "id": "IS-LIB3-02", "name": "remind", "given": "CD-LIB3-01"}
    scenarios = (LOW.structured["integration-scenarios"][0], quiet)
    low = LOW.model_copy(
        update={"structured": LOW.structured | {"integration-scenarios": scenarios}}
    )
    lone = REMIND | {"depends_on": []}
    assert codes(check_against_parent(D, plan(RENEW, lone), {"low-level-tdd": low})) == []


def test_a_parent_with_no_module_accepts_each_area() -> None:
    low = LOW.model_copy(update={"structured": LOW.structured | {"internal-structure": ()}})
    found = check_against_parent(D, plan(RENEW | {"area": ["x"]}, REMIND), {"low-level-tdd": low})
    assert codes(found) == []


def test_malformed_work_orders_give_findings_and_no_exception() -> None:
    bad = plan(
        "not an item",  # type: ignore[arg-type]
        {"id": 7, "builds": "LF-LIB3-01"},
        RENEW | {"depends_on": [{"a": 1}, "WO-LIB3-99"], "proof": [["IS-LIB3-01"]], "area": "x"},
    )
    own_codes = {f.code for f in check_document(D, bad)}
    assert "item-malformed" in own_codes and "work-order-proof" in own_codes
    check_against_parent(D, bad, {"low-level-tdd": LOW})  # no exception


def test_no_parent_no_finding() -> None:
    assert check_against_parent(D, plan(RENEW | {"area": ["x"]}), {}) == []


def test_the_checks_are_in_the_description() -> None:
    lines = [line for line in describe_checks(D, "plan") if line.startswith("work-orders: ")]
    assert "work-orders: an item has proof, or no_proof with text; not both" in lines
    assert any("depends on itself" in line for line in lines)
    assert any("module of an item of the parent" in line for line in lines)
    assert any("a flow with an ending that handles" in line for line in lines)
    assert not any("no_proof" in line for line in describe_checks(D, "low-level-tdd"))
