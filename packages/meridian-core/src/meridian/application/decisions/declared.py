"""The relation to another decision that a person declares with a decision."""

from uuid import UUID

from binnacle_core import DeclaredPartialReplacement

from meridian.application.decisions.model import BadPromotion
from meridian.application.ports import RelationKind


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
