"""The path from an acceptance criterion to a work order (MERIDIAN-237)."""

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.trace import NoPath, criteria_without_path
from meridian.domain.authoring import StoredContent

D = load_declaration()
A, B = "COMP-PRI-04", "COMP-PRI-05"
META = {"block_id": "b", "authored_by": "agent:x"}
AC1, AC2, AC3 = "AC-PRI-004.1", "AC-PRI-004.2", "AC-PRI-005.1"


def frd() -> StoredContent:
    structured = {
        "functional-requirements": [{"id": "REQ-PRI-004"}, {"id": "REQ-PRI-005"}],
        "acceptance-criteria": [
            {"id": AC1, "requirement": "REQ-PRI-004"},
            {"id": AC2, "requirement": "REQ-PRI-004"},
            {"id": AC3, "requirement": "REQ-PRI-005"},
        ],
    }
    return StoredContent(
        document_type="frd", prefix="PRI", document_header="h", section_headers={},
        narrative={}, structured={s: tuple({**META, **i} for i in items)
                                  for s, items in structured.items()},
    )  # fmt: skip


def part(
    component: str,
    realizes: list[str],
    requirements: list[str],
    proof: list[str] | None = None,
    planned: bool = True,
) -> ComponentDocs:
    n = component[-1]
    low: dict[str, list[object]] = {
        "design-summary": [{"realizes": realizes}],
        "integration-scenarios": [{"id": f"IS-PRI{n}-01", "requirements": requirements}],
    }
    orders: list[object] = [{"id": f"WO-PRI{n}-01", "builds": [], "proof": [f"IS-PRI{n}-01"] if proof is None else proof, "depends_on": []}]  # fmt: skip
    return ComponentDocs(component, low, {"work-orders": orders} if planned else None)


def gaps(
    parts: list[ComponentDocs],
    proven: frozenset[str] = frozenset(),
    ancestors: dict[str, StoredContent] | None = None,
) -> list[NoPath]:
    return criteria_without_path(
        D, {"frd": frd()} if ancestors is None else ancestors, parts, proven
    )


def test_each_criterion_with_a_proven_scenario_has_a_path() -> None:
    a = part(A, ["REQ-PRI-004"], [AC1, AC2])
    b = part(B, ["REQ-PRI-005"], [AC3])
    assert gaps([a, b]) == []


def test_a_requirement_that_no_low_level_tdd_realizes() -> None:
    b = part(B, ["REQ-PRI-005"], [AC3])
    assert gaps([b]) == [NoPath(AC1, "REQ-PRI-004", (), ()), NoPath(AC2, "REQ-PRI-004", (), ())]


def test_a_component_with_no_ratified_plan_gives_no_path() -> None:
    a = part(A, ["REQ-PRI-004"], [AC1, AC2], planned=False)
    b = part(B, ["REQ-PRI-005"], [AC3])
    assert gaps([a, b]) == [NoPath(AC1, "REQ-PRI-004", (A,), (A,)), NoPath(AC2, "REQ-PRI-004", (A,), (A,))]  # fmt: skip


def test_a_scenario_in_no_work_orders_proof_gives_no_path() -> None:
    a = part(A, ["REQ-PRI-004"], [AC1, AC2], proof=[])
    b = part(B, ["REQ-PRI-005"], [AC3])
    assert gaps([a, b]) == [NoPath(AC1, "REQ-PRI-004", (A,), ()), NoPath(AC2, "REQ-PRI-004", (A,), ())]  # fmt: skip


def test_one_of_two_components_is_enough() -> None:
    a = part(A, ["REQ-PRI-004"], [AC2], proof=[])
    b = part(B, ["REQ-PRI-004", "REQ-PRI-005"], [AC1, AC3])
    assert gaps([a, b]) == [NoPath(AC2, "REQ-PRI-004", (A, B), ())]


def test_a_system_scenario_proves_a_criterion() -> None:
    b = part(B, ["REQ-PRI-005"], [AC3])
    assert gaps([b], frozenset({AC1})) == [NoPath(AC2, "REQ-PRI-004", (), ())]


def test_no_frd_in_the_ancestors_is_no_finding() -> None:
    assert gaps([part(B, ["REQ-PRI-005"], [AC3])], ancestors={}) == []


def test_one_realizing_component_has_a_plan_and_one_has_none() -> None:
    a = part(A, ["REQ-PRI-004"], [], proof=[])
    b = part(B, ["REQ-PRI-004", "REQ-PRI-005"], [AC1, AC2, AC3], planned=False)
    assert gaps([a, b])[0] == NoPath(AC1, "REQ-PRI-004", (A, B), (B,))
