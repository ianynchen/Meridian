"""The checks of an integration plan, I4 to I8
(docs/superpowers/specs/2026-12-06-integration-plan-design.md, "The checks").

The integration work orders are found by their shape: their item has the ref fields `proof`
and `depends_on` and the field `waits`. A component plan's work orders also have `builds`, and
`work_order_section` needs it, so neither finder sees the other's type. The checks read the
latest ratified low-level TDDs and plans of the TDD (`parts`).

- `wait-unknown` (I4): a wait is not a work order of a plan in `parts`;
- `criterion-not-proven` (I5): a criterion in `proven_elsewhere` of a low-level TDD is in no
  system scenario;
- `wait-misses-operation` (I6): an operation that a scenario in `proof` uses is built by no
  work order in the waits, closed under their `depends_on` and their needs (`work_order_needs`).
  "Built" is the rule of `work_order_needs`: the work order builds a flow of the provider's
  low-level TDD that builds the operation. An existing system's operation needs no work order;
- `integration-work-order-cycle` (I7): an integration work order depends on itself through
  others (the direct case is `ref-self`);
- `criterion-no-path` (I8): an acceptance criterion of the FRD has no path to a work order
  (`trace.criteria_without_path`); a criterion that I5 reports is not reported again.
"""

from collections.abc import Callable, Mapping, Sequence

from meridian.application.docmodel.dependencies import (
    ComponentDocs,
    Content,
    Need,
    _contract,
    _contracts_section,
    _events,
    _items,
    _work_orders_of,
    find_cycles,
    providers,
    work_order_needs,
)
from meridian.application.docmodel.trace import NoPath, criteria_without_path
from meridian.application.docmodel.work_orders import Item, refs, rows, with_ids, work_order_section
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_PROOF, _WAITS, _DEPENDS_ON, _CRITERIA = "proof", "waits", "depends_on", "criteria"
_USES, _PARTIES = "uses", "parties"
#: The low-level TDD's criteria that another component or the system proves.
_PROVEN_ELSEWHERE = "proven_elsewhere"
#: The codes of this module. They refuse Ratify too.
INTEGRATION_CODES: frozenset[str] = frozenset(
    {
        "wait-unknown",
        "criterion-not-proven",
        "wait-misses-operation",
        "integration-work-order-cycle",
        "criterion-no-path",
    }
)


def integration_work_order_section(doc_type: DocumentType) -> Section | None:
    """The section of `doc_type` whose items are integration work orders, or None."""
    for section in doc_type.sections:
        if section.item is None:
            continue
        names = {f.name for f in section.item.fields if f.type == "ref"}
        if {_PROOF, _DEPENDS_ON} <= names and _WAITS in {f.name for f in section.item.fields}:
            return section
    return None


def any_work_order_section(doc_type: DocumentType) -> Section | None:
    """The work orders of a plan of either type: of a component or of the integration."""
    return work_order_section(doc_type) or integration_work_order_section(doc_type)


def system_scenarios_id(doc_type: DocumentType) -> str | None:
    """The id of the section whose items the integration work orders prove, or None."""
    section = integration_work_order_section(doc_type)
    if section is None or section.item is None:
        return None
    proof = next(f for f in section.item.fields if f.name == _PROOF)
    return doc_type.ref_target(proof.targets[0])[1]


def proven_elsewhere(
    declaration: Declaration, parts: Sequence[ComponentDocs]
) -> list[tuple[str, str]]:
    """(component, criterion) for each criterion that the low-level TDD of a component in
    `parts` names in `proven_elsewhere`, in the order of `parts`."""
    summary_section = next(
        (s for t in declaration.document_types if (s := _proven_elsewhere_section(t)) is not None),
        None,
    )
    return [
        (part.component, ac)
        for part in parts
        if summary_section is not None
        for summary in (part.low_level or {}).get(summary_section.id, ())
        if isinstance(summary, Mapping)
        for row in rows(summary, _PROVEN_ELSEWHERE)
        for ac in refs(row, "criterion")
    ]


def key_flows(declaration: Declaration, tdd: Content | None) -> dict[str, Item]:
    """The TDD's key flows by id (found by shape, `_key_flows_section`)."""
    return _items(declaration, tdd, _key_flows_section)


def _key_flows_section(doc_type: DocumentType) -> Section | None:
    """The TDD's key flows: the item has the ref field `uses`."""
    for section in doc_type.sections:
        if section.item and _USES in {f.name for f in section.item.fields if f.type == "ref"}:
            return section
    return None


def _flows_field(declaration: Declaration, doc_type: DocumentType, scenarios: str) -> str | None:
    """The field of the scenarios section that names the TDD's key flows."""

    def key_flows_id(parent: DocumentType) -> str | None:
        section = _key_flows_section(parent)
        return None if section is None else section.id

    return _field_to(declaration, doc_type, scenarios, key_flows_id)


