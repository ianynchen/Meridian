"""The checks of a plan's work orders (docs/components/plan.md §5.1, checks 4 to 7).

A work-order section is found by its shape, as a flow section is: its item has the ref
fields `builds`, `proof` and `depends_on`. The checks read data only: ids and names.

- `work-order-proof`: a work order has `proof` and `no_proof`, or neither;
- `work-order-cycle`: a work order depends on itself through other work orders (the direct
  case is `ref-self`);
- `work-order-area-unknown`: a name in `area` is no module of the parent;
- `work-order-module-unused`: a module of the parent is in no `area` (read at Ratify only);
- `work-order-proof-unbuilt`: a scenario in `proof` tests a contract detail or an error
  item that this work order, with the ones it depends on, does not build.
"""

from collections.abc import Mapping, Sequence

from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_BUILDS, _PROOF, _NO_PROOF, _DEPENDS_ON, _AREA = "builds", "proof", "no_proof", "depends_on", "area"
#: What the checks read in the parent: the module name of an Internal Structure item, and the
#: fields of a flow (low-level-flows §3.1).
_MODULE, _STEPS, _ENDINGS, _HANDLES, _IMPLEMENTS, _CALLS = (
    "module", "steps", "endings", "handles", "implements", "calls",
)  # fmt: skip

Item = Mapping[str, object]


def work_order_section(doc_type: DocumentType) -> Section | None:
    """The section of `doc_type` whose items are work orders, or None."""
    for section in doc_type.sections:
        names = {f.name for f in section.item.fields if f.type == "ref"} if section.item else set()
        if {_BUILDS, _PROOF, _DEPENDS_ON} <= names:
            return section
    return None


