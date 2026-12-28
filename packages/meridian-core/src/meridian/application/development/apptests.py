"""The tests of an iPhone or a Mac app of a run, outside its sandbox (MERIDIAN-280).

The command `bin/meridian-app-test` in the sandbox and `AppTests` talk through files only:

- `<run folder>/cache/app-tests/<id>.request` and `<id>.alive`: the request, and the sign of life
  that the command touches each second. Meridian writes nothing in the run folder.
- `<results>/<run id>/alive`: the sign of life of Meridian, a number that grows each second. It is
  there only while `serve` is open.
- `<results>/<run id>/<id>.out`, then `<id>.exit`: the answer.

The command gets no variable for these: it takes the run folder from `$MERIDIAN_APP_BUILD`
(`<run folder>/cache/app-build`), and the results are always `<work folder>/app-tests`, beside the
folder `runs`. A sandbox can read its own results there, not those of another run
(`Workspaces.deny_read`), and it can write none."""

import asyncio
import contextlib
import itertools
import logging
import os
import re
import shutil
import tempfile
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from meridian.application.development import appletools
from meridian.application.development.apprequest import (
    Platform,
    Product,
    Refused,
    Request,
    folder_below,
    open_product,
    read_request,
)
from meridian.application.development.workspace import RunFolder

logger = logging.getLogger(__name__)
#: Without a sign of life for this time a command is gone.
SILENT = 10.0
_REQUESTS = ("cache", "app-tests")
_REQUEST = re.compile(r"([A-Za-z0-9]{10})\.request")
#: The requests of one `serve`, and the files of its folder that a look reads. Nobody needs so many.
_MOST = 1000
#: The answers that stay: a command reads its answer after a second.
_ANSWERS = 50
_KILLED = -9


@dataclass(frozen=True)
class Started:
    """One start outside the sandbox. `exit` is what the command gives, or -9 when Meridian stopped
    the tests; `ran` has no skipped test."""

    platform: Platform
    exit: int
    ran: int
    seconds: float


type Record = Callable[[Started], Awaitable[None]]


async def _stop(task: asyncio.Task[None] | asyncio.Task[tuple[int, str]]) -> None:
    """One cancel, and a wait until the task has cleaned up, also through more cancels."""
    task.cancel()
    cancelled = None
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError as e:
            cancelled = e
    if cancelled:
        raise cancelled


class AppTests:
    def __init__(self, results: Path, mac: asyncio.Lock | None = None) -> None:
        """`results`: `Workspaces.app_results`. The command knows that place. `mac`: the lock that
        the instances of one Meridian share, one instance for each work folder."""
        self.on = False  # the owner's switch, read for each request
        self._results = results
        self._served: set[str] = set()
        #: The app of a Mac test sees the settings of its bundle ID: one at a time in all runs.
        self._mac = mac or asyncio.Lock()
        #: Held while a run that a crash left is cleaned: a new step of that run comes after it.
        self._cleaning = asyncio.Lock()
        self._xcode: bool | None = None  # None: not asked yet, or no answer

    @contextlib.asynccontextmanager
    async def serve(
        self, folder: RunFolder, *, project: bool, record: Record
    ) -> AsyncIterator[None]:
        """Answer the commands of the run while this is open. After it, also after a cancel, no
        test, app or simulator of it is left. `project`: the base commit has an Xcode project.
        One at a time for each run."""
        name = folder.root.name
        async with self._cleaning:
            if name in self._served:
                raise RuntimeError("the app tests of this run are already open")
            self._served.add(name)
        try:
            own = self._results / name
            left = own.exists()  # an earlier step or a crash could not delete its simulators
            await asyncio.to_thread(shutil.rmtree, own, True)
            own.mkdir(parents=True)
            step = _Step(self, self._mac, folder.root, own, project, record, left)
            task = asyncio.create_task(step.work())
            try:
                # a task that is cancelled before its first step cleans nothing up
                await asyncio.sleep(0)
                yield
            finally:
                await _stop(task)
        finally:
            self._served.discard(name)

    async def remove_left_simulators(self) -> None:
        """For the start of Meridian: the simulators of the runs that a crash left open. The folder
        of such a run is still in the results, so another Meridian on this Mac loses nothing."""
        if not self._results.is_dir():
            return
        for left in list(self._results.iterdir()):
            with contextlib.suppress(ValueError):
                if str(UUID(left.name)) == left.name:
                    async with self._cleaning:
                        if left.name not in self._served:
                            await self.clean(left)

    async def clean(self, own: Path) -> None:
        """Delete the simulators of a run, then its results: when the first fails, the next start of
        Meridian tries again. Without Xcode there is no simulator."""
        try:
            if await self.has_xcode():
                await appletools.delete_simulators(own.name)
        except Exception:
            logger.exception("The simulators of the run %s are not deleted", own.name)
        else:
            await asyncio.to_thread(shutil.rmtree, own, True)

    async def has_xcode(self) -> bool:
        """Asked one time: Meridian sees an Xcode that comes later after its next start."""
        if self._xcode is None:
            self._xcode = await appletools.has_xcode()
        return self._xcode


