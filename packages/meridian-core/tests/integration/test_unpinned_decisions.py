"""The decisions in force that name no system and no module (MERIDIAN-234)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import uuid4

from binnacle_core import NewDecision, Ref
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.decisions.applies import Applies
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.ports import NewDomain, ScopeProposal


def unpinned(world: World) -> UnpinnedDecisions:
    return UnpinnedDecisions(
        world.store, world.meridian, DomainsService(world.meridian, world.store), world.catalog
    )


async def test_a_decision_with_no_subject_is_listed(world: World) -> None:
    did = await world.long_term("Free")
    rows = await unpinned(world).listing()
    assert [(r.decision_id, r.outcome, r.domain) for r in rows] == [(did, "Free", "architecture")]
    assert rows[0].proposal is None and rows[0].hints == () and rows[0].source == ""


async def test_only_the_decisions_in_force_with_no_system_or_module_are_listed(
    world: World,
) -> None:
    await world.long_term("Pinned", ("module", world.api.id))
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
    await world.record(1, None)  # short-term
    assert [r.outcome for r in await unpinned(world).listing()] == ["New"]


async def test_a_component_subject_is_a_hint(world: World) -> None:
    cid = str(uuid4())
    await world.long_term("Hinted", ("component", cid))  # type: ignore[arg-type]
    (row,) = await unpinned(world).listing()
    assert row.hints == (f"component:{cid}",)


async def test_the_source_is_the_global_id_of_an_ingested_decision(world: World) -> None:
    await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="Ingested",
            reasoning="r",
            source="meridian",
            refs=[Ref(role="subject", kind="component", identifier="x")],
            metadata={"global_id": "meridian:DEC-0016"},
        ),
        operator(),
    )
    (row,) = await unpinned(world).listing()
    assert row.source == "meridian:DEC-0016"


async def test_a_stored_proposal_gives_the_view_with_names(world: World) -> None:
    did = await world.long_term("Free")
    await world.meridian.put_decision_proposal(
        did,
        ScopeProposal(
            systems=(world.shop.id,),
            modules=(world.api.id,),
            domain="platform",
            reason="It is about the shop.",
        ),
    )
    (row,) = await unpinned(world).listing()
    view = row.proposal
    assert view is not None
    assert [(e.kind, e.name) for e in view.applies] == [("system", "Shop"), ("module", "Api")]
    assert (view.domain, view.proposed_domain, view.domain_open) == ("platform", None, False)
    assert view.reason == "It is about the shop."


async def test_a_proposal_that_found_nothing_has_no_entries(world: World) -> None:
    did = await world.long_term("Free")
    await world.meridian.put_decision_proposal(did, ScopeProposal((), (), reason="None fits."))
    (row,) = await unpinned(world).listing()
    assert row.proposal is not None and row.proposal.applies == ()
    assert row.proposal.domain == "architecture"


async def test_a_proposal_whose_domain_is_still_open_shows_the_name_and_is_open(
    world: World,
) -> None:
    did = await world.long_term("Free")
    await world.meridian.put_decision_proposal(
        did, ScopeProposal((), (), domain="billing", reason="Money.")
    )
    await DomainsService(world.meridian, world.store).propose(NewDomain("billing", "M", "w"), did)
    (row,) = await unpinned(world).listing()
    assert row.proposal is not None
    assert (row.proposal.proposed_domain, row.proposal.domain_open) == ("billing", True)


async def test_a_proposal_whose_domain_is_settled_shows_the_settled_name(world: World) -> None:
    domains = DomainsService(world.meridian, world.store)
    did = await world.long_term("Free")
    await world.meridian.put_decision_proposal(
        did, ScopeProposal((), (), domain="billing", reason="Money.")
    )
    await domains.propose(NewDomain("billing", "M", "w"), did)
    (pending,) = await domains.proposals()
    await domains.use_existing(pending.row.id, "platform", operator())
    (row,) = await unpinned(world).listing()
    assert row.proposal is not None
    assert (row.proposal.domain, row.proposal.domain_open) == ("platform", False)


async def test_a_decision_for_everything_is_not_in_not_pinned(world: World) -> None:
    did = await world.long_term("Imported", ("component", "c1"))  # type: ignore[arg-type]
    changer = ScopeChanger(world.store, world.catalog)
    made = await changer.change(did, Applies(everything=True), operator())
    assert await unpinned(world).listing() == []
    [now] = await world.store.get_many([made])
    assert ("component", "c1") in {(r.kind, r.identifier) for r in now.refs}


async def test_a_reader_is_not_a_hint(world: World) -> None:
    await world.long_term("Read by code", ("work", "code"))  # type: ignore[arg-type]
    (row,) = await unpinned(world).listing()
    assert row.hints == ()