def check_work_orders(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """`work-order-proof` and `work-order-cycle`, which need no other document."""
    section = work_order_section(declaration.document_type(content.document_type))
    if section is None:
        return []
    orders = _with_ids(content.structured.get(section.id, ()))
    findings = []
    for order_id, order in orders.items():
        proof, reason = bool(_refs(order, _PROOF)), _has_text(order.get(_NO_PROOF))
        if proof == reason:
            findings.append(
                DocFinding(
                    code="work-order-proof", section=section.id, item=order_id, field=_PROOF,
                    message=f"{order_id} has {_PROOF} and {_NO_PROOF}: keep one of them"
                    if proof
                    else f"{order_id} has no {_PROOF}: name the scenarios that pass after it, or"
                    f" say in {_NO_PROOF} why none can pass and what shows that it is done",
                )
            )  # fmt: skip
    for order_id in orders:
        if order_id in _before(orders, order_id):
            findings.append(
                DocFinding(
                    code="work-order-cycle", section=section.id, item=order_id, field=_DEPENDS_ON,
                    message=f"{order_id} depends on itself through other work orders: no order"
                    f" of the work exists; remove one {_DEPENDS_ON} of the cycle",
                )
            )  # fmt: skip
    return findings


def check_work_orders_against_parent(
    declaration: Declaration, content: DocumentContent, ancestors: Mapping[str, StoredContent]
) -> list[DocFinding]:
    """`work-order-area-unknown`, `work-order-module-unused` and `work-order-proof-unbuilt`,
    which read the parent. `[]` when `ancestors` lacks the parent."""
    doc_type = declaration.document_type(content.document_type)
    section = work_order_section(doc_type)
    if section is None or doc_type.parent is None or doc_type.parent not in ancestors:
        return []
    parent = ancestors[doc_type.parent].structured
    parent_type = declaration.document_type(doc_type.parent)
    orders = _with_ids(content.structured.get(section.id, ()))
    assert section.item is not None
    builds = next(f for f in section.item.fields if f.name == _BUILDS)
    buildable = {
        str(item["id"])
        for target in builds.targets
        for item in parent.get(doc_type.ref_target(target)[1], ())
        if isinstance(item.get("id"), str)
    }
    return _areas(section.id, orders, parent_type, parent) + _proofs(
        section.id, orders, parent_type, parent, buildable
    )


def describe_work_order_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module, for a type that has work orders."""
    section = work_order_section(doc_type)
    if section is None:
        return []
    return [
        f"{section.id}: an item has {_PROOF}, or {_NO_PROOF} with text; not both",
        f"{section.id}: no item depends on itself through the {_DEPENDS_ON} of other items",
        (
            f"{section.id}: each {_AREA} entry is the {_MODULE} of an item of the parent, and each"
            f" {_MODULE} of the parent is in the {_AREA} of an item"
        ),
        (
            f"{section.id}: for each scenario in {_PROOF}, the item or an item that it depends on"
            f" has in {_BUILDS}: each contract detail that the scenario names, a flow that"
            f" implements or calls an operation of that detail, and a flow with an ending that"
            f" handles each error item that the scenario names"
        ),
    ]


def _areas(
    section_id: str,
    orders: Mapping[str, Item],
    parent_type: DocumentType,
    parent: Mapping[str, Sequence[Item]],
) -> list[DocFinding]:
    """Check 6: the names of `area` against the modules of the parent, with no difference of
    case and of space at the ends."""
    modules: dict[str, str] = {}
    for section in parent_type.sections:
        if section.item is not None and any(f.name == _MODULE for f in section.item.fields):
            for item in parent.get(section.id, ()):
                if isinstance(name := item.get(_MODULE), str) and name.strip():
                    modules[_name(name)] = name.strip()
    if not modules:  # the parent names no module (Internal Structure is not required)
        return []
    listed = ", ".join(modules.values())
    findings, used = [], set()
    for order_id, order in orders.items():
        for area in _refs(order, _AREA):
            used.add(_name(area))
            if _name(area) not in modules:
                findings.append(
                    DocFinding(
                        code="work-order-area-unknown", section=section_id, item=order_id,
                        field=_AREA,
                        message=f"{area!r} is no module of the parent's Internal Structure"
                        f" (its modules: {listed}); write the name as it is there",
                    )
                )  # fmt: skip
    return findings + [
        DocFinding(
            code="work-order-module-unused", section=section_id, item=None, field=None,
            message=f"no work order has the module {name!r} in {_AREA}",
        )
        for key, name in modules.items()
        if key not in used
    ]  # fmt: skip


def _proofs(
    section_id: str,
    orders: Mapping[str, Item],
    parent_type: DocumentType,
    parent: Mapping[str, Sequence[Item]],
    buildable: set[str],
) -> list[DocFinding]:
    """Check 7. `buildable` holds the ids that `builds` can name. A scenario names contract details and error items by its ref fields. An error
    item needs one flow with an ending that handles it; a contract detail needs itself, and one
    flow that implements or calls one of its operations. A need that no flow of the parent
    meets is not a fault of the plan, so it is not reported here."""
    flows = [
        flow
        for section in parent_type.sections
        if section.item is not None and {_STEPS, _ENDINGS} <= {f.name for f in section.item.fields}
        for flow in parent.get(section.id, ())
        if isinstance(flow.get("id"), str)
    ]
    handlers: dict[str, set[str]] = {}  # an error item -> the flows that handle it
    users: dict[str, set[str]] = {}  # an operation -> the flows that implement or call it
    for flow in flows:
        flow_id = str(flow["id"])
        for ending in _rows(flow, _ENDINGS):
            for handled in _refs(ending, _HANDLES):
                handlers.setdefault(handled, set()).add(flow_id)
        for op in [*_refs(flow, _IMPLEMENTS), *(c for s in _rows(flow, _STEPS) for c in _refs(s, _CALLS))]:  # fmt: skip
            users.setdefault(op, set()).add(flow_id)
    # Each item of the parent with an id, and the ids that its ref fields hold.
    cites = {
        str(item["id"]): {
            value for f in section.item.fields if f.type == "ref" for value in _refs(item, f.name)
        }
        for section in parent_type.sections
        if section.item is not None
        for item in parent.get(section.id, ())
        if isinstance(item.get("id"), str)
    }
    findings = []
    for order_id, order in orders.items():
        built = set(_refs(order, _BUILDS))
        for earlier in _before(orders, order_id):
            built |= set(_refs(orders[earlier], _BUILDS))
        for scenario_id in _refs(order, _PROOF):
            for cited in sorted(cites.get(scenario_id, ())):
                needs: list[tuple[str, set[str]]] = []
                if cited in buildable:
                    needs.append((cited, {cited}))
                    if ops := cites[cited] & users.keys():
                        what = f"a flow that implements or calls an operation of {cited}"
                        needs.append((what, set().union(*(users[op] for op in ops))))
                if cited in handlers:
                    needs.append((f"a flow that handles {cited}", handlers[cited]))
                findings += [
                    DocFinding(
                        code="work-order-proof-unbuilt", section=section_id, item=order_id,
                        field=_PROOF,
                        message=f"{scenario_id} cannot pass after {order_id}: it needs {what}"
                        f" ({', '.join(sorted(need))}), and neither {order_id} nor a work order"
                        f" that it depends on has it in {_BUILDS}",
                    )
                    for what, need in needs
                    if not need & built
                ]  # fmt: skip
    return findings


def _before(orders: Mapping[str, Item], start: str) -> set[str]:
    """Each work order that `start` depends on, directly or through others. `start` is in the
    set only when a cycle leads back to it; a work order that names itself is `ref-self`."""
    seen: set[str] = set()
    todo = [d for d in _refs(orders[start], _DEPENDS_ON) if d != start]
    while todo:
        order_id = todo.pop()
        if order_id in seen or order_id not in orders:
            continue
        seen.add(order_id)
        todo += [d for d in _refs(orders[order_id], _DEPENDS_ON) if d != order_id]
    return seen


def _with_ids(items: Sequence[object]) -> dict[str, Item]:
    """The items that are mappings with an id, by id (else item-malformed, id-missing say so)."""
    return {
        item["id"]: item
        for item in items
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }


def _refs(item: Item, name: str) -> list[str]:
    """The strings of field `name`: a single value or a list (as checks._ref_values)."""
    value = item.get(name)
    values = [value] if isinstance(value, str) else value
    return [v for v in values if isinstance(v, str)] if isinstance(values, Sequence) else []


def _rows(item: Item, name: str) -> list[Item]:
    """The records of the records field `name` that are mappings (as checks._rows)."""
    rows = item.get(name)
    if not isinstance(rows, Sequence) or isinstance(rows, str):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _name(text: str) -> str:
    return text.strip().casefold()
