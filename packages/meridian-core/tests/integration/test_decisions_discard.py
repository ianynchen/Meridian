"""Discard a promoted decision: one Binnacle `retire` call (MERIDIAN-238)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import uuid4

import pytest
from binnacle_core import NewDecision
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.model import BadPromotion, NotInForce
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.domains.model import ProposalView
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.ports import NewDomain


def discarder(world: World) -> Discarder:
    return Discarder(world.store)


async def test_discard_takes_the_decision_out_of_force(world: World) -> None:
    pinned = await world.long_term("Pinned", ("module", world.api.id))
    free = await world.long_term("Free")
    domains = DomainsService(world.meridian, world.store)
    unpinned = UnpinnedDecisions(world.store, world.meridian, domains, world.catalog)
    promoted = PromotedDecisions(world.store, world.catalog)
    assert [r.decision_id for r in await unpinned.listing()] == [free]
    assert {r.decision_id for r in await promoted.listing()} == {free, pinned}

    async def to_runs() -> set[object]:
        """What a run can read: the relation targets and the context of a prompt."""
        targets = await world.sweep.promoted_for([world.api.id])
        return {d.decision_id for d in [*targets, *(await world.sweep.context())[0]]}

    assert await to_runs() == {free, pinned}
    await discarder(world).discard(free, "Not a decision.", operator())
    await discarder(world).discard(pinned, "Not a decision.", operator())
    for did in (free, pinned):
        assert (await world.store.get_many([did]))[0].status == "retired"
    assert [r.decision_id for r in await unpinned.listing()] == []
    assert await promoted.listing() == []
    assert await to_runs() == set()


async def test_blank_reason_is_refused_and_changes_nothing(world: World) -> None:
    did = await world.long_term("Free")
    with pytest.raises(BadPromotion, match="Give a reason."):
        await discarder(world).discard(did, "   ", operator())
    assert (await world.store.get_many([did]))[0].status == "current"


async def test_unknown_decision(world: World) -> None:
    with pytest.raises(LookupError):
        await discarder(world).discard(uuid4(), "r", operator())


async def test_a_replaced_decision_is_refused(world: World) -> None:
    old = await world.long_term("Old")
    await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="New",
            reasoning="r",
            source="t",
            supersedes=[old],
        ),
        operator(),
    )
    with pytest.raises(NotInForce):
        await discarder(world).discard(old, "r", operator())


async def test_a_waiting_decision_is_refused(world: World) -> None:
    did = await world.record(1, None)
    with pytest.raises(NotInForce):
        await discarder(world).discard(did, "r", operator())


async def test_a_second_discard_is_refused(world: World) -> None:
    did = await world.long_term("Free")
    await discarder(world).discard(did, "r", operator())
    with pytest.raises(NotInForce):
        await discarder(world).discard(did, "r", operator())


async def test_a_domain_proposal_goes_with_its_discarded_decisions(world: World) -> None:
    """A discard leaves no open domain proposal that nobody can settle (the list and its count)."""
    gone = await world.long_term("Gone")
    kept = await world.long_term("Kept")
    domains = DomainsService(world.meridian, world.store)
    await domains.propose(NewDomain("privacy", "Personal data", "no fit"), gone)
    await domains.propose(NewDomain("billing", "Money", "no fit"), gone)  # keeps its first
    await domains.propose(NewDomain("billing", "Money", "no fit"), kept)
    await domains.propose(NewDomain("privacy", "Personal data", "no fit"), late := uuid4())

    def shown(views: list[ProposalView]) -> dict[str, list[object]]:
        return {v.row.name: [p.decision_id for p in v.decisions] for v in views}

    assert shown(await domains.proposals()) == {"privacy": [gone], "billing": [kept]}
    await discarder(world).discard(gone, "Not a decision.", operator())
    # `late` is not recorded yet, so the proposal stays for it; the discarded one is not named
    assert shown(await domains.proposals()) == {"privacy": [], "billing": [kept]}
    await discarder(world).discard(kept, "Not a decision.", operator())
    assert shown(await domains.proposals()) == {"privacy": []}
    assert late  # the proposal of a decision that is not recorded yet stays
