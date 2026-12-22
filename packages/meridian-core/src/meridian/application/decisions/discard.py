"""Take a promoted decision out of force with no successor: one Binnacle `retire` call
(MERIDIAN-238)."""

from uuid import UUID

from binnacle_core import Actor, Binnacle, DecisionNotFound, InvalidTransition

from meridian.application.decisions.model import BadPromotion, NotInForce


class Discarder:
    def __init__(self, binnacle: Binnacle) -> None:
        self._binnacle = binnacle

    async def discard(self, decision_id: UUID, reason: str, actor: Actor) -> None:
        """LookupError, NotInForce, BadPromotion (blank reason; nothing is called then)."""
        if not reason.strip():
            raise BadPromotion("Give a reason.")
        try:
            await self._binnacle.retire(decision_id, actor, reason.strip())
        except DecisionNotFound as e:
            raise LookupError(f"No decision {decision_id}") from e
        except InvalidTransition as e:
            raise NotInForce(decision_id) from e
