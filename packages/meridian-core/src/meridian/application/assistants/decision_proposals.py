"""The three labels that a decisions record may carry (MERIDIAN-231): APPLIES TO, RELATION and
PART. `resolve` checks the raw text of a record against the document's scope and the promoted
decisions that were offered, and gives the `ScopeProposal` or the problems. Pure functions."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from binnacle_core import Decision

from meridian.application.decisions.scopes import DocumentScope
from meridian.application.ports import RelationKind, ScopeProposal

_RELATION = re.compile(
    r"(new|replaces|partially\s+replaces|supplements)(?:\s+(\S+))?", re.IGNORECASE
)
_KINDS: dict[str, RelationKind] = {
    "new": "new",
    "replaces": "replaces",
    "partially replaces": "partially_replaces",
    "supplements": "supplements",
}
_RELATION_MISSING = (
    "RELATION is missing; write `new`, `replaces <id>`, `partially replaces <id>`"
    " or `supplements <id>`"
)


@dataclass(frozen=True)
class RawProposal:
    """The text after each label of one record; None: the label is not in the record."""

    applies: str | None
    relation: str | None
    part: str | None


def _bare(value: str) -> str:
    return value.replace("`", "").strip()


def _applies(text: str | None, scope: DocumentScope) -> ScopeProposal | str:
    names = [m.name for m in scope.modules]
    offer = ", ".join(names)
    offered = (
        f"`system` or one or more of: {offer}"
        if scope.system and names
        else "`system`"
        if scope.system
        else f"one or more of: {offer}"
    )
    if not text or not _bare(text):
        return f"APPLIES TO is missing; write {offered}"
    systems: list[UUID] = []
    modules: list[UUID] = []
    for word in (_bare(w) for w in text.split(",")):
        if scope.system and word.casefold() == "system":
            systems.append(scope.system.id)
        elif found := next(
            (m for m in scope.modules if m.name.casefold() == word.casefold()), None
        ):
            modules.append(found.id)
        else:
            return f"APPLIES TO `{word}` is not offered; write {offered}"
    return ScopeProposal(tuple(dict.fromkeys(systems)), tuple(dict.fromkeys(modules)))


def _relation(
    text: str | None, part: str | None, targets: Collection[UUID]
) -> tuple[RelationKind, UUID | None] | str:
    """The kind and target of RELATION, or the message of its problem."""
    match = _RELATION.fullmatch(_bare(text or ""))
    if match is None:
        return _RELATION_MISSING
    word, given = " ".join(match.group(1).lower().split()), match.group(2)
    kind = _KINDS[word]
    if (kind == "new") != (given is None):
        return _RELATION_MISSING
    target: UUID | None = None
    if given is not None:
        try:
            target = UUID(given)
        except ValueError:
            target = None
        if target is None or target not in targets:
            return f"RELATION names `{given}`, which is not one of the promoted decisions given"
    if kind == "partially_replaces" and not part:
        return (
            "RELATION `partially replaces` needs PART:"
            " the part of the earlier decision that is replaced"
        )
    if kind != "partially_replaces" and part:
        return "PART is only for `partially replaces`"
    return kind, target


def resolve(
    raw: RawProposal, scope: DocumentScope | None, targets: Collection[UUID]
) -> ScopeProposal | list[tuple[str, str]] | None:
    """The proposal, or the problems as (code, message). Codes: `decisions-applies`,
    `decisions-relation`. With no scope (the document offers none) a record that has no label
    gives None, and one that has a label is a problem."""
    if scope is None:
        if raw == RawProposal(None, None, None):
            return None
        return [
            (
                "decisions-applies",
                "this document has no scope; remove APPLIES TO, RELATION and PART",
            )
        ]
    problems: list[tuple[str, str]] = []
    where = _applies(raw.applies, scope)
    if isinstance(where, str):
        problems.append(("decisions-applies", where))
    part = raw.part.strip() if raw.part else None
    how = _relation(raw.relation, part, targets)
    if isinstance(how, str):
        problems.append(("decisions-relation", how))
    if problems:
        return problems
    assert not isinstance(where, str) and not isinstance(how, str)
    return ScopeProposal(where.systems, where.modules, how[0], how[1], part)


def scope_input(scope: DocumentScope | None) -> dict[str, object] | None:
    """The `$scope` value of the decisions prompt."""
    if scope is None:
        return None
    return {
        "system": scope.system.name if scope.system else None,
        "modules": [m.name for m in scope.modules],
    }


def promoted_input(promoted: Sequence[Decision], scope: DocumentScope | None) -> list[object]:
    """The `$promoted` entries: each decision's id, outcome and the names of its subjects that
    the document's own scope holds (other subject ids are left out)."""
    names: dict[str, str] = {}
    if scope is not None:
        names = {str(m.id): m.name for m in scope.modules}
        if scope.system:
            names[str(scope.system.id)] = scope.system.name
    return [
        {
            "id": str(d.decision_id),
            "decision": d.outcome,
            "applies_to": [
                names[r.identifier] for r in d.refs if r.role == "subject" and r.identifier in names
            ],
        }
        for d in promoted
    ]


def target_ids(promoted: Sequence[Decision]) -> set[UUID]:
    """The ids that RELATION may name."""
    return {d.decision_id for d in promoted}
