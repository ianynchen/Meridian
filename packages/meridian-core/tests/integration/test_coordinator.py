"""The RunCoordinator holds the current runner; a swap closes the old engine only after its
runs end (run-coordinator spec). Fake runners: the coordinator needs only `wait_idle` and a
service to wire its checks to."""

import asyncio
from types import SimpleNamespace

from meridian.application.assistants.coordinator import RunCoordinator


class FakeRunner:
    """A runner whose runs are held tasks, like `DraftRunner._schedule`."""

    def __init__(self) -> None:
        self.tasks: set[asyncio.Task[None]] = set()
        self.service = SimpleNamespace(on_decisions_pending=lambda check: None)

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
    coordinator.swap(new)  # type: ignore[arg-type]
    assert coordinator.runner is new
    await coordinator.wait_idle()


async def test_the_old_engine_closes_only_after_its_run_ends() -> None:
    old, new = FakeRunner(), FakeRunner()
    close = FakeClose()
    coordinator = RunCoordinator(old, close)  # type: ignore[arg-type]
    gate = asyncio.Event()
    old.hold(gate)
    coordinator.swap(new)  # type: ignore[arg-type]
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
    coordinator.swap(new)  # type: ignore[arg-type]
    new.hold(new_gate)
    chain_done: list[bool] = []

    async def chain() -> None:
        await chain_gate.wait()
        chain_done.append(True)

    coordinator.schedule(chain())  # type: ignore[arg-type]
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
