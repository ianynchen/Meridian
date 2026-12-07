"""The input of the review of all plans
(docs/superpowers/specs/2026-12-07-all-plans-review-design.md, "The input, built by code").

The documents are synthetic: the Draft runner (COMP-R) calls `CON-04.convert` of the Converter
(COMP-C) and `CON-05.render` of the Markdown adapter (COMP-M), which no flow builds; the
Markdown adapter emits the event `CON-07.done`, which the runner handles."""

from collections.abc import Sequence

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.system_review import (
    Dependency,
    ReviewInput,
    ScenarioInput,
    WorkOrderBrief,
    review_input,
)

D = load_declaration()
R, C, M = "COMP-R", "COMP-C", "COMP-M"
NAMES = {R: "Draft runner", C: "Converter", M: "Markdown adapter"}
Item = dict[str, object]

CONVERT: Item = {
    "name": "convert",
    "input": "A file.",
    "output": "Markdown.",
    "errors": "too-large.",
}


def contract(
    id: str, parties: list[str], provider: str, ops: list[Item], kind: str = "api"
) -> Item:
    return {"id": id, "name": id, "kind": kind, "op": "add", "parties": parties,
            "provider": provider, "description": "A.", "operations": ops}  # fmt: skip


FLOW_01: Item = {"id": "FLOW-01", "name": "convert", "uses": ["CON-04.convert"]}
FLOW_02: Item = {"id": "FLOW-02", "name": "render", "uses": ["CON-05.render", "CON-07.done"]}
TDD: dict[str, list[Item]] = {
    "components": [],
    "key-flows": [FLOW_01, FLOW_02],
    "contracts": [
        contract("CON-04", [R, C], C, [CONVERT]),
        contract("CON-05", [R, M], M, [{"name": "render"}]),
        contract("CON-07", [R, M], M, [{"name": "done"}], kind="event"),
    ],
}


def flow(id: str, implements: tuple[str, ...] = (), calls: tuple[str, ...] = ()) -> Item:
    steps = [{"step": f"s{n}", "calls": c} for n, c in enumerate(calls, 1)]
    return {"id": id, "name": id, "implements": list(implements), "steps": steps}


def detail(id: str, contract: str, *ops: str) -> Item:
    return {"id": id, "contract": contract, "operations": list(ops), "detail": f"{id} text."}


def order(id: str, builds: list[str], depends_on: Sequence[str] = ()) -> Item:
    return {"id": id, "title": f"{id} title", "goal": f"{id} goal.", "builds": builds,
            "depends_on": list(depends_on)}  # fmt: skip


R_DETAIL = detail("CD-R-01", "CON-04", "CON-04.convert")
R_FLOW = flow("LF-R-01", calls=("CON-04.convert",))
R_HANDLER = flow("LF-R-03", implements=("CON-07.done",))
C_DETAIL = detail("CD-C-01", "CON-04", "CON-04.convert")
C_FLOW = flow("LF-C-01", implements=("CON-04.convert",))
M_EMITTER = flow("LF-M-01", calls=("CON-07.done",))
PARTS = [
    ComponentDocs(
        R,
        {"contract-details": [R_DETAIL],
         "flows": [R_FLOW, flow("LF-R-02", calls=("CON-05.render",)), R_HANDLER]},
        {"work-orders": [order("WO-R-01", ["LF-R-01"]), order("WO-R-02", ["LF-R-02"]),
                         order("WO-R-03", ["LF-R-03"])]},
    ),
    ComponentDocs(
        C,
        {"contract-details": [C_DETAIL, detail("CD-C-02", "CON-04")], "flows": [C_FLOW]},
        {"work-orders": [order("WO-C-01", []), order("WO-C-02", ["LF-C-01"], ["WO-C-01"])]},
    ),
    ComponentDocs(M, {"flows": [M_EMITTER]}, {"work-orders": [order("WO-M-01", ["LF-M-01"])]}),
]  # fmt: skip
SCENARIO = {"id": "SYS-01", "name": "Convert", "flows": ["FLOW-02", "FLOW-99", "FLOW-01"]}
INTEGRATION = {
    "system-scenarios": [SCENARIO],
    "integration-work-orders": [],
}


def _input() -> ReviewInput:
    return review_input(D, TDD, PARTS, INTEGRATION, NAMES)


def test_one_block_per_dependency_with_both_sides() -> None:
    found = [d for d in _input().dependencies if d.operation == "CON-04.convert"]
    assert found == [
        Dependency(
            caller=R,
            provider=C,
            operation="CON-04.convert",
            contract_operation=CONVERT,
            provider_details=(C_DETAIL,),
            provider_flows=(C_FLOW,),
            caller_details=(R_DETAIL,),
            caller_steps=(R_FLOW,),
            caller_work_orders=(("WO-R-01", 3),),
            provider_work_orders=(("WO-C-02", 2),),
        )
    ]


def test_an_event_contract_has_its_emitter_as_provider() -> None:
    (found,) = [d for d in _input().dependencies if d.operation == "CON-07.done"]
    assert (found.caller, found.provider) == (R, M)
    assert found.provider_flows == (M_EMITTER,)
    assert found.caller_steps == (R_HANDLER,)
    assert found.caller_work_orders == (("WO-R-03", 2),)
    assert found.provider_work_orders == (("WO-M-01", 1),)


def test_a_gap_gives_no_block() -> None:
    # no flow of the Markdown adapter builds CON-05.render
    assert [d.operation for d in _input().dependencies] == ["CON-04.convert", "CON-07.done"]


def test_each_work_order_is_in_the_briefs_with_its_wave() -> None:
    assert _input().work_orders == (
        WorkOrderBrief(R, "WO-R-01", "WO-R-01 title", "WO-R-01 goal.", 3),
        WorkOrderBrief(R, "WO-R-02", "WO-R-02 title", "WO-R-02 goal.", None),  # waits on the gap
        WorkOrderBrief(R, "WO-R-03", "WO-R-03 title", "WO-R-03 goal.", 2),
        WorkOrderBrief(C, "WO-C-01", "WO-C-01 title", "WO-C-01 goal.", 1),
        WorkOrderBrief(C, "WO-C-02", "WO-C-02 title", "WO-C-02 goal.", 2),
        WorkOrderBrief(M, "WO-M-01", "WO-M-01 title", "WO-M-01 goal.", 1),
    )


def test_the_scenarios_are_the_integration_plans() -> None:
    # each with the key flows that it names, in that order, with their `uses`; FLOW-99 is unknown
    assert _input().scenarios == (ScenarioInput(SCENARIO, (FLOW_02, FLOW_01)),)


def test_two_work_orders_that_need_one_operation_share_its_block() -> None:
    runner = PARTS[0]
    plan = {"work-orders": [*runner.plan["work-orders"], order("WO-R-04", ["LF-R-01"])]}  # type: ignore[index]
    parts = [ComponentDocs(R, runner.low_level, plan), *PARTS[1:]]
    found = review_input(D, TDD, parts, INTEGRATION, NAMES).dependencies
    (convert,) = [d for d in found if d.operation == "CON-04.convert"]
    assert convert.caller_work_orders == (("WO-R-01", 3), ("WO-R-04", 3))
