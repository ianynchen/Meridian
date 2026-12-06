"""The checks of the dependencies between the components of a TDD
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md, "Declaration v25",
"The graphs"): a contract names its provider, and no component needs itself."""

import itertools
import time

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    describe_checks,
    load_declaration,
)
from meridian.application.docmodel.dependencies import (
    ComponentDocs,
    check_across_components,
    check_components,
    check_provided_operations,
    find_cycles,
)
from meridian.domain.authoring import StoredContent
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


def test_the_provider_in_the_parties_is_no_ref_overlap() -> None:
    """`provider` is a single ref to the components, like `parties`: a list never holds its
    single sibling (`ref-overlap`), but the provider is one of the parties."""
    comps = tuple({**c, "id": f"COMP-AC-0{n}"} for n, c in enumerate(COMPONENTS[:2], 1))
    parties = ["COMP-AC-01", "COMP-AC-02"]
    content = DocumentContent(
        document_type="tdd", prefix="AC", narrative={},
        structured={"components": comps, "contracts": (contract("CON-AC-01", parties, parties[0]),)},
    )  # fmt: skip
    found = check_document(D, content)
    assert "ref-unresolved" not in codes(found)  # the refs are read
    assert "ref-overlap" not in codes(found)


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


def test_find_cycles_is_fast_on_many_paths_and_few_cycles() -> None:
    """15 components of 8 work orders: each work order needs the one before it, and each needs
    the last work order of the next component (the trial's id order: needer < needed). The
    paths are many; the one cycle is inside COMP-15."""
    comps = [f"COMP-{n:02}" for n in range(1, 16)]
    edges = {((c, f"WO-{k}"), (c, f"WO-{k - 1}")) for c in comps for k in range(2, 9)}
    edges |= {
        ((a, f"WO-{k}"), (b, "WO-8")) for a, b in itertools.pairwise(comps) for k in range(1, 9)
    }
    edges.add((("COMP-15", "WO-1"), ("COMP-15", "WO-8")))
    started = time.perf_counter()
    found = find_cycles(edges)
    # the SCC search takes milliseconds here; the old enumeration of all paths took 2.2 s
    assert time.perf_counter() - started < 1.0
    assert found == [(("COMP-15", "WO-1"), *(("COMP-15", f"WO-{k}") for k in range(8, 1, -1)))]


def test_the_checks_say_the_provider_is_one_of_the_parties() -> None:
    lines = describe_checks(D, "tdd")
    assert "contracts: the provider of an item is one of its parties" in lines
    assert not [line for line in lines if "parties" in line and "never names provider" in line]


# The checks across components ("A provided operation needs a flow", "The graphs").
META = {"block_id": "b", "authored_by": "agent:x"}


def stored_tdd(*contracts: dict[str, object]) -> StoredContent:
    return StoredContent(
        document_type="tdd", prefix="X", document_header="h", section_headers={}, narrative={},
        structured={"components": tuple({**META, **c} for c in COMPONENTS),
                    "contracts": tuple({**META, **c} for c in contracts)},
    )  # fmt: skip


def flow(
    id: str, implements: tuple[str, ...] = (), calls: tuple[str, ...] = ()
) -> dict[str, object]:
    steps = [
        {"step": f"s{n}", "actor": "A", "action": "acts", "calls": c}
        for n, c in enumerate(calls, 1)
    ]
    return {"id": id, "name": id, "implements": list(implements), "inputs": [], "steps": steps}  # fmt: skip


def low_level(component: str, *flows: dict[str, object]) -> DocumentContent:
    return DocumentContent(
        document_type="low-level-tdd", prefix="X", narrative={},
        structured={"parent-tdd-link": ({"tdd": "t", "component": component},), "flows": flows},
    )  # fmt: skip


