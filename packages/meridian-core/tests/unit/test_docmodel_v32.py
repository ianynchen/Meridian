"""Version 32 of the declaration (MERIDIAN-240): an Integration Scenario can state a rule, which
a test proves with generated inputs."""

from typing import Any

import pytest

from meridian.application.docmodel import check_document, load_declaration
from meridian.application.docmodel.template import empty_content

RULE_GUIDANCE = (
    " A `rule` scenario states what is always true: `given` is the state, `input` is what varies"
    " and its range, `expected` is what holds for each such input."
)
RULE_QUESTION = (
    " Does each realized `invariant` criterion whose inputs can vary, and each total, limit or"
    " state that many inputs can break, have a `rule` scenario? Ask for no `rule` scenario when"
    " two or three examples show the same."
)
EXACT = "Is each `expected` exact (the result and the state after"
RULE_EXACT = "; for a `rule` scenario: the rule, with its exact limit when it has one"
RULE = {
    "id": "IS-SHOP1-01",
    "name": "The refunds stay under the price",
    "kind": "rule",
    "given": "An order of any price.",
    "input": "1 to 20 refunds of any amount.",
    "expected": "The sum of the accepted refunds is never more than the price.",
}


def test_v32_is_the_default() -> None:
    assert load_declaration().version == 32


def test_v32_differs_from_v31_only_by_the_rule_scenario() -> None:
    old = load_declaration(31).model_dump(mode="json")
    new = load_declaration(32).model_dump(mode="json")
    old["version"] = 32
    [low] = [t for t in old["document_types"] if t["id"] == "low-level-tdd"]
    [section] = [s for s in low["sections"] if s["id"] == "integration-scenarios"]
    section["guidance"] += RULE_GUIDANCE
    [kind] = [f for f in section["item"]["fields"] if f["name"] == "kind"]
    assert kind["values"] == ["positive", "negative", "boundary"]
    kind["values"].append("rule")
    [plannable] = [c for c in low["review_criteria"] if c["id"] == "plannable"]
    assert plannable["question"].count(EXACT) == 1
    plannable["question"] = plannable["question"].replace(EXACT, EXACT + RULE_EXACT) + RULE_QUESTION
    assert new == old


@pytest.mark.parametrize(("version", "refused"), [(31, ["kind"]), (32, [])])
def test_a_rule_scenario_is_valid_from_v32(version: int, refused: list[str]) -> None:
    declaration = load_declaration(version)
    base = empty_content(declaration, "low-level-tdd", "SHOP1")
    structured: dict[str, Any] = {**base.structured, "integration-scenarios": [RULE]}
    found = check_document(declaration, base.model_copy(update={"structured": structured}))
    assert [f.field for f in found if f.section == "integration-scenarios"] == refused