def components_field(
    declaration: Declaration, doc_type: DocumentType, scenarios: str
) -> str | None:
    """The field of the scenarios section that names the TDD's components."""
    return _field_to(declaration, doc_type, scenarios, _components_id)


def _components_id(doc_type: DocumentType) -> str | None:
    """The id of the TDD's components: the section that `parties` of a contract names."""
    contracts = _contracts_section(doc_type)
    if contracts is None or contracts.item is None:
        return None
    parties = next(f for f in contracts.item.fields if f.name == _PARTIES)
    return doc_type.ref_target(parties.targets[0])[1]


def _field_to(
    declaration: Declaration,
    doc_type: DocumentType,
    scenarios: str,
    find: Callable[[DocumentType], str | None],
) -> str | None:
    """The ref field of the scenarios section to the section of an ancestor whose id `find`
    gives."""
    section = next((s for s in doc_type.sections if s.id == scenarios), None)
    for field in section.item.fields if section is not None and section.item else ():
        for target in field.targets if field.type == "ref" else ():
            ancestor, section_id, _ = doc_type.ref_target(target)
            if ancestor and find(declaration.document_type(ancestor)) == section_id:
                return field.name
    return None


def _proven_elsewhere_section(doc_type: DocumentType) -> Section | None:
    """A low-level TDD's summary: the item has the field `proven_elsewhere`."""
    for section in doc_type.sections:
        if section.item and _PROVEN_ELSEWHERE in {f.name for f in section.item.fields}:
            return section
    return None


def operation_builders(
    declaration: Declaration, tdd: Content, parts: Sequence[ComponentDocs]
) -> dict[str, tuple[str, ...]]:
    """Each operation that a key flow of `tdd` uses -> the work orders of its provider's plan
    that build it, sorted; `()` when the provider is not known or none builds it."""
    events, given = _events(declaration, tdd), providers(declaration, tdd, parts)
    by_component = {part.component: part for part in parts}
    found: dict[str, tuple[str, ...]] = {}
    for flow in key_flows(declaration, tdd).values():
        for op in refs(flow, _USES):
            provider = given.get(_contract(op))
            orders = (
                set()
                if provider is None
                else _work_orders_of(declaration, events, by_component.get(provider), op)[0]
            )
            found.setdefault(op, tuple(sorted(orders)))
    return found


def check_integration(
    declaration: Declaration,
    content: DocumentContent,
    ancestors: Mapping[str, StoredContent],
    parts: Sequence[ComponentDocs],
    names: Mapping[str, str],
) -> list[DocFinding]:
    """I4 to I8 on an integration plan; `[]` for any other type or without the TDD. `parts`
    are the ratified low-level TDDs and plans of the TDD; `names` component id -> name."""
    doc_type = declaration.document_type(content.document_type)
    section = integration_work_order_section(doc_type)
    tdd = ancestors.get(doc_type.parent) if doc_type.parent is not None else None
    if section is None or tdd is None:
        return []
    scenarios_id = system_scenarios_id(doc_type)
    assert scenarios_id is not None
    orders = with_ids(content.structured.get(section.id, ()))
    scenarios = with_ids(content.structured.get(scenarios_id, ()))
    # A work order of a component plan -> its component (the ids are unique across plans).
    owner = {
        order_id: part.component
        for part in parts
        for order_id in _items(declaration, part.plan, work_order_section)
    }
    findings = [
        DocFinding(code="wait-unknown", section=section.id, item=order_id, field=_WAITS,
                   message=f"{order_id} waits for {wait}, which is not a work order of a"
                   " ratified plan of this TDD")
        for order_id, order in orders.items()
        for wait in refs(order, _WAITS)
        if wait not in owner
    ]  # fmt: skip
    flows_field = _flows_field(declaration, doc_type, scenarios_id)
    findings += _waits_miss(declaration, tdd.structured, parts, names, section.id, orders, scenarios, flows_field, owner)  # fmt: skip
    proven = {ac for scenario in scenarios.values() for ac in refs(scenario, _CRITERIA)}
    elsewhere = proven_elsewhere(declaration, parts)
    findings += [
        DocFinding(code="criterion-not-proven", section=scenarios_id, item=None, field=_CRITERIA,
                   message=f"{ac} (proven elsewhere by the"
                   f" {names.get(component, component)}) is in no system scenario")
        for component, ac in elsewhere
        if ac not in proven
    ]  # fmt: skip
    skip = {ac for _, ac in elsewhere}
    findings += [
        DocFinding(code="criterion-no-path", section=scenarios_id, item=None, field=_CRITERIA,
                   message=f"{gap.criterion} has no path to a work order: {_cause(gap, names)}")
        for gap in criteria_without_path(declaration, ancestors, parts, proven)
        if gap.criterion not in skip
    ]  # fmt: skip
    edges = {(o, d) for o, order in orders.items() for d in refs(order, _DEPENDS_ON) if d != o}
    findings += [
        DocFinding(code="integration-work-order-cycle", section=section.id, item=cycle[0],
                   field=_DEPENDS_ON, message=f"{' → '.join((*cycle, cycle[0]))}: each work order"
                   " depends on the next one, so no order of the work exists")
        for cycle in find_cycles(edges)
    ]  # fmt: skip
    return findings


