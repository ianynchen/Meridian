"""The components of each integration work order, and the rules of the planner on their repos
(pure)."""

import pytest

from meridian.application.docmodel import available_versions, load_declaration
from meridian.application.docmodel.integration_repos import check_repos, order_components
from meridian.domain.docmodel import DocumentContent


def plan(**proofs: list[str]) -> dict[str, list[object]]:
    return {
        "system-scenarios": [
            {"id": "SYS-1", "components": ["C1", "C2"]},
            {"id": "SYS-2", "components": ["C2", "C3"]},
        ],
        "integration-work-orders": [{"id": i, "proof": p} for i, p in proofs.items()],
    }


def test_an_order_has_the_components_of_the_scenarios_in_its_proof() -> None:
    content = plan(IWO1=["SYS-1", "SYS-2"], IWO2=["SYS-9", "SYS-2"], IWO3=["SYS-9"])
    assert order_components(load_declaration(), content) == {
        "IWO1": ("C1", "C2", "C3"),
        "IWO2": ("C2", "C3"),  # the plan does not have SYS-9
        "IWO3": (),
    }


@pytest.mark.parametrize("version", [v for v in available_versions() if v >= 26])
def test_each_declaration_with_system_scenarios_gives_the_components(version: int) -> None:
    declaration = load_declaration(version)
    assert order_components(declaration, plan(IWO1=["SYS-1"])) == {"IWO1": ("C1", "C2")}
    mixed = repo_plan({"SYS-1": ["C1"], "SYS-2": ["C3"]}, {"IWO-1": (["SYS-1", "SYS-2"], [])})
    [finding] = check_repos(declaration, mixed, REPOS)
    assert finding.code == "integration-order-mixes-repos"


def test_a_declaration_without_an_integration_plan_gives_nothing() -> None:
    assert order_components(load_declaration(1), plan(IWO1=["SYS-1"])) == {}


REPOS = {"C1": "shop", "C2": "shop", "C3": "mobile"}


def repo_plan(
    scenarios: dict[str, list[str]],
    orders: dict[str, tuple[list[str], list[str]]],
    checks: str = "not given",
) -> DocumentContent:
    """`scenarios`: id -> components; `orders`: id -> (`proof`, `depends_on`)."""
    return DocumentContent(
        document_type="integration-plan",
        prefix="ACME",
        narrative={},
        structured={
            "integration-summary": ({"goal": "G.", "checks": [checks]},),
            "system-scenarios": tuple({"id": s, "components": c} for s, c in scenarios.items()),
            "integration-work-orders": tuple(
                {"id": o, "proof": proof, "depends_on": after}
                for o, (proof, after) in orders.items()
            ),
        },
    )


def found(plan: DocumentContent, repos: dict[str, str] = REPOS) -> list[tuple[str, str | None]]:
    return [(f.code, f.item) for f in check_repos(load_declaration(), plan, repos)]


def test_an_order_with_one_repo_and_more_repos_is_a_finding() -> None:
    mixed = repo_plan(
        {"SYS-1": ["C1", "C2"], "SYS-2": ["C1", "C3"]}, {"IWO-1": (["SYS-1", "SYS-2"], [])}
    )
    [finding] = check_repos(load_declaration(), mixed, REPOS)
    assert (finding.code, finding.section, finding.item, finding.field) == (
        "integration-order-mixes-repos", "integration-work-orders", "IWO-1", "proof"
    )  # fmt: skip
    assert finding.message == (
        "IWO-1 proves scenarios in one repo and scenarios in more repos"
        " (SYS-1: shop; SYS-2: mobile, shop): make a work order for each kind"
    )


def test_an_order_with_two_scenarios_in_different_repos_is_a_finding() -> None:
    mixed = repo_plan({"SYS-1": ["C1"], "SYS-2": ["C3"]}, {"IWO-1": (["SYS-1", "SYS-2"], [])})
    [finding] = check_repos(load_declaration(), mixed, REPOS)
    assert finding.code == "integration-order-mixes-repos"
    assert finding.message == (
        "IWO-1 proves scenarios in different repos (SYS-1: shop; SYS-2: mobile):"
        " make a work order for each repo"
    )


@pytest.mark.parametrize("components", [["C1", "C2"], ["C1", "C3"]])
def test_an_order_of_one_kind_is_no_finding(components: list[str]) -> None:
    kept = repo_plan(
        {"SYS-1": components, "SYS-2": components[::-1]}, {"IWO-1": (["SYS-1", "SYS-2"], [])}
    )
    assert found(kept) == []


