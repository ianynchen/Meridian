"""The input of the review of all plans
(docs/superpowers/specs/2026-12-07-all-plans-review-design.md, "The input, built by code").

Pure: the caller reads the documents. For each pair "component A uses operation X, which
component B builds" (the needs of A's work orders, `work_order_needs`) one `Dependency` holds
both sides; an event goes the other way (`_sides`: the emitter builds it). A need with a gap,
or with no known provider, gives none: code reports it already. The waves come from
`build_queue` over the plans, every one queued. The contract details section is found by its
shape: its item has the ref fields `contract` and `operations`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from meridian.application.docmodel.dependencies import (
    ComponentDocs,
    Content,
    _contract,
    _contracts_section,
    _events,
    _flows_section,
    _items,
    _sides,
    _work_orders_of,
    work_order_needs,
)
from meridian.application.docmodel.integration import (
    _flows_field,
    _key_flows_section,
    system_scenarios_id,
)
from meridian.application.docmodel.queue import Status, build_queue
from meridian.application.docmodel.work_orders import Item, refs, rows, with_ids, work_order_section
from meridian.domain.docmodel import Declaration, DocumentType, Section

_CONTRACT, _OPERATIONS = "contract", "operations"


@dataclass(frozen=True)
class Dependency:
    """`caller` uses `operation` (`<contract id>.<operation name>`), which `provider` builds:
    the TDD's operation record, each side's contract details that name it and flows that build
    (provider) or use (caller) it, and each side's work orders as (id, wave); a wave is None
    when the work order waits."""

    caller: str
    provider: str
    operation: str
    contract_operation: Mapping[str, object]
    provider_details: tuple[Item, ...]
    provider_flows: tuple[Item, ...]
    caller_details: tuple[Item, ...]
    caller_steps: tuple[Item, ...]
    caller_work_orders: tuple[tuple[str, int | None], ...]
    provider_work_orders: tuple[tuple[str, int | None], ...]


@dataclass(frozen=True)
class WorkOrderBrief:
    """A work order of a plan in short; `wave` is None when it waits."""

    component: str
    id: str
    title: str
    goal: str
    wave: int | None


@dataclass(frozen=True)
class ScenarioInput:
    """A system scenario and the TDD's key flows that it names, in its order, with their
    `uses`; an unknown flow id is skipped."""

    scenario: Item
    key_flows: tuple[Item, ...]


@dataclass(frozen=True)
class ReviewInput:
    dependencies: tuple[Dependency, ...]
    work_orders: tuple[WorkOrderBrief, ...]
    scenarios: tuple[ScenarioInput, ...]


def _details_section(doc_type: DocumentType) -> Section | None:
    for section in doc_type.sections:
        names = {f.name for f in section.item.fields if f.type == "ref"} if section.item else set()
        if {_CONTRACT, _OPERATIONS} <= names:
            return section
    return None


def review_input(
    declaration: Declaration,
    tdd: Content,
    parts: Sequence[ComponentDocs],
    integration: Content,
    names: Mapping[str, str],
) -> ReviewInput:
    """The input of the review of all plans. Raises `QueueCycle` as `build_queue` does."""
    status: dict[str, Status] = {p.component: "queued" for p in parts if p.plan is not None}
    entries, _ = build_queue(declaration, tdd, parts, status, names)
    wave = {entry.ref: entry.wave for entry in entries}
    events = _events(declaration, tdd)
    contracts = _items(declaration, tdd, _contracts_section)
    by_component = {part.component: part for part in parts}

    def details(part: ComponentDocs, op: str) -> tuple[Item, ...]:
        found = _items(declaration, part.low_level, _details_section).values()
        return tuple(d for d in found if op in refs(d, _OPERATIONS))

    def flows(part: ComponentDocs, op: str, side: int) -> tuple[Item, ...]:
        found = _items(declaration, part.low_level, _flows_section).values()
        return tuple(f for f in found if op in _sides(f, events)[side])

    callers: dict[tuple[str, str, str], list[str]] = {}  # (caller, provider, op) -> work orders
    for part in parts:
        for order_id, needs in work_order_needs(declaration, tdd, parts, part.component).items():
            for need in needs:
                if need.gap is None and need.component:
                    for op in need.operations:
                        callers.setdefault((part.component, need.component, op), []).append(
                            order_id
                        )
    dependencies = []
    for (caller, provider, op), orders in callers.items():
        a, b = by_component[caller], by_component[provider]
        name = op.partition(".")[2]
        record = next(
            (
                r
                for r in rows(contracts.get(_contract(op), {}), _OPERATIONS)
                if r.get("name") == name
            ),
            {},
        )
        built = sorted(_work_orders_of(declaration, events, b, op)[0])
        dependencies.append(
            Dependency(
                caller=caller,
                provider=provider,
                operation=op,
                contract_operation=record,
                provider_details=details(b, op),
                provider_flows=flows(b, op, 0),
                caller_details=details(a, op),
                caller_steps=flows(a, op, 1),
                caller_work_orders=tuple((o, wave.get((caller, o))) for o in orders),
                provider_work_orders=tuple((o, wave.get((provider, o))) for o in built),
            )
        )
    goals = {
        (part.component, order_id): str(order.get("goal", ""))
        for part in parts
        for order_id, order in _items(declaration, part.plan, work_order_section).items()
    }
    briefs = tuple(
        WorkOrderBrief(*entry.ref, entry.title, goals.get(entry.ref, ""), entry.wave)
        for entry in sorted(entries, key=lambda e: e.order)
    )
    scenarios_type = next(
        (t for t in declaration.document_types if system_scenarios_id(t) is not None), None
    )
    if scenarios_type is None or (scenarios_id := system_scenarios_id(scenarios_type)) is None:
        return ReviewInput(tuple(dependencies), briefs, ())
    flows_field = _flows_field(declaration, scenarios_type, scenarios_id)
    key_flows = _items(declaration, tdd, _key_flows_section)
    scenarios = tuple(
        ScenarioInput(
            scenario,
            tuple(key_flows[f] for f in refs(scenario, flows_field or "") if f in key_flows),
        )
        for scenario in with_ids(integration.get(scenarios_id, ())).values()
    )
    return ReviewInput(tuple(dependencies), briefs, scenarios)
