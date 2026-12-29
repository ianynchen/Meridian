"""The tool `run` of a reviewer session (MERIDIAN-170): a shell command at the head, in the run's
clone and in the sandbox, and the code check of a finding's proof against the output that the
reviewer saw."""

import asyncio
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.application.assistants.engine import EngineTool
from meridian.application.development.ports import DevRunRow
from meridian.application.development.report import clean
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.services import no_access
from meridian.application.development.workspace import Access, Workspaces

COMMAND_SECONDS = 600.0
#: All commands of one session and their waits. It keeps a tool call below the 30 minutes after
#: which Tradewind ends a silent turn.
SESSION_SECONDS = 1500.0
OUTPUT_LINES = 200
OUTPUT_CHARS = 20000
PROOF_LINES = 40
TIME_USED = "the run time is used; write your answer now"

_TEXT: dict[str, object] = {"type": "string"}
_FILE: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["path", "text"],
    "properties": {"path": _TEXT, "text": _TEXT},
}
_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["command", "files"],
    "properties": {"command": _TEXT, "files": {"type": "array", "items": _FILE}},
}


@dataclass(frozen=True)
class _Done:
    """A run that the reviewer saw. `exit` is None when it was stopped at its limit."""

    command: str
    files: list[Mapping[str, str]]
    exit: int | None
    answer: str


class Runs:
    """The runs of one session. Its time starts here."""

    def __init__(
        self,
        workspaces: Workspaces,
        run: DevRunRow,
        head: str,
        *,
        allowed_domains: Sequence[str],
        swift_temp: bool,
        hide: Sequence[str],
        budget: ReadBudget,
        access: Callable[[], Awaitable[Access]] = no_access,
    ) -> None:
        """`access`: what the switch for local services gives, read for each command."""
        self._ws, self._run, self._head = workspaces, run, head
        self._domains, self._hide, self._budget = allowed_domains, hide, budget
        self._swift_temp, self._access = swift_temp, access
        self._time = asyncio.get_running_loop().time
        self._end = self._time() + SESSION_SECONDS
        self._done: dict[int, _Done] = {}
        self._tasks: list[asyncio.Task[str]] = []
        self._closed = False

    @property
    def tool(self) -> EngineTool:
        return EngineTool(
            "run",
            "Run a shell command from the root of the repository at the head, after the new `files`"
            " are written. The files and each change are removed after the command. It gives"
            f" `run <n>: exit <code>` and the last {OUTPUT_LINES} lines of the output.",
            _SCHEMA,
            self.run,
        )

    async def run(self, *, command: str, files: Sequence[Mapping[str, str]]) -> str:
        if self._closed:
            raise ValueError("the session is closed")
        # its own task: when the engine drops this call, `close` still waits for the clean clone
        task = asyncio.create_task(self._work(command, files))
        self._tasks.append(task)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            self._stop(task)
            raise

    @staticmethod
    def _stop(task: asyncio.Task[str]) -> None:
        # one cancel only: a second one would end the wait for the killed process
        if not task.cancelling():
            task.cancel()

    def _used(self) -> str | None:
        if self._budget.reached:
            return BUDGET_USED
        return TIME_USED if self._time() >= self._end else None

    async def _work(self, command: str, files: Sequence[Mapping[str, str]]) -> str:
        if used := self._used():
            return used
        srt = exe("srt")
        folder = self._ws.folder(self._run.id)
        new = [(f["path"], f["text"]) for f in files]
        for path, text in new:
            if "\0" in text:  # the database refuses it in a proof
                raise ValueError(f"{path} holds a NUL character: write it with the command")
        code: int | None
        try:
            # the settings are outside every folder that srt lets the command write
            with tempfile.TemporaryDirectory() as tmp:
                async with self._ws.scratch(self._run, self._head, new, wait=self._end):
                    permissions = await self._ws.permissions(
                        self._run, swift_temp=self._swift_temp, access=await self._access()
                    )
                    settings = self._ws.srt_settings(
                        self._run,
                        Path(tmp),
                        allowed_domains=self._domains,
                        permissions=permissions,
                        git_read_only=True,
                    )
                    if used := self._used():  # the wait for another session
                        return used
                    now = self._time()
                    limit = min(COMMAND_SECONDS, self._end - now)
                    try:
                        code, out = await shell(
                            # a `.pyc` in an ignored folder would stay in the clone
                            f"export PYTHONDONTWRITEBYTECODE=1; {command}",
                            srt=srt,
                            settings=settings,
                            folder=folder,
                            hide=self._hide,
                            deadline=now + limit,
                            lines=OUTPUT_LINES,
                            more_env=permissions.env,
                        )
                        result = f"exit {code}\n{out[-OUTPUT_CHARS:]}"
                    except TimeoutError:
                        code, result = None, f"stopped after {limit:.0f} s"
        except TimeoutError:  # no turn in the clone before the end
            return TIME_USED
        except OSError as e:  # a file that cannot be written, or the put-back; it holds a path
            raise ValueError(f"the run has no result: {clean(str(e), self._hide)}") from None
        number = len(self._done) + 1
        answer = f"run {number}: {result}"
        if not self._budget.charge(answer):
            return BUDGET_USED
        self._done[number] = _Done(command, list(files), code, answer)
        return answer

    def check(self, raw: Mapping[str, object] | None) -> dict[str, object]:
        """The part of a finding's `detail` for its `proof`. Words are compared: the cleaner joins
        the spaces of a line."""
        if raw is None:
            return {}
        number, words = raw["run"], str(raw["line"]).split()
        done = self._done.get(number) if isinstance(number, int) else None
        if done is None:
            return {"proof_refused": f"there is no run {number} in this session"}
        if not words:
            return {"proof_refused": "the line is blank"}
        lines = done.answer.split("\n")
        at = next((i for i, x in enumerate(lines) if x.split() == words), None)
        if at is None:
            return {"proof_refused": f"run {number} does not have this line"}
        expected = str(raw["expected"]).replace("\0", "")  # the database refuses it
        first = max(0, min(at - PROOF_LINES // 2, len(lines) - PROOF_LINES))
        return {
            "proof": {
                "command": done.command,
                "files": done.files,
                "line": lines[at],
                "expected": clean(expected, self._hide, limit=None, prose=True),
                "exit": done.exit,
                "output": "\n".join(lines[first : first + PROOF_LINES]),
            }
        }

    async def close(self) -> None:
        """Stop the running commands and wait until the clone is back, also through cancels."""
        self._closed = True
        for task in self._tasks:
            self._stop(task)
        cancelled = None
        while running := [t for t in self._tasks if not t.done()]:
            try:
                await asyncio.wait(running)
            except asyncio.CancelledError as e:  # an anyio scope sends it again and again
                cancelled = e
        if cancelled:
            raise cancelled
