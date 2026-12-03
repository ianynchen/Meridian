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
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from meridian.application.docmodel.work_orders import _refs, _with_ids
from meridian.domain.docmodel import Declaration, DocFinding, DocumentContent, DocumentType, Section

_PARTIES, _PROVIDER = "parties", "provider"

Edge = tuple[str, str]
#: The codes of this module. They refuse Ratify too: a save keeps a known failure (a TDD that
#: moves to v25 at an unrelated save), and the gate reads only the codes it is given.
DEPENDENCY_CODES: frozenset[str] = frozenset(
    {"provider-missing", "provider-not-party", "component-cycle"}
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


def _tdd_contracts(declaration: Declaration) -> Section | None:
    """The contracts section of the type that has one (the TDD)."""
    return next(
        (s for t in declaration.document_types if (s := _contracts_section(t)) is not None), None
    )


def _provider(item: Mapping[str, object]) -> str | None:
    value = item.get(_PROVIDER)
    return value if isinstance(value, str) and value.strip() else None


def providers(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs] = (),
) -> dict[str, str | None]:
    """Each contract of `tdd` -> the component that provides it, or None when not known."""
    section = _tdd_contracts(declaration)
    if section is None:
        return {}
    return {
        contract_id: _provider(item)
        for contract_id, item in _with_ids(tdd.get(section.id, ())).items()
    }


def component_edges(
    declaration: Declaration,
    tdd: Mapping[str, Sequence[object]],
    parts: Sequence[ComponentDocs] = (),
) -> set[Edge]:
    """An edge from each component party of a contract to its provider, when it is known."""
    section = _tdd_contracts(declaration)
    if section is None:
        return set()
    contracts = _with_ids(tdd.get(section.id, ()))
    return {
        (party, provider)
        for contract_id, provider in providers(declaration, tdd, parts).items()
        if provider is not None
        for party in _refs(contracts[contract_id], _PARTIES)
        if party != provider
    }


def find_cycles[T: Any](edges: Iterable[tuple[T, T]]) -> list[tuple[T, ...]]:
    """Each simple cycle once, rotated to start at its smallest member, sorted. A cycle is
    found only from its smallest member, which is why each comes once."""
    after: dict[T, set[T]] = {}
    for a, b in edges:
        after.setdefault(a, set()).add(b)
    cycles: list[tuple[T, ...]] = []
    for start in sorted(after):
        todo: list[tuple[T, ...]] = [(start,)]
        while todo:
            path = todo.pop()
            for nxt in after.get(path[-1], ()):
                if nxt == start:
                    cycles.append(path)
                elif nxt > start and nxt not in path:
                    todo.append((*path, nxt))
    return sorted(cycles)


def check_components(declaration: Declaration, content: DocumentContent) -> list[DocFinding]:
    """`provider-missing`, `provider-not-party` and `component-cycle`."""
    section = _contracts_section(declaration.document_type(content.document_type), _PROVIDER)
    if section is None:
        return []
    findings = []
    for contract_id, item in _with_ids(content.structured.get(section.id, ())).items():
        parties, provider = set(_refs(item, _PARTIES)), _provider(item)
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


def describe_dependency_checks(doc_type: DocumentType) -> list[str]:
    """One line for each check of this module, for a type whose contracts have a provider."""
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
