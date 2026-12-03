"""The RunCoordinator: it holds the current runner and owns the run chains (run-coordinator
spec). A swap makes every later step use the new runner; a run that works finishes on the
runner it started on, and that runner's engine closes only after its runs end."""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine

from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.sessions import _log_escaped
from meridian.application.ports import RunRow

Close = Callable[[], Awaitable[None]]


class RunCoordinator:
    """Holds the current `DraftRunner` and each engine's close, and the chain work."""

    def __init__(self, runner: DraftRunner, close: Close | None = None) -> None:
        self._runner = runner
        self._tasks: set[asyncio.Task[object]] = set()
        #: The closes of the engines not yet closed (the current one and each retiring one).
        self._unclosed: list[Close] = [] if close is None else [close]
        self._close = close

    @property
    def runner(self) -> DraftRunner:
        """The current runner: read it at each step, so a swap reaches the next step."""
        return self._runner

    def swap(self, runner: DraftRunner, close: Close | None = None) -> None:
        """Make `runner` current; the old runner's engine closes when its runs end."""
        old, old_close = self._runner, self._close
        self._runner, self._close = runner, close
        if close is not None:
            self._unclosed.append(close)
        self._hold(asyncio.create_task(self._retire(old, old_close)))

    def schedule(self, work: Coroutine[object, object, RunRow]) -> None:
        """Run chain `work` in the background, holding its task until it ends."""
        task = asyncio.create_task(work)
        self._hold(task)
        task.add_done_callback(_log_escaped)

    async def wait_idle(self) -> None:
        """Wait until the chain work, the retiring runners and the current runner are idle."""
        while True:
            await self._runner.wait_idle()
            if not self._tasks:
                return
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # a finished task leaves the set only when the loop gets a turn
            await asyncio.sleep(0)

    async def aclose(self) -> None:
        """Close every engine not yet closed, each once. It does not wait for runs: the
        caller waits first (`wait_idle`, bounded as it chooses), as a shutdown does."""
        closes, self._unclosed = self._unclosed, []
        for close in closes:
            await close()

    def _hold(self, task: "asyncio.Task[object]") -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _retire(self, old: DraftRunner, close: Close | None) -> None:
        await old.wait_idle()
        if close is not None and close in self._unclosed:  # not closed by `aclose`
            self._unclosed.remove(close)
            await close()
