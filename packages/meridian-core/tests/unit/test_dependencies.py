"""The graphs of the dependencies between the components of a TDD
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md, "Who provides a
contract", "The direction of a need", "The graphs", "A provided operation needs a flow").

The documents are synthetic and name the trial example: the Draft runner (COMP-R) calls
`CON-04.convert`, which the Converter (COMP-C) provides."""

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.dependencies import (
    ComponentDocs,
    Need,
    component_edges,
    find_cycles,
    flow_edges,
    needed_by,
    operations_not_built,
    providers,
    steps,
    unknown_providers,
    work_order_needs,
)

D = load_declaration()
Content = dict[str, list[dict[str, object]]]


def contract(
    id: str,
    parties: list[str],
    provider: str | None = None,
    kind: str = "api",
    ops: tuple[str, ...] = ("op",),
) -> dict[str, object]:
    item: dict[str, object] = {
        "id": id,
        "name": id,
        "kind": kind,
        "op": "add",
        "parties": parties,
        "description": "A.",
        "operations": [{"name": op} for op in ops],
    }
    if provider is not None:
        item["provider"] = provider
    return item


def tdd(*contracts: dict[str, object]) -> Content:
    return {"components": [], "contracts": list(contracts)}


def flow(
    id: str, implements: tuple[str, ...] = (), calls: tuple[str, ...] = ()
) -> dict[str, object]:
    return {
        "id": id,
        "name": id,
        "implements": list(implements),
        "steps": [{"step": f"s{i}", "calls": c} for i, c in enumerate(calls, 1)],
    }


def low_level(*flows: dict[str, object]) -> Content:
    return {"flows": list(flows)}


def plan(*orders: tuple[str, list[str]]) -> Content:
    return {
        "work-orders": [{"id": id, "builds": builds, "depends_on": []} for id, builds in orders]
    }


def test_a_work_order_needs_the_work_orders_that_build_what_it_calls() -> None:
    content = tdd(contract("CON-04", ["COMP-R", "COMP-C"], "COMP-C", ops=("convert",)))
    parts = [
        ComponentDocs(
            "COMP-R",
            low_level(flow("LF-R1"), flow("LF-R2", calls=("CON-04.convert",))),
            plan(("WO-R1", ["LF-R2"]), ("WO-R2", ["LF-R1"])),
        ),
        ComponentDocs(
            "COMP-C",
            low_level(flow("LF-C1", implements=("CON-04.convert",))),
            # one flow split over two work orders: the need names each of them
            plan(("WO-C1", ["LF-C1"]), ("WO-C2", []), ("WO-C3", ["LF-C1"])),
        ),
    ]
    needs = work_order_needs(D, content, parts, "COMP-R")
    assert needs["WO-R1"] == (Need("COMP-C", ("WO-C1", "WO-C3"), ("CON-04.convert",), None),)
    assert needs.get("WO-R2", ()) == ()
    assert not any(work_order_needs(D, content, parts, "COMP-C").values())


def test_needs_say_no_plan_and_no_low_level_tdd_and_the_gap() -> None:
    content = tdd(
        contract("CON-04", ["COMP-R", "COMP-C"], "COMP-C", ops=("convert",)),
        contract("CON-05", ["COMP-R", "COMP-A"], "COMP-A", ops=("render_markdown",)),
        contract("CON-06", ["COMP-R", "COMP-S"], "COMP-S", ops=("put",)),
        contract("CON-07", ["COMP-R", "COMP-S", "COMP-C"], ops=("read",)),
    )
    parts = [
        ComponentDocs(
            "COMP-R",
            low_level(
                flow(
                    "LF-R1",
                    calls=("CON-04.convert", "CON-05.render_markdown", "CON-06.put", "CON-07.read"),
                )
            ),
            plan(("WO-R1", ["LF-R1"])),
        ),
        ComponentDocs("COMP-C", low_level(flow("LF-C1", implements=("CON-04.convert",))), None),
        ComponentDocs("COMP-A", low_level(flow("LF-A1")), plan(("WO-A1", ["LF-A1"]))),
        ComponentDocs("COMP-S", None, None),
    ]
    assert work_order_needs(D, content, parts, "COMP-R")["WO-R1"] == (
        Need("", (), ("CON-07.read",), "provider not known: set it in the TDD"),
        Need("COMP-A", (), ("CON-05.render_markdown",), "no flow builds CON-05.render_markdown"),
        Need("COMP-C", (), ("CON-04.convert",), "no plan"),
        Need("COMP-S", (), ("CON-06.put",), "no low-level TDD"),
    )


