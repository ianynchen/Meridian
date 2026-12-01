"""Version 19 of the declaration: the size of one work order (owner decision 2026-12-01).
A work order builds at most 3 modules, or its goal says why; a plan has no limit on the
number of its work orders."""

from meridian.application.docmodel import load_declaration

D = load_declaration(19)


def _without_size(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    plan = next(t for t in d["document_types"] if t["id"] == "plan")
    plan["review_criteria"] = [c for c in plan["review_criteria"] if c["id"] != "size"]
    for criterion in plan["review_criteria"]:
        if criterion["id"] == "full":  # it permits the size reason in a goal
            criterion["question"] = ""
    return d


def test_v19_is_version_19() -> None:
    assert D.version == 19


def test_v19_differs_from_v18_only_by_the_size_criterion_and_its_reason() -> None:
    assert _without_size(load_declaration(18)) == _without_size(D)


def test_the_size_of_one_work_order_is_a_review_question() -> None:
    criteria = D.document_type("plan").review_criteria
    assert [c.id for c in criteria] == ["slice", "size", "full", "whole", "no-design", "order"]
    size = next(c for c in criteria if c.id == "size")
    assert "more than 3 modules" in size.question and "blocking" in size.question
    assert "number of work orders in a plan has no limit" in size.question
