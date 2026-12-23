"""The open deferrals of a repository, read by the decision in force (MERIDIAN-223)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from dataclasses import replace
from uuid import UUID

import pytest
from test_decision_links import change, make
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)
from test_store_deferrals import DEFER, deferral, open_finding

from meridian.application.decisions.deferrals import Deferrals, deferral_line
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.links import DecisionLinks
from meridian.application.identity import operator


async def defer(world: World, decision: UUID) -> tuple[UUID, UUID]:
    from test_development_store import make_tdd

    tdd = await make_tdd(world.meridian)
    repo, run, finding = await open_finding(world.meridian, tdd)
    await world.meridian.defer_finding(finding.id, deferral(run.id, tdd, repo, decision), DEFER)
    return repo, tdd


@pytest.fixture
def deferrals(world: World) -> Deferrals:
    return Deferrals(world.meridian, DecisionLinks(world.store))


async def test_of_repo_follows_a_replacement_and_leaves_out_the_others(
    world: World, deferrals: Deferrals
) -> None:
    a = await make(world, "A")
    other = await make(world, "O")
    repo, _ = await defer(world, a)
    b = await change(world, a)
    [row] = await deferrals.of_repo(repo, {b})
    assert row.decision_id == b
    assert await deferrals.of_repo(repo, {other}) == []
    assert deferral_line(row) == (
        f"- store.py:88, decision {b}: no retry (reason: a one-off import)"
    )


async def test_of_repo_leaves_out_a_discarded_decision(world: World, deferrals: Deferrals) -> None:
    a = await make(world, "A")
    repo, _ = await defer(world, a)
    await Discarder(world.store).discard(a, "gone", operator())
    assert await deferrals.of_repo(repo, {a}) == []


async def test_of_decision_adds_those_of_its_predecessors_and_close_ends_one(
    world: World, deferrals: Deferrals
) -> None:
    a = await make(world, "A")
    await defer(world, a)
    b = await change(world, a)
    [row] = await deferrals.of_decision(b)
    assert row.decision_id == a
    await deferrals.close(row.id)
    assert await deferrals.of_decision(b) == []
    assert replace(row).id == row.id
