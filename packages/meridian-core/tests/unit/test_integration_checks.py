"""The checks of an integration plan, I4 to I8
(docs/superpowers/specs/2026-12-06-integration-plan-design.md, "The checks").

The documents are synthetic and have the trial's shape: the Draft runner (COMP-PRI-03) calls
`CON-PRI-04.convert` of the Converter adapter (COMP-PRI-04) and `render_markdown` and
`append_part` of `CON-PRI-05`, which the Markdown adapter (COMP-PRI-05) provides.
`CON-PRI-09` is provided by an existing system."""

from meridian.application.docmodel import load_declaration, work_order_section
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.integration import (
    INTEGRATION_CODES,
    check_integration,
    describe_integration_checks,
    integration_work_order_section,
    operation_builders,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocFinding, DocumentContent

D = load_declaration()
RUNNER, CONVERTER, MARKDOWN = "COMP-PRI-03", "COMP-PRI-04", "COMP-PRI-05"
NAMES = {RUNNER: "Draft runner", CONVERTER: "Converter adapter", MARKDOWN: "Markdown adapter"}
Item = dict[str, object]


def contract(
    id: str, parties: list[str], provider: str | None, ops: tuple[str, ...], **more: object
) -> Item:
    item: Item = {"id": id, "name": id, "kind": "api", "op": "add", "parties": parties,
                  "description": "A.", "operations": [{"name": op} for op in ops], **more}  # fmt: skip
    if provider is not None:
        item["provider"] = provider
    return item


CONTRACTS = (
    contract("CON-PRI-04", [RUNNER, CONVERTER], CONVERTER, ("convert",)),
    contract("CON-PRI-05", [RUNNER, MARKDOWN], MARKDOWN, ("render_markdown", "append_part")),
    contract("CON-PRI-09", [], None, ("read_template",), others=["@pandoc"]),
)
KEY_FLOWS = (
    {"id": "FLOW-PRI-02", "name": "convert", "uses": ["CON-PRI-04.convert", "CON-PRI-09.read_template"]},
    {"id": "FLOW-PRI-03", "name": "render", "uses": ["CON-PRI-05.render_markdown", "CON-PRI-05.append_part"]},
)  # fmt: skip


META = {"block_id": "b", "authored_by": "agent:x"}


def tdd(*contracts: Item) -> StoredContent:
    structured = {"contracts": contracts or CONTRACTS, "key-flows": KEY_FLOWS}
    return StoredContent(
        document_type="tdd", prefix="PRI", document_header="h", section_headers={},
        narrative={}, structured={s: tuple({**META, **i} for i in items)  # type: ignore[dict-item]
                                  for s, items in structured.items()},
    )  # fmt: skip


def flow(id: str, implements: tuple[str, ...] = (), calls: tuple[str, ...] = ()) -> Item:
    steps = [{"step": f"s{n}", "calls": c} for n, c in enumerate(calls, 1)]
    return {"id": id, "name": id, "implements": list(implements), "steps": steps}


def low_level(component: str, *flows: Item, elsewhere: tuple[str, ...] = ()) -> Item:
    proven = [
        {"entry": f"e{n}", "criterion": ac, "reason": "R."} for n, ac in enumerate(elsewhere, 1)
    ]
    return {"parent-tdd-link": [{"tdd": "t", "component": component}],
            "design-summary": [{"summary": "S.", "proven_elsewhere": proven}],
            "flows": list(flows)}  # fmt: skip


def plan(*orders: tuple[str, list[str]] | tuple[str, list[str], list[str]]) -> Item:
    """Work orders: (id, builds) or (id, builds, depends_on)."""
    return {"work-orders": [
        {"id": o[0], "builds": o[1], "depends_on": o[2] if len(o) > 2 else []} for o in orders
    ]}  # fmt: skip


LOW = {
    RUNNER: low_level(RUNNER, flow("LF-PRI3-01", calls=("CON-PRI-04.convert",)),
                      flow("LF-PRI3-02", calls=("CON-PRI-05.render_markdown", "CON-PRI-05.append_part"))),
    CONVERTER: low_level(CONVERTER, flow("LF-PRI4-01", implements=("CON-PRI-04.convert",)),
                         elsewhere=("AC-PRI-005.3",)),
    MARKDOWN: low_level(MARKDOWN, flow("LF-PRI5-01", implements=("CON-PRI-05.render_markdown",)),
                        flow("LF-PRI5-02", implements=("CON-PRI-05.append_part",))),
}  # fmt: skip
PLANS = {
    RUNNER: plan(("WO-PRI3-01", ["LF-PRI3-01"]), ("WO-PRI3-02", ["LF-PRI3-02"])),
    CONVERTER: plan(("WO-PRI4-01", ["LF-PRI4-01"])),
    MARKDOWN: plan(("WO-PRI5-01", ["LF-PRI5-01"]), ("WO-PRI5-02", ["LF-PRI5-02"], ["WO-PRI5-01"])),
}


def parts(**plans: Item) -> list[ComponentDocs]:
    """The three components; `plans` replaces a plan by the component's name in lower case."""
    by_name = {"runner": RUNNER, "converter": CONVERTER, "markdown": MARKDOWN}
    given = {**PLANS, **{by_name[k]: v for k, v in plans.items()}}
    return [ComponentDocs(c, LOW[c], given[c]) for c in (RUNNER, CONVERTER, MARKDOWN)]


def scenario(id: str, flows: list[str], criteria: list[str] = ()) -> Item:  # type: ignore[assignment]
    return {"id": id, "name": id, "flows": flows, "criteria": list(criteria),
            "components": [RUNNER], "given": "G.", "steps": "S.", "expected": "E."}  # fmt: skip


def order(id: str, proof: list[str], waits: list[str], depends_on: list[str] = ()) -> Item:  # type: ignore[assignment]
    return {"id": id, "title": id, "goal": "G.", "proof": proof, "waits": waits,
            "depends_on": list(depends_on)}  # fmt: skip


def integration(*orders: Item, criteria: tuple[str, ...] = ("AC-PRI-005.3",)) -> DocumentContent:
    """SYS-PRI-01 runs FLOW-PRI-02, SYS-PRI-02 runs FLOW-PRI-03. By default IWO-PRI-01 proves
    SYS-PRI-01 and waits for the converter; IWO-PRI-02 proves SYS-PRI-02 and waits for both
    work orders of the Markdown adapter."""
    orders = orders or (
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-01", "WO-PRI5-02"], ["IWO-PRI-01"]),
    )
    return DocumentContent(
        document_type="integration-plan", prefix="PRI", narrative={},
        structured={
            "system-scenarios": (scenario("SYS-PRI-01", ["FLOW-PRI-02"], list(criteria)),
                                 scenario("SYS-PRI-02", ["FLOW-PRI-03"])),
            "integration-work-orders": orders,
        },
    )  # fmt: skip


def check(
    content: DocumentContent | None = None,
    the_parts: list[ComponentDocs] | None = None,
    the_tdd: StoredContent | None = None,
    the_frd: StoredContent | None = None,
) -> list[DocFinding]:
    return check_integration(
        D,
        content or integration(),
        {"tdd": the_tdd or tdd(), **({"frd": the_frd} if the_frd else {})},
        parts() if the_parts is None else the_parts,
        NAMES,
    )


def found(findings: list[DocFinding]) -> list[tuple[str, str, str | None, str | None, str]]:
    return [(f.code, f.section, f.item, f.field, f.message) for f in findings]


def test_the_trial_shape_passes() -> None:
    assert check() == []


def test_a_wait_that_is_no_ratified_work_order() -> None:
    content = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01", "WO-PRI4-12"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-02"]),
    )
    assert found(check(content)) == [
        ("wait-unknown", "integration-work-orders", "IWO-PRI-01", "waits",
         ("IWO-PRI-01 waits for WO-PRI4-12, which is not a work order of a ratified plan of this"
         " TDD")),
    ]  # fmt: skip


