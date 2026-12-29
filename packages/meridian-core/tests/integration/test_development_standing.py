"""The standing of a TDD's work orders, the tickets that stay done, the halt and the hold
(MERIDIAN-276), through the real store, authoring and ticket services."""

import asyncio
from uuid import UUID

import pytest
from test_development_service import (  # noqa: F401
    FakeEngine,
    Host,
    Make,
    engine,
    gate_tools,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    tickets_done,
    tools,
    view_of,
)
from test_development_store import make_tdd, new_run
from test_integration_plan_checks import IWO, W1B, Integration, design  # noqa: F401
from test_low_level_state import C2, C3, service  # noqa: F401
from test_ticket_service import Hub, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3, a_plan, three

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.development import service as development_service
from meridian.application.development.ports import ACTIVE
from meridian.application.development.service import DevelopmentRefused, DevelopmentService
from meridian.application.development.standing import Standing
from meridian.application.identity import operator
from meridian.application.placement.step import PlacementStep
from meridian.application.projects.service import ProjectRefused, ProjectsService
from meridian.application.projects.system import ProjectSystems
from meridian.application.systems.service import SystemsService, Tag
from meridian.application.tickets.service import TicketService

ME = operator()
HELD = "Open the project again first."
ALL = sorted([W1, W1B, W3, W2, IWO])


@pytest.fixture
def reads(tickets: TicketService, monkeypatch: pytest.MonkeyPatch) -> list[str]:  # noqa: F811
    """The work orders whose ticket was read, in order."""
    seen: list[str] = []
    real = tickets.read_status

    async def counted(link):  # type: ignore[no-untyped-def]
        seen.append(link.work_order)
        return await real(link)

    monkeypatch.setattr(tickets, "read_status", counted)
    return seen


async def standing_of(dev: DevelopmentService, tdd: UUID) -> Standing:
    found = await asyncio.wait_for(dev.standing(tdd), 10)
    assert found is not None
    return found


def complete_in(standing: Standing) -> list[str]:
    return sorted(o.work_order for o in standing.orders if o.complete)


async def refreshed(dev: DevelopmentService, *tdds: UUID) -> None:
    dev.refresh_tickets_soon(tdds)
    await dev.wait_idle()


# -- the standing


async def test_no_queue_is_no_standing(make: Make, design: Integration) -> None:  # noqa: F811
    assert await make().standing(design.tdd) is None


async def test_the_standing_is_what_the_plans_page_shows(
    make: Make, ready: Integration, engine: FakeEngine  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=1)
    standing = await standing_of(dev, ready.tdd)
    assert (standing.start.wave, standing.start.on) == (1, True)
    assert (standing.paused, standing.out_of_date) == (False, False)
    gate = engine.hold(W1)
    await dev.start_wave(ready.tdd, 1, ME)
    await engine.started(W1)
    standing, view = await standing_of(dev, ready.tdd), await view_of(dev, ready.tdd)
    assert [(o.work_order, o.wave, o.tag) for o in standing.orders] == [
        (r.work_order, r.wave, r.tag) for r in view.runs
    ]
    assert standing.start == view.start
    assert [o.work_order for o in standing.orders if o.active] == [W1]
    assert {o.work_order: o.repo for o in standing.orders} == {
        W1: "api", W1B: "api", W3: "web", W2: "store", IWO: None,
    }  # fmt: skip
    gate.set()
    await dev.wait_idle()


