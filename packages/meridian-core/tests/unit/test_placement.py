"""Where a TDD's design is built (docs/superpowers/specs/2026-12-07-tickets-design.md, Part 1,
"Checks"): the TDD names its system and each component's repo; Ratify checks them."""

from meridian.application.docmodel import check_document, load_declaration
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.placement import (
    Placement,
    check_placement,
    check_systems,
    describe_placement_checks,
    placement,
)
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()


def component(id: str, name: str, **fields: str) -> dict[str, object]:
    return {"id": id, "name": name, "op": "add", "responsibility": "Does.", **fields}


def tdd(*components: dict[str, object], **summary: str) -> DocumentContent:
    return DocumentContent(
        document_type="tdd",
        prefix="X",
        narrative={},
        structured={
            "design-summary": ({"summary": "One service.", "realizes": [], **summary},),
            "components": components,
        },
    )


def messages(findings: list[DocFinding]) -> list[tuple[str, str]]:
    return [(f.code, f.message) for f in findings]


def test_a_v27_tdd_with_no_system_and_no_repos_has_the_completeness_findings() -> None:
    content = tdd(component("COMP-X-01", "Api"), component("COMP-X-02", "Store"))
    findings = check_placement(D, content)
    assert messages(findings) == [
        ("system-missing", "Name the system that this design changes"),
        ("repo-missing", "Name the repo of Api"),
        ("repo-missing", "Name the repo of Store"),
    ]
    assert [(f.section, f.item) for f in findings] == [
        ("design-summary", None),
        ("components", "COMP-X-01"),
        ("components", "COMP-X-02"),
    ]
    assert {"system-missing", "repo-missing"} <= COMPLETENESS_CODES
    assert {"system-missing", "repo-missing"} <= {f.code for f in check_document(D, content)}


def test_a_named_system_and_repos_have_no_finding() -> None:
    content = tdd(component("COMP-X-01", "Api", repo="api"), system="Shop")
    assert check_placement(D, content) == []


def test_a_v26_tdd_has_none() -> None:
    v26 = load_declaration(26)
    content = tdd(component("COMP-X-01", "Api"))
    assert check_placement(v26, content) == []
    assert placement(v26, content) == Placement(None, [])
    assert check_systems(v26, content, None) == []


def test_placement_reads_the_system_and_each_component() -> None:
    content = tdd(
        component("COMP-X-01", "Api", repo="api"),
        component("COMP-X-02", "Store", repo="store", repo_op="new"),
        component("COMP-X-03", "Web", repo=" "),
        system="Shop",
    )
    assert placement(D, content) == Placement(
        "Shop",
        [
            ("COMP-X-01", "Api", "api", None),
            ("COMP-X-02", "Store", "store", "new"),
            ("COMP-X-03", "Web", None, None),
        ],
    )


def test_check_systems_against_the_repo_names_of_the_system() -> None:
    content = tdd(
        component("COMP-X-01", "Api", repo="api"),  # no repo_op: existing
        component("COMP-X-02", "Store", repo="store", repo_op="existing"),
        component("COMP-X-03", "Web", repo="orders", repo_op="new"),
        component("COMP-X-04", "Jobs", repo="jobs", repo_op="new"),
        component("COMP-X-05", "Cli"),  # repo-missing covers it
        system="Shop",
    )
    findings = check_systems(D, content, ["api", "orders"])
    assert messages(findings) == [
        ("repo-unknown", "Store: no repo named store in Shop; add it to the system or mark it new"),
        ("repo-exists", "Web: orders exists in Shop; mark it existing"),
    ]
    assert [(f.section, f.item) for f in findings] == [
        ("components", "COMP-X-02"),
        ("components", "COMP-X-03"),
    ]


def test_check_systems_with_no_such_system_names_only_the_system() -> None:
    content = tdd(component("COMP-X-01", "Api", repo="api"), system="Shop")
    findings = check_systems(D, content, None)
    assert messages(findings) == [("system-unknown", "No system named Shop in Systems")]
    assert findings[0].section == "design-summary"


def test_check_systems_with_no_system_named_is_left_to_system_missing() -> None:
    assert check_systems(D, tdd(component("COMP-X-01", "Api", repo="api")), None) == []


def test_a_v27_tdd_type_describes_its_placement_checks_and_a_v26_one_none() -> None:
    assert describe_placement_checks(D.document_type("tdd")) == [
        "design-summary: Ratify needs a system: the name of a system in Systems",
        (
            "components: Ratify needs a repo for each item: a repo of the system, or a new one"
            " (repo_op new) that the system does not have"
        ),
    ]
    assert describe_placement_checks(load_declaration(26).document_type("tdd")) == []
