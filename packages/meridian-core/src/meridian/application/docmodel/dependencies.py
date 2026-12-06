"""The dependencies between the components of a TDD
(docs/superpowers/specs/2026-12-03-component-dependencies-design.md).

A contract has one provider; each other component party uses it, so it needs the provider.
The component graph has an edge from each such user to the provider (`Edge`: needer, needed).
The contracts section is found by its shape: its item has the ref field `parties`; the checks
run only on a declaration whose item also has the ref field `provider` (v25 on), so a TDD
written before v25 gets none of them.

- `provider-missing`: a contract with two or more components in `parties` has no `provider`;
- `provider-not-party`: the `provider` is not one of the contract's `parties`;
- `component-cycle`: a component needs itself through the contracts of other components, so
  no order of the build exists.

The checks across components read the other low-level TDDs and plans of the same TDD
(`ComponentDocs`, the latest revision of each):

- `operation-not-built` (a low-level TDD; needs only the TDD): an operation of a contract
  whose `provider` is this component has no flow that builds it;
- `flow-cycle` (a low-level TDD): a flow of this document needs itself through a flow of
  another component;
- `work-order-cycle-across` (a plan): a work order of this plan needs itself through a work
  order of another component (`depends_on` and the needs). A need alone never is a finding.

The graphs are pure functions over the TDD and the documents of its components
(`ComponentDocs`). They share one rule, the direction of a need: for an operation
(`<contract id>.<operation name>`) of an API or a schema, the flow that `calls` it needs the
flow that `implements` it; for an operation of an event, the flow that `implements` it (the
handler) needs the flow that `calls` it (the emitter). So a flow builds the operations it
implements (API, schema) or calls (event), and uses the others. A low-level TDD's flows
section is found by its shape (its item has `implements` and `steps`), a plan's work orders by
`work_order_section`.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from meridian.application.docmodel.work_orders import Item, refs, rows, with_ids, work_order_section
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_PARTIES, _PROVIDER, _KIND, _OPERATIONS = "parties", "provider", "kind", "operations"
_IMPLEMENTS, _STEPS, _CALLS, _BUILDS = "implements", "steps", "calls", "builds"
_COMPONENT, _DEPENDS_ON = "component", "depends_on"
#: The gap words of a need: the provider has no low-level TDD, or no plan; the provider is not known.
NO_LOW_LEVEL, NO_PLAN = "no low-level TDD", "no plan"
NO_PROVIDER = "provider not known: set it in the TDD"

Edge = tuple[str, str]
#: A flow of a component: (component id, flow id).
FlowRef = tuple[str, str]
#: A node of a graph across components: (component id, flow or work order id).
_Node = tuple[str, str]
Content = Mapping[str, Sequence[object]]
#: The codes of this module. They refuse Ratify too: a save keeps a known failure (a TDD that
#: moves to v25 at an unrelated save), and the gate reads only the codes it is given.
DEPENDENCY_CODES: frozenset[str] = frozenset(
    {
        "provider-missing",
        "provider-not-party",
        "component-cycle",
        "operation-not-built",
        "flow-cycle",
        "work-order-cycle-across",
    }
)


@dataclass(frozen=True)
class ComponentDocs:
    """The documents of one component under a TDD: its low-level TDD and its plan, as the
    structured content of their latest revisions (None when there is none)."""

    component: str
    low_level: Mapping[str, Sequence[object]] | None
    plan: Mapping[str, Sequence[object]] | None


def _contracts_section(doc_type: DocumentType, *fields: str) -> Section | None:
    for section in doc_type.sections:
        names = {f.name for f in section.item.fields if f.type == "ref"} if section.item else set()
        if {_PARTIES, *fields} <= names:
            return section
    return None


def _flows_section(doc_type: DocumentType) -> Section | None:
    for section in doc_type.sections:
        if section.item and {_IMPLEMENTS, _STEPS} <= {f.name for f in section.item.fields}:
            return section
    return None


def _items(
    declaration: Declaration,
    content: Content | None,
    find: Callable[[DocumentType], Section | None],
) -> dict[str, Item]:
    """The items with an id of the section that `find` gives in the first type that has one."""
    section = next((s for t in declaration.document_types if (s := find(t)) is not None), None)
    return with_ids(content.get(section.id, ())) if section is not None and content else {}


def _provider(item: Mapping[str, object]) -> str | None:
    value = item.get(_PROVIDER)
    return value if isinstance(value, str) and value.strip() else None


def _contract(op: str) -> str:
    return op.partition(".")[0]


def _events(declaration: Declaration, tdd: Content) -> set[str]:
    """The contracts of `tdd` whose kind is event."""
    contracts = _items(declaration, tdd, _contracts_section)
    return {contract_id for contract_id, item in contracts.items() if item.get(_KIND) == "event"}


def _sides(flow: Item, events: set[str]) -> tuple[list[str], list[str]]:
    """The operations that `flow` builds, and the ones that it uses (the direction rule)."""
    implements = refs(flow, _IMPLEMENTS)
    calls = [call for step in rows(flow, _STEPS) for call in refs(step, _CALLS)]
    builds = [op for op in implements if _contract(op) not in events]
    builds += [op for op in calls if _contract(op) in events]
    uses = [op for op in calls if _contract(op) not in events]
    uses += [op for op in implements if _contract(op) in events]
    return builds, uses


def used_operations(declaration: Declaration, tdd: Content, flows: Iterable[Item]) -> set[str]:
    """The operations that `flows` use (the direction rule): those of an API or a schema that
    a step calls, and those of an event that a flow implements (a handler uses its emitter)."""
    events = _events(declaration, tdd)
    return {op for flow in flows for op in _sides(flow, events)[1]}


def _flows(declaration: Declaration, parts: Sequence[ComponentDocs]) -> dict[FlowRef, Item]:
    return {
        (part.component, flow_id): flow
        for part in parts
        for flow_id, flow in _items(declaration, part.low_level, _flows_section).items()
    }


def providers(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs] = (),
) -> dict[str, str | None]:
    """Each contract of `tdd` -> the component that provides it, or None when not known.

    The `provider` field when it is set. Else inferred from the flows of `parts` (spec, "Who
    provides a contract"): the one party with a flow that builds an operation of the contract;
    else, with two component parties and one of them known to use it, the other one; else None.
    """
    events = _events(declaration, tdd)
    builders: dict[str, set[str]] = {}  # a contract -> the components that build an operation
    users: dict[str, set[str]] = {}  # a contract -> the components that use an operation
    for (component, _), flow in _flows(declaration, parts).items():
        builds, uses = _sides(flow, events)
        for op in builds:
            builders.setdefault(_contract(op), set()).add(component)
        for op in uses:
            users.setdefault(_contract(op), set()).add(component)
    found: dict[str, str | None] = {}
    for contract_id, item in _items(declaration, tdd, _contracts_section).items():
        parties = list(dict.fromkeys(refs(item, _PARTIES)))
        built = [p for p in parties if p in builders.get(contract_id, ())]
        used = [p for p in parties if p in users.get(contract_id, ())]
        if (provider := _provider(item)) is None and len(built) == 1:
            provider = built[0]
        elif provider is None and not built and len(parties) == 2 and len(used) == 1:
            provider = next(p for p in parties if p != used[0])
        found[contract_id] = provider
    return found


def unknown_providers(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs] = (),
) -> list[str]:
    """The contracts of `tdd` with two or more components in `parties` whose provider is not
    known (a contract with one component party is provided by an existing system)."""
    contracts = _items(declaration, tdd, _contracts_section)
    return [
        contract_id
        for contract_id, provider in providers(declaration, tdd, parts).items()
        if provider is None and len(set(refs(contracts[contract_id], _PARTIES))) >= 2
    ]


def component_edges(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs] = (),
) -> set[Edge]:
    """An edge from each component party of a contract to its provider, when it is known."""
    contracts = _items(declaration, tdd, _contracts_section)
    return {
        (party, provider)
        for contract_id, provider in providers(declaration, tdd, parts).items()
        if provider is not None
        for party in refs(contracts[contract_id], _PARTIES)
        if party != provider
    }


def flow_edges(
    declaration: Declaration, tdd: Content, parts: Sequence[ComponentDocs]
) -> set[tuple[FlowRef, FlowRef]]:
    """An edge from each flow of `parts` to each flow that it needs (the direction rule)."""
    events, flows = _events(declaration, tdd), _flows(declaration, parts)
    builders: dict[str, set[FlowRef]] = {}  # an operation -> the flows that build it
    for ref, flow in flows.items():
        for op in _sides(flow, events)[0]:
            builders.setdefault(op, set()).add(ref)
    return {
        (ref, builder)
        for ref, flow in flows.items()
        for op in _sides(flow, events)[1]
        for builder in builders.get(op, ())
        if builder != ref
    }


@dataclass(frozen=True)
class Need:
    """What a work order needs from one other component: the work orders of its plan that build
    the flows needed, through which operations; or `gap`, why no work order can be named (one
    of the gap words, `no flow builds <operation>` or `no work order builds <flow id>`). `component` is "" when the provider of
    the operations is not known."""

    component: str
    work_orders: tuple[str, ...]
    operations: tuple[str, ...]
    gap: str | None


def work_order_needs(
    declaration: Declaration, tdd: Content, parts: Sequence[ComponentDocs], component: str
) -> dict[str, tuple[Need, ...]]:
    """Each work order of the plan of `component` -> its needs on other components, one `Need`
    for each (component, gap), sorted by component then work order. `{}` with no plan."""
    by_component = {part.component: part for part in parts}
    part = by_component.get(component)
    if part is None or part.plan is None:
        return {}
    events, given = _events(declaration, tdd), providers(declaration, tdd, parts)
    contracts = _items(declaration, tdd, _contracts_section)
    own_flows = _items(declaration, part.low_level, _flows_section)
    found: dict[str, tuple[Need, ...]] = {}
    for order_id, order in _items(declaration, part.plan, work_order_section).items():
        grouped: dict[tuple[str, str | None], tuple[set[str], set[str]]] = {}
        built = [own_flows[f] for f in refs(order, _BUILDS) if f in own_flows]
        for op in (op for flow in built for op in _sides(flow, events)[1]):
            provider = given.get(_contract(op))
            if provider == component:
                continue  # `depends_on` covers the needs inside one plan
            others = set(refs(contracts.get(_contract(op), {}), _PARTIES)) - {component}
            if provider is None and not others:
                continue  # an existing system in `others` provides it
            orders, gap = (
                (set(), NO_PROVIDER)
                if provider is None
                else _work_orders_of(declaration, events, by_component.get(provider), op)
            )
            key = (provider or "", gap)
            grouped.setdefault(key, (set(), set()))[0].update(orders)
            grouped[key][1].add(op)
        found[order_id] = tuple(
            sorted(
                (
                    Need(c, tuple(sorted(o)), tuple(sorted(ops)), gap)
                    for (c, gap), (o, ops) in grouped.items()
                ),
                key=lambda need: (need.component, need.work_orders, need.gap or ""),
            )
        )
    return found


def _work_orders_of(
    declaration: Declaration, events: set[str], provider: ComponentDocs | None, op: str
) -> tuple[set[str], str | None]:
    """The work orders of `provider`'s plan that build a flow that builds `op`, or the gap."""
    if provider is None or provider.low_level is None:
        return set(), NO_LOW_LEVEL
    flows = {
        flow_id
        for flow_id, flow in _items(declaration, provider.low_level, _flows_section).items()
        if op in _sides(flow, events)[0]
    }
    if not flows:
        return set(), f"no flow builds {op}"
    if provider.plan is None:
        return set(), NO_PLAN
    orders = _items(declaration, provider.plan, work_order_section)
    found = {order_id for order_id, order in orders.items() if flows & set(refs(order, _BUILDS))}
    return found, None if found else f"no work order builds {', '.join(sorted(flows))}"


def needed_by(
    declaration: Declaration, tdd: Content, parts: Sequence[ComponentDocs], component: str
) -> tuple[str, ...]:
    """The components with a work order (or, with no plan, a flow) that needs `component`."""
    events, given = _events(declaration, tdd), providers(declaration, tdd, parts)
    found = set()
    for part in parts:
        if part.component == component:
            continue
        if part.plan is not None:
            needs = work_order_needs(declaration, tdd, parts, part.component).values()
            if any(need.component == component for order in needs for need in order):
                found.add(part.component)
        elif any(
            given.get(_contract(op)) == component
            for flow in _items(declaration, part.low_level, _flows_section).values()
            for op in _sides(flow, events)[1]
        ):
            found.add(part.component)
    return tuple(sorted(found))


def steps(components: Sequence[str], edges: Iterable[Edge]) -> dict[str, int]:
    """Each component -> its build step: 1 when it needs no component, else 1 + the highest
    step of the ones it needs. No entry for a component in a cycle or one that needs one."""
    needs: dict[str, set[str]] = {c: set() for c in components}
    for needer, needed in edges:
        if needer in needs and needed in needs:
            needs[needer].add(needed)
    found: dict[str, int] = {}
    while todo := [c for c in needs if c not in found and needs[c] <= found.keys()]:
        for c in todo:
            found[c] = 1 + max((found[n] for n in needs[c]), default=0)
    return found


def operations_not_built(
    declaration: Declaration,
    tdd: Content,
    low_level: Content,
    component: str,
    parts: Sequence[ComponentDocs] | None = None,
) -> list[str]:
    """`<contract id>.<operation>` of each operation of a contract whose `provider` field is
    `component` that no flow of `low_level` builds, in the order of the TDD. With `parts`
    (a display, never a check), the provider is the inferred one (`providers`) when the
    field is empty."""
    events = _events(declaration, tdd)
    built = {
        op
        for flow in _items(declaration, low_level, _flows_section).values()
        for op in _sides(flow, events)[0]
    }
    given = None if parts is None else providers(declaration, tdd, parts)
    return [
        f"{contract_id}.{op['name']}"
        for contract_id, item in _items(declaration, tdd, _contracts_section).items()
        if (_provider(item) if given is None else given.get(contract_id)) == component
        for op in rows(item, _OPERATIONS)
        if isinstance(op.get("name"), str) and f"{contract_id}.{op['name']}" not in built
    ]


def find_cycles[T: Any](edges: Iterable[tuple[T, T]]) -> list[tuple[T, ...]]:
    """Each simple cycle once, rotated to start at its smallest member, sorted. A cycle is
    found only from its smallest member, which is why each comes once. A path stays inside the
    strongly connected component of its start: a path that leaves it never comes back, and
    without this rule the paths of an acyclic graph are too many to walk."""
    after: dict[T, set[T]] = {}
    for a, b in edges:
        after.setdefault(a, set()).add(b)
    part = _components(after)
    cycles: list[tuple[T, ...]] = []
    for start in sorted(after):
        todo: list[tuple[T, ...]] = [(start,)]
        while todo:
            path = todo.pop()
            for nxt in after.get(path[-1], ()):
                if nxt == start:
                    cycles.append(path)
                elif nxt > start and nxt not in path and part[nxt] == part[start]:
                    todo.append((*path, nxt))
    return sorted(cycles)


def _components[T](after: Mapping[T, set[T]]) -> dict[T, int]:
    """Each node -> the number of its strongly connected component (Kosaraju, no recursion)."""
    nodes = {*after, *(b for found in after.values() for b in found)}
    finished: list[T] = []
    seen: set[T] = set()
    for root in nodes:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(after.get(root, ())))]
        while stack:
            _, rest = stack[-1]
            nxt = next((n for n in rest if n not in seen), None)
            if nxt is None:
                finished.append(stack.pop()[0])
            else:
                seen.add(nxt)
                stack.append((nxt, iter(after.get(nxt, ()))))
    before: dict[T, set[T]] = {}
    for a, found in after.items():
        for b in found:
            before.setdefault(b, set()).add(a)
    part: dict[T, int] = {}
    for root in reversed(finished):
        if root in part:
            continue
        todo = [root]
        part[root] = len(part)
        while todo:
            for n in before.get(todo.pop(), ()):
                if n not in part:
                    part[n] = part[root]
                    todo.append(n)
    return part


