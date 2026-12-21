"""Where a TDD's design is built (docs/superpowers/specs/2026-12-07-tickets-design.md, Part 1,
"Checks"): the TDD names its system and each component's repo; Ratify checks them."""

from meridian.application.docmodel import check_document, load_declaration
from meridian.application.docmodel.checks import COMPLETENESS_CODES
from meridian.application.docmodel.placement import (
    Component,
    Placement,
    Registered,
    check_placement,
    check_systems,
    describe_placement_checks,
    placement,
)
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
V28 = load_declaration(28)
REG = Registered(
    systems=frozenset({"Shop"}),
    modules=frozenset({"orders"}),
    repos=frozenset({"api", "web"}),
)


def component(id: str, name: str, **fields: str) -> dict[str, object]:
    return {"id": id, "name": name, "op": "add", "responsibility": "Does.", **fields}


def new_component(id: str, name: str, **fields: str) -> dict[str, object]:
    return component(id, name, **({"module": name, "module_op": "existing"} | fields))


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


def test_a_v28_tdd_with_no_system_and_no_repos_has_the_completeness_findings() -> None:
    content = tdd(component("COMP-X-01", "Api"), component("COMP-X-02", "Store"))
    findings = check_placement(V28, content)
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
    assert {"system-missing", "repo-missing"} <= {f.code for f in check_document(V28, content)}


def test_a_named_system_and_repos_have_no_finding() -> None:
    content = tdd(component("COMP-X-01", "Api", repo="api"), system="Shop")
    assert check_placement(V28, content) == []


def test_a_v26_tdd_has_none() -> None:
    v26 = load_declaration(26)
    content = tdd(component("COMP-X-01", "Api"))
    assert check_placement(v26, content) == []
    assert placement(v26, content) == Placement(None, None, [], False)
    assert check_systems(v26, content, REG) == []


def test_placement_reads_the_system_and_each_component_of_the_old_form() -> None:
    content = tdd(
        component("COMP-X-01", "Api", repo="api"),
        component("COMP-X-02", "Store", repo="store", repo_op="new"),
        component("COMP-X-03", "Web", repo=" "),
        system="Shop",
    )
    assert placement(V28, content) == Placement(
        "Shop",
        None,
        [
            Component("COMP-X-01", "Api", None, None, "api", None),
            Component("COMP-X-02", "Store", None, None, "store", "new"),
            Component("COMP-X-03", "Web", None, None, None, None),
        ],
        False,
    )


def test_placement_reads_the_module_of_each_component() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="orders", module_op="existing"),
        component("COMP-X-02", "Store", module=" stock ", module_op="new", repo="api"),
        component("COMP-X-03", "Web"),
        system="Shop",
        system_op="new",
    )
    found = placement(D, content)
    assert found == Placement(
        "Shop",
        "new",
        [
            Component("COMP-X-01", "Api", "orders", "existing", None, None),
            Component("COMP-X-02", "Store", "stock", "new", "api", None),
            Component("COMP-X-03", "Web", None, None, None, None),
        ],
        True,
    )
    assert found.repo_of("COMP-X-02") == ("Store", "api", None)
    assert found.why_of("COMP-X-02") is None


def test_check_systems_old_form_against_the_registered_repos() -> None:
    content = tdd(
        component("COMP-X-01", "Api", repo="api"),  # no repo_op: existing
        component("COMP-X-02", "Store", repo="store", repo_op="existing"),
        component("COMP-X-03", "Web", repo="web", repo_op="new"),
        component("COMP-X-04", "Jobs", repo="jobs", repo_op="new"),
        component("COMP-X-05", "Cli"),  # repo-missing covers it
        system="Shop",
    )
    findings = check_systems(V28, content, REG)
    assert messages(findings) == [
        ("repo-unknown", "Store: no repo named store in Systems: add it in Systems or mark it new"),
        ("repo-exists", "Web: web exists in Shop; mark it existing"),
    ]
    assert [(f.section, f.item) for f in findings] == [
        ("components", "COMP-X-02"),
        ("components", "COMP-X-03"),
    ]


def test_the_old_form_keeps_its_findings() -> None:
    content = tdd(component("COMP-X-01", "Api", repo="api"), system="Nope")
    findings = check_systems(V28, content, REG)
    assert messages(findings) == [("system-unknown", "No system named Nope in Systems")]
    assert findings[0].section == "design-summary"
    assert check_systems(V28, tdd(component("COMP-X-01", "Api", repo="api")), REG) == []


def test_system_unknown() -> None:
    content = tdd(new_component("COMP-X-01", "orders"), system="Nope", system_op="existing")
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("system-unknown", "No system named Nope in Systems: add it in Systems, or mark it new")
    ]
    assert (findings[0].section, findings[0].item, findings[0].field) == (
        "design-summary", None, "system"
    )  # fmt: skip
    # no system_op: existing
    assert [f.code for f in check_systems(D, tdd(new_component("COMP-X-01", "orders"), system="Nope"), REG)] == ["system-unknown"]  # fmt: skip