async def test_an_entry_in_no_wave_is_there(
    make: Make, meridian_store: MeridianStore, queue: WorkQueueService, shop: UUID,  # noqa: F811
    service: AuthoringService, systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    parts = await three(service, meridian_store)
    await PlacementStep(service, systems).try_now(parts.tdd)
    for component in (C2, C3):  # Api has no plan: W2 waits
        await a_plan(service, meridian_store, parts.low[component])
    await queue.build(parts.tdd, ME)
    standing = await standing_of(make(), parts.tdd)
    assert [(o.work_order, o.wave, o.complete) for o in standing.orders] == [
        (W3, 1, False), (W2, None, False),
    ]  # fmt: skip
    assert standing.orders[1].tag == Tag("none", "not started")


async def test_the_standing_never_waits_for_a_tracker(
    make: Make, ready: Integration, tickets: TicketService,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    asked: list[str] = []

    async def never(link):  # type: ignore[no-untyped-def]
        asked.append(link.work_order)
        await asyncio.Event().wait()

    monkeypatch.setattr(tickets, "read_status", never)
    dev = make()
    await standing_of(dev, ready.tdd)
    assert asked == []
    dev.refresh_tickets_soon([ready.tdd])
    async with asyncio.timeout(10):
        while sorted(asked) != ALL:
            await asyncio.sleep(0.01)
    await standing_of(dev, ready.tdd)
    await asyncio.wait_for(dev.aclose(), 10)  # the stop ends the read
    assert dev._tasks == set()
    dev.refresh_tickets_soon([ready.tdd])
    assert dev._tasks == set()


# -- the tickets


async def test_a_done_ticket_stays_done_after_a_restart(
    make: Make, ready: Integration, tickets: TicketService, hub: Hub,  # noqa: F811
    reads: list[str],
) -> None:  # fmt: skip
    await tickets_done(tickets, hub, ready.tdd, W1, W2)
    await refreshed(make(), ready.tdd)
    hub.status.clear()  # opened again: the stored state stays
    reads.clear()
    dev = make(poll=0.0)
    assert complete_in(await standing_of(dev, ready.tdd)) == sorted([W1, W2])
    await refreshed(dev, ready.tdd)
    assert sorted(reads) == sorted([W1B, W3, IWO])
    assert complete_in(await standing_of(dev, ready.tdd)) == sorted([W1, W2])


async def test_a_refresh_reads_each_ticket_once_in_each_state_of_the_queue(
    make: Make, ready: Integration, reads: list[str]  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3)
    dev.refresh_tickets_soon([ready.tdd])  # never started
    await refreshed(dev, ready.tdd)
    assert sorted(reads) == ALL
    await dev.start_wave(ready.tdd, 1, ME)
    await dev.wait_idle()
    await dev.pause(ready.tdd, ME)
    reads.clear()
    await refreshed(dev, ready.tdd)
    assert reads == []
    await refreshed(make(), ready.tdd)  # paused, and nothing was read yet
    assert sorted(reads) == ALL


async def test_an_error_keeps_the_last_state_and_stops_no_other(
    make: Make, ready: Integration, tickets: TicketService, hub: Hub,  # noqa: F811
    meridian_store: MeridianStore, caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    dev = make(poll=0.0)
    await tickets_done(tickets, hub, ready.tdd, W1, W2)
    await refreshed(dev, ready.tdd)
    hub.refuse.add("github.com")
    await tickets_done(tickets, hub, ready.tdd, IWO)  # in Plane
    prd = await make_tdd(meridian_store, "Other")  # no TDD: its read raises
    await refreshed(dev, prd, ready.tdd)
    assert complete_in(await standing_of(dev, ready.tdd)) == sorted([W1, W2, IWO])
    assert str(prd) in caplog.text


async def test_a_large_queue_reads_few_tickets_at_the_same_time(
    make: Make, ready: Integration, tickets: TicketService,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    now, most, read = 0, 0, 0

    async def slow(link):  # type: ignore[no-untyped-def]
        nonlocal now, most, read
        now, read = now + 1, read + 1
        most = max(most, now)
        await asyncio.sleep(0.01)
        now -= 1
        return "not_started"

    monkeypatch.setattr(tickets, "read_status", slow)
    monkeypatch.setattr(development_service, "TICKET_READS", 2)
    await refreshed(make(), ready.tdd)
    assert (read, most) == (len(ALL), 2)


async def test_one_refresh_goes_at_a_time(
    make: Make, ready: Integration, tickets: TicketService,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    dev, asked, answer = make(poll=0.0), 0, asyncio.Event()

    async def slow(link):  # type: ignore[no-untyped-def]
        nonlocal asked
        asked += 1
        await answer.wait()
        return "not_started"

    monkeypatch.setattr(tickets, "read_status", slow)
    monkeypatch.setattr(development_service, "TICKET_READS", 2)
    dev.refresh_tickets_soon([ready.tdd])
    async with asyncio.timeout(10):
        while asked < 2:
            await asyncio.sleep(0.01)
    dev.refresh_tickets_soon([ready.tdd])  # the next read of the page
    await asyncio.sleep(0.3)
    assert asked == 2
    answer.set()
    await dev.wait_idle()
    assert asked == len(ALL)

    real = dev._refresh

    async def broken(tdd_ids: object) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(dev, "_refresh", broken)
    await refreshed(dev, ready.tdd)
    monkeypatch.setattr(dev, "_refresh", real)
    await refreshed(dev, ready.tdd)
    assert asked == 2 * len(ALL)


async def test_a_cancelled_read_is_read_again(
    make: Make, ready: Integration, tickets: TicketService, reads: list[str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    dev, counted, asked = make(), tickets.read_status, asyncio.Event()

    async def never(link):  # type: ignore[no-untyped-def]
        asked.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(tickets, "read_status", never)
    page = asyncio.create_task(dev.view(ready.tdd))
    await asyncio.wait_for(asked.wait(), 10)
    page.cancel()
    with pytest.raises(asyncio.CancelledError):
        await page
    monkeypatch.setattr(tickets, "read_status", counted)
    await refreshed(dev, ready.tdd)
    assert sorted(reads) == ALL


async def test_the_standing_does_not_ask_for_the_again_button(
    make: Make, ready: Integration, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    dev = make(engine=FakeEngine(fail=RuntimeError("down")), parallel=3)
    await dev.start_wave(ready.tdd, 1, ME)
    await dev.wait_idle()
    tags = [r.tag for r in (await view_of(dev, ready.tdd)).runs]

    async def refused(*_: object) -> None:
        raise AssertionError("not for a tag")

    monkeypatch.setattr(dev, "_again_reason", refused)
    monkeypatch.setattr(dev, "_red_base", refused)
    assert [o.tag for o in (await standing_of(dev, ready.tdd)).orders] == tags


# -- the halt


async def test_a_halt_and_a_take_at_the_same_time(meridian_store: MeridianStore) -> None:
    for n in range(20):
        tdd = await make_tdd(meridian_store, f"T{n}")
        await meridian_store.start_development(tdd, 1, [new_run("WO-1")])
        taken, halted = await asyncio.gather(
            meridian_store.take_waiting(100), meridian_store.halt_development(tdd)
        )
        queue = await meridian_store.dev_queue(tdd)
        assert queue is not None
        assert (taken is None) == halted == queue.paused


async def test_a_halt_waits_for_no_run_and_pauses(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=1)
    await dev.halt(ready.tdd)  # no queue is started: nothing to pause
    assert await meridian_store.dev_queue(ready.tdd) is None
    gate = engine.hold(W1)
    await dev.start_wave(ready.tdd, 1, ME)
    await engine.started(W1)
    with pytest.raises(DevelopmentRefused, match="^An agent works on a work order now$"):
        await dev.halt(ready.tdd)
    assert not (await standing_of(dev, ready.tdd)).paused
    gate.set()
    await dev.wait_idle()
    await dev.halt(ready.tdd)
    assert (await standing_of(dev, ready.tdd)).paused


# -- the hold


async def test_a_hold_refuses_each_start(
    make: Make, ready: Integration, tickets: TicketService, hub: Hub,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    dev = make(engine=FakeEngine(fail=RuntimeError("down")), parallel=3)
    reason: str | None = HELD
    asked: list[UUID] = []

    async def hold(tdd_id: UUID) -> str | None:
        asked.append(tdd_id)
        return reason

    dev.use_hold(hold)
    with pytest.raises(DevelopmentRefused, match=f"^{HELD}$"):
        await dev.start_wave(ready.tdd, 1, ME)
    assert await meridian_store.dev_queue(ready.tdd) is None
    reason = None
    await dev.start_wave(ready.tdd, 1, ME)
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed"
    reason = HELD
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    await dev.poll_once()  # the queue is not paused
    assert W2 not in [r.work_order for r in await meridian_store.dev_runs(ready.tdd)]
    await dev.pause(ready.tdd, ME)
    with pytest.raises(DevelopmentRefused, match=f"^{HELD}$"):
        await dev.resume(ready.tdd, ME)
    assert (await standing_of(dev, ready.tdd)).paused
    with pytest.raises(DevelopmentRefused, match=f"^{HELD}$"):
        await dev.start_again(run.id, ME)
    assert set(asked) == {ready.tdd}


async def test_a_wave_whose_tickets_were_read_during_the_mark_does_not_start(
    make: Make, ready: Integration, tickets: TicketService,  # noqa: F811
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    dev = make()
    held: list[str] = []

    async def hold(_: UUID) -> str | None:
        return held[0] if held else None

    async def marked_meanwhile(link):  # type: ignore[no-untyped-def]
        held.append(HELD)
        return "not_started"

    dev.use_hold(hold)
    monkeypatch.setattr(tickets, "read_status", marked_meanwhile)
    with pytest.raises(DevelopmentRefused, match=f"^{HELD}$"):
        await dev.start_wave(ready.tdd, 1, ME)
    assert await meridian_store.dev_queue(ready.tdd) is None


async def test_a_marked_project_starts_nothing_until_it_is_open_and_resumed(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore  # noqa: F811
) -> None:  # fmt: skip
    documents, table = DocumentReads(meridian_store), ProjectTable(meridian_store)
    dev = make(parallel=1)
    projects = ProjectsService(
        table, documents, meridian_store, ProjectSystems(table, documents, meridian_store), dev
    )
    dev.use_hold(projects.hold)
    root = await documents.document(ready.tdd)
    while root.parent_id is not None:
        root = await documents.document(root.parent_id)
    gate = engine.hold(W1)
    await dev.start_wave(ready.tdd, 1, ME)
    await engine.started(W1)
    with pytest.raises(ProjectRefused, match="^An agent works on this project$"):
        await projects.mark(root.id, "stopped", ME)
    assert [r.mark for r in await table.projects() if r.id == root.id] == [None]
    await dev.pause(ready.tdd, ME)
    gate.set()
    await dev.wait_idle()
    await projects.mark(root.id, "stopped", ME)
    for press_ in (dev.resume(ready.tdd, ME), dev.start_wave(ready.tdd, 1, ME)):
        with pytest.raises(DevelopmentRefused, match=f"^{HELD}$"):
            await press_
    await projects.reopen(root.id, ME)
    assert (await standing_of(dev, ready.tdd)).paused
    assert not {r.state for r in await meridian_store.dev_runs(ready.tdd)} & ACTIVE
    await dev.resume(ready.tdd, ME)
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
