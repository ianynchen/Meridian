"""Version 17 of the declaration: the plan, the child of a low-level TDD, and the delta
kinds `data` and `configuration` (docs/components/plan.md §3, §5.4)."""

from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel import Field

D = load_declaration(17)


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    d["document_types"] = [t for t in d["document_types"] if t["id"] != "plan"]
    for doc_type in d["document_types"]:
        # The lane of a design now names the plan, not the work order.
        doc_type["lane"]["does_not_belong"] = [
            e for e in doc_type["lane"]["does_not_belong"] if e["goes_to"] not in ("plan", "work-order")
        ]  # fmt: skip
    low = next(t for t in d["document_types"] if t["id"] == "low-level-tdd")
    # The cases that no requirement names (plan-formats §8, row "Review Focus").
    low["review_criteria"] = [c for c in low["review_criteria"] if c["id"] != "unmet"]
    delta = next(s for s in low["sections"] if s["id"] == "architecture-delta")
    delta["guidance"] = ""
    kind = next(f for f in delta["item"]["fields"] if f["name"] == "kind")
    kind["values"] = [v for v in kind["values"] if v not in ("data", "configuration")]
    return d


def _fields(fields: tuple[Field, ...]) -> dict[str, Field]:
    return {f.name: f for f in fields}


def test_v17_is_version_17() -> None:
    assert D.version == 17


def test_v17_differs_from_v16_only_by_the_plan_the_lanes_and_the_delta_kinds() -> None:
    assert _without_new_parts(load_declaration(16)) == _without_new_parts(D)


def test_the_plan_is_the_child_of_a_low_level_tdd_started_from_it() -> None:
    plan = D.document_type("plan")
    assert (plan.parent, plan.created_from) == ("low-level-tdd", "parent")
    assert [s.id for s in plan.sections] == [
        "parent-low-level-tdd-link", "plan-summary", "work-orders",
    ]  # fmt: skip
    assert plan.section("parent-low-level-tdd-link").populated_by == "system"
    # Each type has one gate section: the place of the tool-limit finding.
    assert [s.id for s in plan.sections if s.role == "gate"] == ["plan-summary"]
    assert [c.id for c in plan.review_criteria] == ["slice", "full", "whole", "no-design", "order"]


def test_the_work_order_fields() -> None:
    item = D.document_type("plan").section("work-orders").item
    assert item is not None and item.id_pattern == "WO-{prefix}-NN"
    fields = _fields(item.fields)
    assert list(fields) == ["title", "goal", "builds", "proof", "no_proof", "depends_on", "area"]
    assert fields["builds"].to == (
        "low-level-tdd.flows", "low-level-tdd.contract-details", "low-level-tdd.architecture-delta",
    )  # fmt: skip
    assert fields["builds"].covers and fields["builds"].many and fields["builds"].required
    assert fields["proof"].to == "low-level-tdd.integration-scenarios"
    assert fields["proof"].covers and not fields["proof"].required
    assert (fields["depends_on"].to, fields["depends_on"].many) == ("work-orders", True)
    assert fields["area"].type == "text" and fields["area"].many


def test_a_low_level_review_asks_for_the_cases_that_no_scenario_covers() -> None:
    criteria = D.document_type("low-level-tdd").review_criteria
    assert [c.id for c in criteria] == [
        "plannable",
        "fits",
        "failure",
        "unmet",
        "meets",
        "verified",
    ]
    unmet = next(c for c in criteria if c.id == "unmet")
    # an end condition: with none, each review could ask for five more cases
    assert "raise nothing" in unmet.question and "at most five" in unmet.question


def test_a_delta_item_can_be_data_or_configuration() -> None:
    item = D.document_type("low-level-tdd").section("architecture-delta").item
    assert item is not None
    assert _fields(item.fields)["kind"].values[-2:] == ("data", "configuration")