def _cause(gap: NoPath, names: Mapping[str, str]) -> str:
    if not gap.realized_by:
        return f"no ratified low-level TDD realizes {gap.requirement}"
    if gap.unplanned == gap.realized_by:
        said = ", ".join(names.get(c, c) for c in gap.realized_by)
        return f"the plan of the {said} is not ratified"
    return "no scenario that a work order proves names it"


def _waits_miss(
    declaration: Declaration,
    tdd: Content,
    parts: Sequence[ComponentDocs],
    names: Mapping[str, str],
    section_id: str,
    orders: Mapping[str, Item],
    scenarios: Mapping[str, Item],
    flows_field: str | None,
    owner: Mapping[str, str],
) -> list[DocFinding]:
    """I6: one finding for each (work order, scenario, operation), in the order of the plan."""
    given, builders = (
        providers(declaration, tdd, parts),
        operation_builders(declaration, tdd, parts),
    )
    contracts = _items(declaration, tdd, _contracts_section)
    flow_items = key_flows(declaration, tdd)
    needs: dict[str, dict[str, tuple[Need, ...]]] = {}
    deps = {
        part.component: {
            order_id: refs(order, _DEPENDS_ON)
            for order_id, order in _items(declaration, part.plan, work_order_section).items()
        }
        for part in parts
    }
    findings = []
    for order_id, order in orders.items():
        todo = [(owner[w], w) for w in refs(order, _WAITS) if w in owner]
        reached: set[tuple[str, str]] = set()
        while todo:
            here = todo.pop()
            if here in reached:
                continue
            reached.add(here)
            component, wo = here
            if component not in needs:
                needs[component] = work_order_needs(declaration, tdd, parts, component)
            todo += [(component, d) for d in deps[component].get(wo, ())]
            todo += [(n.component, o) for n in needs[component].get(wo, ()) for o in n.work_orders]
        for scenario_id in refs(order, _PROOF):
            flows = refs(scenarios.get(scenario_id, {}), flows_field) if flows_field else []
            ops = dict.fromkeys(op for f in flows for op in refs(flow_items.get(f, {}), _USES))
            for op in ops:
                contract_id = _contract(op)
                provider = given.get(contract_id)
                said = f"{order_id} proves {scenario_id}, which uses {op}; "
                if provider is None:
                    if len(set(refs(contracts.get(contract_id, {}), _PARTIES))) < 2:
                        continue  # an existing system in `others` provides it
                    said += f"provider not known for {contract_id}: set it in the TDD"
                elif any((provider, wo) in reached for wo in builders.get(op, ())):
                    continue
                elif not builders.get(op):
                    said += "no work order of any plan builds it: see the low-level TDD of the"
                    said += f" {names.get(provider, provider)}"
                else:
                    said += "no work order in its waits, or in what they need, builds it"
                findings.append(
                    DocFinding(code="wait-misses-operation", section=section_id, item=order_id,
                               field=_PROOF, message=said)
                )  # fmt: skip
    return findings


def describe_integration_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module, for an integration plan."""
    section, scenarios_id = integration_work_order_section(doc_type), system_scenarios_id(doc_type)
    if section is None or scenarios_id is None:
        return []
    return [
        f"{section.id}: each id in {_WAITS} is a work order of a ratified plan of a component",
        (
            f"{scenarios_id}: each criterion in {_PROVEN_ELSEWHERE} of a low-level TDD is in"
            f" {_CRITERIA} of a scenario"
        ),
        (
            f"{scenarios_id}: each acceptance criterion is in {_CRITERIA} of a scenario, or in a"
            " scenario of a component that a work order of its ratified plan proves"
        ),
        (
            f"{section.id}: each operation that the key flows of a scenario in {_PROOF} use is"
            f" built by a work order in {_WAITS}, or in what they need: their {_DEPENDS_ON} in"
            " their own plan, and the work orders of other components that they need. An"
            " operation of an existing system needs none"
        ),
        f"{section.id}: no item depends on itself through the {_DEPENDS_ON} of other items",
    ]
