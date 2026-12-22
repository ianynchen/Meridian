"""The placement step (MERIDIAN-229): a state machine over two ports, with fake ports."""

import asyncio
from uuid import UUID, uuid4

import pytest

from meridian.application.docmodel.placement import Placement
from meridian.application.placement.ports import Ratified
from meridian.application.placement.step import PlacementState, PlacementStep

DOC, RAT = uuid4(), uuid4()
PLACE = Placement("Shop", "new", [], True)
RATIFIED = Ratified(DOC, RAT, PLACE)


class FakeDesigns:
    def __init__(self, found: list[Ratified]) -> None:
        self.found = found

    async def ratified_design(self, document_id: UUID) -> Ratified | None:
        return next((r for r in self.found if r.document_id == document_id), None)

    async def ratified_designs(self) -> list[Ratified]:
        return self.found


class FakePlanner:
    def __init__(self, fail_times: int = 0, done: set[UUID] | None = None) -> None:
        self.fail_times = fail_times
        self.calls = 0
        self.done = done or set()
        self.succeeded = asyncio.Event()

    async def plan(self, ratification_id: UUID, document_id: UUID, place: Placement) -> int:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError("connection lost")
        self.done.add(ratification_id)
        self.succeeded.set()
        return 2

    async def planned(self, ratification_id: UUID) -> int | None:
        return 2 if ratification_id in self.done else None


async def test_a_failed_plan_repeats_until_it_succeeds() -> None:
    planner = FakePlanner(fail_times=2)
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(0, 0))
    step.ratified(DOC)
    await planner.succeeded.wait()
    assert planner.calls == 3
    assert await step.state(DOC) == PlacementState("done", None, 2)
    await step.aclose()


async def test_the_state_while_a_try_fails() -> None:
    planner = FakePlanner(fail_times=10**6)
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(0, 0))
    step.ratified(DOC)
    while planner.calls < 2:
        await asyncio.sleep(0)
    assert await step.state(DOC) == PlacementState("waiting", "connection lost", 0)
    await step.aclose()


async def test_start_plans_each_ratified_design_in_state_a() -> None:
    other = Ratified(uuid4(), uuid4(), PLACE)
    planner = FakePlanner(done={other.ratification_id})
    step = PlacementStep(FakeDesigns([RATIFIED, other]), planner, waits=(0, 0))
    await step.start()
    await planner.succeeded.wait()
    await step.aclose()
    assert planner.calls == 1  # the one in state B gets no call
    assert RAT in planner.done


async def test_try_now_runs_one_try_at_once() -> None:
    planner = FakePlanner(fail_times=1)
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(0, 0))
    assert await step.try_now(DOC) == PlacementState("waiting", "connection lost", 0)
    assert await step.try_now(DOC) == PlacementState("done", None, 2)
    assert planner.calls == 2


async def test_a_document_with_no_ratification_has_the_state_none() -> None:
    step = PlacementStep(FakeDesigns([]), FakePlanner(), waits=(0,))
    assert await step.state(DOC) == PlacementState("none", None, 0)
    assert await step.try_now(DOC) == PlacementState("none", None, 0)


async def test_two_ratified_calls_make_one_task() -> None:
    planner = FakePlanner(fail_times=10**6)
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(60,))
    step.ratified(DOC)
    step.ratified(DOC)
    assert len(step._tasks) == 1
    await step.aclose()


class SwitchingDesigns(FakeDesigns):
    """A new ratification lands while the try reads its end state (the 2nd read): the new one
    is told to the step at once, and the read still gives the old one."""

    def __init__(self) -> None:
        super().__init__([RATIFIED])
        self.step: PlacementStep | None = None
        self.second = uuid4()
        self.reads = 0

    async def ratified_design(self, document_id: UUID) -> Ratified | None:
        self.reads += 1
        found = await super().ratified_design(document_id)
        if self.reads == 2 and self.step is not None:
            self.found = [Ratified(DOC, self.second, PLACE)]
            self.step.ratified(DOC)
        return found


async def test_a_ratification_told_during_a_try_is_planned_too() -> None:
    planner, designs = FakePlanner(), SwitchingDesigns()
    step = designs.step = PlacementStep(designs, planner, waits=(0,))
    step.ratified(DOC)
    await asyncio.gather(*step._tasks.values())
    assert planner.done == {RAT, designs.second}
    assert await step.state(DOC) == PlacementState("done", None, 2)


async def test_a_later_success_clears_the_error() -> None:
    step = PlacementStep(FakeDesigns([RATIFIED]), FakePlanner(fail_times=1), waits=(0,))
    assert (await step.try_now(DOC)).error == "connection lost"
    assert await step.try_now(DOC) == PlacementState("done", None, 2)
    assert (await step.state(DOC)).error is None


async def test_the_waits_repeat_the_last_value(monkeypatch: pytest.MonkeyPatch) -> None:
    real, slept = asyncio.sleep, []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        await real(0)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    planner = FakePlanner(fail_times=3)
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(1, 2))
    step.ratified(DOC)
    await planner.succeeded.wait()
    await step.aclose()
    assert slept == [1, 2, 2]


class BadPlanner(FakePlanner):
    """`planned` raises for one ratification (a document that does not parse)."""

    def __init__(self, bad: UUID) -> None:
        super().__init__()
        self.bad = bad

    async def planned(self, ratification_id: UUID) -> int | None:
        if ratification_id == self.bad:
            raise ValueError("does not parse")
        return await super().planned(ratification_id)


async def test_start_never_raises_and_the_other_documents_get_their_try() -> None:
    other = Ratified(uuid4(), uuid4(), PLACE)
    planner = BadPlanner(RAT)
    step = PlacementStep(FakeDesigns([RATIFIED, other]), planner, waits=(0, 0))
    await step.start()
    await planner.succeeded.wait()
    await step.aclose()
    assert planner.done == {other.ratification_id}


async def test_start_never_raises_when_the_listing_fails() -> None:
    class Broken(FakeDesigns):
        async def ratified_designs(self) -> list[Ratified]:
            raise ConnectionError("down")

    await PlacementStep(Broken([]), FakePlanner(), waits=(0,)).start()


async def test_first_try_waits_for_the_first_try_only() -> None:
    planner = FakePlanner(fail_times=10**6)  # every try fails: the wait still ends
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(60,))
    step.ratified(DOC)
    await asyncio.wait_for(step.first_try(DOC), 5)
    assert planner.calls == 1
    await step.aclose()


async def test_first_try_waits_for_a_slow_try() -> None:
    planner = FakePlanner()
    gate = asyncio.Event()
    real = planner.plan

    async def slow(*args: object) -> int:
        await gate.wait()
        return await real(*args)  # type: ignore[arg-type]

    planner.plan = slow  # type: ignore[method-assign]
    step = PlacementStep(FakeDesigns([RATIFIED]), planner, waits=(0,))
    step.ratified(DOC)
    waiter = asyncio.create_task(step.first_try(DOC))
    await asyncio.sleep(0.05)
    assert not waiter.done()
    gate.set()
    await asyncio.wait_for(waiter, 5)
    assert await step.state(DOC) == PlacementState("done", None, 2)
    await step.aclose()


async def test_first_try_returns_at_once_with_no_task() -> None:
    step = PlacementStep(FakeDesigns([RATIFIED]), FakePlanner(), waits=(0,))
    await asyncio.wait_for(step.first_try(DOC), 1)