def test_needs_on_the_own_component_are_not_listed() -> None:
    content = tdd(contract("CON-04", ["COMP-R", "COMP-C"], "COMP-R", ops=("convert",)))
    parts = [
        ComponentDocs(
            "COMP-R",
            low_level(
                flow("LF-R1", calls=("CON-04.convert",)),
                flow("LF-R2", implements=("CON-04.convert",)),
            ),
            plan(("WO-R1", ["LF-R1"]), ("WO-R2", ["LF-R2"])),
        )
    ]
    assert not any(work_order_needs(D, content, parts, "COMP-R").values())


def _event_parts() -> list[ComponentDocs]:
    return [
        ComponentDocs(
            "COMP-A",
            low_level(
                flow("LF-A1", calls=("CON-E.closed",)), flow("LF-A2", implements=("CON-X.get",))
            ),
            plan(("WO-A1", ["LF-A1"]), ("WO-A2", ["LF-A2"])),
        ),
        ComponentDocs(
            "COMP-B",
            low_level(
                flow("LF-B1", implements=("CON-E.closed",)), flow("LF-B2", calls=("CON-X.get",))
            ),
            plan(("WO-B1", ["LF-B1"]), ("WO-B2", ["LF-B2"])),
        ),
    ]


def test_an_event_handler_needs_the_emitter() -> None:
    content = tdd(contract("CON-E", ["COMP-A", "COMP-B"], "COMP-A", "event", ("closed",)))
    parts = _event_parts()
    assert work_order_needs(D, content, parts, "COMP-B")["WO-B1"] == (
        Need("COMP-A", ("WO-A1",), ("CON-E.closed",), None),
    )
    assert not work_order_needs(D, content, parts, "COMP-A").get("WO-A1")
    assert (("COMP-B", "LF-B1"), ("COMP-A", "LF-A1")) in flow_edges(D, content, parts)
    assert (("COMP-A", "LF-A1"), ("COMP-B", "LF-B1")) not in flow_edges(D, content, parts)


def test_an_event_breaks_a_cycle() -> None:
    # No provider field: the inference reads the flows.
    parts = _event_parts()
    as_event = tdd(
        contract("CON-E", ["COMP-A", "COMP-B"], kind="event", ops=("closed",)),
        contract("CON-X", ["COMP-A", "COMP-B"], ops=("get",)),
    )
    assert find_cycles(component_edges(D, as_event, parts)) == []
    as_api = tdd(
        contract("CON-E", ["COMP-A", "COMP-B"], ops=("closed",)),
        contract("CON-X", ["COMP-A", "COMP-B"], ops=("get",)),
    )
    assert find_cycles(component_edges(D, as_api, parts)) == [("COMP-A", "COMP-B")]
    assert find_cycles(flow_edges(D, as_event, parts)) == []


def test_the_provider_is_inferred_for_a_tdd_without_the_field() -> None:
    content = tdd(
        contract("CON-1", ["COMP-A", "COMP-B"]),
        contract("CON-2", ["COMP-A", "COMP-B"], kind="event"),
        contract("CON-3", ["COMP-A", "COMP-B"]),
        contract("CON-4", ["COMP-A", "COMP-B", "COMP-C"]),
        contract("CON-5", ["COMP-A", "COMP-B"], "COMP-A"),
    )
    parts = [
        ComponentDocs(
            "COMP-A", low_level(flow("LF-A1", calls=("CON-2.op", "CON-3.op", "CON-5.op"))), None
        ),
        ComponentDocs("COMP-B", low_level(flow("LF-B1", implements=("CON-1.op",))), None),
        # C is not a party of CON-1, so its flow does not make it the provider
        ComponentDocs("COMP-C", low_level(flow("LF-C1", implements=("CON-1.op",))), None),
    ]
    assert providers(D, content, parts) == {
        "CON-1": "COMP-B",  # B's flow implements it
        "CON-2": "COMP-A",  # A's flow emits the event
        "CON-3": "COMP-B",  # A calls it, B is the other party
        "CON-4": None,  # three parties and no flow
        "CON-5": "COMP-A",  # the field wins
    }


def test_the_other_party_provides_when_it_has_no_low_level_tdd() -> None:
    content = tdd(contract("CON-3", ["COMP-A", "COMP-B"]))
    parts = [ComponentDocs("COMP-A", low_level(flow("LF-A1", calls=("CON-3.op",))), None)]
    assert providers(D, content, parts) == {"CON-3": "COMP-B"}