def test_a_one_repo_order_does_not_wait_for_an_order_of_more_repos() -> None:
    scenarios = {"SYS-1": ["C1", "C2"], "SYS-2": ["C1", "C3"], "SYS-3": ["C2"]}
    waits = repo_plan(scenarios, {"IWO-1": (["SYS-1"], ["IWO-2"]), "IWO-2": (["SYS-2"], [])})
    [finding] = check_repos(load_declaration(), waits, REPOS)
    assert (finding.code, finding.item, finding.field) == (
        "integration-order-needs-other-repos", "IWO-1", "depends_on"
    )  # fmt: skip
    assert finding.message == (
        "IWO-1 needs only the repo shop, and it depends on IWO-2, which needs more repos"
        " (mobile, shop): a person builds IWO-2, so remove it from depends_on"
    )
    opposite = {"IWO-1": (["SYS-1"], []), "IWO-2": (["SYS-2"], ["IWO-1"])}
    assert found(repo_plan(scenarios, opposite)) == []
    one_repo = {"IWO-1": (["SYS-1"], []), "IWO-2": (["SYS-3"], ["IWO-1"])}
    assert found(repo_plan(scenarios, one_repo)) == []


@pytest.mark.parametrize("second", [["C3"], ["C1", "C3"]])
def test_a_mixed_order_gives_no_second_finding_to_the_order_that_waits_for_it(
    second: list[str],
) -> None:
    """After the split an agent builds the shop part, so the dependency can stay."""
    waits = repo_plan(
        {"SYS-1": ["C1"], "SYS-2": second},
        {"IWO-1": (["SYS-1"], ["IWO-2"]), "IWO-2": (["SYS-1", "SYS-2"], [])},
    )
    assert found(waits) == [("integration-order-mixes-repos", "IWO-2")]


def test_an_order_with_an_unknown_component_is_not_an_order_of_one_repo() -> None:
    waits = repo_plan(
        {"SYS-1": ["C1"], "SYS-2": ["C1", "C3"], "SYS-3": ["C1", "C9"]},
        {"IWO-1": (["SYS-1", "SYS-3"], ["IWO-2"]), "IWO-2": (["SYS-2"], [])},
    )
    assert found(waits) == []


def test_an_order_with_two_single_repos_and_more_repos_names_each_part() -> None:
    mixed = repo_plan(
        {"SYS-1": ["C1"], "SYS-2": ["C3"], "SYS-3": ["C1", "C3"]},
        {"IWO-1": (["SYS-1", "SYS-2", "SYS-3"], [])},
    )
    [finding] = check_repos(load_declaration(), mixed, REPOS)
    assert finding.message == (
        "IWO-1 proves scenarios in one repo and scenarios in more repos"
        " (SYS-1: shop; SYS-2: mobile; SYS-3: mobile, shop):"
        " make a work order for each repo, and one for the scenarios that need more repos"
    )


def test_a_command_needs_all_components_in_one_repo() -> None:
    scenarios, orders = {"SYS-1": ["C1", "C2"]}, {"IWO-1": (["SYS-1"], [])}
    command = repo_plan(scenarios, orders, "make test")
    [finding] = check_repos(load_declaration(), command, REPOS)
    assert (finding.code, finding.section, finding.field) == (
        "integration-checks-more-repos", "integration-summary", "checks"
    )  # fmt: skip
    assert "(mobile, shop)" in finding.message and '"not given"' in finding.message
    assert found(repo_plan(scenarios, orders)) == []
    assert found(command, {"C1": "shop", "C2": "shop"}) == []


def test_a_scenario_with_a_component_of_no_known_repo_is_left_out() -> None:
    scenarios = {"SYS-1": ["C1", "C2"], "SYS-2": ["C1", "C3", "C9"], "SYS-3": ["C9"]}
    mixed = {"IWO-1": (["SYS-1", "SYS-2", "SYS-3"], [])}
    assert found(repo_plan(scenarios, mixed)) == []
    waits = {"IWO-1": (["SYS-1"], ["IWO-2"]), "IWO-2": (["SYS-2"], ["IWO-3"])}
    assert found(repo_plan(scenarios, waits)) == []
    assert found(repo_plan(scenarios, mixed, "make test"), {}) == []


def test_a_document_that_is_no_integration_plan_has_no_repo_finding() -> None:
    other = DocumentContent(document_type="plan", prefix="ACME", narrative={}, structured={})
    assert found(other) == []
