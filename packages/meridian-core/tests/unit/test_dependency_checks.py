"""The checks of the dependencies between the components of a TDD
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md, "Declaration v25",
"The graphs"): a contract names its provider, and no component needs itself."""

from meridian.application.docmodel import check_document, describe_checks, load_declaration
from meridian.application.docmodel.dependencies import check_components, find_cycles
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
COMPONENTS = tuple(
    {"id": f"COMP-{c}", "name": c.lower(), "op": "add", "responsibility": "Does."}
    for c in ("A", "B", "C")
)


def contract(id: str, parties: list[str], provider: str | None = None) -> dict[str, object]:
    item: dict[str, object] = {
        "id": id, "name": "an api", "kind": "api", "op": "add", "parties": parties,
        "description": "An API.",
        "operations": [{"name": "get", "input": "an id", "output": "a row", "errors": "none",
                        "outside_flows": "Read by a test."}],
    }  # fmt: skip
    if provider is not None:
        item["provider"] = provider
    return item


def tdd(*contracts: dict[str, object]) -> DocumentContent:
    return DocumentContent(
        document_type="tdd",
        prefix="X",
        narrative={},
        structured={"components": COMPONENTS, "contracts": contracts},
    )


def codes(findings: list[DocFinding]) -> list[str]:
    return [f.code for f in findings]


def test_a_contract_with_two_component_parties_needs_a_provider() -> None:
    findings = check_components(D, tdd(contract("CON-X-01", ["COMP-A", "COMP-B"])))
    assert codes(findings) == ["provider-missing"]
    assert findings[0].item == "CON-X-01" and findings[0].section == "contracts"
    assert "CON-X-01" in findings[0].message


def test_a_contract_with_one_component_party_needs_none() -> None:
    assert check_components(D, tdd(contract("CON-X-01", ["COMP-A"]))) == []


def test_the_provider_must_be_a_party() -> None:
    findings = check_components(D, tdd(contract("CON-X-01", ["COMP-A", "COMP-B"], "COMP-C")))
    assert "provider-not-party" in codes(findings)
    assert "provider-missing" not in codes(findings)


def test_a_component_cycle_is_a_finding() -> None:
    content = tdd(
        contract("CON-X-01", ["COMP-A", "COMP-B"], "COMP-B"),  # A uses B's contract
        contract("CON-X-02", ["COMP-A", "COMP-B"], "COMP-A"),  # B uses A's contract
    )
    findings = check_components(D, content)
    assert codes(findings) == ["component-cycle"]
    assert findings[0].section == "contracts"
    assert "COMP-A → COMP-B → COMP-A" in findings[0].message
    # check_document runs it at every save
    assert "component-cycle" in codes(check_document(D, content))


def test_no_cycle_no_finding() -> None:
    content = tdd(
        contract("CON-X-01", ["COMP-A", "COMP-B"], "COMP-B"),
        contract("CON-X-02", ["COMP-B", "COMP-C"], "COMP-C"),
    )
    assert check_components(D, content) == []


def test_a_tdd_without_provider_fields_gets_no_finding() -> None:
    content = tdd(
        contract("CON-X-01", ["COMP-A", "COMP-B"]),
        contract("CON-X-02", ["COMP-A", "COMP-B"]),
    )
    assert check_components(load_declaration(24), content) == []


def test_find_cycles_rotates_and_dedups() -> None:
    assert find_cycles({("b", "a"), ("a", "b"), ("c", "c")}) == [("a", "b"), ("c",)]


def test_the_checks_say_the_provider_is_one_of_the_parties() -> None:
    lines = describe_checks(D, "tdd")
    assert "contracts: the provider of an item is one of its parties" in lines
    assert not [line for line in lines if "parties" in line and "never names provider" in line]
