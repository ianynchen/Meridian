"""The single-document checks, generated from the declaration (FR-1.13).

`check_document` is a function from content to findings: a malformed value is a
finding, never an exception (the one exception is an undeclared document type,
which is a caller bug, not document content). `describe_checks` walks the same
declaration in the same order and states each check in one line, so what is
checked is readable without reading this module.

Checks read data, never prose (FR-1.3a): a text field is present-and-non-blank
or it is not; nothing here inspects wording.
"""

import re
from collections.abc import Mapping, Sequence

from meridian.application.docmodel.dependencies import (
    check_components,
    check_provided_operations,
    describe_dependency_checks,
)
from meridian.application.docmodel.evidence import evidence_in
from meridian.application.docmodel.integration import describe_integration_checks
from meridian.application.docmodel.placement import check_placement, describe_placement_checks
from meridian.application.docmodel.scenarios import check_scenario_needs, describe_scenario_checks
from meridian.application.docmodel.work_orders import (
    check_work_orders,
    check_work_orders_against_parent,
    describe_work_order_checks,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    RECORD_KEY,
    Condition,
    Declaration,
    DocFinding,
    DocumentContent,
    DocumentType,
    Field,
    Section,
    id_regex,
    is_prefix,
    stem,
    type_name,
)

_MENTION = re.compile(r"#[a-z0-9][a-z0-9-]*")
_MENTION_FORM = (
    "a #mention: # then a lowercase letter or digit, then lowercase letters, digits and "
    "hyphens, such as #search-api"
)

#: Findings read at the ratification gate, not at a save (journey §2: a draft may be incomplete).
COMPLETENESS_CODES: frozenset[str] = frozenset(
    {
        "section-missing",
        "ref-uncovered",
        "tag-uncovered",
        "choice-none",
        "choice-open",
        "settle-open",
        "flow-error-unhandled",
        "flow-implements-unknown",
        "system-missing",
        "module-missing",
        "repo-missing",
    }
)
#: The only findings a review item raise cares about; the content was checked when it was saved.
ITEM_CODES: frozenset[str] = frozenset(
    {
        "review-kind-unknown",
        "review-rating-unknown",
        "review-anchor-unresolved",
        "rating-forced",
        "review-class-invalid",
    }
)


