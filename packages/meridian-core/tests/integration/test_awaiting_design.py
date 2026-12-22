"""A decision of a PRD or an FRD waits for a design until the TDD below is ratified
(MERIDIAN-233, Task 3)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle
from test_document_scopes import systems  # noqa: F401 (fixture)
from test_frd import prd as make_prd
from test_prd_frd_decisions import sweep  # noqa: F401 (fixture)

# ruff: noqa: F811 (a test names the fixture that it imports)
from test_tdd_ratify import chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import BadPromotion, Promotion
from meridian.application.decisions.promotion import Promoter
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.ports import ScopeProposal
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, decision_id
from meridian.application.systems.service import SystemsService

RUN = uuid4()


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
def awaiting(store: Binnacle, meridian_store: MeridianStore) -> AwaitingDesign:
    return AwaitingDesign(DocumentReads(meridian_store), store, meridian_store)


async def record(
    sweep: DecisionSweep, document: UUID, n: int, proposal: ScopeProposal | None = None
) -> UUID:
    it = SweepItem(f"PD-{n}", f"blk-{n}", {"name": f"PD-{n}"}, ())
    d = Draft(it.item_id, f"ctx {n}", f"out {n}", "why", (), "cons", proposal=proposal)
    await sweep.record(document_id=document, title="Doc", run_id=RUN, items=[it], drafts=[d])
    return decision_id(document, it)


async def test_design_of_follows_the_tree_to_a_ratified_tdd(
    service: AuthoringService, meridian_store: MeridianStore, awaiting: AwaitingDesign
):
    prd, frd, tdd = await chain(service, meridian_store)
    assert await awaiting.design_of(prd) is None  # the TDD is a draft
    assert await awaiting.design_of(frd) is None
    await complete_tdd(service, meridian_store, tdd)
    await ratify(service, meridian_store, tdd)
    assert await awaiting.design_of(frd) == tdd
    assert await awaiting.design_of(prd) == tdd
    assert await awaiting.design_of(tdd) is None  # a document of the design stream


async def test_design_of_a_prd_with_no_frd_is_none(
    service: AuthoringService, awaiting: AwaitingDesign
):
    assert await awaiting.design_of(await make_prd(service)) is None


async def test_waits_until_the_tdd_is_ratified(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    awaiting: AwaitingDesign,
):
    prd, _frd, tdd = await chain(service, meridian_store)
    from_prd = await record(sweep, prd, 1)
    from_tdd = await record(sweep, tdd, 2)
    got = {d.decision_id: d for d in await store.get_many([from_prd, from_tdd])}
    assert await awaiting.waits(got[from_prd])
    assert not await awaiting.waits(got[from_tdd])  # no proposal, but a TDD decision
    await complete_tdd(service, meridian_store, tdd)
    await ratify(service, meridian_store, tdd)
    assert not await awaiting.waits(got[from_prd])


async def test_a_decision_with_a_proposal_does_not_wait(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    awaiting: AwaitingDesign,
):
    prd, _, _ = await chain(service, meridian_store)
    did = await record(sweep, prd, 1, ScopeProposal(systems=(uuid4(),), modules=(), relation="new"))
    assert not await awaiting.waits((await store.get_many([did]))[0])


async def test_waiting_for_takes_the_prd_and_frd_decisions_without_a_proposal(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    awaiting: AwaitingDesign,
):
    prd, frd, tdd = await chain(service, meridian_store)
    first = await record(sweep, prd, 1)
    second = await record(sweep, frd, 2)
    await record(sweep, frd, 3, ScopeProposal(systems=(uuid4(),), modules=(), relation="new"))
    from_tdd = await record(sweep, tdd, 4)
    declined = await record(sweep, prd, 5)
    await sweep.decline(declined, operator(), "No.")
    got = await awaiting.waiting_for(tdd)
    assert [d.decision_id for d in got] == [first, second]
    assert from_tdd not in [d.decision_id for d in got]


async def test_a_waiting_decision_cannot_be_promoted(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
    awaiting: AwaitingDesign,
    systems: SystemsService,
):
    prd, _, _ = await chain(service, meridian_store)
    did = await record(sweep, prd, 1)
    promoter = Promoter(
        store, DomainsService(meridian_store, store), ScopeCatalog(systems), awaiting
    )
    with pytest.raises(BadPromotion, match="^This decision waits for a design.$"):
        await promoter.promote(
            did, Promotion(systems=(), modules=(), domain="architecture"), operator()
        )
