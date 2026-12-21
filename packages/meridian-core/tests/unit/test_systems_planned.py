"""`plan_changes`: what a placement plans in Systems (MERIDIAN-229)."""

from uuid import uuid4

from meridian.application.docmodel.placement import Component, Placement
from meridian.application.ports import PlannedModule, RepoRow
from meridian.application.systems.planned import PlanChanges, plan_changes


def comp(cid: str, **kw: str | None) -> Component:
    base: dict[str, str | None] = {"module": None, "module_op": None, "repo": None, "repo_op": None}
    return Component(cid, cid, **{**base, **kw})  # type: ignore[arg-type]


def test_plan_changes_of_a_new_system_and_two_modules() -> None:
    place = Placement("Shop", "new", [
        comp("C1", module="Checkout", module_op="new", repo="shop", repo_op="new"),
        comp("C2", module="Checkout", module_op="new", repo="shop", repo_op="new"),
        comp("C3", module="Auth library", module_op="existing"),
    ], modules_form=True)  # fmt: skip
    assert plan_changes(place, []) == PlanChanges(
        "Shop", (PlannedModule("Checkout", None, "shop"),)
    )


def test_plan_changes_takes_a_repo_that_the_tdd_names_as_existing() -> None:
    repo = RepoRow(uuid4(), "shop", "u", "main", None)
    place = Placement("Shop", "existing", [
        comp("C1", module="Checkout", module_op="new", repo="shop", repo_op="existing"),
    ], modules_form=True)  # fmt: skip
    assert plan_changes(place, [repo]) == PlanChanges(
        None, (PlannedModule("Checkout", repo.id, "shop"),)
    )


def test_a_new_repo_name_is_never_matched() -> None:
    repo = RepoRow(uuid4(), "shop", "u", "main", None)
    place = Placement("Shop", "existing", [
        comp("C1", module="Checkout", module_op="new", repo="shop", repo_op="new"),
    ], modules_form=True)  # fmt: skip
    assert plan_changes(place, [repo]).modules == (PlannedModule("Checkout", None, "shop"),)


def test_the_old_form_plans_nothing() -> None:
    place = Placement("Shop", "new", [comp("C1", repo="shop", repo_op="new")], modules_form=False)
    assert plan_changes(place, []) == PlanChanges(None, ())
