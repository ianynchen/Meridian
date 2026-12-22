"""The sweep with domains: record, list, and the move at promotion (MERIDIAN-220)."""

from typing import Any
from uuid import uuid4

import pytest
from binnacle_core import Binnacle, NewDecision

from meridian.adapters.store import MeridianStore
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.ports import NewDomain
from meridian.application.sweep import DecisionSweep, DomainOpen, Draft, SweepItem, decision_id

DOC = uuid4()
RUN = uuid4()
ITEM = SweepItem("OPT-1", "blk-OPT-1", {"name": "OPT-1"}, ())
DID = decision_id(DOC, ITEM)


@pytest.fixture
async def domains(store: Binnacle, meridian_store: MeridianStore) -> DomainsService:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    await store.add_domain("business", "Business rules", operator())
    return DomainsService(meridian_store, store)


@pytest.fixture
def sweep(store: Binnacle, domains: DomainsService, meridian_store: MeridianStore) -> DecisionSweep:
    return DecisionSweep(store, domains, meridian_store)


def _draft(domain: str = "architecture", new: NewDomain | None = None) -> Draft:
    return Draft("OPT-1", "ctx", "out", "why", (("alt", "slow"),), "cons", domain, new)


async def _record(sweep: DecisionSweep, draft: Draft) -> None:
    await sweep.record(document_id=DOC, title="T", run_id=RUN, items=[ITEM], drafts=[draft])


SECURITY = NewDomain("security", "Data protection", "no fit")


async def test_record_uses_the_drafts_domain(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep, _draft("business"))
    assert (await store.get_many([DID]))[0].domain == "business"
    assert [d.domain for d in await sweep.listing(DOC)] == ["business"]


async def test_record_stores_the_proposal_with_the_decision(
    sweep: DecisionSweep, domains: DomainsService
) -> None:
    await _record(sweep, _draft(new=SECURITY))
    (view,) = await domains.proposals()
    assert (view.row.name, view.row.decisions) == ("security", (DID,))
    assert await sweep.known_domains() == await domains.known()


async def test_a_stop_before_binnacle_loses_nothing(
    sweep: DecisionSweep, store: Binnacle, domains: DomainsService
) -> None:
    real = store.record
    calls = 0

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("stopped")
        return await real(*args, **kwargs)

    store.record = flaky  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await _record(sweep, _draft(new=SECURITY))
    await _record(sweep, _draft(new=SECURITY))
    assert len(await store.get_many([DID])) == 1
    (view,) = await domains.proposals()
    assert view.row.decisions == (DID,)


async def test_listing_shows_domain_and_proposal(sweep: DecisionSweep) -> None:
    await _record(sweep, _draft(new=SECURITY))
    (d,) = await sweep.listing(DOC)
    assert (d.domain, d.proposed_domain, d.domain_open) == ("architecture", "security", True)


async def test_decline_waits_for_an_open_proposal(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep, _draft(new=SECURITY))
    with pytest.raises(DomainOpen) as err:
        await sweep.decline(DID, operator(), "no")
    assert str(err.value) == "security"
    assert (await store.get_many([DID]))[0].status == "current"


async def test_the_listing_gives_the_domain_a_proposal_settled(
    sweep: DecisionSweep, domains: DomainsService
) -> None:
    await _record(sweep, _draft(new=SECURITY))
    (view,) = await domains.proposals()
    await domains.approve(view.row.id, "security", "Data protection", operator())
    (d,) = await sweep.listing(DOC)
    assert (d.domain, d.proposed_domain, d.domain_open) == ("security", "security", False)


async def test_provisional_reads_all_domains(sweep: DecisionSweep, store: Binnacle) -> None:
    await _record(sweep, _draft("business"))
    await store.record(
        NewDecision(domain="architecture", source="x", scenario="s", outcome="o2", reasoning="r"),
        operator(),
    )
    provisional = await sweep.provisional()
    assert {d.domain for d in provisional} == {"business", "architecture"}