def test_a_proven_elsewhere_criterion_in_no_scenario() -> None:
    assert found(check(integration(criteria=()))) == [
        ("criterion-not-proven", "system-scenarios", None, "criteria",
         "AC-PRI-005.3 (proven elsewhere by the Converter adapter) is in no system scenario"),
    ]  # fmt: skip
    assert check(integration(criteria=("AC-PRI-005.3",))) == []


def test_waits_that_miss_an_operation() -> None:
    no_depends = plan(("WO-PRI5-01", ["LF-PRI5-01"]), ("WO-PRI5-02", ["LF-PRI5-02"]))
    content = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-02"]),
    )
    assert found(check(content, parts(markdown=no_depends))) == [
        ("wait-misses-operation", "integration-work-orders", "IWO-PRI-02", "proof",
         ("IWO-PRI-02 proves SYS-PRI-02, which uses CON-PRI-05.render_markdown; no work order in"
         " its waits, or in what they need, builds it")),
    ]  # fmt: skip


def test_a_wait_that_builds_it_through_depends_on_or_another_components_need_passes() -> None:
    # WO-PRI5-02 depends on WO-PRI5-01, which builds render_markdown
    through_depends_on = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-02"]),
    )
    assert check(through_depends_on) == []
    # Review Focus 2: the runner's work orders need the work orders of the other components
    through_needs = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI3-01"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI3-02"]),
    )
    assert check(through_needs) == []


