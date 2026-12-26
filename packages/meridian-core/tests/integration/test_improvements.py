"""Improvements as the database records them (MERIDIAN-259)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import product
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg import OperationalError
from test_improvement_replay import TEXTS, Engine, case, gone, replay
from test_prompt_versions import change_file, new_texts
from test_prompt_versions import ended as ended_with_a_gain
from test_review_quality import (
    NOT_DECIDED,
    NOTHING,
    USEFUL,
    WRONG_DOCUMENT,
    Saved,
)

import meridian.application.improvement.improvements as improvements_module
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    part_texts,
    review_files,
    texts_in_use,
)
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import engine, operator
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.improvements import (
    Improvements,
    ImprovementSettings,
    NotReady,
    NotRunning,
    Order,
    Readiness,
)
from meridian.application.improvement.ports import ImprovementRuns, RunningStep
from meridian.application.improvement.replay import ReplayFailed
from meridian.application.improvement.report import ImprovementReport, TriedText
from meridian.application.improvement.versions import PromptVersions
from meridian.application.ports import APPRAISAL_FORMS, APPRAISAL_NEEDS
from meridian.application.review_quality import count_items

BETTER = Verdict("clearly-better", (), 0.5, 0.01)
Work = Callable[[Any], Awaitable[Verdict]]


@dataclass
class World:
    """The service on the real store. `work` is what an improvement does; it gets `progress`."""

    store: MeridianStore
    saved: Saved
    work: Work
    after: int = 1
    automatic: bool = False
    engines: int = 0
    begun: asyncio.Event = field(default_factory=asyncio.Event)
    orders: list[Order] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.table = ImprovementTable(self.store)
        self.versions = PromptVersions(PromptVersionTable(self.store))
        self.improvements = Improvements(
            self.table,
            self.versions,
            self.make,
            lambda: ImprovementSettings(self.after, 7, self.automatic),
        )

    @asynccontextmanager
    async def make(self, order: Order) -> AsyncIterator[Any]:
        world = self
        self.orders.append(order)
        self.engines += 1

        class Improver:
            async def improve(self, texts: Mapping[str, str], progress: Any) -> Verdict:
                assert texts == texts_in_use(REVIEW_PARTS)
                world.begun.set()
                return await world.work(progress)

        try:
            yield Improver()
        finally:
            await asyncio.sleep(0)
            self.engines -= 1

    async def reviews(self, count: int, answers: list[dict[str, str]] | None = None) -> None:
        doc = await self.saved.document()
        for _ in range(count):
            await self.judged(doc, [NOTHING] if answers is None else answers)

    async def judged(self, doc: UUID, answers: list[dict[str, str]]) -> None:
        await self.judge(doc, await self.saved.review(doc), answers)

    async def judge(self, doc: UUID, run: UUID, answers: list[dict[str, str]]) -> None:
        rows = await self.saved.items(doc, "raised", run, answers)
        assert all(row.run_id == run for row in rows)
        await self.saved.add(doc, "round", {}, run, created_at=datetime.now(UTC))

    async def gain(self) -> UUID:
        """An improvement that ended now, with a better text."""
        now = datetime.now(UTC)
        return await ended_with_a_gain(self.table, started_at=now, ended_at=now)

    async def start(self) -> UUID:
        self.begun.clear()
        found = await self.improvements.start(operator())
        async with asyncio.timeout(10):
            await self.begun.wait()
        return found

    async def ended(self) -> Any:
        """The newest one, when it has ended."""
        async with asyncio.timeout(10):
            while (row := (await self.improvements.list())[0]).state == "running":
                await asyncio.sleep(0.01)
        return row


def report(**over: Any) -> ImprovementReport:
    start = TriedText(part_texts(REVIEW_PARTS), "", {"one": 0.5}, None)
    new = TriedText({"review-find.md": "New."}, "It is short.", {"one": 0.75}, 0.5)
    base = ImprovementReport("learn", 3, 7, 6, 1.5, (start, new), None, (), None)
    return replace(base, **over)


async def at_once(_: Any) -> Verdict:
    return BETTER


async def never(_: Any) -> Verdict:
    await asyncio.Event().wait()
    raise AssertionError


@pytest.fixture
async def world(meridian_store: MeridianStore) -> AsyncIterator[World]:
    saved = Saved(AuthoringService(meridian_store, load_declaration()), meridian_store)
    made = World(meridian_store, saved, at_once)
    yield made
    await made.improvements.aclose()


async def test_an_improvement_is_recorded_from_its_start_to_its_end(world: World) -> None:
    async def work(progress: Any) -> Verdict:
        await progress(report(step="check", best=1, verdict=BETTER))
        return BETTER

    world.work = work
    await world.reviews(1)
    found = await world.start()
    row = await world.ended()
    assert (row.id, row.prompt, row.state, row.outcome) == (
        found,
        "review",
        "ended",
        "clearly-better",
    )
    assert (row.rounds, world.orders, row.started_by) == (
        7,
        [Order(7, [], None)],
        operator().as_str(),
    )
    assert row.start_texts == part_texts(REVIEW_PARTS)
    assert row.base_texts == review_files()
    assert row.best_texts == {"review-find.md": "New."}
    assert row.report == report(step="check", best=1, verdict=BETTER)
    assert row.error is None and row.ended_at > row.started_at
    assert world.engines == 0


async def test_a_second_start_is_refused_while_one_runs(world: World) -> None:
    world.work = never
    await world.reviews(1)
    await world.start()
    with pytest.raises(ImprovementRuns):
        await world.improvements.start(operator())
    assert len(await world.improvements.list()) == 1


async def test_of_two_starts_at_the_same_time_one_is_refused(world: World) -> None:
    world.work = never
    await world.reviews(1)
    both = [world.improvements.start(operator()) for _ in range(2)]
    first, second = await asyncio.gather(*both, return_exceptions=True)
    assert {type(first), type(second)} == {UUID, ImprovementRuns}
    assert len(await world.improvements.list()) == 1


async def test_nine_of_ten_reviews_are_not_enough_and_ten_are(world: World) -> None:
    world.after = 10
    await world.reviews(9)
    assert await world.improvements.readiness() == Readiness(False, 9, 10, 9, 7, None, None, False)
    with pytest.raises(NotReady, match="9 of 10"):
        await world.improvements.start(operator())
    await world.reviews(1)
    assert await world.improvements.readiness() == Readiness(True, 10, 10, 10, 7, None, None, False)
    await world.start()


async def test_the_setting_of_now_counts(world: World) -> None:
    world.after = 3
    await world.reviews(2)
    assert not (await world.improvements.readiness()).ready
    world.after = 2
    assert (await world.improvements.readiness()).ready


async def test_ten_reviews_with_no_bad_result_are_not_ready(world: World) -> None:
    world.after = 10
    await world.reviews(10, [USEFUL, NOT_DECIDED])
    assert await world.improvements.readiness() == Readiness(False, 10, 10, 0, 7, None, None, False)
    with pytest.raises(NotReady, match="no bad result"):
        await world.improvements.start(operator())


async def test_an_item_of_a_draft_is_no_bad_result_of_a_review(world: World) -> None:
    doc = await world.saved.document()
    await world.saved.items(doc, "raised", None, [NOTHING])
    await world.judged(doc, [USEFUL])
    assert (await world.improvements.readiness()).bad == 0


async def test_the_bad_results_are_those_of_the_review_quality(world: World) -> None:
    """Each pair of answers, and each with a correction of the owner."""
    doc = await world.saved.document()
    answers = [
        {"need": need, "document": "prd", "form": form}
        for need, form in product(APPRAISAL_NEEDS, APPRAISAL_FORMS)
    ]
    await world.judged(doc, answers * 3)
    rows = [r for r in await world.store.appraisals([doc]) if r.view == "raised"]
    for row in rows[: len(answers)]:
        await world.store.correct_appraisal(row.id, WRONG_DOCUMENT, "human:x")
    for row in rows[len(answers) : 2 * len(answers)]:
        await world.store.correct_appraisal(row.id, USEFUL, "human:x")
    counts = count_items(r for r in await world.store.appraisals([doc]) if r.view == "raised")
    assert counts.useful and counts.not_decided
    assert (await world.improvements.readiness()).bad == counts.items - counts.useful


async def test_a_failed_or_stopped_one_does_not_use_up_the_reviews(world: World) -> None:
    await world.reviews(1)
    before = await world.improvements.readiness()

    async def fails(_: Any) -> Verdict:
        raise ReplayFailed("usage limit reached")

    world.work = fails
    await world.start()
    row = await world.ended()
    assert (row.state, row.error, row.outcome) == ("failed", "usage limit reached", None)
    assert await world.improvements.readiness() == before
    world.work = never
    await world.improvements.stop(await world.start())
    assert await world.improvements.readiness() == before


async def test_an_ended_one_starts_the_count_again(world: World) -> None:
    async def no_gain(_: Any) -> Verdict:
        return Verdict("no-gain-shown", ("No.",), 0.0, 1.0)

    world.work = no_gain
    await world.reviews(1)
    await world.start()
    assert (await world.ended()).outcome == "no-gain-shown"
    assert await world.improvements.readiness() == Readiness(False, 0, 1, 0, 7, None, None, False)
    await world.reviews(1)
    assert await world.improvements.readiness() == Readiness(True, 1, 1, 1, 7, None, None, False)


async def test_an_approval_starts_the_count_again(world: World) -> None:
    offer = await world.gain()
    await world.reviews(1)
    assert (await world.improvements.readiness()).reviews == 1
    await world.versions.approve(offer, operator())
    assert await world.improvements.readiness() == Readiness(False, 0, 1, 0, 7, None, None, False)
    await world.reviews(1)
    assert await world.improvements.readiness() == Readiness(True, 1, 1, 1, 7, None, None, False)


async def test_a_review_from_before_the_approval_that_is_judged_later_does_not_count(
    world: World,
) -> None:
    doc = await world.saved.document()
    old = await world.saved.review(doc)
    await world.versions.approve(await world.gain(), operator())
    await world.judge(doc, old, [NOTHING])
    assert await world.improvements.readiness() == Readiness(False, 0, 1, 0, 7, None, None, False)


async def test_a_refusal_does_not_start_the_count_again(world: World) -> None:
    offer = await world.gain()
    await world.reviews(1)
    await world.versions.refuse(offer, "Too long.", operator())
    assert (await world.improvements.readiness()).reviews == 1


async def test_stop_records_stopped_and_drops_the_scratch_schema(world: World) -> None:
    engine = Engine([], gate=asyncio.Event())

    async def work(progress: Any) -> Verdict:
        await progress(report())
        async with replay(engine).run(case(), TEXTS):
            raise AssertionError("the turn never ends")

    world.work = work
    await world.reviews(1)
    before = asyncio.all_tasks()
    found = await world.start()
    async with asyncio.timeout(30):
        await engine.turning.wait()
        await world.improvements.stop(found)
    assert await gone(engine)
    assert engine.sessions[0][3].closed
    assert world.engines == 0
    # the pool of the owner's store has workers of its own
    assert [t for t in asyncio.all_tasks() - before if "pool" not in t.get_name()] == []
    [row] = await world.improvements.list()
    assert (row.state, row.outcome, row.error) == ("stopped", None, None)
    assert row.report == report()  # what it tried stays


async def test_a_stop_in_the_middle_of_a_progress_write_is_recorded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    writes = asyncio.Event()

    async def slow(*_: object) -> None:
        writes.set()
        await asyncio.Event().wait()

    async def work(progress: Any) -> Verdict:
        await progress(report())
        raise AssertionError

    monkeypatch.setattr(ImprovementTable, "save_report", slow)
    world.work = work
    await world.reviews(1)
    found = await world.start()
    await writes.wait()
    await asyncio.gather(
        *(world.improvements.stop(found) for _ in range(2)), return_exceptions=True
    )
    [row] = await world.improvements.list()
    assert (row.state, row.report) == ("stopped", report())


async def test_a_stop_before_the_first_step_is_recorded(world: World) -> None:
    world.work = never
    await world.reviews(1)
    await world.improvements.stop(await world.improvements.start(operator()))
    assert [row.state for row in await world.improvements.list()] == ["stopped"]


async def test_stop_of_an_unknown_one_and_of_one_that_does_not_run(world: World) -> None:
    with pytest.raises(LookupError):
        await world.improvements.stop(uuid4())
    await world.reviews(1)
    found = await world.start()
    await world.ended()
    with pytest.raises(NotRunning):
        await world.improvements.stop(found)


async def test_aclose_records_stopped(world: World) -> None:
    world.work = never
    await world.reviews(1)
    await world.start()
    await world.improvements.aclose()
    assert [row.state for row in await world.improvements.list()] == ["stopped"]
    assert world.engines == 0


async def test_a_row_that_a_crash_left_running_is_stopped_at_the_next_start(world: World) -> None:
    world.work = never
    await world.reviews(1)
    await world.start()
    next_start = Improvements(world.table, world.versions, world.make, ImprovementSettings)
    assert await next_start.stop_left("Meridian restarted") == 1
    [row] = await next_start.list()
    assert (row.state, row.error) == ("stopped", "Meridian restarted")
    assert await next_start.stop_left("Meridian restarted") == 0


async def test_the_report_can_be_read_while_it_runs(world: World) -> None:
    told, go_on = asyncio.Event(), asyncio.Event()

    async def work(progress: Any) -> Verdict:
        await progress(report(round=2))
        await asyncio.gather(progress(report()), progress(report(round=4)))
        told.set()
        await go_on.wait()
        return BETTER

    world.work = work
    await world.reviews(1)
    await world.start()
    await told.wait()
    [row] = await world.improvements.list()
    assert (row.state, row.report) == ("running", report(round=4))  # the newest one, in order
    ready = await world.improvements.readiness()
    assert (ready.ready, ready.running) == (False, RunningStep("learn", 4, 7))
    go_on.set()
    await world.ended()


async def test_an_error_text_has_no_dsn(world: World, caplog: pytest.LogCaptureFixture) -> None:
    async def fails(_: Any) -> Verdict:
        raise OperationalError("no connection to postgresql://someone:secret-word@host/db\nmore")

    world.work = fails
    await world.reviews(1)
    await world.start()
    row = await world.ended()
    assert (row.state, row.error) == (
        "failed", "OperationalError: no connection to postgresql://host/db",
    )  # fmt: skip
    await world.improvements.aclose()
    assert "secret-word" not in caplog.text and "OperationalError" in caplog.text


async def test_a_failed_progress_write_fails_it_with_the_reason(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: object) -> None:
        raise OperationalError("the server closed the connection")

    async def work(progress: Any) -> Verdict:
        await progress(report())
        raise AssertionError

    monkeypatch.setattr(ImprovementTable, "save_report", down)
    world.work = work
    await world.reviews(1)
    await world.start()
    row = await world.ended()
    assert (row.state, row.error) == (
        "failed", "OperationalError: the server closed the connection",
    )  # fmt: skip
    assert row.report == report()


class Down:
    """The write of the end fails `times` times."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, times: float) -> None:
        self.times, self.tries = times, 0
        end = ImprovementTable.end

        async def write(table: ImprovementTable, *args: Any, **values: Any) -> bool:
            self.tries += 1
            if self.tries <= self.times:
                raise OperationalError("no connection to postgresql://someone:secret-word@host/db")
            return await end(table, *args, **values)

        monkeypatch.setattr(ImprovementTable, "end", write)
        monkeypatch.setattr(improvements_module, "_END_WAIT", 0.01)


