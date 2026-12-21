"""The list of promoted decisions and the page of one decision (MERIDIAN-232)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID, uuid4

import pytest
from binnacle_core import DeclaredPartialReplacement, NewDecision
from test_decisions_promotion import both, promoter
from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.decisions import promoted
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.identity import operator


def lists(world: World) -> PromotedDecisions:
    return PromotedDecisions(world.store, world.catalog)


def pages(world: World) -> DecisionPages:
    return DecisionPages(world.store, world.catalog)


async def record(world: World, outcome: str, *, supersedes: list[UUID]) -> UUID:
    made = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome=outcome,
            reasoning="r",
            source="t",
            supersedes=supersedes,
        ),
        operator(),
    )
    return made.decision_id


async def test_listing_has_the_decisions_in_force_newest_first(world: World) -> None:
    api = ("module", world.api.id)
    first = await world.long_term("First", api)
    second = await world.long_term("Second", ("system", world.shop.id), api)
    await record(world, "Third", supersedes=[first])
    rows = await lists(world).listing()
    assert [r.outcome for r in rows] == ["Third", "Second"]
    assert [e.name for e in rows[1].applies] == ["Shop", "Api"]
    assert rows[1].decision_id == second


async def test_listing_reads_all_pages(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(promoted, "_PAGE", 2)
    for n in range(5):
        await world.long_term(f"D{n}")
    assert len(await lists(world).listing()) == 5


async def test_page_of_a_promoted_decision(world: World) -> None:
    did = await world.record(1, None)
    got = await promoter(world).promote(did, both(world), operator())
    page = await pages(world).of(got)
    assert page.state == "promoted" and page.in_force
    assert page.document_id == world.design.tdd and page.document == "The TDD"
    assert page.item == "OPT-1"
    assert [e.name for e in page.applies] == ["Shop", "Api"]
    assert (await pages(world).of(did)).state == "promoted"


async def test_page_relations(world: World) -> None:
    a = await world.long_term("A")
    b = await record(world, "B", supersedes=[a])
    c = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="C",
            reasoning="r",
            source="t",
            supplements=[b],
        ),
        operator(),
    )
    d = await world.store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="D",
            reasoning="r",
            source="t",
            partially_supersedes=[DeclaredPartialReplacement(target=b, part="the cache")],
        ),
        operator(),
    )

    def view(page):  # type: ignore[no-untyped-def]
        return [(r.name, r.decision_id, r.part) for r in page.relations]

    p = pages(world)
    assert view(await p.of(b)) == [
        ("replaces", a, None),
        ("replaced_in_part_by", d.decision_id, "the cache"),
        ("supplemented_by", c.decision_id, None),
    ]
    pa = await p.of(a)
    assert view(pa) == [("replaced_by", b, None)]
    assert pa.state == "replaced" and not pa.in_force
    assert view(await p.of(c.decision_id)) == [("supplements", b, None)]
    assert view(await p.of(d.decision_id)) == [("replaces_in_part", b, "the cache")]


async def test_page_of_a_waiting_decision_says_waiting(world: World) -> None:
    page = await pages(world).of(await world.record(1, None))
    assert page.state == "waiting" and not page.in_force


async def test_page_of_an_unknown_id_raises_lookup_error(world: World) -> None:
    with pytest.raises(LookupError):
        await pages(world).of(uuid4())


async def test_a_subject_with_no_row_is_left_out(world: World) -> None:
    did = await world.long_term("X", ("module", world.api.id), ("module", uuid4()))
    assert [e.name for e in (await pages(world).of(did)).applies] == ["Api"]
    assert [e.name for e in (await lists(world).listing())[0].applies] == ["Api"]


async def test_no_document_gives_no_from(world: World) -> None:
    page = await pages(world).of(await world.long_term("X"))
    assert page.document_id is None and page.document == "" and page.item == ""