def check_document(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """Every finding the declaration implies for this one document, in order.

    Order: document-level findings, then section by section in declaration
    order (item by item, field by field), then uncovered targets, then the
    review items.
    """
    doc_type = declaration.document_type(content.document_type)
    return (
        _Checker(declaration, doc_type, content).run()
        + check_contracts(declaration, content)
        + check_flows(declaration, content)
        + check_work_orders(declaration, content)
        + check_components(declaration, content)
        + check_placement(declaration, content)
        + _evidence_required(doc_type, content.structured)
    )


def _evidence_required(
    doc_type: DocumentType,
    structured: Mapping[str, Sequence[object]],
    parent: tuple[DocumentType, Mapping[str, Sequence[object]]] | None = None,
) -> list[DocFinding]:
    """`evidence-required` (design-review-loop §6): a field marked `evidence: required` whose
    rule holds and that holds no cite. With no `parent`, the item's own conditions; with
    `parent` (the parent type and its content), the conditions on the parent item a ref names,
    for an item that its own conditions do not already catch."""
    findings: list[DocFinding] = []
    for section in doc_type.sections:
        if section.item is None:
            continue
        for field in section.item.fields:
            if field.evidence is None:
                continue
            own = [c for c in field.evidence_when if not c.parent]
            refs = [c for c in field.evidence_when if c.parent]
            if parent is not None and not refs:
                continue
            for index, item in enumerate(structured.get(section.id, ()), start=1):
                if not isinstance(item, Mapping):
                    continue
                if any(evidence_in(item.get(field.name), field.name)):
                    continue
                if parent is None:
                    needed = not field.evidence_when or _holds(
                        doc_type, structured, section, item, own
                    )
                else:
                    needed = not _holds(doc_type, structured, section, item, own) and any(
                        _parent_needs(doc_type, section, item, c, parent) for c in refs
                    )
                if needed:
                    label = item.get("id") if isinstance(item.get("id"), str) else f"#{index}"
                    findings.append(_finding(
                        "evidence-required", section.id, str(label), field.name,
                        f"{label} {field.name} states a fact about today:"
                        " cite it with [evidence: …]",
                    ))  # fmt: skip
    return findings


def _parent_needs(
    doc_type: DocumentType,
    section: Section,
    item: Mapping[str, object],
    condition: Condition,
    parent: tuple[DocumentType, Mapping[str, Sequence[object]]],
) -> bool:
    """Whether the parent item that the ref `condition.field` of `item` names needs a cite by
    its own rule (it need not hold the cite: the child states the same fact in more detail)."""
    assert section.item is not None
    ref = next(f for f in section.item.fields if f.name == condition.field)
    _, target, _ = doc_type.ref_target(ref.targets[0])
    parent_type, structured = parent
    held = next(
        (
            i
            for i in structured.get(target, ())
            if isinstance(i, Mapping) and i.get("id") == item.get(ref.name)
        ),
        None,
    )
    target_section = parent_type.section(target)
    assert target_section.item is not None
    return held is not None and any(
        not f.evidence_when
        or _holds(parent_type, structured, target_section, held, f.evidence_when)
        for f in target_section.item.fields
        if f.evidence is not None
    )


def _holds(
    doc_type: DocumentType,
    structured: Mapping[str, Sequence[object]],
    section: Section,
    item: Mapping[str, object],
    conditions: Sequence[Condition],
) -> bool:
    """Whether any of the item's own `conditions` is true."""
    assert section.item is not None
    for condition in conditions:
        if condition.mentions is not None:
            mentioned = doc_type.section(condition.mentions).item
            names = [f.name for f in mentioned.fields if f.type == "mention"] if mentioned else []
            entities = {
                v
                for held in structured.get(condition.mentions, ())
                if isinstance(held, Mapping)
                for name in names
                for v in _ref_values(held, name)
            }
            texts = [f.name for f in section.item.fields if f.type == "text"]
            values = [item.get(t) for t in texts]
            for records in (f for f in section.item.fields if f.type == "records"):
                subs = [f.name for f in records.fields if f.type == "text"]
                rows = item.get(records.name)
                if isinstance(rows, Sequence) and not isinstance(rows, str):
                    values += [r.get(t) for r in rows if isinstance(r, Mapping) for t in subs]
            if any(entities & set(_MENTION.findall(v)) for v in values if isinstance(v, str)):
                return True
            continue
        value = item.get(str(condition.field))
        if condition.set:
            if value.strip() if isinstance(value, str) else value:
                return True
        elif any(v in condition.values for v in _ref_values(item, str(condition.field))):
            return True
    return False


#: The record sub-field that says why no flow uses an operation, the record sub-field and the
#: item field of the component refs that R3 compares (design-review-loop §2a).
_OUTSIDE_FLOWS, _WRITES, _PARTIES = "outside_flows", "writes", "parties"
#: The one single ref that its list sibling holds: a contract's provider is one of its parties.
_PROVIDER = "provider"


def _overlap_siblings(section: Section, field: Field) -> list[Field]:
    """The single refs to the target of the list `field` that it never holds (`ref-overlap`),
    but a contract's provider, which is one of its parties (`provider-not-party`)."""
    assert section.item is not None
    return [
        sibling
        for sibling in section.item.fields
        if sibling is not field
        and sibling.type == "ref"
        and not sibling.many
        and sibling.to == field.to
        and (field.name, sibling.name) != (_PARTIES, _PROVIDER)
    ]


def check_contracts(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """The operation references of this document (design-review-loop §2a), for each ref field
    whose target is a records field of the same type (a flow's `uses`):

    - `op-ref-unknown`: a value, or a reference in a text field of the same item (a step),
      names no item of the target section, or an item with no record of that name;
    - `flow-op-unlisted`: a step names an operation that the item's ref field does not hold;
    - `contract-op-unused`: no ref field names an operation, and it has no `outside_flows`;
    - `contract-writes-party`: an operation `writes` a component that is not a party (R3)."""
    doc_type = declaration.document_type(content.document_type)
    if not is_prefix(content.prefix):
        return []  # prefix-malformed says so
    findings: list[DocFinding] = []
    used: dict[tuple[str, str], set[str]] = {}  # (section, records) -> the names refs hold
    for section in doc_type.sections:
        if section.item is None:
            continue
        texts = [f.name for f in section.item.fields if f.type == "text"]
        for field in section.item.fields:
            if field.type != "ref" or field.to is None:
                continue
            ancestor, target, records = doc_type.ref_target(field.targets[0])
            if ancestor is not None or records is None:
                continue
            target_item = doc_type.section(target).item
            assert target_item is not None and target_item.id_pattern is not None
            spec = _records(declaration, doc_type.id, target, records)
            items = [i for i in content.structured.get(target, ()) if isinstance(i, Mapping)]
            known = {n for i in items for n in _op_names(i, spec)}
            contracts = {i.get("id") for i in items}
            title = doc_type.section(target).title
            names = used.setdefault((target, records), set())
            pattern = id_regex(target_item.id_pattern, content.prefix)
            for index, item in enumerate(content.structured.get(section.id, ()), start=1):
                if not isinstance(item, Mapping):
                    continue
                own = item.get("id")
                label = own if isinstance(own, str) else f"#{index}"
                listed = _ref_values(item, field.name)
                names.update(listed)
                found = [(field.name, v) for v in listed]
                for text in texts:
                    value = item.get(text)
                    refs = op_refs(value, pattern) if isinstance(value, str) else []
                    found += [(text, r) for r in dict.fromkeys(".".join(r) for r in refs)]
                for at, ref in found:
                    contract, _, name = ref.rpartition(".")
                    if ref not in known:
                        message = (
                            f"{contract} has no operation {name}"
                            if contract in contracts
                            else f"{ref} names no item of {title}"
                        )
                        findings.append(_finding("op-ref-unknown", section.id, label, at, message))
                    elif at != field.name and ref not in listed:
                        findings.append(_finding(
                            "flow-op-unlisted", section.id, label, at,
                            f"the text names {ref}; add it to {field.name}",
                        ))  # fmt: skip
    for (target, records), names in used.items():
        findings += _unused_and_writes(declaration, doc_type, content, target, records, names)
    return findings


def _unused_and_writes(
    declaration: Declaration,
    doc_type: DocumentType,
    content: DocumentContent,
    target: str,
    records: str,
    names: set[str],
) -> list[DocFinding]:
    """`contract-op-unused` and `contract-writes-party` of each record of `target`."""
    spec = _records(declaration, doc_type.id, target, records)
    findings = []
    for item in content.structured.get(target, ()):
        if not isinstance(item, Mapping) or not isinstance(item_id := item.get("id"), str):
            continue
        rows = item.get(records)
        if not isinstance(rows, Sequence) or isinstance(rows, str):
            continue
        parties = set(_ref_values(item, _PARTIES))
        for n, row in enumerate(rows, start=1):
            key = row.get(spec.key) if isinstance(row, Mapping) else None
            if not isinstance(key, str):
                continue
            where = f"{records}[{n}]"
            if f"{item_id}.{key}" not in names and not _has_text(row.get(_OUTSIDE_FLOWS)):
                findings.append(_finding(
                    "contract-op-unused", target, item_id, f"{where}.{spec.key}",
                    f"no flow uses {item_id}.{key}: name it in the uses of a flow, or say in"
                    f" {_OUTSIDE_FLOWS} why no flow uses it",
                ))  # fmt: skip
            for component in _ref_values(row, _WRITES):
                if component not in parties:
                    findings.append(_finding(
                        "contract-writes-party", target, item_id, f"{where}.{_WRITES}",
                        f"{item_id}.{key} writes the data of {component}, which is not a party"
                        f" of {item_id}: add it to {_PARTIES}, or move the operation to a"
                        f" contract that {component} is a party of",
                    ))  # fmt: skip
    return findings


#: The records fields of a flow item, and the sub-fields that the flow checks read
#: (low-level-flows §3.1): the section whose item has both is a flow section.
_STEPS, _ENDINGS, _HANDLES, _IMPLEMENTS = "steps", "endings", "handles", "implements"


def _flow_sections(
    doc_type: DocumentType,
) -> list[tuple[Section, str | None, list[tuple[str, str]]]]:
    """Each flow section of `doc_type`, with the section that its endings' `handles` names
    (None without one) and each (section, field) of another section whose ref names the same
    target as the flow's `implements` (the Contracts (detail) `operations`)."""
    found = []
    for section in doc_type.sections:
        fields = {f.name: f for f in section.item.fields} if section.item is not None else {}
        steps, endings = fields.get(_STEPS), fields.get(_ENDINGS)
        if steps is None or endings is None or steps.type != "records" or endings.type != "records":
            continue
        handles = next((f for f in endings.fields if f.name == _HANDLES), None)
        implements = fields.get(_IMPLEMENTS)
        details = [
            (other.id, f.name)
            for other in doc_type.sections
            if other is not section and other.item is not None and implements is not None
            for f in other.item.fields
            if f.type == "ref" and f.to == implements.to
        ]
        found.append((section, handles.targets[0] if handles is not None else None, details))
    return found


def check_flows(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """The checks of each flow (low-level-flows §3.3), in each flow section of the type:

    - `flow-value-unknown`: a name in a step's `uses` is not in the flow's `inputs`, the
      step's `reads` or the `gives` of an earlier step;
    - `flow-error-ending`: an `error` ending names no Error Handling entry in `handles`;
    - `flow-step-after`: an ending's `after` is not a step of the flow;
    - `flow-release-missing`: a resource that the steps up to an ending's `after` take is not
      in its `releases`, and its `keeps` is empty;

    then `flow_coverage`, which only the Ratify gate reads (`COMPLETENESS_CODES`)."""
    doc_type = declaration.document_type(content.document_type)
    findings: list[DocFinding] = []
    for section, _, _ in _flow_sections(doc_type):
        for index, item in enumerate(content.structured.get(section.id, ()), start=1):
            if isinstance(item, Mapping):  # else item-malformed says so
                label = item.get("id") if isinstance(item.get("id"), str) else f"#{index}"
                findings += _flow_form(section.id, str(label), item)
    return findings + flow_coverage(doc_type, content.structured)


def _flow_form(section: str, label: str, item: Mapping[str, object]) -> list[DocFinding]:
    findings: list[DocFinding] = []
    steps = _rows(item, _STEPS)
    known = set(_ref_values(item, "inputs"))
    for n, step in enumerate(steps, start=1):
        own = known | set(_ref_values(step, "reads"))
        findings += [
            _finding(
                "flow-value-unknown", section, label, f"{_STEPS}[{n}].uses",
                f"step {step.get('step')} uses {value}: name it in inputs, in the step's"
                " reads, or in the gives of an earlier step",
            )
            for value in _ref_values(step, "uses")
            if value not in own
        ]  # fmt: skip
        known |= set(_ref_values(step, "gives"))
    order = [step.get("step") for step in steps]
    for n, ending in enumerate(_rows(item, _ENDINGS), start=1):
        where, name = f"{_ENDINGS}[{n}]", ending.get("name")
        if ending.get("kind") == "error" and not _ref_values(ending, _HANDLES):
            findings.append(_finding(
                "flow-error-ending", section, label, f"{where}.{_HANDLES}",
                f"the error ending {name} names no Error Handling entry in {_HANDLES}",
            ))  # fmt: skip
        after = ending.get("after")
        if not _has_text(after):
            continue  # record-missing-field says so
        if after not in order:
            findings.append(_finding(
                "flow-step-after", section, label, f"{where}.after",
                f"the ending {name} is after {after}, which is not a step of the flow",
            ))  # fmt: skip
            continue
        if _has_text(ending.get("keeps")):
            continue
        taken = [r for step in steps[: order.index(after) + 1] for r in _ref_values(step, "takes")]
        released = set(_ref_values(ending, "releases"))
        findings += [
            _finding(
                "flow-release-missing", section, label, f"{where}.releases",
                f"the ending {name} does not release {resource}, which a step up to {after}"
                " takes: add it to releases, or say in keeps why it is kept",
            )
            for resource in dict.fromkeys(taken)
            if resource not in released
        ]  # fmt: skip
    return findings


def flow_coverage(
    doc_type: DocumentType, structured: Mapping[str, Sequence[object]]
) -> list[DocFinding]:
    """The coverage of each flow section (low-level-flows §3.3); the gate and the design 1
    phase check read it, a save does not (a design 1 save may have Error Handling first):

    - `flow-error-unhandled`: no ending's `handles` names an item of the section it targets
      (Error Handling), and the item has no `outside_flows` (as `contract-op-unused`);
    - `flow-implements-unknown`: a flow's `implements` is named by no ref of another section
      with the same target (the Contracts (detail) `operations`)."""
    findings: list[DocFinding] = []
    for section, errors, details in _flow_sections(doc_type):
        flows = [i for i in structured.get(section.id, ()) if isinstance(i, Mapping)]
        handled = {h for f in flows for e in _rows(f, _ENDINGS) for h in _ref_values(e, _HANDLES)}
        findings += [
            _finding(
                "flow-error-unhandled", errors, eh, None,
                f"no flow ending handles {eh}: name it in the {_HANDLES} of an ending, or say"
                f" in {_OUTSIDE_FLOWS} why no flow handles it",
            )
            for item in (structured.get(errors, ()) if errors is not None else ())
            if isinstance(item, Mapping) and isinstance(eh := item.get("id"), str)
            if eh not in handled and not _has_text(item.get(_OUTSIDE_FLOWS))
        ]  # fmt: skip
        detailed = {
            op
            for other, field in details
            for item in structured.get(other, ())
            if isinstance(item, Mapping)
            for op in _ref_values(item, field)
        }
        for index, flow in enumerate(flows, start=1):
            label = flow.get("id") if isinstance(flow.get("id"), str) else f"#{index}"
            findings += [
                _finding(
                    "flow-implements-unknown", section.id, str(label), _IMPLEMENTS,
                    f"{op} is in the operations of no Contracts (detail) item: detail it there,"
                    " or name an operation that a Contracts (detail) item names",
                )
                for op in _ref_values(flow, _IMPLEMENTS)
                if op not in detailed
            ]  # fmt: skip
    return findings


def _rows(item: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    """The records of the records field `name` of `item` that are mappings."""
    rows = item.get(name)
    if not isinstance(rows, Sequence) or isinstance(rows, str):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _place(declaration: Declaration, doc_type: DocumentType, to: str) -> str:
    """How a message names a dotted target: the parent's {title}, or the {TYPE}'s {title}."""
    type_id, section_id, _ = doc_type.ref_target(to)
    assert type_id is not None  # a dotted target names an ancestor here
    title = declaration.document_type(type_id).section(section_id).title
    return (
        f"the parent's {title}"
        if type_id == doc_type.parent
        else f"the {type_name(type_id)}'s {title}"
    )


def _places(declaration: Declaration, doc_type: DocumentType, field: Field) -> list[str]:
    """The phrase for each target of a dotted ref: the parent first, then the other
    ancestors in declared order."""
    ordered = sorted(field.targets, key=lambda to: to.partition(".")[0] != doc_type.parent)
    return [_place(declaration, doc_type, to) for to in ordered]


def check_against_parent(
    declaration: Declaration,
    content: DocumentContent,
    ancestors: Mapping[str, StoredContent],
) -> list[DocFinding]:
    """The findings that need an ancestor document: dotted refs and block citations
    resolve in it, and a dotted `covers` ref leaves none of its targets unnamed.

    `ancestors` maps a type id to its content. A field whose targets need a type that
    is not in the mapping is skipped."""
    doc_type = declaration.document_type(content.document_type)
    findings: list[DocFinding] = []
    for section in doc_type.sections:
        if section.item is None:
            continue
        items = content.structured.get(section.id, ())
        for field, records in _ref_paths(section.item.fields):
            dotted = field.type == "ref" and all(
                doc_type.ref_target(t)[0] is not None for t in field.targets
            )
            if not dotted and field.type != "block":
                continue
            assert field.to is not None
            targets = [doc_type.ref_target(t) for t in field.targets] if dotted else []
            if not all(type_id in ancestors for type_id, _, _ in targets):
                continue
            if field.type == "block" and field.targets[0] not in ancestors:
                continue
            known: set[str]
            code = "ref-unresolved"
            if dotted:
                known = set()
                places = _places(declaration, doc_type, field)
                for type_id, target_id, held in targets:
                    assert type_id is not None
                    for held_item in ancestors[type_id].structured.get(target_id, ()):
                        if held is None:
                            known.update([i] if isinstance(i := held_item.get("id"), str) else [])
                        else:  # an operation: `<item id>.<key>` (design-review-loop §2a)
                            known.update(
                                _op_names(
                                    held_item, _records(declaration, type_id, target_id, held)
                                )
                            )
                            code = "op-ref-unknown"
                what = "an operation of an item" if code == "op-ref-unknown" else "item"
                where = f"{what} in {' or '.join(places)}"
            else:
                known, where = set(ancestors[field.targets[0]].block_ids()), "block of the parent"
            named: set[str] = set()
            for index, item in enumerate(items, start=1):
                if not isinstance(item, Mapping):
                    continue
                item_id = item.get("id")
                label = item_id if isinstance(item_id, str) else f"#{index}"
                for at, entry in _path_values(item, field.name, records):
                    named.add(entry)
                    if entry not in known:
                        findings.append(
                            _finding(code, section.id, label, at, f"{entry} names no {where}")
                        )
            if dotted and field.covers:
                required = known
            elif dotted and field.covers_from is not None:
                required = _required_from(declaration, content, field, ancestors)
            else:
                continue
            findings.extend(
                _finding(
                    "ref-uncovered",
                    section.id,
                    None,
                    None,
                    f"no {section.id}.{field.name} names {missing}",
                )
                for missing in sorted(required - named)
            )
    if doc_type.parent is not None and doc_type.parent in ancestors:
        parent = (
            declaration.document_type(doc_type.parent),
            ancestors[doc_type.parent].structured,
        )
        findings += _evidence_required(doc_type, content.structured, parent)
    return (
        findings
        + _contract_owners(declaration, doc_type, content, ancestors)
        + check_work_orders_against_parent(declaration, content, ancestors)
        + check_scenario_needs(declaration, content, ancestors)
        + check_provided_operations(declaration, content, ancestors)
    )


def _contract_owners(
    declaration: Declaration,
    doc_type: DocumentType,
    content: DocumentContent,
    ancestors: Mapping[str, StoredContent],
) -> list[DocFinding]:
    """Fix ruling b (design-review-loop §2a), for an item with a single ref into a parent
    section (a Contracts (detail) item's `contract`):

    - `op-ref-contract`: an operation ref of the same item names an operation of another
      item of that section;
    - `contract-not-party`: the component of the document's system link to the parent is not
      in the `parties` of the parent item that the ref names."""
    parent = doc_type.parent
    if parent is None or parent not in ancestors:
        return []
    link: tuple[str, str] | None = None  # (component id, its parent section)
    for section in doc_type.sections:
        if section.populated_by != "system" or section.item is None:
            continue
        for field in section.item.fields:
            to = doc_type.ref_target(field.targets[0]) if field.type == "ref" else None
            if to is not None and to[0] == parent and to[2] is None:
                for item in content.structured.get(section.id, ()):
                    value = item.get(field.name) if isinstance(item, Mapping) else None
                    if isinstance(value, str):
                        link = (value, to[1])
    findings: list[DocFinding] = []
    for section in doc_type.sections:
        if section.item is None or section.populated_by == "system":
            continue
        refs = [(f, doc_type.ref_target(f.targets[0])) for f in section.item.fields
                if f.type == "ref" and len(f.targets) == 1]  # fmt: skip
        for owner, (type_id, target, held) in refs:
            if type_id != parent or held is not None or owner.many:
                continue
            ops = [f for f, t in refs if t[:2] == (parent, target) and t[2] is not None]
            target_item = declaration.document_type(parent).section(target).item
            assert target_item is not None
            parties = next((f for f in target_item.fields if f.name == _PARTIES), None)
            by_id = {i.get("id"): i for i in ancestors[parent].structured.get(target, ())}
            for index, item in enumerate(content.structured.get(section.id, ()), start=1):
                if not isinstance(item, Mapping) or not isinstance(
                    named := item.get(owner.name), str
                ):
                    continue
                label = item.get("id") if isinstance(item.get("id"), str) else f"#{index}"
                for op_field in ops:
                    for value in _ref_values(item, op_field.name):
                        other = value.rpartition(".")[0]
                        if other != named:
                            findings.append(_finding(
                                "op-ref-contract", section.id, label, op_field.name,
                                f"{value} is an operation of {other}; this item details {named}",
                            ))  # fmt: skip
                held_item = by_id.get(named)
                if (
                    link is not None
                    and parties is not None
                    and parties.to == link[1]
                    and isinstance(held_item, Mapping)
                    and link[0] not in _ref_values(held_item, _PARTIES)
                ):
                    findings.append(_finding(
                        "contract-not-party", section.id, label, owner.name,
                        f"{link[0]} is not a party of {named}; a {section.title} item details"
                        " a contract of this component",
                    ))  # fmt: skip
    return findings


def _records(declaration: Declaration, type_id: str, section_id: str, name: str) -> Field:
    """The records field `name` of a section (a ref target that names records)."""
    item = declaration.document_type(type_id).section(section_id).item
    assert item is not None  # the model checked the target
    return next(f for f in item.fields if f.name == name)


def _op_names(item: Mapping[str, object], records: Field) -> list[str]:
    """`<item id>.<key>` of each record of the records field `records` of `item`."""
    item_id, rows = item.get("id"), item.get(records.name)
    if not isinstance(item_id, str) or not isinstance(rows, Sequence) or isinstance(rows, str):
        return []
    return [
        f"{item_id}.{key}"
        for row in rows
        if isinstance(row, Mapping) and isinstance(key := row.get(records.key), str)
    ]


def op_refs(text: str, contract: re.Pattern[str]) -> list[tuple[str, str]]:
    """(contract id, operation name) of each operation reference in `text`, in order: an id
    that `contract` matches whole, a dot, then a name like `RECORD_KEY` (design-review-loop
    §2a). A dot with no name after it ends a sentence; it is not a reference."""
    found = re.compile(rf"(?<![\w-])({contract.pattern})\.({RECORD_KEY.pattern})(?!\w)", re.ASCII)
    return [(m.group(1), m.group(2)) for m in found.finditer(text)]


def _ref_paths(fields: Sequence[Field]) -> list[tuple[Field, str | None]]:
    """Each field with None, and each sub-field of a records field with that field's name."""
    return [(f, None) for f in fields] + [(sub, f.name) for f in fields for sub in f.fields]


def _path_values(
    item: Mapping[str, object], name: str, records: str | None
) -> list[tuple[str, str]]:
    """The string values of field `name` (of each record of `records` when given), each
    with the finding field that names it: `name`, or `<records>[<n>].<name>`."""
    if records is None:
        return [(name, v) for v in _ref_values(item, name)]
    rows = item.get(records)
    if not isinstance(rows, Sequence) or isinstance(rows, str):
        return []
    return [
        (f"{records}[{n}].{name}", v)
        for n, row in enumerate(rows, start=1)
        if isinstance(row, Mapping)
        for v in _ref_values(row, name)
    ]


def _ref_values(item: Mapping[str, object], name: str) -> list[str]:
    value = item.get(name)
    values = [value] if isinstance(value, str) else value
    return [v for v in values if isinstance(v, str)] if isinstance(values, Sequence) else []


def _required_from(
    declaration: Declaration,
    content: DocumentContent,
    field: Field,
    ancestors: Mapping[str, StoredContent],
) -> set[str]:
    """The ids a `covers_from` ref must name: each id its source field names, and each
    target item with a ref that names one of those ids."""
    assert field.covers_from is not None
    source, _, source_field = field.covers_from.partition(".")
    roots = {
        v
        for item in content.structured.get(source, ())
        if isinstance(item, Mapping)
        for v in _ref_values(item, source_field)
    }
    required = set(roots)
    for type_id, _, section_id in (t.partition(".") for t in field.targets):
        item_decl = declaration.document_type(type_id).section(section_id).item
        assert item_decl is not None  # a ref target has an id_pattern (model rule)
        refs = [f.name for f in item_decl.fields if f.type == "ref"]
        for item in ancestors[type_id].structured.get(section_id, ()):
            item_id = item.get("id")
            if isinstance(item_id, str) and any(roots & set(_ref_values(item, r)) for r in refs):
                required.add(item_id)
    if field.covers_except is not None:  # the document says that these are proven elsewhere
        section, name, *sub = field.covers_except.split(".")
        for held in content.structured.get(section, ()):
            if isinstance(held, Mapping):
                holders = _rows(held, name) if sub else [held]
                required -= {v for h in holders for v in _ref_values(h, sub[0] if sub else name)}
    return required


def cite_ids(declaration: Declaration, doc_type: DocumentType, content: StoredContent) -> list[str]:
    """Every value of every `ref` field whose every target is in the parent: the parent
    items this content cites, sorted and unique (`[]` for a type with no parent)."""
    if doc_type.parent is None:
        return []
    into_parent = f"{doc_type.parent}."
    found: set[str] = set()
    for section in doc_type.sections:
        if section.item is None:
            continue
        fields = [
            (f.name, records, any(doc_type.ref_target(t)[2] for t in f.targets))
            for f, records in _ref_paths(section.item.fields)
            if f.type == "ref" and all(t.startswith(into_parent) for t in f.targets)
        ]
        for item in content.structured.get(section.id, ()):
            for name, records, ops in fields:
                # an operation cites its item: the state view reads item hashes (DEC-0022)
                found.update(
                    v.rpartition(".")[0] if ops else v for _, v in _path_values(item, name, records)
                )
    return sorted(found)


def choice_section(doc_type: DocumentType) -> Section | None:
    """The section of `doc_type` that carries a `choice` rule, or None."""
    return next((s for s in doc_type.sections if s.choice is not None), None)


def settle_section(doc_type: DocumentType) -> Section | None:
    """The section of `doc_type` that carries a `settle` rule, or None."""
    return next((s for s in doc_type.sections if s.settle is not None), None)


def _finding(
    code: str, section: str | None, item: str | None, field: str | None, message: str
) -> DocFinding:
    return DocFinding(code=code, section=section, item=item, field=field, message=message)


class _Checker:
    """One run over one document. State is the labels, ids and coverage the
    reference checks share; each code group is one method."""

    def __init__(
        self, declaration: Declaration, doc_type: DocumentType, content: DocumentContent
    ) -> None:
        self.declaration = declaration
        self.doc_type = doc_type
        self.content = content
        self.prefix_ok = is_prefix(content.prefix)
        self.labels = self._labels()
        self.resolvable = {
            section_id: {label for label in labels if not label.startswith("#")}
            for section_id, labels in self.labels.items()
        }
        #: (target section, "referrer.field") -> every value that field carried.
        self.referenced: dict[tuple[str, str], set[str]] = {}
        self.seen_ids: set[str] = set()
        self.findings: list[DocFinding] = []

    def run(self) -> list[DocFinding]:
        if not self.prefix_ok:
            self.findings.append(
                _finding(
                    "prefix-malformed",
                    None,
                    None,
                    None,
                    f"prefix {self.content.prefix!r} is not [A-Z][A-Z0-9]{{1,7}}",
                )
            )
        self._unknown_sections()
        for section in self.doc_type.sections:
            if section.part == "narrative":
                self._check_narrative(section)
            else:
                self._check_structured(section)
        if self.prefix_ok:
            self._uncovered()
        self._check_review_items()
        return self.findings

    # -- sections -----------------------------------------------------------

    def _unknown_sections(self) -> None:
        declared = {
            part: [s.id for s in self.doc_type.sections if s.part == part]
            for part in ("narrative", "structured")
        }
        for part, keys in (
            ("narrative", self.content.narrative),
            ("structured", self.content.structured),
        ):
            for key in keys:
                if key not in declared[part]:
                    self.findings.append(
                        _finding(
                            "section-unknown",
                            key,
                            None,
                            None,
                            f"no {part} section {key!r} is declared",
                        )
                    )

    def _check_narrative(self, section: Section) -> None:
        blocks = self.content.narrative.get(section.id, ())
        if section.required and not any(block.markdown.strip() for block in blocks):
            self.findings.append(
                _finding("section-missing", section.id, None, None, "required section is empty")
            )

    def _check_structured(self, section: Section) -> None:
        items = self.content.structured.get(section.id, ())
        if section.required and not items:
            self.findings.append(
                _finding("section-missing", section.id, None, None, "required section has no items")
            )
            return
        if section.holds == "record" and items and len(items) != 1:
            self.findings.append(
                _finding(
                    "record-count",
                    section.id,
                    None,
                    None,
                    f"holds exactly one item, not {len(items)}",
                )
            )
        for index, item in enumerate(items, start=1):
            label = self.labels[section.id][index - 1]
            if not isinstance(item, Mapping):
                self.findings.append(
                    _finding(
                        "item-malformed", section.id, f"#{index}", None, "an item is a mapping"
                    )
                )
                continue
            self._check_id(section, item, index)
            self._check_unknown_keys(section, item, label)
            assert section.item is not None  # structured sections carry an item (model rule)
            for field in section.item.fields:
                self._check_field(section, item, label, field)
        self._check_tag_coverage(section, items)
        self._check_choice(section, items)
        self._check_settle(section, items)

    def _check_tag_coverage(self, section: Section, items: tuple[object, ...]) -> None:
        """A `covers` tag: every value is named by an item, and by one item only."""
        assert section.item is not None
        for field in section.item.fields:
            if field.type != "tag" or not field.covers:
                continue
            named: dict[str, str] = {}
            for label, item in zip(self.labels[section.id], items, strict=True):
                if not isinstance(item, Mapping):
                    continue
                value = item.get(field.name)
                if isinstance(value, str):
                    entries: Sequence[object] = (value,)
                elif isinstance(value, Sequence) and not isinstance(value, bytes):
                    entries = value
                else:
                    entries = ()  # a wrong type is _check_field's field-type finding
                for entry in entries:
                    if entry not in field.values:
                        continue  # tag-invalid says so
                    if entry in named:
                        self.findings.append(
                            _finding(
                                "tag-duplicate",
                                section.id,
                                label,
                                field.name,
                                f"{field.name} '{entry}' is already named by {named[entry]}",
                            )
                        )
                    named.setdefault(entry, label)
            self.findings.extend(
                _finding(
                    "tag-uncovered",
                    section.id,
                    None,
                    None,
                    f"{field.name} '{missing}' has no entry",
                )
                for missing in field.values
                if missing not in named
            )

    def _check_choice(self, section: Section, items: tuple[object, ...]) -> None:
        rule = section.choice
        if rule is None:
            return
        labels = self.labels[section.id]
        states = [
            (label, item.get(rule.field) if isinstance(item, Mapping) else None)
            for label, item in zip(labels, items, strict=True)
        ]
        reasons = {
            label: item.get(rule.reason) if isinstance(item, Mapping) else None
            for label, item in zip(labels, items, strict=True)
        }
        chosen = [label for label, state in states if state == rule.chosen]
        if len(chosen) > 1:
            self._choice(
                "choice-many",
                section,
                None,
                f"{section.title}: only one item can be {rule.chosen}; {', '.join(chosen)} are",
            )
        for label, state in states:
            if state == rule.rejected and not _has_text(reasons[label]):
                self._choice(
                    "choice-reason",
                    section,
                    label,
                    f"{label} is {rule.rejected} and needs {rule.reason}",
                )
        if not chosen:
            self._choice("choice-none", section, None, f"no item is {rule.chosen}")
        for label, state in states:
            if state is not None and state not in (rule.chosen, rule.rejected):
                self._choice(
                    "choice-open",
                    section,
                    label,
                    f"{label} is neither {rule.chosen} nor {rule.rejected}",
                )

    def _check_settle(self, section: Section, items: tuple[object, ...]) -> None:
        rule = section.settle
        if rule is None:
            return
        for label, item in zip(self.labels[section.id], items, strict=True):
            if not isinstance(item, Mapping):
                continue
            state = item.get(rule.field)
            if state == rule.open:
                self._settle("settle-open", section, label, f"{label} is {rule.open}")
            elif state == rule.settled:
                for need in rule.needs:
                    if not _has_text(item.get(need)):
                        self._settle(
                            "settle-needs",
                            section,
                            label,
                            f"{label} is {rule.settled} and needs {need}",
                        )

    def _settle(self, code: str, section: Section, item: str, message: str) -> None:
        field = section.settle.field if section.settle else None
        self.findings.append(_finding(code, section.id, item, field, message))

    def _choice(self, code: str, section: Section, item: str | None, message: str) -> None:
        field = section.choice.field if section.choice else None
        self.findings.append(_finding(code, section.id, item, field, message))

    # -- items and fields ---------------------------------------------------

    def _check_id(self, section: Section, item: Mapping[object, object], index: int) -> None:
        assert section.item is not None
        pattern = section.item.id_pattern
        if pattern is None or not self.prefix_ok:
            return
        value = item.get("id")
        if value is None:
            self.findings.append(
                _finding(
                    "id-missing",
                    section.id,
                    f"#{index}",
                    "id",
                    f"every item carries an id like {pattern}",
                )
            )
            return
        if not isinstance(value, str) or not id_regex(pattern, self.content.prefix).fullmatch(
            value
        ):
            self.findings.append(
                _finding(
                    "id-malformed",
                    section.id,
                    f"#{index}",
                    "id",
                    f"{value!r} does not match {pattern}",
                )
            )
            return
        if value in self.seen_ids:
            self.findings.append(
                _finding("id-duplicate", section.id, value, "id", f"{value} appears twice")
            )
        self.seen_ids.add(value)

    def _check_unknown_keys(
        self, section: Section, item: Mapping[object, object], label: str
    ) -> None:
        assert section.item is not None
        allowed = {field.name for field in section.item.fields} | {"block_id", "authored_by"}
        if section.item.id_pattern is not None:
            allowed.add("id")
        for key in item:
            if key not in allowed:
                self.findings.append(
                    _finding(
                        "field-unknown",
                        section.id,
                        label,
                        str(key),
                        f"no field {key!r} is declared",
                    )
                )
        meta_messages = (
            ("block_id", "a block id is a string"),
            ("authored_by", "an author is a string"),
        )
        for key, message in meta_messages:
            value = item.get(key)
            if value is not None and not isinstance(value, str):
                self.findings.append(_finding("field-type", section.id, label, key, message))

    def _check_field(
        self,
        section: Section,
        item: Mapping[object, object],
        label: str,
        field: Field,
        owner: Mapping[object, object] | None = None,
    ) -> None:
        """`owner` is the item a record belongs to; its id is the one `ref-self` reads."""
        value = item.get(field.name)
        if (
            field.stem
            and not field.required
            and (value is None or (isinstance(value, str) and not value.strip()))
        ):
            self._check_stem(section, label, field, None, None)
        if value is None:
            if field.required:
                self.findings.append(
                    _finding(
                        "field-missing", section.id, label, field.name, "required field is absent"
                    )
                )
            return
        if field.type == "records":
            self._check_records(section, item, label, field, value)
            return
        if field.type == "shape":
            if not isinstance(value, Mapping):
                self.findings.append(
                    _finding(
                        "field-type", section.id, label, field.name, "a shape field is a mapping"
                    )
                )
                return
            self._check_shape(section, label, field, value)
            return
        if field.many:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
                self.findings.append(
                    _finding("field-type", section.id, label, field.name, "a list field is a list")
                )
                return
            if not value:
                if field.required:
                    self.findings.append(
                        _finding(
                            "field-missing", section.id, label, field.name, "required list is empty"
                        )
                    )
                return
            if any(not isinstance(entry, str) for entry in value):
                self.findings.append(
                    _finding("field-type", section.id, label, field.name, "every entry is a string")
                )
                return
            values = [entry for entry in value if isinstance(entry, str)]
            for entry in values:
                if "\n" in entry:
                    self.findings.append(
                        _finding(
                            "field-newline",
                            section.id,
                            label,
                            field.name,
                            "a list entry is one line",
                        )
                    )
                    break
        else:
            if not isinstance(value, str):
                self.findings.append(
                    _finding("field-type", section.id, label, field.name, "the value is a string")
                )
                return
            if not value.strip():
                if field.required:
                    self.findings.append(
                        _finding(
                            "field-missing",
                            section.id,
                            label,
                            field.name,
                            "required field is blank",
                        )
                    )
                return
            values = [value]
        if field.type == "tag":
            for entry in values:
                if entry not in field.values:
                    allowed = ", ".join(field.values)
                    self.findings.append(
                        _finding(
                            "tag-invalid",
                            section.id,
                            label,
                            field.name,
                            f"{entry!r} is not one of {allowed}",
                        )
                    )
        elif field.type == "mention":
            for entry in values:
                if not _MENTION.fullmatch(entry):
                    self.findings.append(
                        _finding(
                            "mention-malformed",
                            section.id,
                            label,
                            field.name,
                            f"{entry!r} is not {_MENTION_FORM}",
                        )
                    )
        elif field.type == "ref" and self.prefix_ok:
            self._check_ref(section, item, label, field, values, owner)

    def _check_records(
        self,
        section: Section,
        item: Mapping[object, object],
        label: str,
        field: Field,
        value: object,
    ) -> None:
        """R2: a list of records; each record is checked as an item's fields are, its
        findings named `<field>[<n>].<sub-field>`; the key is unique and like `RECORD_KEY`."""
        if (
            not isinstance(value, Sequence)
            or isinstance(value, (str, bytes))
            or not all(isinstance(r, Mapping) for r in value)
        ):
            self.findings.append(
                _finding(
                    "field-type",
                    section.id,
                    label,
                    field.name,
                    "a records field is a list of mappings",
                )
            )
            return
        if not value:
            if field.required:
                self.findings.append(
                    _finding(
                        "field-missing", section.id, label, field.name, "required list is empty"
                    )
                )
            return
        declared = {sub.name for sub in field.fields}
        keys: set[str] = set()
        for n, record in enumerate(value, start=1):
            where = f"{field.name}[{n}]"
            for name in record:
                if name not in declared:
                    self.findings.append(
                        _finding(
                            "field-unknown",
                            section.id,
                            label,
                            f"{where}.{name}",
                            f"no sub-field {name!r} is declared",
                        )
                    )
            for sub in field.fields:
                entry = record.get(sub.name)
                if sub.required and (
                    entry is None or (isinstance(entry, str | list | tuple) and not _filled(entry))
                ):
                    self.findings.append(
                        _finding(
                            "record-missing-field",
                            section.id,
                            label,
                            f"{where}.{sub.name}",
                            "a record carries every required sub-field",
                        )
                    )
                    continue
                start = len(self.findings)
                self._check_field(section, record, label, sub, item)
                for i in range(start, len(self.findings)):
                    found = self.findings[i]
                    self.findings[i] = found.model_copy(update={"field": f"{where}.{found.field}"})
            key = record.get(field.key)
            if not isinstance(key, str) or not key.strip():
                continue  # its finding is above
            if not RECORD_KEY.fullmatch(key):
                self.findings.append(
                    _finding(
                        "record-key-form",
                        section.id,
                        label,
                        f"{where}.{field.key}",
                        f"{key!r} is not a lowercase letter then lowercase letters, digits and _",
                    )
                )
            elif key in keys:
                self.findings.append(
                    _finding(
                        "record-key-repeated",
                        section.id,
                        label,
                        f"{where}.{field.key}",
                        f"{key} names another record of {field.name}",
                    )
                )
            keys.add(key)

    def _check_shape(
        self, section: Section, label: str, field: Field, value: Mapping[object, object]
    ) -> None:
        shapes = {shape.id: shape for shape in self.declaration.criterion_shapes}
        name = value.get("shape")
        if not isinstance(name, str) or name not in shapes:
            declared = ", ".join(shapes)
            self.findings.append(
                _finding(
                    "shape-unknown",
                    section.id,
                    label,
                    field.name,
                    f"'shape' names one of {declared}",
                )
            )
            return
        for key in value:
            if key != "shape" and key not in shapes[name].fields:
                self.findings.append(
                    _finding(
                        "field-unknown",
                        section.id,
                        label,
                        str(key),
                        f"the {name} shape declares no {key!r}",
                    )
                )
        for shape_field in shapes[name].fields:
            entry = value.get(shape_field)
            if not isinstance(entry, str) or not entry.strip():
                self.findings.append(
                    _finding(
                        "shape-field-missing",
                        section.id,
                        label,
                        shape_field,
                        f"the {name} shape carries {shape_field}",
                    )
                )
            elif "\n" in entry:
                self.findings.append(
                    _finding(
                        "field-newline",
                        section.id,
                        label,
                        shape_field,
                        f"a {name} value is one line",
                    )
                )

    # -- references ---------------------------------------------------------

    def _check_ref(
        self,
        section: Section,
        item: Mapping[object, object],
        label: str,
        field: Field,
        values: list[str],
        owner: Mapping[object, object] | None = None,
    ) -> None:
        assert field.to is not None  # the model validated refs carry a target
        assert section.item is not None
        own_id = (item if owner is None else owner).get("id")
        ancestor, _, records = self.doc_type.ref_target(field.targets[0])
        if ancestor is None and records is not None:
            pass  # an operation of this document: `check_contracts` resolves it
        elif ancestor is not None:
            patterns = []
            for to in field.targets:
                parent_id, target_id, held = self.doc_type.ref_target(to)
                assert parent_id is not None
                target_section = self.declaration.document_type(parent_id).section(target_id)
                assert target_section.item is not None
                assert target_section.item.id_pattern is not None
                pattern = id_regex(target_section.item.id_pattern, None)
                if held is not None:  # `<item id>.<key>` (design-review-loop §2a)
                    pattern = re.compile(rf"{pattern.pattern}\.{RECORD_KEY.pattern}", re.ASCII)
                patterns.append(pattern)
            for value in values:  # a dotted ref points into another document: no ref-self
                if not any(p.fullmatch(value) for p in patterns):
                    self.findings.append(
                        _finding(
                            "ref-malformed",
                            section.id,
                            label,
                            field.name,
                            f"{value!r} does not look like "
                            + ("<item id>.<operation name> of an item" if records else "an id")
                            + " from "
                            + " or ".join(_places(self.declaration, self.doc_type, field)),
                        )
                    )
                elif field.stem:
                    self._check_stem(section, label, field, value, None)
        else:
            target_id = field.targets[0]
            resolvable = self.resolvable.get(target_id, set())
            for value in values:
                if value == own_id:
                    self.findings.append(
                        _finding(
                            "ref-self",
                            section.id,
                            label,
                            field.name,
                            "an item does not reference itself",
                        )
                    )
                elif value not in resolvable:
                    self.findings.append(
                        _finding(
                            "ref-unresolved",
                            section.id,
                            label,
                            field.name,
                            f"{value!r} names no item in {target_id}",
                        )
                    )
            self._check_stem(section, label, field, values[0], resolvable)
            if field.covers:
                key = (target_id, f"{section.id}.{field.name}")
                self.referenced.setdefault(key, set()).update(values)
        if field.many:
            if len(set(values)) != len(values):
                self.findings.append(
                    _finding(
                        "ref-duplicate",
                        section.id,
                        label,
                        field.name,
                        "a reference list repeats no id",
                    )
                )
            for sibling in _overlap_siblings(section, field):
                sibling_value = item.get(sibling.name)
                if isinstance(sibling_value, str) and sibling_value in values:
                    self.findings.append(
                        _finding(
                            "ref-overlap",
                            section.id,
                            label,
                            field.name,
                            f"{field.name} never contains {sibling.name}",
                        )
                    )

    def _check_stem(
        self,
        section: Section,
        label: str,
        field: Field,
        value: str | None,
        resolvable: set[str] | None,
    ) -> None:
        """R5: a dotted id is numbered under the item its single ref names.

        An item with a stem field (v6) is checked on that field only, whatever its target,
        and an empty value expects `000`; `resolvable` is None for a parent ref, whose
        value needs no resolving. v1-v5 name no stem field: every same-document single
        ref is checked."""
        assert section.item is not None
        dotted = section.item.id_pattern is not None and section.item.id_pattern.endswith(".N")
        own = any(f is field for f in section.item.fields)  # a record sub-field has no stem
        if field.many or not dotted or not own or label.startswith("#"):
            return
        marked = section.item.stem_field
        if marked is not None and field is not marked:
            return
        if marked is None and resolvable is None:
            return
        if value is not None and resolvable is not None and value not in resolvable:
            return
        expected = stem(value) if value else "000"
        if stem(label) == expected:
            return
        if marked is None:
            message = f"{label} is numbered under {stem(label)} but references {value}"
        else:
            message = (
                f"{label} is numbered under {stem(label)} but {field.name} names "
                f"{value or 'nothing'}; to change {field.name}, remove {label} and add a new one"
            )
        self.findings.append(_finding("ref-stem-mismatch", section.id, label, field.name, message))

    def _uncovered(self) -> None:
        for target in self.doc_type.sections:
            for referrer in self.doc_type.sections:
                if referrer.item is None:
                    continue
                for field in referrer.item.fields:
                    if field.type != "ref" or not field.covers or field.to != target.id:
                        continue
                    key = (target.id, f"{referrer.id}.{field.name}")
                    referenced = self.referenced.get(key, set())
                    reported: set[str] = set()
                    for item_id in self.labels.get(target.id, []):
                        if item_id.startswith("#") or item_id in reported:
                            continue
                        reported.add(item_id)
                        if item_id not in referenced:
                            self.findings.append(
                                _finding(
                                    "ref-uncovered",
                                    target.id,
                                    item_id,
                                    None,
                                    f"no {referrer.id}.{field.name} names {item_id}",
                                )
                            )

    # -- review items -------------------------------------------------------

    def _check_review_items(self) -> None:
        kinds = {kind.id for kind in self.declaration.item_kinds}
        ratings = {rating.id for rating in self.declaration.ratings}
        sections = {section.id: section for section in self.doc_type.sections}
        for review in self.content.review_items:
            if review.kind not in kinds:
                declared = ", ".join(sorted(kinds))
                self.findings.append(
                    _finding(
                        "review-kind-unknown",
                        review.section,
                        review.item,
                        "kind",
                        f"{review.kind!r} is not one of {declared}",
                    )
                )
            rating_known = review.rating in ratings
            if not rating_known:
                declared = ", ".join(sorted(ratings))
                self.findings.append(
                    _finding(
                        "review-rating-unknown",
                        review.section,
                        review.item,
                        "rating",
                        f"{review.rating!r} is not one of {declared}",
                    )
                )
            classes = (
                self.declaration.finding_classes
                if review.kind == self.declaration.classed_kind
                else ()
            )
            if review.class_ not in classes and (classes or review.class_ is not None):
                what = ", ".join(classes) if classes else "no class"
                self.findings.append(
                    _finding(
                        "review-class-invalid",
                        review.section,
                        review.item,
                        "class",
                        f"a {review.kind} carries {what}; got {review.class_!r}",
                    )
                )
            anchored = self._anchor(sections, review.section, review.item)
            if anchored is _UNRESOLVED:
                # The repair names the section that holds the id, if another one does.
                home = next(
                    (
                        section_id
                        for section_id, entries in self.content.structured.items()
                        if review.item
                        and section_id != review.section
                        and any(
                            isinstance(e, Mapping) and e.get("id") == review.item for e in entries
                        )
                    ),
                    None,
                )
                target = sections.get(review.section)
                if target is None:
                    what = f"{review.section} is not a section of this document"
                elif target.part != "structured":
                    what = f"{review.section} holds no items; give item null to anchor on it"
                else:
                    what = f"{review.section} has no item {review.item}"
                self.findings.append(
                    _finding(
                        "review-anchor-unresolved",
                        review.section,
                        review.item,
                        None,
                        what + (f"; {review.item} is in {home}" if home else ""),
                    )
                )
                continue
            if not rating_known:
                continue
            if isinstance(anchored, Mapping):
                anchor_pool: tuple[object, ...] = (anchored,)
            else:
                # A section-level anchor (item: null) must not dodge a forced
                # rating: the rule applies when any item of the section matches.
                anchor_pool = self.content.structured.get(review.section, ())
            for rule in self.declaration.forced_ratings:
                if (
                    rule.document_type == self.doc_type.id
                    and rule.kind == review.kind
                    and rule.section == review.section
                    and any(
                        isinstance(candidate, Mapping) and candidate.get(rule.field) == rule.equals
                        for candidate in anchor_pool
                    )
                    and review.rating != rule.rating
                ):
                    self.findings.append(
                        _finding(
                            "rating-forced",
                            review.section,
                            review.item,
                            "rating",
                            f"a {rule.kind} whose {rule.field} is {rule.equals} is rated {rule.rating}",
                        )
                    )

    def _anchor(
        self, sections: Mapping[str, Section], section_id: str, item_ref: str | None
    ) -> object:
        """The anchored structured item, `None` for a section anchor, or `_UNRESOLVED`."""
        section = sections.get(section_id)
        if section is None:
            return _UNRESOLVED
        if item_ref is None:
            return None
        if section.part != "structured":
            return _UNRESOLVED
        items = self.content.structured.get(section_id, ())
        labels = self.labels.get(section_id, [])
        if item_ref.startswith("#"):
            # Exactly "#<positive decimal>": bare int() would accept "# 1",
            # "#+1" and "#1_0", which the schema and instructions never promise.
            if not re.fullmatch(r"#[1-9][0-9]*", item_ref, re.ASCII):
                return _UNRESOLVED
            index = int(item_ref[1:])
            if 1 <= index <= len(items):
                return items[index - 1]
            return _UNRESOLVED
        if item_ref in labels:
            return items[labels.index(item_ref)]
        return _UNRESOLVED

    # -- shared state -------------------------------------------------------

    def _labels(self) -> dict[str, list[str]]:
        """Per structured section, each item's label: its well-formed id, else `#<index>`."""
        out: dict[str, list[str]] = {}
        for section in self.doc_type.sections:
            if section.part != "structured":
                continue
            assert section.item is not None
            pattern = section.item.id_pattern
            regex = (
                id_regex(pattern, self.content.prefix)
                if pattern is not None and self.prefix_ok
                else None
            )
            labels = []
            for index, item in enumerate(self.content.structured.get(section.id, ()), start=1):
                item_id = item.get("id") if isinstance(item, Mapping) else None
                if regex is not None and isinstance(item_id, str) and regex.fullmatch(item_id):
                    labels.append(item_id)
                else:
                    labels.append(f"#{index}")
            out[section.id] = labels
        return out


#: Sentinel: an anchor that names nothing (distinct from a section-level anchor).
_UNRESOLVED = object()


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _filled(value: str | list[object] | tuple[object, ...]) -> bool:
    """A string with text, or a list with an entry."""
    return bool(value.strip()) if isinstance(value, str) else bool(value)


def _when(field: Field) -> str:
    """When a marked field needs its cite, as a clause (design-review-loop §6)."""
    rules = [
        f"{c.field} is {' or '.join(c.values)}" if c.values
        else f"{c.field} is not empty" if c.set
        else f"a text names a #mention of a {c.mentions} entity" if c.mentions
        else f"the item that {c.field} names needs one"
        for c in field.evidence_when
    ]  # fmt: skip
    return f" when {', or '.join(rules)}" if rules else ""


def describe_checks(declaration: Declaration, type_id: str) -> list[str]:
    """One line per check `check_document` would run for this type, in order."""
    doc_type = declaration.document_type(type_id)
    lines: list[str] = []
    for section in doc_type.sections:
        if section.required:
            lines.append(f"{section.id}: required section")
        if section.item is None:
            continue
        if section.holds == "record":
            lines.append(f"{section.id}: exactly one item")
        if section.item.id_pattern is not None:
            lines.append(f"{section.id}: every item has an id like {section.item.id_pattern}")
        for field in section.item.fields:
            lines.extend(_field_lines(declaration, doc_type, section, field))
        if section.choice is not None:
            choice = section.choice
            lines.append(
                f"{section.id}: at most one item has {choice.field} {choice.chosen}; each item "
                f"with {choice.field} {choice.rejected} has {choice.reason}; Ratify needs one "
                f"{choice.chosen} and no item that is neither {choice.chosen} nor {choice.rejected}"
            )
        if section.settle is not None:
            settle = section.settle
            lines.append(
                f"{section.id}: each item with {settle.field} {settle.settled} has "
                f"{', '.join(settle.needs)}; Ratify needs no item with {settle.field} {settle.open}"
            )
    for target in doc_type.sections:
        for referrer in doc_type.sections:
            if referrer.item is None:
                continue
            for field in referrer.item.fields:
                if field.type == "ref" and field.covers and field.to == target.id:
                    name = f"{referrer.id}.{field.name}"
                    article = "an" if name[0] in "aeiou" else "a"
                    lines.append(f"{target.id}: every item is named by {article} {name}")
    lines.extend(describe_work_order_checks(doc_type))
    lines.extend(describe_dependency_checks(doc_type))
    lines.extend(describe_placement_checks(doc_type))
    lines.extend(describe_scenario_checks(doc_type))
    lines.extend(describe_integration_checks(doc_type))
    kinds = ", ".join(kind.id for kind in declaration.item_kinds)
    ratings = ", ".join(rating.id for rating in declaration.ratings)
    lines.append(f"review items: kind is one of {kinds}")
    lines.append(f"review items: rating is one of {ratings}")
    if declaration.finding_classes:
        classes = ", ".join(declaration.finding_classes)
        lines.append(f"review items: a {declaration.classed_kind} has a class, one of {classes}")
        lines.append(f"review items: only a {declaration.classed_kind} has a class")
    lines.append("review items: anchor to a declared section and item")
    for rule in declaration.forced_ratings:
        if rule.document_type == doc_type.id:
            lines.append(
                f"review items: a {rule.kind} in {rule.section} whose {rule.field} is "
                f"{rule.equals} is rated {rule.rating}"
            )
    return lines


def _field_lines(
    declaration: Declaration, doc_type: DocumentType, section: Section, field: Field
) -> list[str]:
    assert section.item is not None
    own = any(f is field for f in section.item.fields)  # False for a record sub-field
    lines = []
    if field.required:
        lines.append(f"{section.id}: {field.name} is required")
    if field.evidence is not None:
        # Current Architecture's `evidence` holds bare cites (`evidence.evidence_in`)
        cite = "a cite" if field.name == "evidence" else "an [evidence: …] cite"
        lines.append(f"{section.id}: {field.name} holds {cite}{_when(field)}")
    if field.type == "records":
        lines.append(
            f"{section.id}: {field.name} is a list of records; each {field.key} is unique "
            f"and like {RECORD_KEY.pattern}"
        )
        for sub in field.fields:
            named = sub.model_copy(update={"name": f"{field.name}.{sub.name}"})
            lines.extend(_field_lines(declaration, doc_type, section, named))
    if field.many and field.type != "records":
        lines.append(f"{section.id}: each {field.name} entry is one line")
    if field.type == "tag":
        lines.append(f"{section.id}: {field.name} is one of {', '.join(field.values)}")
    elif field.type == "mention":
        lines.append(f"{section.id}: {field.name} is a #mention")
    elif field.type == "shape":
        shapes = ", ".join(shape.id for shape in declaration.criterion_shapes)
        lines.append(
            f"{section.id}: {field.name} names a shape ({shapes}) and carries that shape's fields"
        )
        lines.append(f"{section.id}: each {field.name} value is one line")
    elif field.type == "block":
        lines.append(f"{section.id}: {field.name} names a block of the parent")
    elif field.type == "ref":
        assert field.to is not None
        ancestor, target, records = doc_type.ref_target(field.targets[0])
        if records is not None:  # design-review-loop §2a
            place = target if ancestor is None else " or ".join(
                _places(declaration, doc_type, field))  # fmt: skip
            lines.append(
                f"{section.id}: {field.name} names an operation of an item in {place}, as"
                f" <item id>.<the name of a record of {records}>"
            )
            if ancestor is None:
                lines.append(
                    f"{section.id}: each <item id>.<name> in a text names an operation of"
                    f" {target} that {field.name} holds"
                )
                lines.append(
                    f"{target}: each record of {records} is named by a {section.id}.{field.name},"
                    f" or has {_OUTSIDE_FLOWS}; each {_WRITES} value is one of {_PARTIES}"
                )
        elif ancestor is not None:
            places = _places(declaration, doc_type, field)
            lines.append(f"{section.id}: {field.name} names an item in {' or '.join(places)}")
            if field.covers:
                lines.append(
                    f"{section.id}: every item of {' and of '.join(places)} is named by "
                    f"{field.name}"
                )
            if field.covers_from is not None:
                lines.append(
                    f"{section.id}: {field.name} names each id that {field.covers_from} names, "
                    f"and each item of {' or of '.join(places)} that refers to one of them"
                    + (
                        f", except an id that {field.covers_except} names"
                        if field.covers_except is not None
                        else ""
                    )
                )
            if field.stem:
                lines.append(f"{section.id}: {field.name} shares the stem of the item's own id")
        else:
            lines.append(f"{section.id}: {field.name} names an item in {field.to}")
            dotted = section.item.id_pattern is not None and section.item.id_pattern.endswith(".N")
            marked = section.item.stem_field is not None
            if dotted and own and not field.many and (field.stem or not marked):
                lines.append(f"{section.id}: {field.name} shares the stem of the item's own id")
        if field.many:
            siblings = [s.name for s in _overlap_siblings(section, field)] if own else []
            if siblings:
                lines.append(
                    f"{section.id}: {field.name} repeats no id and never names {', '.join(siblings)}"
                )
            else:
                lines.append(f"{section.id}: {field.name} repeats no id")
    return lines