def plan(*orders: tuple[str, list[str]] | tuple[str, list[str], list[str]]) -> DocumentContent:
    """Work orders: (id, builds) or (id, builds, depends_on)."""
    return DocumentContent(
        document_type="plan", prefix="X", narrative={},
        structured={"work-orders": tuple(
            {"id": o[0], "builds": o[1], "depends_on": o[2] if len(o) > 2 else []} for o in orders
        )},
    )  # fmt: skip


def stored(content: DocumentContent) -> StoredContent:
    return StoredContent(
        document_type=content.document_type, prefix="X", document_header="h",
        section_headers={}, narrative={},
        structured={s: tuple({**META, **i} for i in items)  # type: ignore[dict-item]
                    for s, items in content.structured.items()},
    )  # fmt: skip


def part(component: str, low: DocumentContent, p: DocumentContent | None = None) -> ComponentDocs:
    return ComponentDocs(component, low.structured, p.structured if p is not None else None)


A, B, C = "COMP-A", "COMP-B", "COMP-C"
#: A provides CON-X-01; B provides CON-X-02 (each `get`).
PROVIDED = stored_tdd(contract("CON-X-01", [A, B], A), contract("CON-X-02", [A, B], B))


def test_operation_not_built_is_a_finding_on_the_provider() -> None:
    found = check_provided_operations(D, low_level(A, flow("LF-A-01")), {"tdd": PROVIDED})
    assert [(f.code, f.section, f.message) for f in found] == [
        ("operation-not-built", "flows",
         "CON-X-01.get is provided by this component, and no flow builds it"),
    ]  # fmt: skip
    # check_against_parent runs it at every save and at the gate
    assert "operation-not-built" in codes(
        check_against_parent(D, low_level(A, flow("LF-A-01")), {"tdd": PROVIDED})
    )
    built = low_level(A, flow("LF-A-01", implements=("CON-X-01.get",)))
    assert check_provided_operations(D, built, {"tdd": PROVIDED}) == []
    # a user of the contract provides nothing
    assert check_provided_operations(D, low_level(B, flow("LF-B-01", implements=("CON-X-02.get",))), {"tdd": PROVIDED}) == []  # fmt: skip


def test_no_finding_without_provider_in_the_tdd() -> None:
    old = stored_tdd(contract("CON-X-01", [A, B]))
    assert check_provided_operations(D, low_level(A, flow("LF-A-01")), {"tdd": old}) == []
    assert check_provided_operations(D, low_level(A, flow("LF-A-01")), {}) == []


def test_a_flow_cycle_closed_by_this_save_is_a_finding() -> None:
    mine = low_level(A, flow("LF-A-01", implements=("CON-X-01.get",), calls=("CON-X-02.get",)))
    b = low_level(B, flow("LF-B-01", implements=("CON-X-02.get",), calls=("CON-X-01.get",)))
    found = check_across_components(D, mine, {"tdd": PROVIDED}, [part(B, b)])
    assert [(f.code, f.section, f.item) for f in found] == [("flow-cycle", "flows", "LF-A-01")]
    assert "LF-A-01 of COMP-A → LF-B-01 of COMP-B → LF-A-01 of COMP-A" in found[0].message
    # without the call back, no cycle
    alone = low_level(B, flow("LF-B-01", implements=("CON-X-02.get",)))
    assert check_across_components(D, mine, {"tdd": PROVIDED}, [part(B, alone)]) == []


def test_a_flow_cycle_without_this_document_is_none() -> None:
    tdd = stored_tdd(contract("CON-X-01", [B, C], B), contract("CON-X-02", [B, C], C))
    b = low_level(B, flow("LF-B-01", implements=("CON-X-01.get",), calls=("CON-X-02.get",)))
    c = low_level(C, flow("LF-C-01", implements=("CON-X-02.get",), calls=("CON-X-01.get",)))
    mine = low_level(A, flow("LF-A-01", calls=("CON-X-01.get",)))
    assert check_across_components(D, mine, {"tdd": tdd}, [part(B, b), part(C, c)]) == []


