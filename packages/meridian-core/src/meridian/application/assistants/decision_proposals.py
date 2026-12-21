"""The three labels that a decisions record may carry (MERIDIAN-231): APPLIES TO, RELATION and
PART. `resolve` checks the raw text of a record against the document's scope and the promoted
decisions that were offered, and gives the `ScopeProposal` or the problems. Pure functions."""

import re
from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from meridian.application.decisions.scopes import DocumentScope
from meridian.application.ports import RelationKind, ScopeProposal

_RELATION = re.compile(r"(new|replaces|partially replaces|supplements)(?:\s+(\S+))?", re.IGNORECASE)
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
    kind: RelationKind = "new"
    target: UUID | None = None
    part = raw.part.strip() if raw.part else None
    match = _RELATION.fullmatch(_bare(raw.relation or ""))
    word = _KINDS[" ".join(match.group(1).lower().split())] if match else None
    given = match.group(2) if match else None
    try:
        target = UUID(given) if given else None
    except ValueError:
        word = None  # the id is no UUID: the whole value is not a form of RELATION
    if word is None or (word == "new") != (given is None):
        problems.append(("decisions-relation", _RELATION_MISSING))
    elif target is not None and target not in targets:
        problems.append(
            (
                "decisions-relation",
                f"RELATION names `{target}`, which is not one of the promoted decisions given",
            )
        )
    elif word == "partially_replaces" and not part:
        problems.append(
            (
                "decisions-relation",
                (
                    "RELATION `partially replaces` needs PART:"
                    " the part of the earlier decision that is replaced"
                ),
            )
        )
    elif word != "partially_replaces" and part:
        problems.append(("decisions-relation", "PART is only for `partially replaces`"))
    else:
        assert word is not None
        kind = word
    if problems or isinstance(where, str):
        return problems
    return ScopeProposal(where.systems, where.modules, kind, target, part)