def check_components(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """`provider-missing`, `provider-not-party` and `component-cycle`."""
    section = _contracts_section(declaration.document_type(content.document_type), _PROVIDER)
    if section is None:
        return []
    findings = []
    for contract_id, item in with_ids(content.structured.get(section.id, ())).items():
        parties, provider = set(refs(item, _PARTIES)), _provider(item)
        if provider is None and len(parties) >= 2:
            findings.append(
                DocFinding(
                    code="provider-missing", section=section.id, item=contract_id,
                    field=_PROVIDER,
                    message=f"{contract_id} has {len(parties)} components in {_PARTIES} and no"
                    f" {_PROVIDER}: name the one that provides it (for an event, the one that"
                    " emits it)",
                )
            )  # fmt: skip
        elif provider is not None and provider not in parties:
            findings.append(
                DocFinding(
                    code="provider-not-party", section=section.id, item=contract_id,
                    field=_PROVIDER,
                    message=f"the {_PROVIDER} {provider} of {contract_id} is not one of its"
                    f" {_PARTIES}",
                )
            )  # fmt: skip
    for cycle in find_cycles(component_edges(declaration, content.structured)):
        findings.append(
            DocFinding(
                code="component-cycle", section=section.id, item=None, field=_PROVIDER,
                message=f"{' → '.join((*cycle, cycle[0]))}: each component needs the next one"
                f" through a contract that the next one provides, so no order of the build"
                f" exists; change a contract or its {_PROVIDER} to break the cycle",
            )
        )  # fmt: skip
    return findings


def _component_of(doc_type: DocumentType, content: Content) -> str | None:
    """The component of a low-level TDD: the `component` of its system link to the TDD."""
    for section in doc_type.sections:
        if section.populated_by == "system" and section.item is not None:
            for item in content.get(section.id, ()):
                if isinstance(item, Mapping) and isinstance(found := item.get(_COMPONENT), str):
                    return found
    return None


def check_provided_operations(
    declaration: Declaration, content: DocumentContent, ancestors: Mapping[str, StoredContent]
) -> list[DocFinding]:
    """`operation-not-built`, on a low-level TDD whose TDD (its parent) names providers."""
    doc_type = declaration.document_type(content.document_type)
    section = _flows_section(doc_type)
    tdd = ancestors.get(doc_type.parent) if doc_type.parent is not None else None
    component = _component_of(doc_type, content.structured)
    if section is None or tdd is None or component is None:
        return []
    return [
        DocFinding(
            code="operation-not-built", section=section.id, item=None, field=None,
            message=f"{op} is provided by this component, and no flow builds it",
        )
        for op in operations_not_built(declaration, tdd.structured, content.structured, component)
    ]  # fmt: skip


def check_across_components(
    declaration: Declaration,
    content: DocumentContent,
    ancestors: Mapping[str, StoredContent],
    parts: Sequence[ComponentDocs],
) -> list[DocFinding]:
    """`flow-cycle` on a low-level TDD, `work-order-cycle-across` on a plan: a cycle through
    this document and another component. `parts` holds the other components; this
    document's own component is read from it (a low-level TDD) or its parent (a plan)."""
    doc_type = declaration.document_type(content.document_type)
    parent = ancestors.get(doc_type.parent) if doc_type.parent is not None else None
    if parent is None:
        return []
    if (flows := _flows_section(doc_type)) is not None:
        component = _component_of(doc_type, content.structured)
        if component is None:
            return []
        mine = ComponentDocs(component, content.structured, None)
        edges = flow_edges(declaration, parent.structured, _with(mine, parts))
        return [
            DocFinding(
                code="flow-cycle", section=flows.id, item=item, field=None,
                message=f"{path}: each flow needs the next one (it uses an operation that the"
                " next one builds), so no order of the build exists; change a flow, or a"
                " contract of the TDD, to break the cycle",
            )
            for item, path in _cycles_through(component, edges)
        ]  # fmt: skip
    orders = work_order_section(doc_type)
    if orders is None or doc_type.parent is None:
        return []
    low_type = declaration.document_type(doc_type.parent)
    tdd = ancestors.get(low_type.parent) if low_type.parent is not None else None
    component = _component_of(low_type, parent.structured)
    if tdd is None or component is None:
        return []
    every = _with(ComponentDocs(component, parent.structured, content.structured), parts)
    links: set[tuple[_Node, _Node]] = set()
    for part in every:
        for order_id, order in _items(declaration, part.plan, work_order_section).items():
            here = (part.component, order_id)
            links |= {(here, (part.component, dep)) for dep in refs(order, _DEPENDS_ON)}
        for order_id, needs in work_order_needs(
            declaration, tdd.structured, every, part.component
        ).items():
            here = (part.component, order_id)
            links |= {(here, (n.component, o)) for n in needs for o in n.work_orders}
    return [
        DocFinding(
            code="work-order-cycle-across", section=orders.id, item=item, field=None,
            message=f"{path}: each work order needs the next one ({_DEPENDS_ON}, or a flow"
            " that it builds needs a flow that the next one builds), so no order of the work"
            " exists; split a work order or change its flows to break the cycle",
        )
        for item, path in _cycles_through(component, links)
    ]  # fmt: skip


def _with(mine: ComponentDocs, parts: Sequence[ComponentDocs]) -> list[ComponentDocs]:
    return [mine, *(part for part in parts if part.component != mine.component)]


def _cycles_through(component: str, edges: Iterable[tuple[_Node, _Node]]) -> list[tuple[str, str]]:
    """(the first node of `component`, the path) of each cycle through `component` and
    another component."""
    return [
        (
            next(node for c, node in cycle if c == component),
            " → ".join(f"{node} of {c}" for c, node in (*cycle, cycle[0])),
        )
        for cycle in find_cycles(edges)
        if component in {c for c, _ in cycle} and len({c for c, _ in cycle}) > 1
    ]


def describe_dependency_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module that runs on this type."""
    if (flows := _flows_section(doc_type)) is not None:
        return [
            (
                f"{flows.id}: each operation of a contract that this component provides (the"
                f" TDD's {_PROVIDER}) has a flow that builds it: a flow that implements it (an"
                " API, a schema) or calls it (an event)"
            ),
            f"{flows.id}: no flow needs itself through a flow of another component",
        ]
    if (orders := work_order_section(doc_type)) is not None:
        return [
            (
                f"{orders.id}: no item needs itself through a work order of another component's"
                f" plan ({_DEPENDS_ON}, or a flow that it builds needs a flow that the other one"
                " builds)"
            )
        ]
    section = _contracts_section(doc_type, _PROVIDER)
    if section is None:
        return []
    return [
        f"{section.id}: an item with two or more components in {_PARTIES} has a {_PROVIDER}",
        f"{section.id}: the {_PROVIDER} of an item is one of its {_PARTIES}",
        (
            f"{section.id}: no component needs itself through other components: each party of an"
            f" item that is not its {_PROVIDER} needs the {_PROVIDER}"
        ),
    ]
