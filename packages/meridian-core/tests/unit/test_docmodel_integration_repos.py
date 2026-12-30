"""The components of each integration work order (pure)."""

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.integration_repos import order_components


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


def test_a_declaration_without_an_integration_plan_gives_nothing() -> None:
    assert order_components(load_declaration(1), plan(IWO1=["SYS-1"])) == {}
