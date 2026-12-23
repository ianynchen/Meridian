"""The change of what a promoted decision applies to: one Binnacle call (MERIDIAN-232)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from binnacle_core import Binnacle, NewDecision, Ref
from test_decisions_promotion import Spy
from test_decisions_waiting import World, planned_web, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.authoring import AuthoringService
from meridian.application.decisions.applies import Applies
from meridian.application.decisions.model import BadPromotion, NotInForce
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService


def changer(world: World, binnacle: object | None = None) -> ScopeChanger:
    return ScopeChanger(cast(Binnacle, binnacle or world.store), world.catalog)


async def evidenced(world: World) -> UUID:
    """A long-term decision on `api` with a document reference and a system subject."""
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="o",
            reasoning="r",
            source="t",
            refs=[
                Ref(role="evidence", kind="meridian-document", identifier=str(uuid4())),
                Ref(role="subject", kind="module", identifier=str(world.api.id)),
            ],
        ),
        operator(),
    )
    return made.decision_id


async def got(world: World, did: UUID) -> Any:
    return (await world.store.get_many([did]))[0]


async def test_change_makes_a_new_decision_that_replaces_the_old_one(world: World) -> None:
    old_id = await evidenced(world)
    old = await got(world, old_id)
    new_id = await changer(world).change(
        old_id, Applies(modules=frozenset({world.store_module.id})), operator()
    )
    new = await got(world, new_id)
    assert new_id != old_id
    assert (new.tier, new.status) == ("long_term", "current")
    assert (new.outcome, new.scenario, new.reasoning, new.domain) == (
        old.outcome,
        old.scenario,
        old.reasoning,
        old.domain,
    )
    subjects = {(r.kind, r.identifier) for r in new.refs if r.role == "subject"}
    assert subjects == {("module", str(world.store_module.id))}
    assert [r for r in new.refs if r.role != "subject"] == [
        r for r in old.refs if r.role != "subject"
    ]
    assert (await got(world, old_id)).status == "superseded"
    assert [d.decision_id for d in (await world.store.history(new_id)).predecessors] == [old_id]


async def test_change_is_one_binnacle_call(world: World) -> None:
    old_id = await evidenced(world)
    spy = Spy(world.store)
    await changer(world, spy).change(old_id, Applies(frozenset({world.shop.id})), operator())
    writes = [c for c in spy.calls if c not in {"get_many", "history", "queue", "relevant"}]
    assert writes == ["record_long_term"]


async def test_the_same_scope_is_refused(world: World) -> None:
    old_id = await evidenced(world)
    with pytest.raises(BadPromotion, match="The decision applies to this now."):
        await changer(world).change(old_id, Applies(modules=frozenset({world.api.id})), operator())
    with pytest.raises(BadPromotion, match="The decision applies to this now."):
        await changer(world).change(
            old_id, Applies(modules=frozenset({world.api.id})), operator(), domain=""
        )
    assert (await got(world, old_id)).status == "current"
    assert [r.decision_id for r in (await world.store.history(old_id)).successors] == []


@pytest.mark.parametrize(
    ("applies", "text"),
    [
        (Applies(), "Select Everything, or at least one system or module."),
        (Applies(systems=frozenset({uuid4()})), "A selected system or module is not registered."),
        (Applies(modules=frozenset({uuid4()})), "A selected system or module is not registered."),
    ],
)
async def test_nothing_or_an_unregistered_id_is_refused(
    world: World, applies: Applies, text: str
) -> None:
    old_id = await evidenced(world)
    with pytest.raises(BadPromotion, match=text):
        await changer(world).change(old_id, applies, operator())
    assert (await got(world, old_id)).status == "current"


async def test_an_unconfirmed_module_is_refused(
    world: World, systems: SystemsService, service: AuthoringService
) -> None:
    web = await planned_web(world, systems, service)
    old_id = await evidenced(world)
    with pytest.raises(BadPromotion, match="Confirm Web in Systems first."):
        await changer(world).change(old_id, Applies(modules=frozenset({web.id})), operator())
    assert (await got(world, old_id)).status == "current"


async def test_the_same_two_entries_in_another_order_are_the_same_scope(world: World) -> None:
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="o",
            reasoning="r",
            source="t",
            refs=[
                Ref(role="subject", kind="module", identifier=str(world.api.id)),
                Ref(role="subject", kind="system", identifier=str(world.shop.id)),
            ],
        ),
        operator(),
    )
    with pytest.raises(BadPromotion, match="The decision applies to this now."):
        await changer(world).change(
            made.decision_id,
            Applies(frozenset({world.shop.id}), frozenset({world.api.id})),
            operator(),
        )


async def test_a_replaced_decision_is_refused(world: World) -> None:
    old_id = await evidenced(world)
    await changer(world).change(old_id, Applies(frozenset({world.shop.id})), operator())
    with pytest.raises(NotInForce):
        await changer(world).change(
            old_id, Applies(modules=frozenset({world.store_module.id})), operator()
        )
    assert len((await world.store.history(old_id)).successors) == 1


async def test_a_waiting_decision_is_refused(world: World) -> None:
    waiting = await world.record(1, None)
    with pytest.raises(NotInForce):
        await changer(world).change(waiting, Applies(frozenset({world.shop.id})), operator())


async def test_unknown_id(world: World) -> None:
    with pytest.raises(LookupError):
        await changer(world).change(uuid4(), Applies(frozenset({world.shop.id})), operator())


async def test_change_with_a_domain_sets_it_and_keeps_the_other_references(world: World) -> None:
    old_id = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="o",
            reasoning="r",
            source="t",
            refs=[
                Ref(role="subject", kind="component", identifier="c1"),
                Ref(role="evidence", kind="meridian-document", identifier=str(uuid4())),
            ],
        ),
        operator(),
    )
    did = old_id.decision_id
    new_id = await changer(world).change(
        did, Applies(frozenset({world.shop.id})), operator(), domain="platform"
    )
    new = await got(world, new_id)
    assert new.domain == "platform"
    assert ("component", "c1") in {(r.kind, r.identifier) for r in new.refs}
    assert ("system", str(world.shop.id)) in {(r.kind, r.identifier) for r in new.refs}
    assert (await got(world, did)).status == "superseded"


async def test_the_same_scope_with_a_new_domain_is_accepted(world: World) -> None:
    old_id = await evidenced(world)
    new_id = await changer(world).change(
        old_id, Applies(modules=frozenset({world.api.id})), operator(), domain="platform"
    )
    assert (await got(world, new_id)).domain == "platform"
    assert (await got(world, old_id)).status == "superseded"


async def test_an_unregistered_domain_is_refused(world: World) -> None:
    old_id = await evidenced(world)
    with pytest.raises(BadPromotion, match="The domain is not registered."):
        await changer(world).change(
            old_id, Applies(frozenset({world.shop.id})), operator(), domain="nope"
        )
    assert (await got(world, old_id)).status == "current"


async def test_two_fast_changes_give_one_new_decision(world: World) -> None:
    old_id = await evidenced(world)
    done = await asyncio.gather(
        *(
            changer(world).change(old_id, Applies(frozenset({world.shop.id})), operator())
            for _ in range(2)
        ),
        return_exceptions=True,
    )
    assert [type(d) for d in done if isinstance(d, Exception)] == [NotInForce]
    assert len((await world.store.history(old_id)).successors) == 1


async def test_from_everything_to_a_module_and_back_keeps_the_other_references(
    world: World,
) -> None:
    others = [
        Ref(role="evidence", kind="meridian-document", identifier=str(uuid4())),
        Ref(role="subject", kind="component", identifier="c1"),
    ]
    everything = Ref(role="subject", kind="everything", identifier="everything")
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="o",
            reasoning="r",
            source="t",
            refs=[*others, everything],
        ),
        operator(),
    )
    on_api = Applies(modules=frozenset({world.api.id}), readers=frozenset({"code"}))
    pinned = await changer(world).change(made.decision_id, on_api, operator())
    assert (await got(world, pinned)).refs == [
        *others,
        Ref(role="subject", kind="module", identifier=str(world.api.id)),
        Ref(role="subject", kind="work", identifier="code"),
    ]
    back = await changer(world).change(pinned, Applies(everything=True), operator())
    assert (await got(world, back)).refs == [*others, everything]


async def test_a_change_of_the_readers_only_is_accepted(world: World) -> None:
    old_id = await evidenced(world)
    design = Applies(modules=frozenset({world.api.id}), readers=frozenset({"design"}))
    new_id = await changer(world).change(old_id, design, operator())
    assert Applies.of(await got(world, new_id)) == design
    assert (await got(world, old_id)).status == "superseded"


async def test_the_same_choice_is_refused(world: World) -> None:
    code = Applies(everything=True, readers=frozenset({"code"}))
    did = await changer(world).change(await evidenced(world), code, operator())
    with pytest.raises(BadPromotion, match=r"^The decision applies to this now\.$"):
        await changer(world).change(did, code, operator())
    assert (await got(world, did)).status == "current"
