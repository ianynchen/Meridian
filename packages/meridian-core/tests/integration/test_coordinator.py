"""The RunCoordinator holds the current runner; a swap closes the old engine only after its
runs end (run-coordinator spec). Fake runners: the coordinator needs only `wait_idle` and a
service to wire its checks to."""

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from meridian.application.assistants.coordinator import RunCoordinator

#: The one service of every runner (a swap keeps the service).
SERVICE = SimpleNamespace(on_decisions_pending=lambda check: None)


class FakeRunner:
    """A runner whose runs are held tasks, like `DraftRunner._schedule`."""

    def __init__(self) -> None:
        self.tasks: set[asyncio.Task[None]] = set()
        self.service = SERVICE

    def hold(self, gate: asyncio.Event) -> None:
        task = asyncio.create_task(gate.wait())  # type: ignore[arg-type]
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def wait_idle(self) -> None:
        while self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
            await asyncio.sleep(0)


class FakeClose:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self) -> None:
        self.calls += 1


async def test_swap_makes_the_new_runner_current() -> None:
    old, new = FakeRunner(), FakeRunner()
    coordinator = RunCoordinator(old)  # type: ignore[arg-type]
    assert coordinator.runner is old
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    assert coordinator.runner is new
    await coordinator.wait_idle()


async def test_the_old_engine_closes_only_after_its_run_ends() -> None:
    old, new = FakeRunner(), FakeRunner()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    gate = asyncio.Event()
    old.hold(gate)
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    for _ in range(5):
        await asyncio.sleep(0)
    assert close.calls == 0
    gate.set()
    await coordinator.wait_idle()
    assert close.calls == 1


async def test_wait_idle_waits_for_chain_work_and_every_runner() -> None:
    old, new = FakeRunner(), FakeRunner()
    coordinator = RunCoordinator(old)  # type: ignore[arg-type]
    old_gate, new_gate, chain_gate = asyncio.Event(), asyncio.Event(), asyncio.Event()
    old.hold(old_gate)
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    new.hold(new_gate)
    chain_done: list[bool] = []

    async def chain() -> None:
        await chain_gate.wait()
        chain_done.append(True)

    coordinator.schedule(chain(), new)  # type: ignore[arg-type]
    waiting = asyncio.create_task(coordinator.wait_idle())
    for gate in (chain_gate, new_gate, old_gate):
        for _ in range(5):
            await asyncio.sleep(0)
        assert not waiting.done()
        gate.set()
    await asyncio.wait_for(waiting, 1)
    assert chain_done == [True]
    assert not old.tasks and not new.tasks


async def test_aclose_closes_each_engine_once() -> None:
    first, second, third = FakeRunner(), FakeRunner(), FakeRunner()
    close1, close2, close3 = FakeClose(), FakeClose(), FakeClose()
    coordinator = RunCoordinator(first, close1)  # type: ignore[arg-type]
    coordinator.swap(second, close2)  # type: ignore[arg-type]
    await coordinator.wait_idle()  # `first` was idle: its engine closed already
    gate = asyncio.Event()
    second.hold(gate)
    coordinator.swap(third, close3)  # type: ignore[arg-type]
    # A shutdown past its wait: `second` still works, and its engine closes now, once.
    await coordinator.aclose()
    assert (close1.calls, close2.calls, close3.calls) == (1, 1, 1)
    gate.set()
    await coordinator.wait_idle()
    assert (close1.calls, close2.calls, close3.calls) == (1, 1, 1)


async def spin() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_a_shutdown_timeout_cancels_the_chain_work_and_the_runs() -> None:
    """`serve.py` bounds `wait_idle` with a timeout: the cancel reaches the chains too, so
    no chain works on while the engines and the store close."""
    runner = FakeRunner()
    coordinator = RunCoordinator(runner)  # type: ignore[arg-type]
    runner.hold(asyncio.Event())
    cancelled: list[bool] = []

    async def chain() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    coordinator.schedule(chain(), runner)  # type: ignore[arg-type]
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(coordinator.wait_idle(), 0.05)
    await spin()
    assert cancelled == [True]
    assert not runner.tasks


