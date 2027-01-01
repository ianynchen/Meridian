"""The owner's decision on an outside problem (MERIDIAN-296): the real store and ticket service,
with fake trackers."""

import asyncio
from collections.abc import AsyncIterator, Collection
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from metric_recorder import MetricRecorder
from psycopg.errors import CheckViolation, UndefinedTable
from test_development_store import make_tdd, new_run
from test_ticket_service import ORIGIN, TRACKERS, FakeTracker, Hub
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.development.outsideproblems import OutsideProblems, Problem, problem_key
from meridian.application.development.ports import (
    DevelopmentRefused,
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    ProblemRow,
)
from meridian.application.docmodel import load_declaration
from meridian.application.request_cache import request_cache
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import TicketBody, TicketHandle, WorkOrderRef
from meridian.application.tickets.service import TicketService
from meridian.application.trackers import IssuesTarget

TARGET = IssuesTarget("github.com", "acme/billing")
LINK = "https://meridian.test/wo"
OWNER = "human:op"
TAX = NewFinding(
    "coder", "pre_existing", "Tax is rounded before the sum.", "Wrong by some cents.",
    path="billing/invoice.py", line=88, quote="total = round(tax)",
)  # fmt: skip


class World:
    def __init__(self, store: MeridianStore, hub: Hub, tickets: TicketService, tdd: UUID) -> None:
        self.store, self.hub, self.tdd = store, hub, tdd
        self.problems = OutsideProblems(store, tickets)
        self._repo = new_run("WO-0").repo_id  # each run is in this repo

    async def run(self, work_order: str = "WO-1") -> DevRunRow:
        new = replace(new_run(work_order), repo_id=self._repo)
        [run] = await self.store.start_development(self.tdd, 1, [new])
        return run

    async def add(self, run: DevRunRow, *findings: NewFinding) -> list[FindingRow]:
        return await self.store.add_findings(run.id, findings, round=0, sha="h1", actor="agent")

    async def of(self, run: DevRunRow) -> list[Problem]:
        return await self.problems.of(run, await self.store.findings(run.id))

    async def ticket(self, run: DevRunRow, f: FindingRow) -> None:
        await self.problems.make_ticket(run, f, TARGET, link=LINK, actor=OWNER)

    async def row(self, run: DevRunRow, f: FindingRow) -> ProblemRow | None:
        key = problem_key(run.repo_id, f)
        return (await self.store.problems([key])).get(key)

    async def presses(self, run: DevRunRow) -> list[tuple[str, str]]:
        events = await self.store.dev_events(run.id)
        return [(e.actor, e.kind) for e in events if e.kind.startswith("problem_")]


@pytest.fixture
async def world(
    meridian_store: MeridianStore, queue: WorkQueueService, tmp_path: Path
) -> AsyncIterator[World]:
    hub = Hub()
    documents = AuthoringService(meridian_store, load_declaration())
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60, TRACKERS)
    tickets = TicketService(meridian_store, documents, queue, systems, TRACKERS, hub, ORIGIN)
    yield World(meridian_store, hub, tickets, await make_tdd(meridian_store))
    await systems.aclose()


async def test_findings_with_one_key_are_one_problem(world: World) -> None:
    run = await world.run()
    first, _, second, other = await world.add(
        run, TAX, replace(TAX, severity="nit"),
        replace(TAX, source="reviewer", line=90, scenario="The sum is wrong."),
        replace(TAX, path="b.py"),
    )  # fmt: skip
    await world.store.set_finding(first.id, "fixed")
    found = await world.of(run)
    assert [[f.id for f in p.findings] for p in found] == [[first.id, second.id], [other.id]]
    assert [p.row for p in found] == [None, None]


@pytest.mark.parametrize(
    ("state", "shown"),
    [
        ("open", False), ("disputed", False), ("dispute_rejected", False), ("fixed", False),
        ("overruled", True), ("dropped", True),
    ],
)  # fmt: skip
async def test_a_problem_that_the_run_handles_as_important_is_not_on_the_page(
    world: World, state: str, shown: bool
) -> None:
    run = await world.run()
    handled = replace(TAX, severity="important", source="reviewer", line=90)
    _, important = await world.add(run, TAX, handled)
    await world.store.set_finding(important.id, state)  # type: ignore[arg-type]
    assert bool(await world.of(run)) is shown


