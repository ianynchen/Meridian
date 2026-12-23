""" "Change this decision": the new decision and its relation are one Binnacle call
(MERIDIAN-223)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from dataclasses import replace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle, NewDecision, OptionConsidered, Ref
from test_decisions_promotion import Spy
from test_decisions_rescope import got
from test_decisions_waiting import World, planned_web, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.authoring import AuthoringService
from meridian.application.decisions.applies import Applies
from meridian.application.decisions.model import AlreadyRecorded, BadPromotion, NotInForce
from meridian.application.decisions.revise import DecisionReviser
from meridian.application.decisions.statement import Revision, Statement
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService


def reviser(world: World, binnacle: object | None = None) -> DecisionReviser:
    return DecisionReviser(cast(Binnacle, binnacle or world.store), world.catalog)


async def rule(world: World) -> UUID:
    """A promoted decision on `api`, from a document, with an option not chosen."""
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="A call fails.",
            outcome="Retry 3 times.",
            reasoning="One rule.",
            source="t",
            options_considered=[OptionConsidered(option="No retry", why_rejected="It shows.")],
            refs=[
                Ref(role="evidence", kind="meridian-document", identifier=str(uuid4())),
                Ref(role="subject", kind="component", identifier="c1"),
                Ref(role="subject", kind="module", identifier=str(world.api.id)),
            ],
            metadata={"document": "Research", "item": "DD-04"},
        ),
        operator(),
    )
    return made.decision_id


def revision(world: World, **over: Any) -> Revision:
    """The text, the scope and the domain of `rule`, with the changes of `over`."""
    link = {k: over.pop(k) for k in ("relation", "part") if k in over}
    now = Statement(
        outcome="Retry 3 times.",
        scenario="A call fails.",
        reasoning="One rule.",
        applies=Applies(modules=frozenset({world.api.id})),
        domain="architecture",
    )
    return Revision(replace(now, **over), **{"relation": "replaces", "part": None, **link})


async def test_a_replacement_has_the_new_text_and_takes_the_old_one_out_of_force(
    world: World,
) -> None:
    old = await rule(world)
    made = await reviser(world).revise(
        old,
        revision(
            world,
            outcome="  Retry 5 times.\n",
            applies=Applies(frozenset({world.shop.id}), frozenset({world.store_module.id})),
            domain="platform",
        ),
        operator(),
    )
    new = await got(world, made)
    assert (new.tier, new.status, new.domain) == ("long_term", "current", "platform")
    assert (new.outcome, new.scenario, new.reasoning) == (
        "Retry 5 times.",
        "A call fails.",
        "One rule.",
    )
    # A person wrote it: no document, option or other reference of the old one.
    assert {(r.role, r.kind, r.identifier) for r in new.refs} == {
        ("subject", "system", str(world.shop.id)),
        ("subject", "module", str(world.store_module.id)),
    }
    assert (new.options_considered, new.metadata) == ([], {})
    assert (await got(world, old)).status == "superseded"
    assert [d.decision_id for d in (await world.store.history(made)).predecessors] == [old]


async def test_a_partial_replacement_names_the_part_and_keeps_the_old_one(world: World) -> None:
    old = await rule(world)
    made = await reviser(world).revise(
        old, revision(world, relation="partially_replaces", part=" the count "), operator()
    )
    replacers = (await world.store.history(old)).partial_replacers
    assert [(r.decision.decision_id, r.part) for r in replacers] == [(made, "the count")]
    assert (await got(world, old)).status == "current"


async def test_a_supplement_keeps_the_old_one(world: World) -> None:
    old = await rule(world)
    made = await reviser(world).revise(old, revision(world, relation="supplements"), operator())
    assert [d.decision_id for d in (await world.store.history(old)).supplements] == [made]
    assert (await got(world, old)).status == "current"


@pytest.mark.parametrize(
    "over",
    [
        {"outcome": "New."},
        {"relation": "partially_replaces", "part": "the count"},
        {"relation": "supplements"},
    ],
)
async def test_it_is_one_binnacle_write(world: World, over: dict[str, Any]) -> None:
    old = await rule(world)
    spy = Spy(world.store)
    await reviser(world, spy).revise(old, revision(world, **over), operator())
    assert [c for c in spy.calls if c not in {"get_many", "history"}] == ["record_long_term"]


@pytest.mark.parametrize(
    ("over", "text"),
    [
        ({"outcome": " "}, "Write the decision, its context and its reasoning."),
        ({"scenario": ""}, "Write the decision, its context and its reasoning."),
        ({"reasoning": "\n"}, "Write the decision, its context and its reasoning."),
        ({"relation": "partially_replaces"}, "Name the part that this decision replaces."),
        (
            {"relation": "partially_replaces", "part": " "},
            "Name the part that this decision replaces.",
        ),
        ({"outcome": "New.", "part": "x"}, "Only a partial replacement has a part."),
        ({}, "The text is the same as now."),
        ({"outcome": " Retry 3 times. "}, "The text is the same as now."),
        ({"outcome": "New.", "domain": "nope"}, "The domain is not registered."),
        (
            {"outcome": "New.", "applies": Applies()},
            "Select Everything, or at least one system or module.",
        ),
        (
            {"outcome": "New.", "applies": Applies(modules=frozenset({uuid4()}))},
            "A selected system or module is not registered.",
        ),
    ],
)
async def test_a_refusal_says_why_and_stores_nothing(
    world: World, over: dict[str, Any], text: str
) -> None:
    old = await rule(world)
    with pytest.raises(BadPromotion) as e:
        await reviser(world).revise(old, revision(world, **over), operator())
    assert str(e.value) == text
    h = await world.store.history(old)
    assert h.decision.status == "current"
    assert (h.successors, h.supplements, h.partial_replacers) == ([], [], [])


async def test_an_unconfirmed_module_is_refused(
    world: World, systems: SystemsService, service: AuthoringService
) -> None:
    web = await planned_web(world, systems, service)
    with pytest.raises(BadPromotion, match=r"^Confirm Web in Systems first\.$"):
        await reviser(world).revise(
            await rule(world),
            revision(world, outcome="New.", applies=Applies(modules=frozenset({web.id}))),
            operator(),
        )


@pytest.mark.parametrize("change", ["scope", "domain"])
async def test_the_same_text_with_another_scope_or_domain_is_a_change(
    world: World, change: str
) -> None:
    old = await rule(world)
    other = Applies(modules=frozenset({world.store_module.id}))
    over = {"applies": other} if change == "scope" else {"domain": "platform"}
    await reviser(world).revise(old, revision(world, **over), operator())
    assert (await got(world, old)).status == "superseded"


async def test_only_a_promoted_decision_in_force_can_be_changed(world: World) -> None:
    new = revision(world, outcome="New.")
    with pytest.raises(LookupError):
        await reviser(world).revise(uuid4(), new, operator())
    with pytest.raises(NotInForce):
        await reviser(world).revise(await world.record(1, None), new, operator())


@pytest.mark.parametrize(
    ("over", "refusal"),
    [
        ({"outcome": "New."}, NotInForce),
        # The old one stays in force: only the decision that is there already stops the second.
        ({"relation": "supplements"}, AlreadyRecorded),
        ({"relation": "partially_replaces", "part": "the count"}, AlreadyRecorded),
    ],
)
async def test_two_fast_submits_give_one_decision(
    world: World, over: dict[str, Any], refusal: type[Exception]
) -> None:
    old = await rule(world)
    changer, new = reviser(world), revision(world, **over)
    done = await asyncio.gather(
        *(changer.revise(old, new, operator()) for _ in range(2)), return_exceptions=True
    )
    assert sorted(type(d) for d in done if isinstance(d, Exception)) == [refusal]
    h = await world.store.history(old)
    assert len(h.successors) + len(h.supplements) + len(h.partial_replacers) == 1


async def test_two_supplements_with_different_text_are_two_decisions(world: World) -> None:
    old = await rule(world)
    for outcome in ("One.", "Two."):
        await reviser(world).revise(
            old, revision(world, relation="supplements", outcome=outcome), operator()
        )
    assert len((await world.store.history(old)).supplements) == 2


async def test_a_revision_with_other_readers_only_is_accepted(world: World) -> None:
    old = await rule(world)
    design = Applies(modules=frozenset({world.api.id}), readers=frozenset({"design"}))
    made = await reviser(world).revise(old, revision(world, applies=design), operator())
    assert Applies.of(await got(world, made)) == design
    assert (await got(world, old)).status == "superseded"
