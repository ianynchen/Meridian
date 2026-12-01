"""Version 20 of the declaration (docs/components/plan-clarifications.md): the section
Clarifications in a low-level TDD (an amendment section) and in a plan, and the work order
fields that name its entries."""

import pytest

from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel import Field, Section

D = load_declaration(20)
LOW = D.document_type("low-level-tdd")
PLAN = D.document_type("plan")


def _fields(fields: tuple[Field, ...]) -> dict[str, Field]:
    return {f.name: f for f in fields}


def _without_new_parts(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    for doc_type in d["document_types"]:
        doc_type["sections"] = [s for s in doc_type["sections"] if s["id"] != "clarifications"]
    plan = next(t for t in d["document_types"] if t["id"] == "plan")
    orders = next(s for s in plan["sections"] if s["id"] == "work-orders")
    orders["guidance"] = ""
    orders["item"]["fields"] = [
        f for f in orders["item"]["fields"] if f["name"] not in ("follows", "keeps")
    ]
    next(c for c in plan["review_criteria"] if c["id"] == "no-design")["question"] = ""
    return d


def test_v20_is_version_20() -> None:
    assert D.version == 20


def test_v20_differs_from_v19_only_by_the_clarifications() -> None:
    assert _without_new_parts(load_declaration(19)) == _without_new_parts(D)


def test_a_low_level_tdd_has_clarifications_that_amend_it() -> None:
    section = LOW.section("clarifications")
    assert section.amendment and not section.required and section.holds == "list"
    assert section.item is not None and section.item.id_pattern == "CL-{prefix}-NN"
    fields = _fields(section.item.fields)
    assert list(fields) == ["about", "question", "answer", "source"]
    assert fields["source"].values == ("owner", "call", "fact")
    assert [s.id for s in LOW.sections if s.amendment] == ["clarifications"]


def test_a_plan_has_its_own_clarifications_with_other_ids() -> None:
    # A plan has the prefix of its low-level TDD, so the two id forms must differ.
    section = PLAN.section("clarifications")
    assert section.item is not None and section.item.id_pattern == "PC-{prefix}-NN"
    assert not section.amendment  # a plan is not amended: its save is a normal one


def test_a_work_order_names_the_clarifications_that_it_keeps() -> None:
    item = PLAN.section("work-orders").item
    assert item is not None
    fields = _fields(item.fields)
    assert fields["follows"].to == (
        "low-level-tdd.design-decisions", "low-level-tdd.clarifications",
    )  # fmt: skip
    assert (fields["keeps"].to, fields["keeps"].many, fields["keeps"].required) == (
        "clarifications", True, False,
    )  # fmt: skip


def test_amendment_is_only_for_a_list_section() -> None:
    with pytest.raises(ValueError, match="'amendment' is only for a list section"):
        Section(id="x", title="X", part="narrative", required=False, guidance="g", amendment=True)
