"""The links between decisions of a list, and where a decision is now (MERIDIAN-223)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID

from binnacle_core import Decision, DeclaredPartialReplacement, NewDecision
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.decisions.applies import Applies
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.links import DecisionLinks, joined_to
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.identity import operator


async def make(world: World, outcome: str, **over: object) -> UUID:
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome=outcome,
            reasoning="r",
            source="t",
            **over,  # type: ignore[arg-type]
        ),
        operator(),
    )
    return made.decision_id


async def get(world: World, *ids: UUID) -> list[Decision]:
    return [(await world.store.get_many([i]))[0] for i in ids]


async def change(world: World, did: UUID) -> UUID:
    """A replacement: the scope flips between the system and the module."""
    [d] = await get(world, did)
    on_shop = any(r.role == "subject" and r.kind == "system" for r in d.refs)
    api, shop = frozenset({world.api.id}), frozenset({world.shop.id})
    applies = Applies(modules=api) if on_shop else Applies(systems=shop)
    return await ScopeChanger(world.store, world.catalog).change(did, applies, operator())


async def test_a_supplement_in_the_list_is_linked(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    x = await make(world, "X", supplements=[p])
    linked = await DecisionLinks(world.store).among(await get(world, p, s))
    assert [(k.decision.decision_id, k.supplemented_by) for k in linked] == [(p, (s,)), (s, ())]
    assert x not in linked[0].supplemented_by
    assert str(s) in linked[0].text()


async def test_a_link_holds_after_the_parent_is_replaced(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    p2 = await change(world, p)
    linked = await DecisionLinks(world.store).among(await get(world, p2, s))
    assert linked[0].supplemented_by == (s,)
    assert linked[1].supplemented_by == ()


async def test_a_link_holds_after_the_supplement_is_replaced(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    s2 = await change(world, s)
    linked = await DecisionLinks(world.store).among(await get(world, p, s2))
    assert linked[0].supplemented_by == (s2,)
    assert linked[1].supplemented_by == ()


async def test_a_partial_replacement_gives_its_part(world: World) -> None:
    p = await make(world, "P")
    r = await make(
        world, "R", partially_supersedes=[DeclaredPartialReplacement(target=p, part="the cache")]
    )
    linked = await DecisionLinks(world.store).among(await get(world, p, r))
    assert linked[0].replaced_in_part_by == ((r, "the cache"),)
    assert "the cache" in linked[0].text()


async def test_current_of_follows_replacements_and_ends_at_a_discard(world: World) -> None:
    links = DecisionLinks(world.store)
    a = await make(world, "A")
    b = await change(world, a)
    c = await change(world, b)
    assert [await links.current_of(i) for i in (a, b, c)] == [c, c, c]
    await Discarder(world.store).discard(c, "gone", operator())
    assert [await links.current_of(i) for i in (a, c)] == [None, None]


async def test_seen_changes_when_a_supplement_is_added(world: World) -> None:
    p = await make(world, "P")
    links = DecisionLinks(world.store)
    [before] = await links.among(await get(world, p))
    s = await make(world, "S", supplements=[p])
    [after] = (await links.among(await get(world, p, s)))[:1]
    assert before.seen() == [str(p)]
    assert after.seen() == [str(p), str(s)]


async def test_both_the_parent_and_the_supplement_are_replaced(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    p2, s2 = await change(world, p), await change(world, s)
    linked = await DecisionLinks(world.store).among(await get(world, p2, s2))
    assert [k.supplemented_by for k in linked] == [(s2,), ()]


async def test_a_discarded_supplement_gives_no_link(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    p2 = await change(world, p)
    await Discarder(world.store).discard(s, "gone", operator())
    [linked] = await DecisionLinks(world.store).among(await get(world, p2))
    assert linked.supplemented_by == ()


async def test_a_partial_replacement_holds_after_its_target_is_replaced(world: World) -> None:
    p = await make(world, "P")
    r = await make(
        world, "R", partially_supersedes=[DeclaredPartialReplacement(target=p, part="the cache")]
    )
    p2 = await change(world, p)
    linked = await DecisionLinks(world.store).among(await get(world, p2, r))
    assert linked[0].replaced_in_part_by == ((r, "the cache"),)


async def test_joined_to_follows_the_links_in_both_directions(world: World) -> None:
    p = await make(world, "P")
    s = await make(world, "S", supplements=[p])
    more = await make(world, "More", supplements=[s])
    alone = await make(world, "Alone")
    linked = await DecisionLinks(world.store).among(await get(world, alone, more, p, s))
    for i in (p, s, more):
        assert [d.decision.decision_id for d in joined_to([i], linked)] == [more, p, s]
    assert [d.decision.decision_id for d in joined_to([alone], linked)] == [alone]
    assert joined_to([], linked) == []
