"""The read of a decision in force and the write of a new decision, with or without a relation to
that one, with their refusals in our words."""

from uuid import UUID

from binnacle_core import Actor, Binnacle, Decision, InvalidTransition, NewDecision, UnknownDomain

from meridian.application.decisions.model import BadPromotion, NotInForce


async def in_force(binnacle: Binnacle, decision_id: UUID) -> Decision:
    """The promoted decision. LookupError, NotInForce."""
    found = await binnacle.get_many([decision_id])
    if not found:
        raise LookupError(f"No decision {decision_id}")
    if (found[0].tier, found[0].status) != ("long_term", "current"):
        raise NotInForce(decision_id)
    return found[0]


async def record(binnacle: Binnacle, new: NewDecision, actor: Actor) -> UUID:
    """Records `new` as a long-term decision; its id. BadPromotion: the domain is not registered."""
    try:
        return (await binnacle.record_long_term(new, actor)).decision_id
    except UnknownDomain as e:
        raise BadPromotion("The domain is not registered.") from e


async def succeed(binnacle: Binnacle, old: UUID, new: NewDecision, actor: Actor) -> UUID:
    """Records `new`, which names its relation to `old`, in one transaction; its id. BadPromotion,
    and NotInForce when another act took `old` out of force since it was read."""
    try:
        return await record(binnacle, new, actor)
    except InvalidTransition as e:
        raise NotInForce(old) from e
