"""What a person declares with a decision: what it applies to, and its relation to another one."""

from collections.abc import Sequence
from uuid import UUID

from binnacle_core import DeclaredPartialReplacement, Ref

from meridian.application.decisions.model import BadPromotion
from meridian.application.ports import RelationKind
from meridian.application.subjects import MODULE_KIND, SYSTEM_KIND


def subject_refs(systems: Sequence[UUID], modules: Sequence[UUID]) -> list[Ref]:
    return [
        *(Ref(role="subject", kind=SYSTEM_KIND, identifier=str(i)) for i in systems),
        *(Ref(role="subject", kind=MODULE_KIND, identifier=str(i)) for i in modules),
    ]


def require_part(relation: RelationKind, part: str | None) -> None:
    """BadPromotion: a partial replacement with no part, or a part with another relation."""
    if relation == "partially_replaces" and not part:
        raise BadPromotion("Name the part that this decision replaces.")
    if relation != "partially_replaces" and part is not None:
        raise BadPromotion("Only a partial replacement has a part.")


def relation_links(relation: RelationKind, target: UUID, part: str | None) -> dict[str, object]:
    """The fields of a `NewDecision` that link it to `target`."""
    match relation:
        case "replaces":
            return {"supersedes": [target]}
        case "supplements":
            return {"supplements": [target]}
        case "partially_replaces":
            link = DeclaredPartialReplacement(target=target, part=part or "")
            return {"partially_supersedes": [link]}
        case "new":
            return {}
