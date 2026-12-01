"""Version 18 of the declaration (MERIDIAN-115, MERIDIAN-118; owner decisions 2026-12-01):
a module and a data entity of a low-level TDD have ids, a scenario says which other
components it needs, and a work order names what it builds by id and the decisions that it
follows; `area` is gone."""

from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel import Field

D = load_declaration()
LOW = D.document_type("low-level-tdd")
PLAN = D.document_type("plan")


def _fields(fields: tuple[Field, ...]) -> dict[str, Field]:
    return {f.name: f for f in fields}


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    low = next(t for t in d["document_types"] if t["id"] == "low-level-tdd")
    for section in low["sections"]:
        if section["id"] in ("internal-structure", "data-model"):
            section["item"]["id_pattern"] = None
            section["guidance"] = ""
        if section["id"] == "integration-scenarios":
            section["guidance"] = ""
            section["item"]["fields"] = [
                f for f in section["item"]["fields"] if f["name"] != "needs"
            ]
    low["review_criteria"] = [c for c in low["review_criteria"] if c["id"] != "alone"]
    plan = next(t for t in d["document_types"] if t["id"] == "plan")
    orders = next(s for s in plan["sections"] if s["id"] == "work-orders")
    orders["guidance"] = ""
    orders["item"]["fields"] = [
        f for f in orders["item"]["fields"] if f["name"] not in ("builds", "follows", "area")
    ]
    for criterion in plan["review_criteria"]:
        if criterion["id"] in ("whole", "order"):
            criterion["question"] = ""
    return d


def test_v18_is_the_default() -> None:
    assert D.version == 18


def test_v18_differs_from_v17_only_by_the_ids_the_needs_and_the_work_order_fields() -> None:
    assert _without_new_parts(load_declaration(17)) == _without_new_parts(D)


def test_a_module_and_a_data_entity_have_ids() -> None:
    assert LOW.section("internal-structure").item.id_pattern == "MOD-{prefix}-NN"  # type: ignore[union-attr]
    assert LOW.section("data-model").item.id_pattern == "ENT-{prefix}-NN"  # type: ignore[union-attr]


def test_a_scenario_names_the_other_components_that_it_needs() -> None:
    item = LOW.section("integration-scenarios").item
    assert item is not None
    needs = _fields(item.fields)["needs"]
    assert (needs.type, needs.to, needs.many, needs.required) == (
        "ref", "tdd.components", True, False,
    )  # fmt: skip
    assert "alone" in [c.id for c in LOW.review_criteria]


def test_a_work_order_names_what_it_builds_and_what_it_follows() -> None:
    item = PLAN.section("work-orders").item
    assert item is not None
    fields = _fields(item.fields)
    assert list(fields) == ["title", "goal", "builds", "follows", "proof", "no_proof", "depends_on"]
    assert fields["builds"].to == (
        "low-level-tdd.internal-structure", "low-level-tdd.data-model", "low-level-tdd.flows",
        "low-level-tdd.contract-details", "low-level-tdd.architecture-delta",
    )  # fmt: skip
    assert fields["builds"].covers  # each module and each entity is in a work order
    assert (fields["follows"].to, fields["follows"].required, fields["follows"].covers) == (
        "low-level-tdd.design-decisions", False, False,
    )  # fmt: skip
