"""A command in a run's clone, inside `srt` with the agent's environment: the gate's check commands
and the commands of a reviewer. Also the parts that the gate's other tools share with it."""

import asyncio
import contextlib
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path

from meridian.application.assistants.workspace import ENV_ALLOW
from meridian.application.development.report import clean
from meridian.application.development.workspace import RunFolder
from meridian.application.systems.git import kill_group

_USERINFO = re.compile(r"://[^/@\s]+@")
#: The other forms of the sandbox proxy's password in a command's environment.
_PROXY_SECRET = re.compile(r"(_PROXY_PASSWORD=|Proxy-Authorization: Basic )\S+")
#: The deadline of a command when the verb `code` has no time cap.
NO_CAP = 365 * 86400.0
#: `srt` lets each command write here. A short path: a Unix socket can have only 104 characters.
_TEMP = Path("/tmp/claude")
#: How much `shell` reads from the end of an output: a command can write for an hour, and no caller
#: asks for more than 200 lines.
_OUTPUT_BYTES = 2**20
_LATE = "The gate reached the time limit of the run."


class GateUnavailable(Exception):
    """A gate tool is not installed. The agent cannot fix that: the run fails."""


class Late(TimeoutError):
    """A command reached the deadline. `output`: what it wrote before that."""

    def __init__(self, output: str = "") -> None:
        super().__init__(_LATE)
        self.output = output


def exe(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise GateUnavailable(f"The gate needs {name}: install it (see the RUNBOOK)")
    return path


def duration(seconds: float | None) -> str:
    if seconds is not None and seconds >= 60 and seconds % 60 == 0:
        return f"{seconds / 60:g} minutes"
    return f"{seconds:g} seconds"


def last_lines(text: str, count: int) -> str:
    return "\n".join(text.splitlines()[-count:])


def clean_output(text: str, hide: Sequence[str]) -> str:
    """Each line cleaned; a `user:password@` (the sandbox proxy's) shows as `<hidden>@`."""
    # clean() removes a whole `user:password@`; an empty one passes it and gets the mark after
    text = _PROXY_SECRET.sub(r"\1<hidden>", text)
    lines = (
        clean(_USERINFO.sub("://@", x), hide, limit=None, prose=True) for x in text.splitlines()
    )
    return "\n".join(x.replace("://@", "://<hidden>@") for x in lines)


async def call(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    deadline: float,
    merge: bool = False,
    last: int | None = None,
) -> tuple[int, str, str]:
    """The exit code, the output and the errors; `Late` at `deadline`. The whole process
    group is killed at the end, also after a timeout or a cancel: no sandboxed process stays behind.
    Known limit: a child that made its own session is not in the group and can live on. `last`: read
    only that many bytes from the end of each."""
    left = deadline - asyncio.get_running_loop().time()
    if left <= 0:
        raise Late
    # files, not pipes: a child that holds a pipe would hold this call after the command's end
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            start_new_session=True,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=out,
            stderr=asyncio.subprocess.STDOUT if merge else err,
        )
        late = False
        try:
            await asyncio.wait_for(process.wait(), left)
        except TimeoutError:
            late = True
        finally:
            await kill_group(process)  # also after a normal exit: a background child of a check
        # `pread` does not move the position, which a child that lives on shares;
        # the database refuses a text with a NUL character
        text, errors = (
            os.pread(f.fileno(), size if last is None else last, max(0, size - (last or size)))
            .decode("utf-8", "replace")
            .replace("\0", "")
            for f in (out, err)
            for size in (os.fstat(f.fileno()).st_size,)
        )
    if late:
        raise Late(text)
    return process.returncode or 0, text, errors


@contextlib.asynccontextmanager
async def own_folder(parent: Path, prefix: str) -> AsyncIterator[Path]:
    """A new folder that a sandboxed command can write, deleted after. Not `TemporaryDirectory`:
    when a delete is refused, it repairs the mode by path, and a hostile command can lead that path
    out of the folder. A folder that a command leaves read-only stays."""
    path = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    try:
        yield path
    finally:
        await asyncio.to_thread(shutil.rmtree, path, True)


async def shell(
    command: str,
    *,
    srt: str,
    settings: Path,
    folder: RunFolder,
    hide: Sequence[str],
    deadline: float,
    lines: int,
    more_env: Mapping[str, str] = {},
) -> tuple[int, str]:
    """The exit code of a command in the sandbox, and the cleaned last lines of its output, which
    `Late` has too. `more_env`: the variables of its permissions."""
    env = {k: v for k, v in os.environ.items() if any(fnmatchcase(k, p) for p in ENV_ALLOW)}
    first = folder.env["CLAUDE_ENV_FILE"]  # as the agent's shell does
    _TEMP.mkdir(exist_ok=True)
    # else the tools of all runs leave their files in one folder that nobody empties
    async with own_folder(_TEMP, "mrd-") as own:
        try:
            code, out, _ = await call(
                [srt, "--settings", str(settings), "sh", "-c", f'. "{first}"; {command}'],
                cwd=folder.repo,
                # TMPDIR is for `srt` itself: when the group is killed, its socket stays behind.
                # The folder of the settings goes too, and no command can write in it.
                env=env
                | folder.env
                | dict(more_env)
                | {"CLAUDE_CODE_TMPDIR": str(own), "TMPDIR": str(settings.parent)},
                deadline=deadline,
                merge=True,
                last=_OUTPUT_BYTES,
            )
        except Late as late:
            raise Late(clean_output(last_lines(late.output, lines), hide)) from None
    return code, clean_output(last_lines(out, lines), hide)
