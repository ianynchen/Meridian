"""The promotion with scope, domain and relation: one Binnacle call (MERIDIAN-231)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from binnacle_core import AuthorityViolation, Binnacle, InvalidTransition
from test_decisions_waiting import World, awaiting_design, planned_web, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.authoring import AuthoringService
from meridian.application.decisions.model import BadPromotion, Promotion
from meridian.application.decisions.promotion import Promoter
from meridian.application.domains.service import DomainsService
from meridian.application.identity import agent, operator
from meridian.application.ports import NewDomain, ScopeProposal
from meridian.application.sweep import DOCUMENT_KIND, DomainOpen
from meridian.application.systems.service import SystemsService

_READS = {"get_many", "history", "queue", "relevant"}


class Spy:
    """Forwards to Binnacle and notes the name of each call."""

    def __init__(self, inner: Binnacle) -> None:
        self._inner = inner
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        self.calls.append(name)
        return getattr(self._inner, name)


def promoter(world: World, binnacle: object | None = None) -> Promoter:
    return Promoter(
        cast(Binnacle, binnacle or world.store),
        DomainsService(world.meridian, world.store),
        world.catalog,
        awaiting_design(world.store, world.meridian),
    )


def both(world: World, **kw: Any) -> Promotion:
    return Promotion(systems=(world.shop.id,), modules=(world.api.id,), domain="architecture", **kw)


async def status(world: World, did: UUID) -> str:
    return (await world.store.get_many([did]))[0].status


async def test_new_promotes_with_the_subject_references_and_all_evidence(world: World) -> None:
    did = await world.record(1, None)
    source = (await world.store.get_many([did]))[0]
    got = await promoter(world).promote(did, both(world), operator())
    made = (await world.store.get_many([got]))[0]
    assert made.status == "current" and made.tier == "long_term"
    assert all(r in made.refs for r in source.refs)  # all evidence of the source
    assert made.source == source.source
    assert made.metadata["item"] == source.metadata["item"]
    docs = [r for r in made.refs if r.kind == DOCUMENT_KIND]
    assert len(docs) == 1 and docs == [r for r in source.refs if r.kind == DOCUMENT_KIND]
    subjects = {(r.kind, r.identifier) for r in made.refs if r.role == "subject"}
    assert subjects == {("system", str(world.shop.id)), ("module", str(world.api.id))}
    assert await status(world, did) == "promoted"
    assert [w.decision_id for w in await world.waiting.listing()] == []


async def test_it_is_one_binnacle_write(world: World) -> None:
    target = await world.long_term("Old")
    did = await world.record(1, None)
    spy = Spy(world.store)
    await promoter(world, spy).promote(
        did, both(world, relation="partially_replaces", target=target, part="x"), operator()
    )
    assert [c for c in spy.calls if c not in _READS] == ["promote_refined"]


async def test_replaces_supersedes_the_target(world: World) -> None:
    target = await world.long_term("Old")
    did = await world.record(1, None)
    await promoter(world).promote(did, both(world, relation="replaces", target=target), operator())
    assert await status(world, target) == "superseded"


async def test_supplements_keeps_the_target_current_with_the_link(world: World) -> None:
    target = await world.long_term("Old")
    did = await world.record(1, None)
    got = await promoter(world).promote(
        did, both(world, relation="supplements", target=target), operator()
    )
    assert await status(world, target) == "current"
    assert [d.decision_id for d in (await world.store.history(target)).supplements] == [got]


async def test_partially_replaces_links_the_part_and_keeps_the_target(world: World) -> None:
    target = await world.long_term("Old")
    did = await world.record(1, None)
    got = await promoter(world).promote(
        did, both(world, relation="partially_replaces", target=target, part="the cache"), operator()
    )
    replacers = (await world.store.history(target)).partial_replacers
    assert [(r.decision.decision_id, r.part) for r in replacers] == [(got, "the cache")]  # type: ignore[attr-defined]
    assert await status(world, target) == "current"
    assert await status(world, did) == "promoted"


async def test_a_target_that_is_superseded_is_refused_and_nothing_is_stored(world: World) -> None:
    target = await world.long_term("Old")
    await world.store.supersede(await world.long_term("Newer"), target, operator())
    did = await world.record(1, None)
    # The scope of the promotion: a copy left behind would carry these subjects.
    scope = frozenset({world.shop.id, world.api.id})
    before = sorted(d.decision_id for d in await world.sweep.promoted_for(scope))
    with pytest.raises(InvalidTransition):
        await promoter(world).promote(
            did, both(world, relation="replaces", target=target), operator()
        )
    assert await status(world, did) == "current"
    assert [w.decision_id for w in await world.waiting.listing()] == [did]
    after = sorted(d.decision_id for d in await world.sweep.promoted_for(scope))
    assert after == before  # no new long-term decision


@pytest.mark.parametrize(
    "change",
    [
        {"systems": (), "modules": ()},
        {"systems": (uuid4(),)},
        {"modules": (uuid4(),)},
        {"relation": "replaces"},
        {"relation": "supplements"},
        {"relation": "partially_replaces", "target": uuid4()},
        {"relation": "partially_replaces", "target": uuid4(), "part": "  "},
        {"relation": "supplements", "target": uuid4(), "part": "x"},
        {"relation": "new", "part": "x"},
    ],
)
async def test_a_bad_promotion_is_refused_and_nothing_is_stored(
    world: World, change: dict[str, Any]
) -> None:
    did = await world.record(1, None)
    bad = Promotion(
        **{
            "systems": (world.shop.id,),
            "modules": (world.api.id,),
            "domain": "architecture",
            **change,
        }
    )
    with pytest.raises(BadPromotion):
        await promoter(world).promote(did, bad, operator())
    assert await status(world, did) == "current"
    assert [w.decision_id for w in await world.waiting.listing()] == [did]


async def test_a_system_id_given_as_a_module_is_refused(world: World) -> None:
    did = await world.record(1, None)
    with pytest.raises(BadPromotion):
        await promoter(world).promote(
            did, Promotion(systems=(), modules=(world.shop.id,), domain="architecture"), operator()
        )


async def test_an_empty_selection_has_the_given_text(world: World) -> None:
    did = await world.record(1, None)
    with pytest.raises(BadPromotion, match=r"^Select at least one system or module\.$"):
        await promoter(world).promote(
            did, Promotion(systems=(), modules=(), domain="architecture"), operator()
        )


async def test_an_open_domain_proposal_refuses_the_promotion(world: World) -> None:
    did = await world.record(1, None, new_domain=NewDomain("billing", "Money", "why"))
    with pytest.raises(DomainOpen, match="billing"):
        await promoter(world).promote(did, both(world), operator())
    assert await status(world, did) == "current"


async def test_the_domain_of_the_person_wins(world: World) -> None:
    did = await world.record(1, ScopeProposal(systems=(), modules=()))
    got = await promoter(world).promote(
        did, Promotion((world.shop.id,), (), domain="platform"), operator()
    )
    assert (await world.store.get_many([got]))[0].domain == "platform"


async def test_an_unknown_decision(world: World) -> None:
    with pytest.raises(LookupError):
        await promoter(world).promote(uuid4(), both(world), operator())


async def test_an_agent_cannot_promote(world: World) -> None:
    did = await world.record(1, None)
    with pytest.raises(AuthorityViolation):
        await promoter(world).promote(did, both(world), agent())
    assert await status(world, did) == "current"


async def test_the_part_is_stripped_before_it_goes_to_binnacle(world: World) -> None:
    target = await world.long_term("Old")
    did = await world.record(1, None)
    await promoter(world).promote(
        did,
        both(world, relation="partially_replaces", target=target, part=" the cache "),
        operator(),
    )
    replacers = (await world.store.history(target)).partial_replacers
    assert [r.part for r in replacers] == ["the cache"]  # type: ignore[attr-defined]


async def test_a_bad_promotion_wins_over_an_open_domain_proposal(world: World) -> None:
    did = await world.record(1, None, new_domain=NewDomain("billing", "Money", "why"))
    with pytest.raises(BadPromotion):
        await promoter(world).promote(
            did, Promotion(systems=(), modules=(), domain="architecture"), operator()
        )


async def test_an_open_domain_proposal_wins_over_an_unknown_decision(world: World) -> None:
    ghost = uuid4()
    await DomainsService(world.meridian, world.store).propose(NewDomain("billing", "M", "w"), ghost)
    with pytest.raises(DomainOpen):
        await promoter(world).promote(ghost, both(world), operator())


async def test_a_second_promotion_is_refused(world: World) -> None:
    did = await world.record(1, None)
    await promoter(world).promote(did, both(world), operator())
    with pytest.raises(InvalidTransition):
        await promoter(world).promote(did, both(world), operator())


async def test_an_unconfirmed_module_is_refused_by_name_and_nothing_is_promoted(
    world: World, systems: SystemsService, service: AuthoringService
) -> None:
    web = await planned_web(world, systems, service)
    did = await world.record(1, ScopeProposal(systems=(), modules=(web.id,)))
    with pytest.raises(BadPromotion, match=r"^Confirm Web in Systems first\.$"):
        await promoter(world).promote(
            did, Promotion(systems=(), modules=(web.id,), domain="architecture"), operator()
        )
    assert await status(world, did) == "current"
    assert [w.decision_id for w in await world.waiting.listing()] == [did]
