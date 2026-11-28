import pytest
from docmodel_fixtures import _stored

from meridian.application.assistants.groups import (
    Group,
    coherence_groups,
    groups_part,
    touched,
)
from meridian.application.docmodel import item_graph, load_declaration

DECL = load_declaration()


def _op(name: str) -> dict[str, object]:
    return {"name": name, "input": "i", "output": "o", "errors": "none"}


def _tdd():  # type: ignore[no-untyped-def]
    """Two components; CON-PRI-05 between both, CON-PRI-06 of COMP-PRI-02 only."""
    contract = {"kind": "api", "op": "add", "description": "d"}
    return _stored(
        "tdd",
        "PRI",
        {
            "solution-options": [
                {"id": "OPT-PRI-01", "name": "queue", "state": "chosen"},
                {"id": "OPT-PRI-02", "name": "poll", "state": "rejected"},
            ],
            "design-summary": [{"name": "summary", "summary": "a queue", "realizes": []}],
            "current-architecture": [
                {"name": "ca-runner", "entity": "#draft-runner", "kind": "component"},
                {"name": "ca-store", "entity": "#store", "kind": "component"},
            ],
            "components": [
                {"id": "COMP-PRI-01", "name": "a", "op": "add", "responsibility": "r"},
                {
                    "id": "COMP-PRI-02",
                    "name": "b",
                    "op": "change",
                    "responsibility": "r",
                    "existing": "#draft-runner",
                },
            ],
            "contracts": [
                {
                    "id": "CON-PRI-05",
                    "name": "c5",
                    "parties": ["COMP-PRI-01", "COMP-PRI-02"],
                    "operations": [_op("enqueue")],
                    **contract,
                },
                {
                    "id": "CON-PRI-06",
                    "name": "c6",
                    "parties": ["COMP-PRI-02"],
                    "operations": [_op("add_failed_cleanups")],
                    **contract,
                },
            ],
            "key-flows": [
                {"id": "FLOW-PRI-01", "name": "f1", "uses": ["CON-PRI-05.enqueue"], "steps": "1."},
                {
                    "id": "FLOW-PRI-02",
                    "name": "f2",
                    "uses": ["CON-PRI-06.add_failed_cleanups"],
                    "steps": "1. call CON-PRI-06.add_failed_cleanups.",
                },
            ],
            "design-decisions": [
                {"id": "DD-PRI-01", "question": "retry in COMP-PRI-01?", "state": "decided"},
                {"id": "DD-PRI-02", "question": "page size?", "state": "pending"},
            ],
            "risks": [{"name": "risk", "risk": "CON-PRI-06 is slow", "mitigation": "m"}],
            "architecture-delta": [
                {"id": "DELTA-PRI-001", "op": "add", "subject": "s", "contract": "CON-PRI-06"}
            ],
        },
    )


def _groups(stored, ancestors=None):  # type: ignore[no-untyped-def]
    ancestors = ancestors or {}
    graph = item_graph(DECL, stored, ancestors)
    return {g.id: g for g in coherence_groups(DECL, stored, ancestors, graph)}, graph


def test_component_group_holds_its_contracts_and_the_flows_that_use_their_operations() -> None:
    groups, g = _groups(_tdd())
    one, two = groups["COMP-PRI-01"], groups["COMP-PRI-02"]
    assert one.kind == "component"
    ids = g.ids
    assert {ids["COMP-PRI-01"], ids["CON-PRI-05"], ids["FLOW-PRI-01"]} <= one.blocks
    assert ids["CON-PRI-06"] not in one.blocks and ids["FLOW-PRI-02"] not in one.blocks
    assert {ids["CON-PRI-05"], ids["CON-PRI-06"], ids["FLOW-PRI-01"], ids["FLOW-PRI-02"]} <= (
        two.blocks
    )
    # a risk and a delta entry that name CON-PRI-06; the Current Architecture entry by #mention
    assert {"blk-risk", ids["DELTA-PRI-001"], "blk-ca-runner"} <= two.blocks
    assert "blk-ca-store" not in two.blocks
    assert ids["COMP-PRI-01"] not in two.blocks  # a party, not this group's component
    contract = groups["CON-PRI-06"]
    assert contract.kind == "contract"
    assert contract.blocks == {
        ids["CON-PRI-06"],
        ids["COMP-PRI-02"],
        ids["FLOW-PRI-02"],
        ids["DELTA-PRI-001"],
    }


def test_component_group_holds_a_dd_that_names_it() -> None:
    groups, g = _groups(_tdd())
    assert g.ids["DD-PRI-01"] in groups["COMP-PRI-01"].blocks
    assert g.ids["DD-PRI-02"] not in groups["COMP-PRI-01"].blocks


def test_choice_group_holds_the_chosen_option_summary_and_components() -> None:
    groups, g = _groups(_tdd())
    ids = g.ids
    assert groups["choice"] == Group(
        "choice",
        "choice",
        frozenset(
            {
                ids["OPT-PRI-01"],
                "blk-summary",
                ids["COMP-PRI-01"],
                ids["COMP-PRI-02"],
                ids["DD-PRI-01"],
                ids["DD-PRI-02"],
            }
        ),
    )


