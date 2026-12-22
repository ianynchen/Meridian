"""The path from an acceptance criterion to a work order (MERIDIAN-237).

Pure and code-only: it finds the criteria with no path and knows nothing of findings or gates.
Everything is found by shape. The scenario field is the `ref` field with `covers_from`; its
targets hold the requirements and their criteria (an item of a target with a `ref` to another
target is a criterion); the work orders that prove a scenario are the `proof` of the
work-order section whose `proof` targets the scenario section.

A criterion has a path through a component when the component has a ratified low-level TDD and
a ratified plan, and a work order of the plan proves a scenario of the TDD that names it.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.work_orders import refs, rows, with_ids, work_order_section
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocumentType, Field

_PROOF = "proof"


@dataclass(frozen=True)
class NoPath:
    criterion: str
    requirement: str
    realized_by: tuple[str, ...]  # components whose low-level TDD realizes the requirement
    unplanned: tuple[str, ...]  # those of `realized_by` with no ratified plan


def criteria_without_path(
    declaration: Declaration,
    ancestors: Mapping[str, StoredContent],
    parts: Sequence[ComponentDocs],
    proven: Collection[str],
) -> list[NoPath]:
    """Each acceptance criterion with no path to a work order, in the FRD's order. `proven`
    are the criteria that a system scenario proves. `[]` when the declaration has no scenario
    field with `covers_from`, or the criteria's document is not in `ancestors`."""
    found = _scenario_field(declaration)
    if found is None:
        return []
    low_type, scenarios_id, field = found
    criteria = _criteria(declaration, low_type, field, ancestors)
    assert field.covers_from is not None
    summary_id, _, realizes_field = field.covers_from.partition(".")
    realized = {
        part.component: {
            r
            for summary in rows(part.low_level or {}, summary_id)
            for r in refs(summary, realizes_field)
        }
        for part in parts
        if part.low_level is not None
    }
    named = {
        part.component: _named_by_proven(declaration, low_type, scenarios_id, field.name, part)
        for part in parts
    }
    gaps = []
    for criterion, requirement in criteria:
        if criterion in proven or any(criterion in n for n in named.values()):
            continue
        by = tuple(c for c, r in realized.items() if requirement in r)
        no_plan = {p.component for p in parts if p.plan is None}
        gaps.append(NoPath(criterion, requirement, by, tuple(c for c in by if c in no_plan)))
    return gaps


def _scenario_field(declaration: Declaration) -> tuple[DocumentType, str, Field] | None:
    """(type, section id, field) of the first `ref` field with `covers_from`."""
    for doc_type in declaration.document_types:
        for section in doc_type.sections:
            for field in section.item.fields if section.item else ():
                if field.type == "ref" and field.covers_from is not None:
                    return doc_type, section.id, field
    return None


def _criteria(
    declaration: Declaration,
    doc_type: DocumentType,
    field: Field,
    ancestors: Mapping[str, StoredContent],
) -> list[tuple[str, str]]:
    """(criterion, requirement) in document order: the items of a target of `field` that have a
    `ref` to another target of `field`."""
    targets = [(a, s) for t in field.targets for a, s, _ in [doc_type.ref_target(t)] if a]
    for type_id, section_id in targets:
        content = ancestors.get(type_id)
        item_decl = declaration.document_type(type_id).section(section_id).item
        if content is None or item_decl is None:
            continue
        own = declaration.document_type(type_id)
        for ref in (f for f in item_decl.fields if f.type == "ref"):
            if any((type_id, own.ref_target(t)[1]) in targets and own.ref_target(t)[1] != section_id for t in ref.targets):  # fmt: skip
                return [
                    (item_id, req)
                    for item_id, item in with_ids(content.structured.get(section_id, ())).items()
                    for req in refs(item, ref.name)
                ]
    return []


def _named_by_proven(
    declaration: Declaration,
    low_type: DocumentType,
    scenarios_id: str,
    field_name: str,
    part: ComponentDocs,
) -> set[str]:
    """What the scenarios that a work order of the part's plan proves name in `field_name`;
    empty when the part has no low-level TDD or no plan."""
    if part.low_level is None or part.plan is None:
        return set()
    target = f"{low_type.id}.{scenarios_id}"
    for doc_type in declaration.document_types:
        section = work_order_section(doc_type)
        proof = next((f for f in section.item.fields if f.name == _PROOF), None) if section and section.item else None  # fmt: skip
        if section is None or proof is None or target not in proof.targets:
            continue
        proofs = {p for order in with_ids(part.plan.get(section.id, ())).values() for p in refs(order, _PROOF)}  # fmt: skip
        return {
            ac
            for sid, scenario in with_ids(part.low_level.get(scenarios_id, ())).items()
            if sid in proofs
            for ac in refs(scenario, field_name)
        }
    return set()
