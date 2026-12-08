"""Version 26 of the declaration (MERIDIAN-131): the integration plan, the second child type of a
TDD. Its scenarios cover the key flows; its work orders cover the scenarios."""

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    load_declaration,
)
from meridian.domain.authoring import build_first_draft
from meridian.domain.docmodel import DocumentContent, Field

D = load_declaration(26)
TYPE = D.document_type("integration-plan")


def _fields(section: str) -> dict[str, Field]:
    item = TYPE.section(section).item
    assert item is not None
    return {f.name: f for f in item.fields}


def test_v26_is_the_default() -> None:
    assert D.version == 26


def test_v26_differs_from_v25_only_by_the_integration_plan() -> None:
    def dump(version: int) -> dict:  # type: ignore[type-arg]
        d = load_declaration(version).model_dump(mode="json")
        d.pop("version")
        return d

    v26 = dump(26)
    v26["document_types"] = [t for t in v26["document_types"] if t["id"] != "integration-plan"]
    assert dump(25) == v26


def test_the_integration_plan_type() -> None:
    assert (TYPE.parent, TYPE.created_from, TYPE.title) == ("tdd", "parent", "Integration plan")
    assert [s.id for s in TYPE.sections] == [
        "parent-tdd-link", "integration-summary", "system-scenarios", "integration-work-orders",
    ]  # fmt: skip
    assert TYPE.section("parent-tdd-link").populated_by == "system"
    assert TYPE.section("integration-summary").role == "gate"
    assert [f.name for f in (TYPE.section("integration-summary").item or ()).fields] == [  # type: ignore[attr-defined]
        "goal", "environment", "checks",
    ]  # fmt: skip
    assert TYPE.section("system-scenarios").item.id_pattern == "SYS-{prefix}-NN"  # type: ignore[union-attr]
    assert (
        TYPE.section("integration-work-orders").item.id_pattern == "IWO-{prefix}-NN"  # type: ignore[union-attr]
    )
    scenario = _fields("system-scenarios")
    assert list(scenario) == [
        "name",
        "flows",
        "criteria",
        "components",
        "given",
        "steps",
        "expected",
    ]
    assert "needs" not in scenario
    for name, to, many, required, covers in [
        ("flows", "tdd.key-flows", True, True, True),
        ("criteria", "frd.acceptance-criteria", True, False, False),
        ("components", "tdd.components", True, True, False),
    ]:
        f = scenario[name]
        assert (f.type, f.to, f.many, f.required, f.covers) == ("ref", to, many, required, covers)
    assert all(scenario[n].type == "text" and scenario[n].required for n in ("name", "given", "steps", "expected"))  # fmt: skip
    order = _fields("integration-work-orders")
    assert list(order) == ["title", "goal", "proof", "waits", "depends_on"]
    assert (order["proof"].to, order["proof"].covers, order["proof"].required) == (
        "system-scenarios", True, True,
    )  # fmt: skip
    assert (order["waits"].type, order["waits"].many, order["waits"].required) == (
        "text",
        True,
        True,
    )
    assert (order["depends_on"].to, order["depends_on"].required) == (
        "integration-work-orders", False,
    )  # fmt: skip
    assert [c.id for c in TYPE.review_criteria] == ["end-to-end", "waits", "slice", "no-design"]


def _scenario(label: str, flows: list[str]) -> dict[str, object]:
    return {
        "id": f"SYS-ACME-{label}", "block_id": "b", "authored_by": "agent:x", "name": "n",
        "flows": flows, "components": ["COMP-ACME-01"], "given": "g", "steps": "s", "expected": "e",
    }  # fmt: skip


def test_a_scenario_with_no_key_flow_and_a_scenario_in_no_work_order_fail() -> None:
    tdd, _ = build_first_draft(
        D,
        "tdd",
        "ACME",
        {
            "narrative": {},
            "structured": {
                "components": [{"label": "C1", "name": "Web", "op": "add", "responsibility": "r"}],
                "key-flows": [
                    {"label": "F1", "name": "One", "uses": [], "steps": "s"},
                    {"label": "F2", "name": "Two", "uses": [], "steps": "s"},
                ],
            },
            "review_items": [],
        },
        "agent:x",
    )
    content = DocumentContent(
        document_type="integration-plan",
        prefix="ACME",
        narrative={},
        structured={
            "system-scenarios": (_scenario("01", ["FLOW-ACME-01"]), _scenario("02", ["FLOW-ACME-01"])),
            "integration-work-orders": (
                {"id": "IWO-ACME-01", "block_id": "c", "authored_by": "agent:x", "title": "t",
                 "goal": "g", "proof": ["SYS-ACME-01"], "waits": ["WO-X-01"]},
            ),
        },
    )  # fmt: skip
    parent = [(f.code, f.message) for f in check_against_parent(D, content, {"tdd": tdd})]
    assert parent == [("ref-uncovered", "no system-scenarios.flows names FLOW-ACME-02")]
    own = [(f.code, f.message) for f in check_document(D, content)]
    assert ("ref-uncovered", "no integration-work-orders.proof names SYS-ACME-02") in own