class _Step:
    """One `serve` of a run."""

    def __init__(
        self,
        apps: AppTests,
        mac: asyncio.Lock,
        root: Path,
        own: Path,
        project: bool,
        record: Record,
        simulators: bool,
    ) -> None:
        """`simulators`: there can be some of the run, to delete at the end."""
        self._apps, self._mac, self._project, self._record = apps, mac, project, record
        self._root, self._own = root, own
        self._simulator: str | None = None
        self._numbers = itertools.count(1)
        self._simulators = simulators
        self._answers: deque[str] = deque()

    async def work(self) -> None:
        beat = asyncio.create_task(self._beat())
        try:
            done: set[str] = set()
            while len(done) < _MOST:
                for request in self._new(done):
                    done.add(request)
                    await self._answer(request)
                await asyncio.sleep(0.3)
            logger.warning("The run %s asked for too many app tests", self._own.name)
        except Exception:  # the commands see that Meridian does not answer
            logger.exception("The app tests of the run %s ended", self._own.name)
        finally:
            beat.cancel()
            if self._simulators:
                await self._apps.clean(self._own)
            else:
                shutil.rmtree(self._own, True)

    async def _beat(self) -> None:
        for number in itertools.count():
            (self._own / "alive").write_text(str(number))
            await asyncio.sleep(1)

    def _new(self, done: set[str]) -> list[str]:
        try:
            with folder_below(self._root, _REQUESTS) as folder, os.scandir(folder) as files:
                names = [_REQUEST.fullmatch(f.name) for f in itertools.islice(files, _MOST)]
        except OSError:  # not there yet, or a link
            return []
        return [m[1] for m in names if m and m[1] not in done]

    async def _answer(self, name: str) -> None:
        code, text = 1, "Meridian could not run the tests: the reason is in its log\n"
        try:
            code, text = await self._watched(name)
        except (Refused, appletools.ToolFailed) as e:
            text = f"meridian-app-test: {e}\n"
        except Exception:
            logger.exception("An app test of the run %s failed", self._own.name)
        (self._own / f"{name}.out").write_text(text, "utf-8")
        new = self._own / f"{name}.new"
        new.write_text(f"{code}\n")
        new.rename(self._own / f"{name}.exit")  # never half an answer
        self._answers.append(name)
        if len(self._answers) > _ANSWERS:
            old = self._answers.popleft()
            for end in ("exit", "out"):
                (self._own / f"{old}.{end}").unlink()

    async def _watched(self, name: str) -> tuple[int, str]:
        """The tests of a request, stopped when its command gives no sign of life."""
        silent = Refused("the command that asked is gone")
        last = self._touched(name)
        # a request that waited, or one of an earlier step
        if last is None or abs(time.time() - last / 1e9) > SILENT:
            raise silent
        with self._requests() as folder:
            request = read_request(f"{name}.request", folder)
        clock = asyncio.get_running_loop().time  # it stands still while the Mac sleeps
        seen = clock()
        task = asyncio.create_task(self._tests(request))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=1)
                if (now := self._touched(name)) != last:
                    last, seen = now, clock()
                elif clock() - seen > SILENT:
                    break
        finally:
            await _stop(task)
        if task.cancelled():
            raise silent
        return task.result()

    @contextlib.contextmanager
    def _requests(self) -> Iterator[int]:
        try:
            with folder_below(self._root, _REQUESTS) as folder:
                yield folder
        except OSError:
            raise Refused("the request cannot be read") from None

    def _touched(self, name: str) -> int | None:
        try:
            with folder_below(self._root, _REQUESTS) as folder:
                return os.stat(f"{name}.alive", dir_fd=folder, follow_symlinks=False).st_mtime_ns
        except OSError:
            return None

    async def _check(self) -> None:
        if not self._project:
            raise Refused("the base commit has no Xcode project, so no app test runs")
        if not self._apps.on:
            raise Refused(
                "the switch for app tests is off: the owner can turn it on in Settings, Development"
            )
        # last: with the switch off no program starts outside the sandbox
        if not await self._apps.has_xcode():
            raise Refused("the tests of an app run only on a Mac with Xcode")

    async def _tests(self, request: Request) -> tuple[int, str]:
        await self._check()
        if request.platform == "ios":
            return await self._start(request)
        async with self._mac:
            return await self._start(request)

    async def _start(self, request: Request) -> tuple[int, str]:
        with open_product(self._root, request.build) as product:
            if product.only_ui:
                raise Refused("No test ran: the product has only UI tests, and Meridian skips them")
            destination = "platform=macOS"
            if request.platform == "ios":
                destination = f"platform=iOS Simulator,id={await self._simulator_id()}"
            await self._check()  # the wait for the turn or for a new simulator can be long
            tmp = tempfile.mkdtemp(prefix="meridian-app-")
            try:
                return await self._run(request, product, destination, Path(tmp) / "r.xcresult")
            finally:
                await asyncio.to_thread(shutil.rmtree, tmp, True)  # it can be large

    async def _run(
        self, request: Request, product: Product, destination: str, bundle: Path
    ) -> tuple[int, str]:
        options = ["-xctestrun", str(product.path), "-destination", destination]
        options += ["-resultBundlePath", str(bundle)]
        # else each start leaves a folder in the DerivedData of the owner
        options += ["-derivedDataPath", str(bundle.parent / "derived")]
        # else Xcode makes copies of the simulator, which would stay
        options += ["-parallel-testing-enabled", "NO"]
        options += [f"-skip-testing:{x}" for x in product.ui_targets]
        options += [f"-only-testing:{x}" for x in request.only]
        begin, code, ran = time.monotonic(), _KILLED, 0
        stopped = True
        try:
            exit_code, text = await appletools.run_tests(options)
            ran = await appletools.tests_that_ran(bundle)
            code = exit_code if exit_code > 0 else int(exit_code < 0 or ran == 0)
            stopped = exit_code < 0  # a signal ended it: its app can live on
        finally:
            seconds = time.monotonic() - begin
            async with contextlib.AsyncExitStack() as last:  # each one, also when another fails
                last.push_async_callback(
                    self._record, Started(request.platform, code, ran, seconds)
                )
                last.push_async_callback(
                    self._no_app_stays, request.platform, product.path.parent, stopped
                )
                product.remove()
        if product.ui_targets:
            text += f"\nMeridian does not run UI tests: {', '.join(product.ui_targets)}"
        if ran == 0:
            text += "\nNo test ran."
        return code, f"{text}\n"

    async def _no_app_stays(self, platform: Platform, products: Path, stopped: bool) -> None:
        if platform == "mac":
            await appletools.kill_programs(products)
            if stopped:  # macOS can start the app a moment after `xcodebuild` asked for it
                await asyncio.sleep(1)
                await appletools.kill_programs(products)
        elif stopped:  # the app lives on in the simulator
            self._simulator = None
            await appletools.delete_simulators(self._own.name)

    async def _simulator_id(self) -> str:
        if self._simulator is None:
            self._simulators = True
            name = f"meridian-{self._own.name}-{next(self._numbers)}"
            self._simulator = await appletools.create_simulator(name)
        return self._simulator