def test_a_work_order_cycle_across_plans_is_a_finding_on_the_plan() -> None:
    # No flow cycle: LF-A-01 needs LF-B-01, and LF-B-02 needs LF-A-02. One work order of each
    # plan builds both flows of its component, so each work order needs the other.
    low_a = low_level(A, flow("LF-A-01", calls=("CON-X-02.get",)),
                      flow("LF-A-02", implements=("CON-X-01.get",)))  # fmt: skip
    low_b = low_level(B, flow("LF-B-01", implements=("CON-X-02.get",)),
                      flow("LF-B-02", calls=("CON-X-01.get",)))  # fmt: skip
    ancestors = {"tdd": PROVIDED, "low-level-tdd": stored(low_a)}
    mine = plan(("WO-A-01", ["LF-A-01", "LF-A-02"]))
    found = check_across_components(D, mine, ancestors, [part(B, low_b, plan(("WO-B-01", ["LF-B-01", "LF-B-02"])))])  # fmt: skip
    assert [(f.code, f.section, f.item) for f in found] == [
        ("work-order-cycle-across", "work-orders", "WO-A-01")
    ]
    assert "WO-A-01 of COMP-A → WO-B-01 of COMP-B → WO-A-01 of COMP-A" in found[0].message
    # split, the work orders of B need no work order that needs them
    split = plan(("WO-B-01", ["LF-B-01"]), ("WO-B-02", ["LF-B-02"]))
    mine2 = plan(("WO-A-01", ["LF-A-01"]), ("WO-A-02", ["LF-A-02"]))
    assert check_across_components(D, mine2, ancestors, [part(B, low_b, split)]) == []


def test_a_work_order_cycle_across_plans_through_depends_on_is_a_finding() -> None:
    # WO-A-01 needs WO-B-01 (a flow), WO-B-01 depends on WO-B-02, WO-B-02 needs WO-A-02 (a
    # flow), and WO-A-02 depends on WO-A-01: no need alone closes it, the depends_on edges do.
    low_a = low_level(A, flow("LF-A-01", calls=("CON-X-02.get",)),
                      flow("LF-A-02", implements=("CON-X-01.get",)))  # fmt: skip
    low_b = low_level(B, flow("LF-B-01", implements=("CON-X-02.get",)),
                      flow("LF-B-02", calls=("CON-X-01.get",)))  # fmt: skip
    ancestors = {"tdd": PROVIDED, "low-level-tdd": stored(low_a)}
    b = plan(("WO-B-01", ["LF-B-01"], ["WO-B-02"]), ("WO-B-02", ["LF-B-02"]))
    mine = plan(("WO-A-01", ["LF-A-01"]), ("WO-A-02", ["LF-A-02"], ["WO-A-01"]))
    found = check_across_components(D, mine, ancestors, [part(B, low_b, b)])
    assert [(f.code, f.item) for f in found] == [("work-order-cycle-across", "WO-A-01")]
    assert "WO-A-01 of COMP-A → WO-B-01 of COMP-B → WO-B-02 of COMP-B → WO-A-02 of COMP-A → WO-A-01 of COMP-A" in found[0].message  # fmt: skip
    # without the depends_on of B, no cycle
    free = plan(("WO-B-01", ["LF-B-01"]), ("WO-B-02", ["LF-B-02"]))
    assert check_across_components(D, mine, ancestors, [part(B, low_b, free)]) == []


def test_a_need_alone_is_never_a_finding() -> None:
    low_a = low_level(A, flow("LF-A-01", calls=("CON-X-02.get",)))
    ancestors = {"tdd": PROVIDED, "low-level-tdd": stored(low_a)}
    mine = plan(("WO-A-01", ["LF-A-01"]))
    low_b = low_level(B, flow("LF-B-01", implements=("CON-X-02.get",)))
    assert check_across_components(D, mine, ancestors, [part(B, low_b)]) == []  # B has no plan
    assert check_across_components(D, mine, ancestors, []) == []  # B has no low-level TDD