def test_an_operation_that_no_plan_builds() -> None:
    without = plan(("WO-PRI5-02", ["LF-PRI5-02"]))
    content = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-02"]),
    )
    assert found(check(content, parts(markdown=without))) == [
        ("wait-misses-operation", "integration-work-orders", "IWO-PRI-02", "proof",
         ("IWO-PRI-02 proves SYS-PRI-02, which uses CON-PRI-05.render_markdown; no work order of"
         " any plan builds it: see the low-level TDD of the Markdown adapter")),
    ]  # fmt: skip


def test_an_existing_system_operation_needs_no_work_order() -> None:
    # CON-PRI-09.read_template is in FLOW-PRI-02, and no component provides it
    assert check() == []
    # a contract with one component party and no provider: the existing system provides it
    one_party = contract("CON-PRI-09", [RUNNER], None, ("read_template",), others=["@pandoc"])
    assert check(the_tdd=tdd(*CONTRACTS[:2], one_party)) == []


def test_an_unknown_provider() -> None:
    # three parties, no provider, and no flow builds convert: no provider can be inferred
    unknown = contract("CON-PRI-04", [RUNNER, CONVERTER, MARKDOWN], None, ("convert",))
    the_parts = [
        ComponentDocs(CONVERTER, low_level(CONVERTER, flow("LF-PRI4-01"),
                                           elsewhere=("AC-PRI-005.3",)), PLANS[CONVERTER])
        if p.component == CONVERTER else p
        for p in parts()
    ]  # fmt: skip
    assert found(check(the_parts=the_parts, the_tdd=tdd(unknown, *CONTRACTS[1:]))) == [
        ("wait-misses-operation", "integration-work-orders", "IWO-PRI-01", "proof",
         ("IWO-PRI-01 proves SYS-PRI-01, which uses CON-PRI-04.convert; provider not known for"
         " CON-PRI-04: set it in the TDD")),
    ]  # fmt: skip


def test_a_cycle_of_integration_work_orders() -> None:
    content = integration(
        order("IWO-PRI-01", ["SYS-PRI-01"], ["WO-PRI4-01"], ["IWO-PRI-02"]),
        order("IWO-PRI-02", ["SYS-PRI-02"], ["WO-PRI5-02"], ["IWO-PRI-01"]),
    )
    assert found(check(content)) == [
        ("integration-work-order-cycle", "integration-work-orders", "IWO-PRI-01", "depends_on",
         ("IWO-PRI-01 → IWO-PRI-02 → IWO-PRI-01: each work order depends on the next one, so no"
         " order of the work exists")),
    ]  # fmt: skip