async def usage_limit(_: Any) -> Verdict:
    raise ReplayFailed("usage limit reached")


async def test_the_write_of_the_end_is_repeated(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    down = Down(monkeypatch, 3)
    world.work = usage_limit
    await world.reviews(1)
    await world.start()
    async with asyncio.timeout(10):  # not through the service, which writes it too
        while (row := (await world.table.all())[0]).state == "running":
            await asyncio.sleep(0.01)
    assert (row.state, row.error, down.tries) == ("failed", "usage limit reached", 4)
    assert "is not recorded yet" not in caplog.text


@pytest.mark.parametrize("first", ["readiness", "start", "stop", "list", "aclose"])
async def test_an_end_that_the_database_did_not_take_is_written_later(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, first: str
) -> None:
    down = Down(monkeypatch, float("inf"))
    monkeypatch.setattr(improvements_module, "_END_LIMIT", 0.1)
    world.work = usage_limit
    await world.reviews(1)
    found = await world.start()
    async with asyncio.timeout(10):
        while "is not recorded yet" not in caplog.text:
            await asyncio.sleep(0.01)
    assert down.tries > 1 and "secret-word" not in caplog.text
    [row] = await world.table.all()
    assert row.state == "running"
    if first != "aclose":
        with pytest.raises(OperationalError):  # the database is still down
            await world.improvements.readiness()

    down.times = 0
    now = datetime.now(UTC)
    match first:
        case "readiness":
            assert (await world.improvements.readiness()).ready
        case "start":
            await world.start()
        case "stop":
            await world.improvements.stop(found)
        case "list":
            await world.improvements.list()
        case _:
            await world.improvements.aclose()
    row = next(row for row in await world.table.all() if row.id == found)
    assert (row.state, row.error) == ("failed", "usage limit reached")
    assert row.ended_at < now  # when it ended, not when it was written


async def test_a_dead_database_does_not_hold_up_the_end_of_serve(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hangs(*_: object, **__: object) -> bool:
        await asyncio.Event().wait()
        raise AssertionError

    world.work = never
    await world.reviews(1)
    await world.start()
    with monkeypatch.context() as broken:
        broken.setattr(ImprovementTable, "end", hangs)
        broken.setattr(improvements_module, "_END_LIMIT", 0.1)
        async with asyncio.timeout(5):
            await world.improvements.aclose()
    assert world.engines == 0


async def test_it_starts_from_the_version_in_use(world: World) -> None:
    await world.versions.approve(await world.gain(), operator())
    await world.reviews(1)
    await world.start()
    row = await world.ended()
    assert (row.start_texts, row.base_texts) == (new_texts(), review_files())


async def test_none_starts_while_a_text_waits_for_the_owner(world: World) -> None:
    offer = await world.gain()
    await world.reviews(1)
    assert await world.improvements.readiness() == Readiness(False, 1, 1, 1, 7, None, offer, False)
    with pytest.raises(NotReady, match="^A new text waits for your decision$"):
        await world.improvements.start(operator())
    await world.versions.refuse(offer, "Too long.", operator())
    assert await world.improvements.readiness() == Readiness(True, 1, 1, 1, 7, None, None, False)


async def test_it_gets_the_refusals_and_the_text_that_no_longer_fits(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await world.versions.refuse(await world.gain(), "Too long.", operator())
    await world.versions.approve(await world.gain(), operator())
    change_file(monkeypatch, "review-system.md")
    await world.reviews(1)
    await world.start()
    assert world.orders == [Order(7, ["Too long."], new_texts())]
    assert (await world.ended()).start_texts == part_texts(REVIEW_PARTS)


# -- the start by itself ---------------------------------------------------------


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> Callable[[], Awaitable[None]]:
    """Waits until the watch has done one whole check from now."""
    done = 0
    check = Improvements._start_by_itself

    async def counted(self: Improvements) -> None:
        nonlocal done
        try:
            await check(self)
        finally:
            done += 1

    async def wait() -> None:
        until = done + 2  # the first one can be at work already
        async with asyncio.timeout(10):
            while done < until:
                await asyncio.sleep(0.01)

    monkeypatch.setattr(Improvements, "_start_by_itself", counted)
    return wait


async def test_the_watch_starts_one_when_the_setting_is_automatic(
    world: World, checks: Callable[[], Awaitable[None]]
) -> None:
    world.work = never
    await world.reviews(1)
    world.improvements.watch(0.01)
    await checks()
    assert await world.improvements.list() == []
    world.automatic = True  # the settings change while Meridian runs
    assert (await world.improvements.readiness()).automatic
    async with asyncio.timeout(10):
        await world.begun.wait()
    await checks()
    [row] = await world.improvements.list()
    assert (row.state, row.started_by) == ("running", engine().as_str())


async def test_the_watch_waits_until_it_is_ready(
    world: World, checks: Callable[[], Awaitable[None]]
) -> None:
    world.automatic = True
    offer = await world.gain()
    world.improvements.watch(0.01)
    await world.reviews(1)
    await checks()
    assert len(await world.improvements.list()) == 1  # the offer
    await world.versions.refuse(offer, "Too long.", operator())
    async with asyncio.timeout(10):
        await world.begun.wait()


@pytest.mark.parametrize("state", ["failed", "stopped"])
async def test_after_a_failure_or_a_stop_the_owner_starts_the_next_one(
    world: World, checks: Callable[[], Awaitable[None]], state: str
) -> None:
    world.automatic = True
    world.work = usage_limit if state == "failed" else never
    await world.reviews(1)
    first = await world.start()
    if state == "stopped":
        await world.improvements.stop(first)
    assert (await world.ended()).state == state
    world.improvements.watch(0.01)
    await checks()
    assert len(await world.improvements.list()) == 1

    world.work = at_once
    await world.start()
    await world.ended()
    await world.reviews(1)
    async with asyncio.timeout(10):
        while len(rows := await world.improvements.list()) < 3:
            await asyncio.sleep(0.01)
    assert rows[0].started_by == engine().as_str()


async def test_an_error_in_one_check_does_not_end_the_watch(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def down(_: object) -> None:
        raise OperationalError("no connection to postgresql://someone:secret-word@host/db")

    world.automatic = True
    await world.reviews(1)
    with monkeypatch.context() as broken:
        broken.setattr(ImprovementTable, "new_reviews", down)
        world.improvements.watch(0.01)
        async with asyncio.timeout(10):
            while "OperationalError" not in caplog.text:
                await asyncio.sleep(0.01)
    async with asyncio.timeout(10):
        await world.begun.wait()
    assert "secret-word" not in caplog.text


async def test_after_aclose_none_starts_by_itself(world: World) -> None:
    world.automatic = True
    world.work = at_once
    await world.reviews(1)
    world.improvements.watch(0.01)
    async with asyncio.timeout(10):
        await world.begun.wait()
    await world.ended()  # one that is stopped would hold the watch back
    await world.improvements.aclose()
    world.begun.clear()
    await world.reviews(1)
    await asyncio.sleep(0.1)
    assert not world.begun.is_set()
    assert len(await world.improvements.list()) == 1
