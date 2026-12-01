"""Version 21 of the declaration (docs/components/plan-clarifications.md §3): a
clarification of a plan says its home."""

from meridian.application.docmodel import load_declaration

D = load_declaration()


def _without_home(declaration: object) -> dict:  # type: ignore[type-arg]
    d = declaration.model_dump(mode="json")  # type: ignore[attr-defined]
    d.pop("version")
    plan = next(t for t in d["document_types"] if t["id"] == "plan")
    section = next(s for s in plan["sections"] if s["id"] == "clarifications")
    section["guidance"] = ""
    section["item"]["fields"] = [f for f in section["item"]["fields"] if f["name"] != "home"]
    next(c for c in plan["review_criteria"] if c["id"] == "no-design")["question"] = ""
    return d


def test_v21_is_the_default() -> None:
    assert D.version == 21


def test_v21_differs_from_v20_only_by_the_home_of_a_plan_clarification_and_its_review() -> None:
    assert _without_home(load_declaration(20)) == _without_home(D)


def test_a_plan_clarification_says_its_home() -> None:
    item = D.document_type("plan").section("clarifications").item
    assert item is not None
    home = next(f for f in item.fields if f.name == "home")
    assert (home.values, home.required) == (("design", "plan"), True)
    # the design keeps its own entries: they have no home to say
    low = D.document_type("low-level-tdd").section("clarifications").item
    assert low is not None and "home" not in {f.name for f in low.fields}
