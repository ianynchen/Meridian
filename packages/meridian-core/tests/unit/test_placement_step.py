"""The placement step (MERIDIAN-229): a state machine over two ports, with fake ports."""

import asyncio
from uuid import UUID, uuid4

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
