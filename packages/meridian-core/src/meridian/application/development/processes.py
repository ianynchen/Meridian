"""End the processes that a tool of Meridian leaves outside its process group."""

import contextlib
import os
import signal
from collections.abc import Callable
from pathlib import Path

from meridian.application.development.sandbox import call

PS = "/bin/ps"


async def kill_processes(wanted: Callable[[str], bool], deadline: float) -> None:
    """Kill each process whose command line is `wanted`. An `OSError` when there is no `ps`."""
    # in another locale `ps` changes each letter that is not ASCII
    _, out, _ = await call(
        [PS, "-axww", "-o", "pid=,command="],
        cwd=Path("/"), env={"LC_ALL": "C.UTF-8"}, deadline=deadline,
    )  # fmt: skip
    for line in out.splitlines():
        pid, _, command = line.strip().partition(" ")
        if wanted(command.lstrip()):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(int(pid), signal.SIGKILL)