def test_the_component_plan_finder_never_sees_an_integration_plan() -> None:
    assert work_order_section(D.document_type("integration-plan")) is None
    assert integration_work_order_section(D.document_type("plan")) is None
    section = integration_work_order_section(D.document_type("integration-plan"))
    assert section is not None and section.id == "integration-work-orders"


def test_the_other_types_get_no_integration_check() -> None:
    content = DocumentContent(document_type="plan", prefix="PRI", narrative={},
                              structured=PLANS[RUNNER])  # type: ignore[arg-type]  # fmt: skip
    assert check(content) == []
    assert describe_integration_checks(D.document_type("plan")) == []
    lines = describe_integration_checks(D.document_type("integration-plan"))
    assert len(lines) == 5 and all(line.startswith(("integration-work-orders: ", "system-scenarios: ")) for line in lines)  # fmt: skip
    assert INTEGRATION_CODES == {
        "wait-unknown", "criterion-not-proven", "wait-misses-operation",
        "integration-work-order-cycle", "criterion-no-path",
    }  # fmt: skip


def test_operation_builders() -> None:
    assert operation_builders(D, tdd().structured, parts()) == {
        "CON-PRI-04.convert": ("WO-PRI4-01",),
        "CON-PRI-09.read_template": (),
        "CON-PRI-05.render_markdown": ("WO-PRI5-01",),
        "CON-PRI-05.append_part": ("WO-PRI5-02",),
    }


def the_frd(*criteria: tuple[str, str]) -> StoredContent:
    """An FRD with these (criterion, requirement) pairs."""
    reqs = dict.fromkeys(r for _, r in criteria)
    structured = {
        "functional-requirements": [{"id": r} for r in reqs],
        "acceptance-criteria": [{"id": ac, "requirement": r} for ac, r in criteria],
    }
    return StoredContent(
        document_type="frd", prefix="PRI", document_header="h", section_headers={},
        narrative={}, structured={s: tuple({**META, **i} for i in items)  # type: ignore[dict-item]
                                  for s, items in structured.items()},
    )  # fmt: skip


def realizing(requirement: str, *named: str) -> Item:
    """The Converter's low-level TDD: it realizes `requirement`; scenario IS-PRI4-01 names `named`."""
    return {"design-summary": [{"realizes": [requirement]}],
            "integration-scenarios": [{"id": "IS-PRI4-01", "requirements": list(named)}]}  # fmt: skip


def test_a_criterion_with_no_path_is_a_finding() -> None:
    frd = the_frd(("AC-PRI-004.1", "REQ-PRI-004"))
    assert found(check(the_frd=frd)) == [
        ("criterion-no-path", "system-scenarios", None, "criteria",
         "AC-PRI-004.1 has no path to a work order: no ratified low-level TDD realizes REQ-PRI-004"),
    ]  # fmt: skip


def test_the_cause_names_the_component_without_a_plan() -> None:
    frd = the_frd(("AC-PRI-004.1", "REQ-PRI-004"))
    the_parts = [ComponentDocs(CONVERTER, realizing("REQ-PRI-004", "AC-PRI-004.1"), None)]
    assert [f[4] for f in found(check(the_parts=the_parts, the_frd=frd)) if f[0] == "criterion-no-path"] == [
        "AC-PRI-004.1 has no path to a work order: the plan of the Converter adapter is not ratified",
    ]  # fmt: skip


def test_the_cause_when_no_proven_scenario_names_the_criterion() -> None:
    frd = the_frd(("AC-PRI-004.1", "REQ-PRI-004"))
    the_parts = [ComponentDocs(CONVERTER, realizing("REQ-PRI-004"), PLANS[CONVERTER])]
    assert [f[4] for f in found(check(the_parts=the_parts, the_frd=frd)) if f[0] == "criterion-no-path"] == [
        "AC-PRI-004.1 has no path to a work order: no scenario that a work order proves names it",
    ]  # fmt: skip


def test_a_proven_elsewhere_criterion_gets_one_finding_only() -> None:
    frd = the_frd(("AC-PRI-005.3", "REQ-PRI-005"))
    assert [f[0] for f in found(check(integration(criteria=()), the_frd=frd))] == [
        "criterion-not-proven"
    ]