def test_unknown_providers_are_the_contracts_with_two_components_and_no_provider() -> None:
    content = tdd(
        contract("CON-1", ["COMP-A", "COMP-B"]),  # no flow, two parties: not known
        contract("CON-2", ["COMP-A"]),  # an existing system provides it
        contract("CON-3", ["COMP-A", "COMP-B"], "COMP-A"),
        contract("CON-4", ["COMP-A", "COMP-B", "COMP-C"]),
    )
    assert unknown_providers(D, content) == ["CON-1", "CON-4"]


def test_steps() -> None:
    edges = {("A", "S"), ("A", "M"), ("R", "A"), ("R", "C")}
    assert steps(["S", "M", "C", "A", "R"], edges) == {"S": 1, "M": 1, "C": 1, "A": 2, "R": 3}
    assert steps(["X", "Y", "Z", "W"], {("X", "Y"), ("Y", "X"), ("Z", "X")}) == {"W": 1}


def test_operations_not_built() -> None:
    content = tdd(
        contract("CON-A", ["COMP-A", "COMP-B"], "COMP-A", ops=("read", "write")),
        contract("CON-E", ["COMP-A", "COMP-B"], "COMP-A", "event", ("closed", "opened")),
        contract("CON-B", ["COMP-A", "COMP-B"], "COMP-B", ops=("other",)),
    )
    ll = low_level(
        flow("LF-A1", implements=("CON-A.read",)),
        flow("LF-A2", calls=("CON-E.closed",), implements=("CON-E.opened",)),
    )
    assert operations_not_built(D, content, ll, "COMP-A") == ["CON-A.write", "CON-E.opened"]
    assert operations_not_built(D, content, ll, "COMP-B") == ["CON-B.other"]


def test_operations_not_built_reads_only_the_provider_field() -> None:
    content = tdd(contract("CON-A", ["COMP-A", "COMP-B"], ops=("read",)))
    assert operations_not_built(D, content, low_level(), "COMP-A") == []


def test_operations_not_built_with_parts_reads_the_inferred_provider() -> None:
    """For a display: a TDD with no `provider` field, the provider known from the flows."""
    content = tdd(contract("CON-A", ["COMP-A", "COMP-B"], ops=("read", "write")))
    ll = low_level(flow("LF-A1", implements=("CON-A.read",)))
    parts = [ComponentDocs("COMP-A", ll, None), ComponentDocs("COMP-B", low_level(), None)]
    assert operations_not_built(D, content, ll, "COMP-A", parts) == ["CON-A.write"]
    assert operations_not_built(D, content, low_level(), "COMP-B", parts) == []


def test_needed_by() -> None:
    content = tdd(
        contract("CON-04", ["COMP-R", "COMP-C"], "COMP-C", ops=("convert",)),
        contract("CON-09", ["COMP-W", "COMP-C"], "COMP-C", ops=("convert",)),
    )
    parts = [
        ComponentDocs(
            "COMP-R",
            low_level(flow("LF-R1", calls=("CON-04.convert",))),
            plan(("WO-R1", ["LF-R1"])),
        ),
        ComponentDocs("COMP-W", low_level(flow("LF-W1", calls=("CON-09.convert",))), None),
        ComponentDocs("COMP-C", None, None),
    ]
    assert needed_by(D, content, parts, "COMP-C") == ("COMP-R", "COMP-W")
    assert needed_by(D, content, parts, "COMP-R") == ()


def test_an_existing_system_provider_is_not_a_need() -> None:
    # One component party: an existing system in `others` provides it, `provider` stays empty.
    content = tdd(contract("CON-08", ["COMP-R"], ops=("fetch",)))
    parts = [
        ComponentDocs(
            "COMP-R", low_level(flow("LF-R1", calls=("CON-08.fetch",))), plan(("WO-R1", ["LF-R1"]))
        )
    ]
    assert work_order_needs(D, content, parts, "COMP-R")["WO-R1"] == ()


def test_a_need_says_no_work_order_builds_the_flow() -> None:
    content = tdd(contract("CON-04", ["COMP-R", "COMP-C"], "COMP-C", ops=("convert",)))
    parts = [
        ComponentDocs(
            "COMP-R",
            low_level(flow("LF-R1", calls=("CON-04.convert",))),
            plan(("WO-R1", ["LF-R1"])),
        ),
        ComponentDocs(
            "COMP-C",
            low_level(flow("LF-C1", implements=("CON-04.convert",))),
            plan(("WO-C1", [])),
        ),
    ]
    assert work_order_needs(D, content, parts, "COMP-R")["WO-R1"] == (
        Need("COMP-C", (), ("CON-04.convert",), "no work order builds LF-C1"),
    )