def _lltdd(**extra):  # type: ignore[no-untyped-def]
    return _stored(
        "low-level-tdd",
        "PRI4",
        {
            "parent-tdd-link": [{"name": "link", "tdd": "t", "component": "COMP-PRI-02"}],
            "design-summary": [{"name": "lsummary", "summary": "s", "realizes": ["REQ-ACME-01"]}],
            "contract-details": [
                {
                    "id": "CD-PRI4-01",
                    "name": "cd1",
                    "contract": "CON-PRI-06",
                    "operations": ["CON-PRI-06.add_failed_cleanups"],
                    "detail": "fails as EH-PRI4-01",
                },
                {
                    "id": "CD-PRI4-02",
                    "name": "cd2",
                    "contract": "CON-PRI-05",
                    "operations": ["CON-PRI-05.enqueue"],
                    "detail": "d",
                },
            ],
            "error-handling": [
                {"id": "EH-PRI4-01", "name": "eh1", "failure": "f", "handling": "h"},
                {"id": "EH-PRI4-02", "name": "eh2", "failure": "f", "handling": "see CD-PRI4-02"},
            ],
            "integration-scenarios": [
                {
                    "id": "IS-PRI4-01",
                    "name": "is1",
                    "kind": "negative",
                    "expected": "e",
                    "contracts": ["CD-PRI4-01"],
                    "errors": ["EH-PRI4-01"],
                },
                {
                    "id": "IS-PRI4-02",
                    "name": "is2",
                    "kind": "positive",
                    "expected": "e",
                    "contracts": ["CD-PRI4-02"],
                    "errors": [],
                },
            ],
            **extra,
        },
    )


def _frd():  # type: ignore[no-untyped-def]
    return _stored(
        "frd",
        "ACME",
        {
            "functional-requirements": [
                {"id": "REQ-ACME-01", "name": "r1"},
                {"id": "REQ-ACME-02", "name": "r2"},
            ],
            "acceptance-criteria": [
                {"id": "AC-ACME-01.1", "name": "a1", "requirement": "REQ-ACME-01"},
                {"id": "AC-ACME-02.1", "name": "a2", "requirement": "REQ-ACME-02"},
            ],
        },
    )


def test_error_group_holds_the_scenario_that_refs_it() -> None:
    groups, g = _groups(_lltdd(), {"frd": _frd(), "tdd": _tdd()})
    ids = g.ids
    assert groups["EH-PRI4-01"] == Group(
        "EH-PRI4-01", "error", frozenset({ids["EH-PRI4-01"], ids["IS-PRI4-01"], ids["CD-PRI4-01"]})
    )
    detail = groups["CD-PRI4-02"]
    assert detail.kind == "contract-detail"
    assert detail.blocks == {
        ids["CD-PRI4-02"],
        ids["CON-PRI-05"],
        ids["IS-PRI4-02"],
        ids["EH-PRI4-02"],
    }
    assert groups["summary"].blocks == {
        "blk-lsummary",
        ids["COMP-PRI-02"],
        ids["REQ-ACME-01"],
        ids["AC-ACME-01.1"],
    }
    assert set(groups) == {"summary", "CD-PRI4-01", "CD-PRI4-02", "EH-PRI4-01", "EH-PRI4-02"}


def test_a_flow_joins_the_detail_of_its_operation_and_each_error_it_handles() -> None:
    """low-level-flows §3.3: a fix to the flow asks for the detail and the errors, and back."""
    flow = {"id": "LF-PRI4-01", "name": "lf1", "implements": "CON-PRI-05.enqueue",
            "endings": [{"name": "full", "handles": "EH-PRI4-01"},
                        {"name": "gone", "handles": "EH-PRI4-02"}]}  # fmt: skip
    groups, g = _groups(_lltdd(flows=[flow]), {"frd": _frd(), "tdd": _tdd()})
    block = g.ids["LF-PRI4-01"]
    assert {i for i, group in groups.items() if block in group.blocks} == {
        "CD-PRI4-02",
        "EH-PRI4-01",
        "EH-PRI4-02",
    }


def test_touched_returns_groups_with_a_changed_block() -> None:
    groups, g = _groups(_tdd())
    hit = touched(list(groups.values()), {g.ids["CON-PRI-06"]})
    assert {h.id for h in hit} == {"COMP-PRI-02", "CON-PRI-06"}
    assert touched(list(groups.values()), set()) == []


def test_groups_part_lists_each_group_with_its_item_ids() -> None:
    groups, g = _groups(_tdd())
    part = groups_part([groups["CON-PRI-06"]], g)
    assert part == "- CON-PRI-06 (contract): COMP-PRI-02, CON-PRI-06, DELTA-PRI-001, FLOW-PRI-02"
    assert "blk-summary" in groups_part([groups["choice"]], g)  # an item with no id: its block


def test_low_level_dds_are_in_the_summary_and_in_the_cd_group_they_name() -> None:
    dds = [
        {"id": "DD-PRI4-12", "question": "batch CD-PRI4-01 writes?", "state": "decided"},
        {"id": "DD-PRI4-13", "question": "the brief rule", "state": "decided"},
    ]
    groups, g = _groups(_lltdd(**{"design-decisions": dds}), {"frd": _frd(), "tdd": _tdd()})
    ids = g.ids
    assert ids["DD-PRI4-12"] in groups["CD-PRI4-01"].blocks
    assert ids["DD-PRI4-13"] not in groups["CD-PRI4-01"].blocks
    assert {ids["DD-PRI4-12"], ids["DD-PRI4-13"]} <= groups["summary"].blocks


def test_a_scenario_that_names_a_cd_in_its_text_is_in_that_cd_group() -> None:
    scenario = {"id": "IS-PRI4-01", "name": "is1", "kind": "negative", "contracts": [],
                "expected": "CD-PRI4-02 refuses it"}  # fmt: skip
    groups, g = _groups(
        _lltdd(**{"integration-scenarios": [scenario]}), {"frd": _frd(), "tdd": _tdd()}
    )
    assert g.ids["IS-PRI4-01"] in groups["CD-PRI4-02"].blocks


def test_a_low_level_tdd_needs_the_frd_among_its_ancestors() -> None:
    with pytest.raises(KeyError):
        _groups(_lltdd(), {"tdd": _tdd()})
