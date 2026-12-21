"""The sweep stores a decision's scope proposal and reads its relation targets (MERIDIAN-231)."""

from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle, NewDecision, Ref

from meridian.adapters.store import MeridianStore
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.ports import ScopeProposal
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, decision_id

DOC = uuid4()
RUN = uuid4()
ITEM = SweepItem("OPT-1", "blk-OPT-1", {"name": "OPT-1"}, ())
DID = decision_id(DOC, ITEM)
PROPOSAL = ScopeProposal(systems=(uuid4(),), modules=(uuid4(), uuid4()))


@pytest.fixture
async def sweep(store: Binnacle, meridian_store: MeridianStore) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)


def _draft(proposal: ScopeProposal | None) -> Draft:
    return Draft("OPT-1", "ctx", "out", "why", (), "cons", proposal=proposal)


async def _record(sweep: DecisionSweep, proposal: ScopeProposal | None) -> None:
    await sweep.record(
        document_id=DOC, title="T", run_id=RUN, items=[ITEM], drafts=[_draft(proposal)]
    )


async def test_record_stores_the_proposal(
    sweep: DecisionSweep, meridian_store: MeridianStore
) -> None:
    await _record(sweep, PROPOSAL)
    rows = await meridian_store.decision_proposals_of([DID])
    assert rows[DID].proposal == PROPOSAL


async def test_a_draft_with_no_proposal_stores_no_row(
    sweep: DecisionSweep, meridian_store: MeridianStore
) -> None:
    await _record(sweep, None)
    assert await meridian_store.decision_proposals_of([DID]) == {}


async def test_a_second_run_replaces_the_proposal(
    sweep: DecisionSweep, store: Binnacle, meridian_store: MeridianStore
) -> None:
    await meridian_store.put_decision_proposal(DID, PROPOSAL)  # the run that stopped
    second = ScopeProposal(systems=(), modules=(uuid4(),))
    await _record(sweep, second)
    rows = await meridian_store.decision_proposals_of([DID])
    assert rows[DID].proposal == second
    assert len(await store.get_many([DID])) == 1


async def test_promoted_for(sweep: DecisionSweep, store: Binnacle) -> None:
    mod_a, sys_s, mod_b = uuid4(), uuid4(), uuid4()

    async def long_term(outcome: str, *subjects: tuple[str, UUID]) -> UUID:
        refs = [Ref(role="subject", kind=k, identifier=str(i)) for k, i in subjects]
        d = await store.record_long_term(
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
        return d.decision_id

    first = await long_term("a", ("module", mod_a))
    second = await long_term("s", ("system", sys_s))
    await long_term("b", ("module", mod_b))
    fourth = await long_term("none")
    old = await long_term("old", ("module", mod_a))
    await store.supersede(await long_term("new", ("module", mod_b)), old, operator())
    await store.record(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="short",
            reasoning="r",
            source="t",
            refs=[Ref(role="subject", kind="module", identifier=str(mod_a))],
        ),
        operator(),
    )
    got: list[UUID] = [d.decision_id for d in await sweep.promoted_for({mod_a, sys_s})]
    assert sorted(got) == sorted([first, second, fourth])


async def test_promoted_for_reads_every_page_newest_first(
    sweep: DecisionSweep, store: Binnacle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("meridian.application.sweep._PAGE", 2)
    mine, other = uuid4(), uuid4()
    made: list[UUID] = []
    for n in range(5):
        subjects = [("module", other)] * (n % 2) + [("module", mine)]  # n=1,3: inside and outside
        refs = [Ref(role="subject", kind=k, identifier=str(i)) for k, i in subjects]
        d = await store.record_long_term(
            NewDecision(
                domain="architecture",
                scenario="s",
                outcome=f"d{n}",
                reasoning="r",
                source="t",
                refs=refs,
            ),
            operator(),
        )
        made.append(d.decision_id)
    got = [d.decision_id for d in await sweep.promoted_for({mine})]
    assert got == made[::-1]