async def test_a_press_of_this_run_keeps_its_problem_on_the_page(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    await world.problems.drop(run, f, actor=OWNER)
    await world.add(run, replace(TAX, severity="important", source="reviewer"))
    [problem] = await world.of(run)
    assert problem.row is not None and problem.row.state == "dropped"


async def test_a_dropped_and_a_fixed_finding_ask_for_no_press(world: World) -> None:
    run = await world.run()
    dropped, fixed = await world.add(run, TAX, replace(TAX, path="b.py"))
    await world.store.set_finding(dropped.id, "dropped")
    await world.store.set_finding(fixed.id, "fixed")
    assert await world.of(run) == []


@pytest.mark.parametrize("press", ["ticket", "dropped"])
async def test_a_decided_problem_is_only_on_the_work_order_of_the_press(
    world: World, press: str
) -> None:
    one, two = await world.run("WO-1"), await world.run("WO-2")
    [f] = await world.add(one, TAX)
    await world.add(two, TAX)
    if press == "ticket":
        await world.ticket(one, f)
    else:
        await world.problems.drop(one, f, actor=OWNER)
    await world.store.set_finding(f.id, "fixed")  # the result stays on the page
    [problem] = await world.of(one)
    assert problem.row is not None and problem.row.state == press
    assert await world.of(two) == []


async def test_a_failed_press_of_another_run_decides_nothing(world: World) -> None:
    one, two = await world.run("WO-1"), await world.run("WO-2")
    [f] = await world.add(one, TAX)
    [g] = await world.add(two, TAX)
    world.hub.refuse.add("github.com")
    await world.ticket(one, f)
    [mine], [theirs] = await world.of(one), await world.of(two)
    assert mine.row is not None and mine.row.state == "failed"
    assert theirs.row is None  # the error is on the page of its press only
    world.hub.refuse.clear()
    await world.ticket(two, g)
    row = await world.row(two, g)
    assert row is not None and (row.state, row.run_id, row.finding_id) == ("ticket", two.id, g.id)


async def test_a_press_makes_a_ticket(
    world: World, monkeypatch: pytest.MonkeyPatch, measured: MetricRecorder
) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    before: list[ProblemRow | None] = []
    create = FakeTracker.create

    async def watched(
        self: FakeTracker, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str
    ) -> TicketHandle:
        before.append(await world.row(run, f))
        return await create(self, wo, body, dedupe_key=dedupe_key)

    monkeypatch.setattr(FakeTracker, "create", watched)
    with request_cache():
        assert (await world.of(run))[0].row is None
        await world.ticket(run, f)
        [problem] = await world.of(run)  # the read after the press is new
    [pending] = before
    assert pending is not None and pending.state == "pending"
    row = problem.row
    assert row is not None and row.decided_at is not None
    assert (row.state, row.number, row.url, row.external_id, row.target, row.error) == (
        "ticket", "#1", "https://github.com/acme/billing/1", "id-1", TARGET.target, None
    )  # fmt: skip
    assert (row.repo_id, row.path, row.quote, row.run_id, row.finding_id, row.actor) == (
        run.repo_id, TAX.path, TAX.quote, run.id, f.id, OWNER
    )  # fmt: skip
    assert await world.presses(run) == [(OWNER, "problem_ticket")]
    assert world.hub.calls == [("create", "WO-1", TARGET.target)]
    _, body = world.hub.tickets[row.key]
    assert body.title == "invoice.py: Tax is rounded before the sum."
    assert LINK in body.markdown and body.markdown.endswith(f"\nmeridian-key: {row.key}")
    [point] = list(measured.metrics()[0]["meridian.outside_problems"].data.data_points)
    assert dict(point.attributes or {}) == {
        "meridian.result": "ticket", "meridian.source": "coder"
    }  # fmt: skip


async def test_an_error_of_the_tracker_is_on_the_row_and_the_next_press_goes_on(
    world: World,
) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    world.hub.refuse.add("github.com")
    await world.ticket(run, f)
    row = await world.row(run, f)
    assert row is not None
    assert (row.state, row.error, row.url) == ("failed", "GitHub refused the token (401)", None)
    world.hub.refuse.clear()
    await world.ticket(run, f)
    row = await world.row(run, f)
    assert row is not None and (row.state, row.error) == ("ticket", None)
    assert await world.presses(run) == [(OWNER, "problem_ticket")] * 2


async def test_a_strange_reply_of_the_tracker_is_a_failed_press(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def strange(self: FakeTracker, dedupe_key: str) -> TicketHandle | None:
        raise KeyError("sequence_id")

    monkeypatch.setattr(FakeTracker, "find", strange)
    run = await world.run()
    [f] = await world.add(run, TAX)
    await world.ticket(run, f)
    row = await world.row(run, f)
    assert row is not None and (row.state, row.error) == ("failed", "KeyError: 'sequence_id'")


async def test_a_lost_reply_gives_no_second_ticket(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    world.hub.gate = asyncio.Event()
    lost = asyncio.create_task(world.ticket(run, f))
    async with asyncio.timeout(10):
        while (row := await world.row(run, f)) is None:
            await asyncio.sleep(0.01)
    # GitHub makes the ticket; Meridian stops before the reply
    handle = TicketHandle("github.com", TARGET.target, "id-9", "#9", "https://github.com/9")
    world.hub.tickets[row.key] = (handle, TicketBody("t", "m"))
    lost.cancel()
    with pytest.raises(asyncio.CancelledError):
        await lost
    row = await world.row(run, f)
    assert row is not None and row.state == "pending"
    await world.ticket(run, f)
    row = await world.row(run, f)
    assert row is not None and (row.state, row.number) == ("ticket", "#9")
    assert world.hub.of("create") == []


async def test_two_presses_at_one_time_make_one_ticket(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    await asyncio.gather(world.ticket(run, f), world.ticket(run, f))
    row = await world.row(run, f)
    assert row is not None and (row.state, row.number) == ("ticket", "#1")
    assert len(world.hub.of("create")) == 1
    assert await world.presses(run) == [(OWNER, "problem_ticket")]


async def test_a_slow_tracker_holds_no_press_on_another_problem(world: World) -> None:
    run = await world.run()
    slow, other = await world.add(run, TAX, replace(TAX, path="b.py"))
    world.hub.gate = asyncio.Event()
    waits = asyncio.create_task(world.ticket(run, slow))
    try:
        async with asyncio.timeout(10):
            while await world.row(run, slow) is None:
                await asyncio.sleep(0.01)
            await world.problems.drop(run, other, actor=OWNER)
        assert not waits.done()
    finally:
        world.hub.gate.set()
        await waits
    states = [
        row and row.state for row in (await world.row(run, slow), await world.row(run, other))
    ]
    assert states == ["ticket", "dropped"]


async def test_a_failed_ticket_of_a_dropped_problem_stays_on_the_page(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    await world.problems.drop(run, f, actor=OWNER)
    await world.store.set_finding(f.id, "fixed")
    world.hub.refuse.add("github.com")
    await world.ticket(run, f)
    [problem] = await world.of(run)
    assert problem.row is not None
    assert (problem.row.state, problem.row.error) == ("failed", "GitHub refused the token (401)")


async def test_a_drop_can_still_become_a_ticket_but_not_back(
    world: World, measured: MetricRecorder
) -> None:
    run = await world.run()
    [f] = await world.add(run, replace(TAX, source="reviewer:security"))
    for _ in range(2):  # the second press changes nothing
        await world.problems.drop(run, f, actor=OWNER)
    row = await world.row(run, f)
    assert row is not None and (row.state, row.target, row.actor) == ("dropped", None, OWNER)
    await world.ticket(run, f)
    row = await world.row(run, f)
    assert row is not None and row.state == "ticket"
    with pytest.raises(DevelopmentRefused, match=r"^This problem has a ticket\.$"):
        await world.problems.drop(run, f, actor=OWNER)
    assert await world.row(run, f) == row
    assert [kind for _, kind in await world.presses(run)] == ["problem_drop", "problem_ticket"]
    points: list[Any] = list(measured.metrics()[0]["meridian.outside_problems"].data.data_points)
    assert sorted((*p.attributes.values(), p.value) for p in points) == [
        ("dropped", "reviewer", 1),
        ("ticket", "reviewer", 1),
    ]


async def test_an_audit_problem_is_stored_with_its_own_text(world: World) -> None:
    run = await world.run()
    [f] = await world.add(
        run, NewFinding("gate:audit", "pre_existing", "a 1.0: X", detail={"problem": "a X"})
    )
    await world.problems.drop(run, f, actor=OWNER)
    row = await world.row(run, f)
    assert row is not None and (row.path, row.quote) == (None, "a X")


def sample(run: DevRunRow, f: FindingRow) -> ProblemRow:
    return ProblemRow(
        key="k", repo_id=run.repo_id, path=None, quote="q", run_id=run.id, finding_id=f.id,
        state="dropped", actor=OWNER,
    )  # fmt: skip


async def test_the_row_and_its_event_are_one_transaction(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    with pytest.raises(CheckViolation):
        bad: Any = "open"
        await world.store.write_problem(
            replace(sample(run, f), state=bad), NewEvent(OWNER, "problem_drop")
        )
    assert await world.presses(run) == []
    assert await world.store.problems([]) == {}


async def test_the_keys_can_be_any_collection_in_a_request(world: World) -> None:
    run = await world.run()
    [f] = await world.add(run, TAX)
    await world.store.write_problem(sample(run, f), None)
    kinds: list[Collection[str]] = [["k"], ("k",), {"k"}, {"k": 1}.keys()]
    with request_cache():
        for keys in kinds:
            assert list(await world.store.problems(keys)) == ["k"]


@pytest.mark.fresh_schema
async def test_migration_0062_makes_and_drops_the_table(world: World) -> None:
    store = world.store

    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(
            lambda m: m.id == "0062-outside-problems"
        )
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    await asyncio.to_thread(run, "rollback")
    with pytest.raises(UndefinedTable):
        await store.problems(["k"])
    await asyncio.to_thread(run, "apply")
    assert await store.problems(["k"]) == {}
