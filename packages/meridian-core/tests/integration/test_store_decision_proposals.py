"""Decision proposals (migration 0051, MERIDIAN-231): the agent's scope and relation proposal."""

from uuid import uuid4

import pytest
from psycopg import errors

from meridian.adapters.store import MeridianStore
from meridian.application.ports import ScopeProposal


async def test_put_then_read_back(meridian_store: MeridianStore) -> None:
    d, system, module, target = uuid4(), uuid4(), uuid4(), uuid4()
    proposal = ScopeProposal(
        systems=(system,),
        modules=(module,),
        relation="partially_replaces",
        target=target,
        part="the retry rule",
    )
    row = await meridian_store.put_decision_proposal(d, proposal)
    assert (row.decision_id, row.proposal) == (d, proposal)
    assert (await meridian_store.decision_proposals_of([d])) == {d: row}


async def test_second_put_replaces_the_first(meridian_store: MeridianStore) -> None:
    d, a, b = uuid4(), uuid4(), uuid4()
    await meridian_store.put_decision_proposal(d, ScopeProposal(systems=(a,), modules=()))
    second = await meridian_store.put_decision_proposal(d, ScopeProposal(systems=(b,), modules=()))
    assert (await meridian_store.decision_proposals_of([d])) == {d: second}
    assert second.proposal.systems == (b,)


async def test_proposals_of_returns_only_the_ids_that_have_one(
    meridian_store: MeridianStore,
) -> None:
    has, hasnt = uuid4(), uuid4()
    row = await meridian_store.put_decision_proposal(has, ScopeProposal(systems=(), modules=()))
    assert await meridian_store.decision_proposals_of([has, hasnt]) == {has: row}


async def test_a_relation_outside_the_four_kinds_is_refused_by_the_table(
    meridian_store: MeridianStore,
) -> None:
    with pytest.raises(errors.CheckViolation):
        await meridian_store.put_decision_proposal(
            uuid4(),
            ScopeProposal(systems=(), modules=(), relation="deletes"),  # type: ignore[arg-type]
        )


async def test_domain_and_reason_are_read_back(meridian_store: MeridianStore) -> None:
    d = uuid4()
    proposal = ScopeProposal(
        systems=(), modules=(), domain="architecture", reason="It names two services."
    )
    row = await meridian_store.put_decision_proposal(d, proposal)
    assert row.proposal == proposal
    assert (await meridian_store.decision_proposals_of([d])) == {d: row}


async def test_a_proposal_without_domain_and_reason_reads_them_as_none(
    meridian_store: MeridianStore,
) -> None:
    d = uuid4()
    await meridian_store.put_decision_proposal(d, ScopeProposal(systems=(uuid4(),), modules=()))
    got = (await meridian_store.decision_proposals_of([d]))[d].proposal
    assert (got.domain, got.reason) == (None, None)
