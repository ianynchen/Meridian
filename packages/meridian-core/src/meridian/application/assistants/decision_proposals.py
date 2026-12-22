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
_SCOPE_LABELS = ("APPLIES TO", "RELATION", "PART")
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


_WAITING_LINE = re.compile(r"^[\s>#*_-]*WAITING[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE)
_WAITING_LABEL = re.compile(
    r"^[\s>#*_-]*(APPLIES TO|RELATION|PART)[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE
)
_ANY_LABEL = re.compile(r"^[\s>#*_-]*([A-Z][A-Z ]*?)[*_]*\s*:")  # an upper-case label of any name


def waiting_input(decisions: Sequence[Decision]) -> list[dict[str, str]]:
    """The `$waiting` entries: each decision's id, the title of its document, scenario and
    decision."""
    return [
        {
            "id": str(d.decision_id),
            "document": str(d.metadata.get("document", "")),
            "scenario": d.scenario,
            "decision": d.outcome,
        }
        for d in decisions
    ]


def split_waiting(text: str) -> tuple[str, str]:
    """(the text before the first line that starts with `WAITING:`, the text from it)."""
    at = 0
    for line in text.splitlines(keepends=True):
        if _WAITING_LINE.match(line):
            return text[:at], text[at:]
        at += len(line)
    return text, ""


def waiting_records(
    text: str,
) -> tuple[dict[UUID, RawProposal], list[tuple[str, str | None, str]]]:
    """One record per `WAITING: <id>` line, with the labels APPLIES TO, RELATION and PART (the
    first record of an id gives its text; a line with no label continues the field before
    it); problems as (code, id, message): `decisions-waiting`, and `decisions-waiting-twice`
    for an id with two records."""
    found: dict[UUID, RawProposal] = {}
    problems: list[tuple[str, str | None, str]] = []
    key: str | None = None  # the id of the record being read; None: a record to ignore
    fields: dict[str, str] = {}
    last: str | None = None

    def close() -> None:
        if key is not None and (uid := UUID(key)) not in found:
            found[uid] = RawProposal(*(fields.get(x) for x in _SCOPE_LABELS))

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _WAITING_LINE.match(line):
            close()
            given = m.group(1).strip().strip("`").strip()
            fields, last = {}, None
            try:
                uid = UUID(given)
            except ValueError:
                key = None
                problems.append(
                    ("decisions-waiting", given or None, f"`{given}` is not a decision id")
                    if given
                    else ("decisions-waiting", None, "a WAITING: line has no decision id")
                )
                continue
            key = str(uid)
            if uid in found:
                key = None
                problems.append(
                    ("decisions-waiting-twice", str(uid), f"{uid} has more than one record")
                )
        elif key is None:
            continue  # the lines of a record that is a problem already
        elif m := _WAITING_LABEL.match(line):
            last = m.group(1).upper()
            if last in fields:
                problems.append(("decisions-waiting", key, f"{key} has {last} twice"))
            fields.setdefault(last, m.group(2).strip())
        elif other := _ANY_LABEL.match(line):
            problems.append(
                (
                    "decisions-waiting",
                    key,
                    f"{key}: `{other.group(1)}` is not a label of a WAITING record",
                )
            )
        elif last is None:
            problems.append(("decisions-waiting", key, f"{key}: the line `{line}` has no label"))
        else:
            fields[last] = f"{fields[last]}\n{line}".strip()
    close()
    return found, problems
