"""The check of what a scenario needs (MERIDIAN-118): a component design tests this
component alone, or with the components that it calls. The example is a library: the loan
service calls the catalog; the web calls the loan service."""

from meridian.application.docmodel import check_against_parent, describe_checks, load_declaration
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocumentContent

D = load_declaration()
META = {"block_id": "b", "authored_by": "agent:x"}
LOAN, CATALOG, WEB = "COMP-LIB-01", "COMP-LIB-02", "COMP-LIB-03"
TDD = StoredContent(
    document_type="tdd",
    prefix="LIB",
    document_header="h",
    section_headers={},
    narrative={},
    structured={
        "components": tuple({**META, "id": c} for c in (LOAN, CATALOG, WEB)),
        "contracts": (
            {**META, "id": "CON-LIB-02", "parties": [WEB, LOAN]},  # the web calls renew
            {**META, "id": "CON-LIB-05", "parties": [LOAN, CATALOG]},  # the loan calls holds_of
        ),
    },
)


def loan(*scenarios: dict[str, object]) -> DocumentContent:
    """The low-level TDD of the loan service: one flow, whose step calls the catalog."""
    flow = {
        "id": "LF-LIB1-01", "name": "renew", "implements": "CON-LIB-02.renew", "inputs": [],
        "steps": [{"step": "s1", "actor": "Loans", "action": "asks", "calls": "CON-LIB-05.holds_of"}],
        "endings": [{"name": "done", "kind": "success", "after": "s1", "writes": "w", "returns": "r"}],
    }  # fmt: skip
    return DocumentContent(
        document_type="low-level-tdd",
        prefix="LIB1",
        narrative={},
        structured={"flows": (flow,), "integration-scenarios": tuple(scenarios)},
    )


def system_tests(
    *scenarios: dict[str, object], tdd: StoredContent = TDD
) -> list[tuple[str | None, str]]:
    found = check_against_parent(D, loan(*scenarios), {"tdd": tdd})
    return [(f.item, f.message) for f in found if f.code == "scenario-system-test"]


def test_a_scenario_alone_or_with_a_component_that_this_one_calls_is_fine() -> None:
    alone = {"id": "IS-LIB1-01", "name": "renews"}
    with_catalog = {"id": "IS-LIB1-02", "name": "on hold", "needs": [CATALOG]}
    assert system_tests(alone, with_catalog) == []


def test_a_scenario_that_needs_a_caller_is_a_system_test() -> None:
    # The web calls the loan service, so a test through the web cannot pass here.
    through_web = {
        "id": "IS-LIB1-03",
        "name": "a reader renews in the page",
        "needs": [WEB, CATALOG],
    }
    [(item, message)] = system_tests(through_web)
    assert item == "IS-LIB1-03"
    assert f"needs {WEB}, which this component does not call" in message
    assert "parent_item" in message  # where the system test goes


def test_a_scenario_that_needs_a_second_user_fails_with_provider() -> None:
    # The web uses the catalog too; the catalog provides CON-LIB-05, so the loan service calls
    # the catalog, not the web (component-dependencies spec, "The scenario check becomes exact").
    second_user = {"id": "IS-LIB1-07", "name": "x", "needs": [WEB]}
    contracts = TDD.structured["contracts"]
    shared = {**contracts[1], "parties": [LOAN, CATALOG, WEB]}
    old = TDD.model_copy(
        update={"structured": {**TDD.structured, "contracts": (contracts[0], shared)}}
    )
    assert system_tests(second_user, tdd=old) == []  # no provider: as before
    exact = old.model_copy(update={"structured": {**old.structured, "contracts": (
        contracts[0], {**shared, "provider": CATALOG})}})  # fmt: skip
    assert [item for item, _ in system_tests(second_user, tdd=exact)] == ["IS-LIB1-07"]
    with_catalog = {"id": "IS-LIB1-08", "name": "y", "needs": [CATALOG]}
    assert system_tests(with_catalog, tdd=exact) == []


def test_no_flow_calls_means_each_need_is_a_system_test() -> None:
    doc = loan({"id": "IS-LIB1-04", "name": "x", "needs": [CATALOG]})
    structured = dict(doc.structured) | {"flows": ()}
    lone = doc.model_copy(update={"structured": structured})
    found = check_against_parent(D, lone, {"tdd": TDD})
    assert [f.code for f in found if f.code == "scenario-system-test"] == ["scenario-system-test"]


def test_no_parent_and_malformed_values_give_no_exception() -> None:
    assert check_against_parent(D, loan({"id": "IS-LIB1-05", "needs": [WEB]}), {}) == []
    odd = loan("not an item", {"id": 7, "needs": WEB}, {"id": "IS-LIB1-06", "needs": [{"a": 1}]})  # type: ignore[arg-type]
    assert [i for i, _ in system_tests(*odd.structured["integration-scenarios"])] == ["#2"]  # type: ignore[arg-type]


def test_the_check_is_in_the_description() -> None:
    assert any(
        line.startswith("integration-scenarios: each needs entry is a component that this")
        for line in describe_checks(D, "low-level-tdd")
    )