async def test_a_swap_while_a_start_prepares_its_run_keeps_the_old_engine() -> None:
    """A route between its `use()` entry and its `_schedule` pins the old runner: its engine
    closes only after that run ends."""
    old, new = FakeRunner(), FakeRunner()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    gate = asyncio.Event()
    async with coordinator.use() as runner:
        coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
        await spin()  # the start prepares its run
        runner.hold(gate)  # then schedules it, on the runner of its entry
    await spin()
    assert runner is old and close.calls == 0
    gate.set()
    await coordinator.wait_idle()
    assert close.calls == 1


async def test_a_chain_holds_the_old_runner_only_while_its_step_works_on_it() -> None:
    """A chain's first step works on the old runner: the old engine closes when that step
    ends, while the chain goes on with its next step on the new runner."""
    old, new = FakeRunner(), FakeRunner()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    first, second = asyncio.Event(), asyncio.Event()
    used: list[object] = []

    async def chain() -> None:
        await first.wait()  # the first step, on the runner of the entry
        async with coordinator.use() as runner:  # the next step, on the current runner
            used.append(runner)
            await second.wait()

    async with coordinator.use() as runner:
        coordinator.schedule(chain(), runner)  # type: ignore[arg-type]
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    await spin()
    assert close.calls == 0
    first.set()
    await spin()
    assert used == [new] and close.calls == 1
    second.set()
    await coordinator.wait_idle()
    assert close.calls == 1


async def test_aclose_closes_the_other_engines_when_one_close_fails() -> None:
    first, second = FakeRunner(), FakeRunner()
    after = FakeClose()

    async def fails() -> None:
        raise RuntimeError("the engine did not close")

    coordinator = RunCoordinator(first, fails)  # type: ignore[arg-type]
    coordinator.swap(second, after)  # type: ignore[arg-type]
    await coordinator.aclose()
    assert after.calls == 1
    await coordinator.wait_idle()


# -- the starts of an appraisal (MERIDIAN-256)


class Appraising(FakeRunner):
    """A runner whose appraisals wait at `gate`; `ratified` are the documents of a start."""

    def __init__(self, *ratified: UUID) -> None:
        super().__init__()
        self.ratified = list(ratified)
        self.gate = asyncio.Event()
        self.began: list[UUID] = []

    async def ratified_documents(self) -> list[UUID]:
        return self.ratified

    async def appraise(self, document_id: UUID) -> None:
        self.began.append(document_id)
        await self.gate.wait()


async def test_a_swap_waits_for_the_appraisal() -> None:
    old, new = Appraising(), Appraising()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    coordinator.appraise(uuid4())
    await spin()
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    await spin()
    assert len(old.began) == 1 and close.calls == 0
    old.gate.set()
    await coordinator.wait_idle()
    assert close.calls == 1


async def test_a_swap_does_not_wait_for_each_document_of_a_start() -> None:
    a, b = uuid4(), uuid4()
    old, new = Appraising(a, b), Appraising()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    coordinator.appraise_left()
    await spin()
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    old.gate.set()
    await spin()
    assert (old.began, new.began, close.calls) == ([a], [b], 1)
    new.gate.set()
    await coordinator.wait_idle()


async def test_a_second_appraisal_of_a_document_waits_and_holds_no_engine() -> None:
    a, b = uuid4(), uuid4()
    old, new = Appraising(), Appraising()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    for document_id in (a, a, b):
        coordinator.appraise(document_id)
    await spin()
    assert old.began == [a, b]  # another document does not wait
    coordinator.swap(new, FakeClose())  # type: ignore[arg-type]
    old.gate.set()
    await spin()
    assert (new.began, close.calls) == ([a], 1)
    new.gate.set()
    await coordinator.wait_idle()
    assert not coordinator._appraising  # no lock is left


async def test_a_start_that_cannot_read_the_documents_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken(Appraising):
        async def ratified_documents(self) -> list[UUID]:
            raise RuntimeError("the store is down")

    coordinator = RunCoordinator(Broken())  # type: ignore[arg-type]
    coordinator.appraise_left()
    await coordinator.wait_idle()
    assert "agent run task error" in caplog.text
