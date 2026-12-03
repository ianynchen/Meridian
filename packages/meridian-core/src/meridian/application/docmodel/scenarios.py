"""The check of what a scenario needs (MERIDIAN-118, owner decision 2026-12-01).

A component design tests this component alone, or with the components that it calls. A
test that needs a component which calls this one (a user's action in the web, for a
converter) is a system test: it cannot pass when this component is built, so no work
order of its plan can prove it.

- `scenario-system-test`: a scenario's `needs` names a component that this component does
  not call. This component calls a component when a step of one of its flows calls an
  operation of a contract that has that component as its `provider`; for a contract with no
  `provider` (a TDD written before v25), as a party.

A scenario section is found by its shape, as a flow section is: its item has the ref field
`needs`.
"""

from collections.abc import Mapping, Sequence

from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType

_NEEDS, _STEPS, _CALLS, _PARTIES = "needs", "steps", "calls", "parties"
_PROVIDER = "provider"


def _needs_sections(doc_type: DocumentType) -> list[str]:
    return [
        s.id
        for s in doc_type.sections
        if s.item is not None and any(f.name == _NEEDS and f.type == "ref" for f in s.item.fields)
    ]


def describe_scenario_checks(doc_type: DocumentType) -> list[str]:
    """One line for the check of this module, for a type whose scenarios have `needs`."""
    return [
        f"{section}: each {_NEEDS} entry is a component that this component calls: a step of a"
        f" flow calls an operation of a contract that has it as {_PROVIDER} (with no"
        f" {_PROVIDER}, in {_PARTIES}). A test that needs"
        " another component is a system test and does not belong in this document"
        for section in _needs_sections(doc_type)
    ]


def check_scenario_needs(
    declaration: Declaration, content: DocumentContent, ancestors: Mapping[str, StoredContent]
) -> list[DocFinding]:
    """`scenario-system-test`. `[]` when `ancestors` lacks the parent."""
    doc_type = declaration.document_type(content.document_type)
    sections = _needs_sections(doc_type)
    if not sections or doc_type.parent is None or doc_type.parent not in ancestors:
        return []
    parent = ancestors[doc_type.parent].structured
    # The contracts whose operations a step of this document calls: `<contract id>.<name>`.
    called = {
        call.partition(".")[0]
        for items in content.structured.values()
        for item in items
        if isinstance(item, Mapping)
        for step in _rows(item, _STEPS)
        for call in _strings(step.get(_CALLS))
    }
    callees = {
        party
        for items in parent.values()
        for item in items
        if item.get("id") in called
        for party in _callees(item)
    }
    findings = []
    for section in sections:
        for index, item in enumerate(content.structured.get(section, ()), start=1):
            if not isinstance(item, Mapping):
                continue
            label = item.get("id") if isinstance(item.get("id"), str) else f"#{index}"
            findings += [
                DocFinding(
                    code="scenario-system-test", section=section, item=str(label), field=_NEEDS,
                    message=f"{label} needs {component}, which this component does not call"
                    " (no step of a flow calls an operation of a contract that it provides). When this"
                    f" component does call {component}, a flow step lacks its `calls`: say so"
                    " in a finding, and keep the scenario. Else the test is a system test: no"
                    " work order of this component can prove it. Keep here the part that this"
                    " component proves alone, and raise the system test as an advisory finding"
                    " on the parent's key flow with parent_item",
                )
                for component in _strings(item.get(_NEEDS))
                if component not in callees
            ]  # fmt: skip
    return findings


def _callees(contract: Mapping[str, object]) -> list[str]:
    """The component that a caller of `contract` calls: its `provider`, else its `parties`."""
    provider = contract.get(_PROVIDER)
    if isinstance(provider, str) and provider.strip():
        return [provider]
    return _strings(contract.get(_PARTIES))


def _strings(value: object) -> list[str]:
    values = [value] if isinstance(value, str) else value
    return [v for v in values if isinstance(v, str)] if isinstance(values, Sequence) else []


def _rows(item: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    rows = item.get(name)
    if not isinstance(rows, Sequence) or isinstance(rows, str):
        return []
    return [row for row in rows if isinstance(row, Mapping)]
