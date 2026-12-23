"""The decisions that wait for a person, and the targets of a relation (MERIDIAN-231)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle, NewDecision, Ref
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import Design, design, service  # noqa: F401 (fixtures)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import WaitingDecision
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.domains.service import DomainsService
from meridian.application.identity import agent, operator
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import ModuleRow, NewDomain, ScopeProposal, SystemRow
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, copy_in, decision_id
from meridian.application.systems.service import SystemsService

RUN = uuid4()


def item(n: int) -> SweepItem:
    return SweepItem(f"OPT-{n}", f"blk-{n}", {"name": f"OPT-{n}"}, ())


def awaiting_design(store: Binnacle, meridian_store: MeridianStore) -> AwaitingDesign:
    return AwaitingDesign(DocumentReads(meridian_store), store, meridian_store)


@dataclass
class World:
    design: Design
    sweep: DecisionSweep
    waiting: WaitingDecisions
    catalog: ScopeCatalog
    store: Binnacle
    meridian: MeridianStore
    shop: SystemRow
    api: ModuleRow
    store_module: ModuleRow

    async def record(
        self,
        n: int,
        proposal: ScopeProposal | None,
        *,
        document: UUID | None = None,
        **draft: object,
    ) -> UUID:
        it = item(n)
        doc = document or self.design.tdd
        d = Draft(it.item_id, f"ctx {n}", f"out {n}", "why", (), "cons", proposal=proposal, **draft)
        await self.sweep.record(
            document_id=doc, title="The TDD", run_id=RUN, items=[it], drafts=[d]
        )
        return decision_id(doc, it)

    async def long_term(self, outcome: str, *subjects: tuple[str, UUID | str]) -> UUID:
        refs = [Ref(role="subject", kind=k, identifier=str(i)) for k, i in subjects]
        made = await self.store.record_long_term(
            NewDecision(
                domain="architecture",
                scenario="s",
                outcome=outcome,
                reasoning="r",
                source="t",
                refs=refs,
            ),
            operator(),
        )
        return made.decision_id


@pytest.fixture
async def world(
    store: Binnacle,
    meridian_store: MeridianStore,
    systems: SystemsService,
    scopes: DocumentScopes,
    design: Design,
) -> World:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    await store.add_domain("platform", "Platform decisions", operator())
    shop = await systems.create_system("Shop", None)
    repo = await meridian_store.add_repo("git@h:o/shop.git", "main", None, "shop")
    api = await meridian_store.insert_module(repo.id, "Api", "api", "library")
    store_module = await meridian_store.insert_module(repo.id, "Store", "st", "library")
    domains = DomainsService(meridian_store, store)
    sweep = DecisionSweep(store, domains, meridian_store)
    catalog = ScopeCatalog(systems)
    waiting = WaitingDecisions(
        store,
        sweep,
        meridian_store,
        domains,
        scopes,
        catalog,
        awaiting_design(store, meridian_store),
    )
    return World(design, sweep, waiting, catalog, store, meridian_store, shop, api, store_module)


async def one(world: World, did: UUID) -> WaitingDecision:
    return next(w for w in await world.waiting.listing() if w.decision_id == did)


async def test_a_waiting_decision_shows_its_proposal_with_names_and_target(world: World) -> None:
    target = await world.long_term("Old rule", ("module", world.api.id))
    did = await world.record(
        1,
        ScopeProposal(
            systems=(world.shop.id,),
            modules=(world.api.id, world.store_module.id),
            relation="partially_replaces",
            target=target,
            part="the cache",
        ),
    )
    got = await one(world, did)
    assert (got.item, got.outcome, got.scenario) == ("OPT-1", "out 1", "ctx 1")
    assert got.document_id == world.design.tdd and got.document == "The TDD"
    assert (got.domain, got.proposed_domain, got.domain_open) == ("architecture", None, False)
    p = got.proposal
    assert p is not None and (p.relation, p.part) == ("partially_replaces", "the cache")
    assert [(e.kind, e.name) for e in p.applies] == [
        ("system", "Shop"),
        ("module", "Api"),
        ("module", "Store"),
    ]
    assert p.target is not None
    assert (p.target.decision_id, p.target.outcome, p.target.domain) == (
        target,
        "Old rule",
        "architecture",
    )
    assert [e.name for e in p.target.applies] == ["Api"]


async def test_a_decision_with_no_proposal_row_has_no_proposal(world: World) -> None:
    did = await world.record(1, None)
    assert (await one(world, did)).proposal is None


async def test_a_module_that_is_gone_is_left_out_of_the_proposal(world: World) -> None:
    did = await world.record(
        1, ScopeProposal(systems=(world.shop.id,), modules=(world.api.id, world.store_module.id))
    )
    await world.meridian.retire_module(world.api.id)
    p = (await one(world, did)).proposal
    assert p is not None and [e.name for e in p.applies] == ["Shop", "Store"]


async def test_the_list_is_oldest_request_first(world: World) -> None:
    first = await world.record(1, None)
    second = await world.record(2, None)
    assert [w.decision_id for w in await world.waiting.listing()] == [first, second]


async def test_a_decision_with_no_document_reference_is_absent(world: World) -> None:
    did = uuid4()
    await world.store.record(
        NewDecision(
            decision_id=did,
            domain="architecture",
            scenario="s",
            outcome="o",
            reasoning="r",
            source="t",
        ),
        agent(),
    )
    await world.store.recommend(did, agent(), reason="x")
    assert await world.waiting.listing() == []


async def test_a_promoted_or_declined_decision_is_absent(world: World) -> None:
    kept = await world.record(1, None)
    promoted = await world.record(2, None)
    declined = await world.record(3, None)
    source = (await world.store.get_many([promoted]))[0]
    await world.store.promote_refined([promoted], copy_in(source, "architecture"), operator())
    await world.sweep.decline(declined, operator(), "no")
    assert [w.decision_id for w in await world.waiting.listing()] == [kept]


async def test_domain_open_while_its_domain_proposal_is_open(world: World) -> None:
    did = await world.record(
        1, None, domain="architecture", new_domain=NewDomain("billing", "Money", "why")
    )
    got = await one(world, did)
    assert (got.proposed_domain, got.domain_open) == ("billing", True)


async def test_targets_are_the_promoted_decisions_of_the_document_scope_and_the_unpinned(
    world: World,
) -> None:
    mine = await world.long_term("mine", ("module", world.api.id))
    unpinned = await world.long_term("unpinned")
    await world.long_term("other", ("module", uuid4()))
    did = await world.record(1, None)
    got = await world.waiting.targets(did)
    assert sorted(t.decision_id for t in got) == sorted([mine, unpinned])


async def test_targets_of_a_document_with_no_scope_are_the_unpinned(
    world: World, meridian_store: MeridianStore
) -> None:
    prd = next(d.id for d in await meridian_store.list_documents() if d.doc_type == "prd")
    await world.long_term("mine", ("module", world.api.id))
    unpinned = await world.long_term("unpinned")
    did = await world.record(1, None, document=prd)
    assert [t.decision_id for t in await world.waiting.targets(did)] == [unpinned]


async def test_targets_include_the_decisions_of_the_proposal_scope(
    world: World, meridian_store: MeridianStore
) -> None:
    """The document's scope can resolve to less than the proposal names (its names changed
    since the sweep): the form must still offer what the proposal relates to."""
    prd = next(d.id for d in await meridian_store.list_documents() if d.doc_type == "prd")
    mine = await world.long_term("mine", ("module", world.api.id))
    await world.long_term("other", ("module", uuid4()))
    proposal = ScopeProposal(systems=(), modules=(world.api.id,), relation="replaces", target=mine)
    did = await world.record(1, proposal, document=prd)
    assert [t.decision_id for t in await world.waiting.targets(did)] == [mine]


async def test_targets_of_an_unknown_decision(world: World) -> None:
    with pytest.raises(LookupError):
        await world.waiting.targets(uuid4())


async def planned_web(
    world: World, systems: SystemsService, service: AuthoringService
) -> ModuleRow:
    """The TDD plans module Web (Api and Store are registered): it is `proposed`."""
    await PlacementStep(service, systems).try_now(world.design.tdd)
    web = next(m for m in await world.meridian.plan_rows() if m.name == "Web")
    assert web.state == "proposed"
    return web


async def test_a_proposed_module_is_listed_as_unconfirmed_until_it_is_confirmed(
    world: World, systems: SystemsService, service: AuthoringService
) -> None:
    web = await planned_web(world, systems, service)
    did = await world.record(1, ScopeProposal(systems=(), modules=(world.api.id, web.id)))
    p = (await one(world, did)).proposal
    assert p is not None
    assert [(e.name, e.confirmed) for e in p.applies] == [("Api", True), ("Web", False)]
    assert web.id not in {e.id for e in await world.catalog.all()}
    await systems.confirm_module(web.id)
    p = (await one(world, did)).proposal
    assert p is not None
    assert [(e.name, e.confirmed) for e in p.applies] == [("Api", True), ("Web", True)]
    assert web.id in {e.id for e in await world.catalog.all()}


async def test_a_relation_target_shows_the_readers(world: World) -> None:
    both = await world.long_term("both")
    one = await world.long_term("one", ("work", "code"))
    did = await world.record(1, None)
    got = {t.decision_id: t.readers for t in await world.waiting.targets(did)}
    assert got == {both: ("design", "code"), one: ("code",)}
