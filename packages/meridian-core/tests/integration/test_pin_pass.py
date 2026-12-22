"""The one-time pass over the not-pinned decisions (MERIDIAN-234)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from test_decisions_waiting import World, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_low_level_state import design, service  # noqa: F401 (fixtures)

from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.decisions.pin_pass import PassState, PinPass
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.domains.service import DomainsService

IDS = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def answer(did: str, **over: object) -> dict[str, object]:
    return {
        "id": did,
        "systems": [],
        "modules": ["Api"],
        "domain": "architecture",
        "new_domain": None,
        "reason": "It is about the API.",
    } | over


@dataclass
class Session:
    engine: "Engine"
    number: int
    prompts: list[str] = field(default_factory=list)

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        await asyncio.sleep(0)
        ids = list(dict.fromkeys(IDS.findall(prompt)))
        out = {"answers": self.engine.answers(self.number, ids)}
        return EngineTurn(ok=True, structured_output=out, reason=None, usage={})

    async def close(self) -> None:
        pass


@dataclass
class Engine:
    answers: Callable[[int, list[str]], list[dict[str, object]]] = lambda n, ids: [
        answer(i) for i in ids
    ]
    sessions: list[Session] = field(default_factory=list)

    async def open_session(self, **_: object) -> Session:
        self.sessions.append(Session(self, len(self.sessions) + 1))
        return self.sessions[-1]


def make(world: World, engine: Engine) -> PinPass:
    domains = DomainsService(world.meridian, world.store)
    return PinPass(
        UnpinnedDecisions(world.store, world.meridian, domains, world.catalog),
        PinProposer(engine),  # type: ignore[arg-type]
        world.meridian,
        domains,
        world.catalog,
    )


async def finished(run: PinPass) -> PassState:
    for _ in range(500):
        state = await run.state()
        if state.state == "idle":
            return state
        await asyncio.sleep(0.01)
    raise AssertionError("the pass did not end")


async def stored(world: World, ids: list[UUID]) -> dict[UUID, object]:
    return await world.meridian.decision_proposals_of(ids)  # type: ignore[return-value]


async def test_45_decisions_make_3_sessions_and_45_proposals(world: World) -> None:
    ids = [await world.long_term(f"D{n}") for n in range(45)]
    engine = Engine()
    run = make(world, engine)
    assert (await run.state()) == PassState("idle", 45, None)
    assert run.start() is True
    assert (await finished(run)) == PassState("idle", 0, None)
    assert len(engine.sessions) == 3
    rows = await world.meridian.decision_proposals_of(ids)
    assert len(rows) == 45
    one = rows[ids[0]].proposal
    assert one.modules == (world.api.id,) and one.relation == "new"
    assert (one.domain, one.reason) == ("architecture", "It is about the API.")
    await run.aclose()


async def test_a_second_start_while_it_runs_sends_nothing(world: World) -> None:
    for n in range(25):
        await world.long_term(f"D{n}")
    engine = Engine()
    run = make(world, engine)
    assert run.start() is True
    assert run.start() is False
    await finished(run)
    assert len(engine.sessions) == 2
    await run.aclose()


async def test_a_batch_with_a_bad_answer_two_times_stores_nothing_and_the_next_is_stored(
    world: World,
) -> None:
    ids = [await world.long_term(f"D{n}") for n in range(25)]

    def answers(number: int, got: list[str]) -> list[dict[str, object]]:
        return [answer(i, modules=["ghost"] if number == 1 else ["Api"]) for i in got]

    engine = Engine(answers)
    run = make(world, engine)
    run.start()
    state = await finished(run)
    assert len(engine.sessions) == 2 and len(engine.sessions[0].prompts) == 2
    stored_ids = set(await world.meridian.decision_proposals_of(ids))
    assert len(stored_ids) == 5  # the first batch (the newest 20) failed; 5 are left over
    assert state.left == 20 and state.error is not None and "`ghost`" in state.error
    await run.aclose()


async def test_a_new_domain_is_proposed_once_for_the_decision(world: World) -> None:
    did = await world.long_term("Private")
    new = {"name": "privacy", "definition": "How data is kept.", "reason": "None fits."}
    engine = Engine(lambda n, ids: [answer(i, domain="", new_domain=new) for i in ids])
    run = make(world, engine)
    run.start()
    await finished(run)
    domains = DomainsService(world.meridian, world.store)
    target = (await domains.targets([did]))[did]
    assert target.proposed == "privacy" and target.open
    (row,) = (await world.meridian.decision_proposals_of([did])).values()
    assert row.proposal.domain == "privacy"
    await run.aclose()


async def test_a_pass_that_failed_can_start_again_and_goes_on(world: World) -> None:
    ids = [await world.long_term(f"D{n}") for n in range(3)]
    bad = True

    def answers(number: int, got: list[str]) -> list[dict[str, object]]:
        return [answer(i, modules=["ghost"] if bad else ["Api"]) for i in got]

    run = make(world, Engine(answers))
    run.start()
    assert (await finished(run)).left == 3
    bad = False
    run.start()
    assert (await finished(run)) == PassState("idle", 0, None)
    assert len(await world.meridian.decision_proposals_of(ids)) == 3
    await run.aclose()


async def test_the_state_says_running_while_it_works(world: World) -> None:
    await world.long_term("D")
    gate = asyncio.Event()
    inner = Engine()
    real = inner.open_session

    async def slow(**kw: object) -> Session:
        await gate.wait()
        return await real(**kw)

    inner.open_session = slow  # type: ignore[method-assign]
    run = make(world, inner)
    run.start()
    assert (await run.state()).state == "running"
    gate.set()
    await finished(run)
    await run.aclose()


async def test_a_failure_of_the_domain_proposal_leaves_the_decision_with_no_proposal(
    world: World,
) -> None:
    did = await world.long_term("Private")
    new = {"name": "privacy", "definition": "How data is kept.", "reason": "None fits."}
    engine = Engine(lambda n, ids: [answer(i, domain="", new_domain=new) for i in ids])
    run = make(world, engine)
    real = DomainsService.propose

    async def broken(*_: object) -> None:
        raise RuntimeError("store down")

    DomainsService.propose = broken  # type: ignore[method-assign,assignment]
    try:
        run.start()
        state = await finished(run)
    finally:
        DomainsService.propose = real  # type: ignore[method-assign]
    assert state.left == 1 and state.error == "store down"
    assert await world.meridian.decision_proposals_of([did]) == {}
    run.start()  # a retry stores both
    assert (await finished(run)).left == 0
    await run.aclose()


async def test_the_proposer_gets_the_systems_of_each_module(world: World) -> None:
    await world.long_term("D")
    await world.meridian.add_members(world.shop.id, [world.api.id])
    seen: list[object] = []

    async def spy(batch: object, entries: object, domains: object, systems_of: object) -> dict:  # type: ignore[type-arg]
        seen.append(systems_of)
        return {}

    domains = DomainsService(world.meridian, world.store)
    run = PinPass(
        UnpinnedDecisions(world.store, world.meridian, domains, world.catalog),
        spy,
        world.meridian,
        domains,
        world.catalog,
    )
    run.start()
    await finished(run)
    (got,) = seen
    assert got[world.api.id] == ("Shop",) and got[world.store_module.id] == ()  # type: ignore[index]
    await run.aclose()


async def test_a_pass_that_ends_during_the_read_is_not_idle_with_a_stale_list(
    world: World,
) -> None:
    """The last poll: the list is read while the last batch stores. The answer must not say
    "idle" with the decisions of that stale list still left; the next poll has both right."""
    await world.long_term("D0")
    run = make(world, Engine())
    real = run._unpinned.listing

    async def slow() -> list[object]:
        rows = await real()  # read before the pass stores its proposal
        if (task := run._task) is not None and task is not asyncio.current_task():
            await task
        return rows  # type: ignore[return-value]

    run._unpinned.listing = slow  # type: ignore[method-assign,assignment]
    assert run.start() is True
    await asyncio.sleep(0)  # the pass starts and reads its own list
    rows, state = await run.view()
    assert (state.state, state.left) == ("running", 1)
    assert [r.proposal for r in rows] == [None]
    assert (await run.state()) == PassState("idle", 0, None)
