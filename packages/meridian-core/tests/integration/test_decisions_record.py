"""A person records a new decision by hand (MERIDIAN-239)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from collections.abc import Callable
from dataclasses import replace
from typing import cast

import pytest
from binnacle_core import Binnacle
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)
from test_revise_runner import saved_prd
from test_run_decisions import runs  # noqa: F401 (fixture)

from meridian.application.authoring import AuthoringService
from meridian.application.decisions.applies import Applies
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.model import AlreadyRecorded, BadPromotion
from meridian.application.decisions.record import DecisionRecorder
from meridian.application.decisions.refs import document_of
from meridian.application.decisions.statement import Statement
from meridian.application.identity import operator

SAID = Statement(
    outcome="Retry 3 times.",
    scenario="A call fails.",
    reasoning="One rule.",
    applies=Applies(everything=True),
    domain="architecture",
)


def recorder(world: World) -> DecisionRecorder:
    return DecisionRecorder(cast(Binnacle, world.store), world.catalog)


async def test_a_new_decision_is_in_force_at_once(world: World) -> None:
    said = replace(SAID, outcome="  Retry 3 times.\n", applies=Applies(everything=True))
    made = await recorder(world).record(said, operator())
    (d,) = await world.store.get_many([made])
    assert (d.tier, d.status, d.domain) == ("long_term", "current", "architecture")
    assert (d.outcome, d.scenario, d.reasoning) == ("Retry 3 times.", "A call fails.", "One rule.")
    assert d.recorded_by == operator()
    assert d.supersedes == []
    h = await world.store.history(made)
    assert (h.predecessors, h.supplements, h.partial_replacers) == ([], [], [])
    assert document_of(d) is None
    assert [(r.role, r.kind, r.identifier) for r in d.refs] == [
        ("subject", "everything", "everything")
    ]


async def test_a_run_reads_it(world: World, runs: RunDecisions, service: AuthoringService) -> None:
    made = await recorder(world).record(SAID, operator())
    got = await runs.for_document(await saved_prd(service))  # no design below it
    assert {d.decision_id for d in got} == {made}


@pytest.mark.parametrize("field", ["outcome", "scenario", "reasoning"])
@pytest.mark.parametrize("blank", ["", " \n"])
async def test_a_missing_text_is_refused(world: World, field: str, blank: str) -> None:
    with pytest.raises(BadPromotion, match="Write the decision, its context and its reasoning."):
        await recorder(world).record(replace(SAID, **{field: blank}), operator())


async def test_the_same_decision_is_refused(world: World) -> None:
    r = recorder(world)
    first = await r.record(SAID, operator())
    with pytest.raises(AlreadyRecorded) as e:
        await r.record(replace(SAID, outcome=" Retry 3 times. "), operator())
    assert e.value.args == (first,)


async def test_two_at_the_same_time_make_one(world: World) -> None:
    r = recorder(world)
    done = await asyncio.gather(
        r.record(SAID, operator()), r.record(SAID, operator()), return_exceptions=True
    )
    assert sorted(type(x).__name__ for x in done) == ["AlreadyRecorded", "UUID"]


@pytest.mark.parametrize(
    "other",
    [
        lambda _: replace(SAID, scenario="A call is slow."),
        lambda _: replace(SAID, reasoning="Another rule."),
        lambda _: replace(SAID, domain="platform"),
        lambda w: replace(SAID, applies=Applies(modules=frozenset({w.api.id}))),
        lambda _: replace(SAID, applies=Applies(everything=True, readers=frozenset({"code"}))),
    ],
    ids=["scenario", "reasoning", "domain", "module", "readers"],
)
async def test_a_decision_that_differs_in_one_thing_is_recorded(
    world: World, other: Callable[[World], Statement]
) -> None:
    r = recorder(world)
    a = await r.record(SAID, operator())
    b = await r.record(other(world), operator())
    assert a != b


async def test_an_unknown_domain_is_refused(world: World) -> None:
    with pytest.raises(BadPromotion, match="The domain is not registered."):
        await recorder(world).record(replace(SAID, domain="nowhere"), operator())
