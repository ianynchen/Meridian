"""The inputs of the decisions prompt: the document's scope, the promoted decisions and the ids
that RELATION may name (MERIDIAN-231)."""

from collections.abc import Sequence
from uuid import UUID

from binnacle_core import Decision

from meridian.application.decisions.scopes import DocumentScope
from meridian.application.subjects import EVERYTHING_KIND, is_everything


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
    the document's own scope holds (other subject ids are left out), or `everything`."""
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
                EVERYTHING_KIND if is_everything(r) else names[r.identifier]
                for r in d.refs
                if is_everything(r) or (r.role == "subject" and r.identifier in names)
            ],
        }
        for d in promoted
    ]


def target_ids(promoted: Sequence[Decision]) -> set[UUID]:
    """The ids that RELATION may name."""
    return {d.decision_id for d in promoted}