def test_system_exists() -> None:
    content = tdd(new_component("COMP-X-01", "orders"), system="Shop", system_op="new")
    findings = check_systems(D, content, REG)
    assert messages(findings) == [("system-exists", "Shop exists in Systems: mark it existing")]
    assert findings[0].field == "system_op"


def test_a_new_system_and_an_existing_one_pass() -> None:
    comp = new_component("COMP-X-01", "orders")
    assert check_systems(D, tdd(comp, system="Fresh", system_op="new"), REG) == []
    assert check_systems(D, tdd(comp, system="Shop"), REG) == []


def test_module_missing() -> None:
    content = tdd(component("COMP-X-01", "Api"), system="Shop")
    findings = check_placement(D, content)
    assert messages(findings) == [("module-missing", "Name the module of Api")]
    assert (findings[0].section, findings[0].item, findings[0].field) == (
        "components", "COMP-X-01", "module"
    )  # fmt: skip
    assert "module-missing" in COMPLETENESS_CODES
    assert "repo-missing" in COMPLETENESS_CODES


def test_module_unknown() -> None:
    content = tdd(new_component("COMP-X-01", "Api", module="nope"), system="Shop")
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("module-unknown", "Api: no module named nope in Systems: confirm it in Systems, or mark it new")
    ]  # fmt: skip
    assert findings[0].field == "module"


def test_module_exists() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="orders", module_op="new", repo="api"), system="Shop"
    )
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("module-exists", "Api: a module named orders exists in Systems: mark it existing")
    ]
    assert findings[0].field == "module_op"


def test_repo_missing_names_only_a_new_module() -> None:
    new = component("COMP-X-01", "Api", module="fresh", module_op="new")
    old = new_component("COMP-X-02", "Store", module="orders")
    findings = check_placement(D, tdd(new, old, system="Shop"))
    assert messages(findings) == [("repo-missing", "Name the repo of Api")]
    assert findings[0].item == "COMP-X-01"


def test_repo_unknown() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="fresh", module_op="new", repo="nope"),
        component("COMP-X-02", "Store", module="fresh2", module_op="new", repo="nope2", repo_op="existing"),
        system="Shop",
    )  # fmt: skip
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("repo-unknown", "Api: no repo named nope in Systems: add it in Systems or mark it new"),
        ("repo-unknown", "Store: no repo named nope2 in Systems: add it in Systems or mark it new"),
    ]
    assert findings[0].field == "repo"


def test_repo_exists() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="fresh", module_op="new", repo="api", repo_op="new"),
        system="Shop",
    )
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("repo-exists", "Api: a repo named api exists in Systems: mark it existing")
    ]
    assert findings[0].field == "repo_op"


def test_the_repo_of_an_existing_module_is_not_read() -> None:
    content = tdd(new_component("COMP-X-01", "Api", module="orders", repo="nope"), system="Shop")
    assert check_systems(D, content, REG) == []
    assert check_placement(D, content) == []


def test_module_repo_differs() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="fresh", module_op="new", repo="api"),
        component("COMP-X-02", "Store", module="fresh", module_op="new", repo="web"),
        system="Shop",
    )
    findings = check_systems(D, content, REG)
    assert messages(findings) == [
        ("module-repo-differs", "Store: the new module fresh has the repo web in Api: use one repo")
    ]
    assert (findings[0].item, findings[0].field) == ("COMP-X-02", "repo")


def test_two_components_can_share_a_new_module() -> None:
    content = tdd(
        component("COMP-X-01", "Api", module="fresh", module_op="new", repo="api"),
        component("COMP-X-02", "Store", module="fresh", module_op="new", repo="api"),
        system="Shop",
    )
    assert check_systems(D, content, REG) == []
    assert check_placement(D, content) == []


def test_a_v28_draft_under_v29_names_each_missing_module() -> None:
    content = tdd(
        component("COMP-X-01", "Api", repo="api"), component("COMP-X-02", "Store", repo="web"),
        system="Shop",
    )  # fmt: skip
    findings = check_document(D, content)
    assert [(f.code, f.item) for f in findings if f.code == "module-missing"] == [
        ("module-missing", "COMP-X-01"),
        ("module-missing", "COMP-X-02"),
    ]


def test_the_checks_are_described_by_the_form_of_the_type() -> None:
    assert describe_placement_checks(V28.document_type("tdd")) == [
        "design-summary: Ratify needs a system: the name of a system in Systems",
        (
            "components: Ratify needs a repo for each item: a repo of the system, or a new one"
            " (repo_op new) that the system does not have"
        ),
    ]
    assert describe_placement_checks(load_declaration(26).document_type("tdd")) == []
    assert describe_placement_checks(D.document_type("tdd")) == [
        (
            "design-summary: Ratify needs a system: the name of a system in Systems, or a new one"
            " (system_op new)"
        ),
        (
            "components: Ratify needs a module for each item: the name of a module in Systems, or a new"
            " one (module_op new)"
        ),
        (
            "components: Ratify needs a repo for each new module: a repo in Systems, or a new one"
            " (repo_op new)"
        ),
    ]
