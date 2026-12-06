"""Structured contracts and the flows that name their operations (design-review-loop §2a):
the operation reference `<contract id>.<operation name>`, checked by code."""

import copy

import pytest
from docmodel_fixtures import _stored

from meridian.application.docmodel import (
    check_against_parent,
    check_contracts,
    check_document,
    cite_ids,
    load_declaration,
    op_refs,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.domain.authoring import LabelsInvalid, to_change_ops
from meridian.domain.docmodel import DocFinding, DocumentContent, id_regex

D = load_declaration()
COMPONENTS = tuple(
    {"id": f"COMP-LIB-0{n}", "name": name, "op": "add", "responsibility": "Does."}
    for n, name in ((1, "desk"), (3, "reminders"), (4, "catalog"))
)
STEPS = (
    "1. The desk closes the loan. 2. The desk sends CON-LIB-02.loan_closed to the reminder service."
)


def op(name: str, **extra: object) -> dict[str, object]:
    return {"name": name, "input": "loan id", "output": "none", "errors": "none", **extra}


def contract(*ops: dict[str, object], id: str = "CON-LIB-02") -> dict[str, object]:
    return {"id": id, "name": "loan events", "kind": "event", "op": "add",
            "parties": ["COMP-LIB-01", "COMP-LIB-03"], "provider": "COMP-LIB-01",
            "description": "Loan events.",
            "operations": list(ops)}  # fmt: skip


def flow(uses: list[str], steps: str = STEPS, id: str = "FLOW-LIB-01") -> dict[str, object]:
    return {"id": id, "name": "return a book", "uses": uses, "steps": steps}


def tdd(contracts: list[dict[str, object]], flows: list[dict[str, object]]) -> DocumentContent:
    return DocumentContent(
        document_type="tdd",
        prefix="LIB",
        narrative={},
        structured={"components": COMPONENTS, "contracts": tuple(contracts),
                    "key-flows": tuple(flows)},
    )  # fmt: skip


CLOSED = op("loan_closed", writes=["COMP-LIB-03"])
GOOD = tdd([contract(CLOSED)], [flow(["CON-LIB-02.loan_closed"])])


def codes(findings: list[DocFinding]) -> list[str]:
    return [f.code for f in findings]


def check(content: DocumentContent) -> list[DocFinding]:
    return check_contracts(D, content)


def test_op_refs_finds_each_reference_in_a_text() -> None:
    contract_id = id_regex("CON-{prefix}-NN", "LIB")
    text = "send CON-LIB-02.loan_closed, then CON-LIB-2.x, CON-LIB-02. and CON-LIB-09.lost_it"
    assert op_refs(text, contract_id) == [("CON-LIB-02", "loan_closed"), ("CON-LIB-09", "lost_it")]


def test_good_fixture_has_no_contract_finding() -> None:
    assert check_contracts(D, GOOD) == []
    on_them = [
        f
        for f in check_document(D, GOOD)
        if f.section in ("contracts", "key-flows") and f.code not in COMPLETENESS_CODES
    ]
    assert on_them == []


def test_uses_names_an_operation_the_contract_does_not_have() -> None:
    found = check(tdd([contract(CLOSED)], [flow(["CON-LIB-02.loan_ended"], "1. Close.")]))
    assert "op-ref-unknown" in codes(found)
    [unknown] = [f for f in found if f.code == "op-ref-unknown"]
    assert (unknown.section, unknown.item, unknown.field) == ("key-flows", "FLOW-LIB-01", "uses")
    assert "CON-LIB-02 has no operation loan_ended" in unknown.message


def test_a_step_names_an_unknown_contract() -> None:
    steps = "1. The desk sends CON-LIB-09.loan_closed."
    found = check(tdd([contract(CLOSED)], [flow(["CON-LIB-02.loan_closed"], steps)]))
    assert "op-ref-unknown" in codes(found)
    [unknown] = [f for f in found if f.code == "op-ref-unknown"]
    assert (unknown.field, unknown.message) == (
        "steps",
        "CON-LIB-09.loan_closed names no item of Contracts",
    )


def test_a_step_names_an_op_not_in_uses() -> None:
    steps = STEPS + " 3. The desk sends CON-LIB-02.loan_opened."
    content = tdd([contract(CLOSED, op("loan_opened"))], [flow(["CON-LIB-02.loan_closed"], steps)])
    found = check(content)
    assert "flow-op-unlisted" in codes(found)
    [unlisted] = [f for f in found if f.code == "flow-op-unlisted"]
    assert (unlisted.item, unlisted.field) == ("FLOW-LIB-01", "steps")
    assert "CON-LIB-02.loan_opened" in unlisted.message


def test_an_operation_no_flow_uses_is_unused() -> None:
    t_unused_op = tdd([contract(CLOSED, op("loan_lost"))], [flow(["CON-LIB-02.loan_closed"])])
    found = check(t_unused_op)
    assert codes(found) == ["contract-op-unused"]
    assert (found[0].section, found[0].item, found[0].field) == (
        "contracts",
        "CON-LIB-02",
        "operations[2].name",
    )


def test_outside_flows_clears_unused() -> None:
    lost = op("loan_lost", outside_flows="A nightly job calls it; no key flow shows it.")
    assert check(tdd([contract(CLOSED, lost)], [flow(["CON-LIB-02.loan_closed"])])) == []


def test_writes_a_non_party_is_refused() -> None:
    writes_catalog = op("loan_closed", writes=["COMP-LIB-04"])
    found = check(tdd([contract(writes_catalog)], [flow(["CON-LIB-02.loan_closed"])]))
    assert "contract-writes-party" in codes(found)
    [bad] = [f for f in found if f.code == "contract-writes-party"]
    assert (bad.item, bad.field) == ("CON-LIB-02", "operations[1].writes")
    assert "COMP-LIB-04" in bad.message


def test_check_document_runs_the_contract_checks() -> None:
    writes_catalog = op("loan_closed", writes=["COMP-LIB-04"])
    content = tdd([contract(writes_catalog)], [flow(["CON-LIB-02.loan_closed"])])
    assert "contract-writes-party" in codes(check_document(D, content))


def test_rename_of_an_operation_flags_each_flow_that_names_the_old_one() -> None:
    renamed = contract(op("loan_ended", writes=["COMP-LIB-03"]))
    flows = [
        flow(["CON-LIB-02.loan_closed"]),
        flow(["CON-LIB-02.loan_closed"], "1. Close.", id="FLOW-LIB-02"),
    ]
    found = check(tdd([renamed], flows))
    unknown = [(f.item, f.field) for f in found if f.code == "op-ref-unknown"]
    assert unknown == [("FLOW-LIB-01", "uses"), ("FLOW-LIB-01", "steps"), ("FLOW-LIB-02", "uses")]


# -- the low-level TDD: operation refs into the parent ----------------------------------------


def _low(operations: list[str], component: str | None = None) -> DocumentContent:
    detail = {"id": "CD-LIB3-01", "contract": "CON-LIB-02", "operations": operations,
              "detail": "The fields."}  # fmt: skip
    link = {"parent-tdd-link": ({"tdd": "t", "component": component},)} if component else {}
    return DocumentContent(
        document_type="low-level-tdd",
        prefix="LIB3",
        narrative={},
        structured={"contract-details": (detail,), **link},
    )


PARENT = _stored(
    "tdd",
    "LIB",
    {
        "components": list(COMPONENTS),
        "contracts": [contract(CLOSED), contract(op("loan_lost"), id="CON-LIB-05")],
    },
)


def _against_parent(content: DocumentContent) -> list[DocFinding]:
    """The findings but the gaps: these documents have no flows."""
    return [
        f
        for f in check_against_parent(D, content, {"tdd": PARENT})
        if f.code not in ("ref-uncovered", "operation-not-built")
    ]


def test_a_low_level_operation_of_another_contract_is_refused() -> None:  # fix ruling b
    [other] = [
        f for f in _against_parent(_low(["CON-LIB-05.loan_lost"])) if f.code == "op-ref-contract"
    ]
    assert (other.item, other.field) == ("CD-LIB3-01", "operations")
    assert other.message == (
        "CON-LIB-05.loan_lost is an operation of CON-LIB-05; this item details CON-LIB-02"
    )


def test_the_component_of_the_parent_link_is_a_party_of_each_contract_it_details() -> None:
    assert _against_parent(_low(["CON-LIB-02.loan_closed"], "COMP-LIB-01")) == []
    [not_party] = _against_parent(_low(["CON-LIB-02.loan_closed"], "COMP-LIB-04"))
    assert (not_party.code, not_party.item, not_party.field) == (
        "contract-not-party",
        "CD-LIB3-01",
        "contract",
    )
    assert not_party.message == (
        "COMP-LIB-04 is not a party of CON-LIB-02; a Contracts (detail) item details a"
        " contract of this component"
    )


def test_low_level_operation_not_in_the_parent_is_unknown() -> None:
    low = _low(["CON-LIB-02.loan_closed", "CON-LIB-02.loan_gone"])
    found = [f for f in check_against_parent(D, low, {"tdd": PARENT}) if f.code != "ref-uncovered"]
    assert [(f.code, f.item, f.field) for f in found] == [
        ("op-ref-unknown", "CD-LIB3-01", "operations")
    ]
    assert "CON-LIB-02.loan_gone" in found[0].message


def test_a_low_level_operation_value_has_the_reference_form() -> None:
    found = [
        f
        for f in check_document(D, _low(["CON-LIB-02"]))
        if f.section == "contract-details" and f.code not in COMPLETENESS_CODES
    ]
    assert [(f.code, f.field) for f in found] == [("ref-malformed", "operations")]


def test_a_cite_of_an_operation_is_its_contract() -> None:
    """A cite names a parent item: the state view reads its item hash (DEC-0022)."""
    low = _stored("low-level-tdd", "LIB3", {"contract-details": [
        {"id": "CD-LIB3-01", "name": "cd", "contract": "CON-LIB-02",
         "operations": ["CON-LIB-02.loan_closed"], "detail": "d"}]})  # fmt: skip
    assert cite_ids(D, D.document_type("low-level-tdd"), low) == ["CON-LIB-02"]


# -- a suggestion: labels in an operation ref; a dropped record (owner ruling B) -------------

BASE = _stored(
    "tdd",
    "LIB",
    {
        "components": list(COMPONENTS),
        "contracts": [contract(CLOSED, op("loan_lost", outside_flows="A nightly job."))],
        "key-flows": [flow(["CON-LIB-02.loan_closed"])],
    },
)


def _replace(ops: list[dict[str, object]], **extra: object) -> dict[str, object]:
    item = {k: v for k, v in contract(*ops).items() if k != "id"}
    return {"section": "contracts", "action": "replace", "block_id": "blk-CON-LIB-02",
            "item": item, **extra}  # fmt: skip


def test_a_suggestion_that_drops_a_record_is_refused() -> None:
    with pytest.raises(LabelsInvalid) as caught:
        to_change_ops(D, "tdd", [_replace([CLOSED])], BASE)
    [dropped] = caught.value.findings
    assert (dropped.code, dropped.item, dropped.field) == (
        "record-dropped",
        "CON-LIB-02",
        "operations",
    )
    assert "loan_lost" in dropped.message
    assert "list it in remove to delete it, or copy it back" in dropped.message


def test_a_dropped_record_listed_in_remove_is_deleted() -> None:
    [replace] = to_change_ops(D, "tdd", [_replace([CLOSED], remove=["loan_lost"])], BASE)
    assert [o["name"] for o in replace.fields["operations"]] == ["loan_closed"]  # type: ignore[index, union-attr]


def test_a_label_in_an_operation_ref_becomes_the_contract_id() -> None:
    new = {**{k: v for k, v in contract(op("loan_renewed")).items() if k != "id"}, "label": "NEW-9"}
    renew = {"name": "renew a book", "uses": ["NEW-9.loan_renewed"],
             "steps": "1. The desk sends NEW-9.loan_renewed."}  # fmt: skip
    changes = [
        {"section": "contracts", "action": "insert", "after": None, "item": new},
        {"section": "key-flows", "action": "insert", "after": None, "item": renew},
    ]
    ops = to_change_ops(D, "tdd", changes, BASE)
    flows = [o.fields for o in ops if o.fields and "uses" in o.fields]
    assert [f["uses"] for f in flows] == [["CON-LIB-03.loan_renewed"]]  # type: ignore[index]


def _inserted_pair() -> list[dict[str, object]]:
    comp = {"label": "NEW-1", "name": "audit", "responsibility": "Audits."}
    con = {**{k: v for k, v in contract(op("audited", writes=["NEW-1"])).items() if k != "id"},
           "label": "NEW-2", "parties": ["COMP-LIB-01", "NEW-1"]}  # fmt: skip
    return [
        {"section": "components", "action": "insert", "after": None, "item": comp},
        {"section": "contracts", "action": "insert", "after": None, "item": con},
    ]


def test_to_change_ops_does_not_change_its_input() -> None:
    changes = _inserted_pair()
    before = copy.deepcopy(changes)
    to_change_ops(D, "tdd", changes, BASE)
    assert changes == before


def test_to_change_ops_twice_gives_the_same_ops() -> None:
    changes = _inserted_pair()
    first = to_change_ops(D, "tdd", changes, BASE)
    assert to_change_ops(D, "tdd", changes, BASE) == first


def test_to_change_ops_replace_does_not_change_its_input() -> None:
    """MERIDIAN-84: the replace path also rewrites labels inside nested records."""
    comp = {"label": "NEW-1", "name": "audit", "responsibility": "Audits."}
    changes = [
        {"section": "components", "action": "insert", "after": None, "item": comp},
        _replace([CLOSED, op("loan_lost", writes=["NEW-1"], outside_flows="A nightly job.")]),
    ]
    before = copy.deepcopy(changes)
    ops = to_change_ops(D, "tdd", changes, BASE)
    assert changes == before
    replaced = next(o for o in ops if o.fields and "operations" in o.fields)
    writes = [o.get("writes") for o in replaced.fields["operations"]]  # type: ignore[index, union-attr]
    assert writes[1] != ["NEW-1"]  # the op's copy holds the rewritten label, not the input's


def test_build_first_draft_does_not_change_its_payload() -> None:
    """MERIDIAN-84: the label rewrite edits nested records (an operation's `writes`) in place,
    so the stored items must not share them with the agent's payload."""
    from meridian.domain.authoring.changes import build_first_draft

    con = {**{k: v for k, v in contract(op("audited", writes=["C1"])).items() if k not in ("id", "provider")},
           "label": "K1", "parties": ["C1"]}  # fmt: skip
    payload = {"structured": {"components": [{"label": "C1", "name": "audit", "op": "add",
                                              "responsibility": "Audits."}],
                              "contracts": [con]}}  # fmt: skip
    before = copy.deepcopy(payload)
    stored, _ = build_first_draft(D, "tdd", "LIB", payload, "agent:x")
    assert payload == before
    [built] = stored.structured["contracts"]
    assert built["operations"][0]["writes"] != ["C1"]  # type: ignore[index]  # rewritten in the copy
