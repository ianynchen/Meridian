"""Git calls for Systems that never wait for a person: no password prompt, no SSH prompt."""

import asyncio
import contextlib
import os
import signal
from collections.abc import Sequence
from pathlib import Path

from meridian.application.systems.model import one_line, strip_userinfo

# Meridian keeps no secret: a remote that needs a login fails at once. The SSH agent stays.
# `git replace` in a clone, which an agent can run, never changes what a commit contains.
GIT_ENV = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
    "GIT_NO_REPLACE_OBJECTS": "1",
}


class GitError(Exception):
    """A Git call failed; the message is one line, with no `user:password@` part."""


async def kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill the process group of `process` and wait for the process."""
    # git may have ended just now; macOS gives PermissionError for an ended group not yet reaped
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    await process.wait()


async def run_git(
    *args: str, timeout: float, hide: Sequence[str] = (), pre: Sequence[str] = ()
) -> str:
    """`pre` goes before the subcommand (`-C`, `-c`); `args[0]` is the subcommand."""
    process = await asyncio.create_subprocess_exec(
        "git",
        *pre,
        *args,
        start_new_session=True,  # one process group: a kill reaches ssh and the filters too
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, **GIT_ENV},
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        await kill_group(process)
        raise GitError(f"git {args[0]} timed out") from None
    except asyncio.CancelledError:
        await kill_group(process)
        raise
    if process.returncode != 0:
        # R18: the first line; SSH's own reason comes before Git's generic "fatal: Could not …"
        lines = [x for x in err.decode("utf-8", "replace").splitlines() if x.strip()]
        raise GitError(one_line(lines[0], hide) if lines else f"git {args[0]} failed")
    return out.decode("utf-8", "replace")


async def remote_head(url: str, branch: str, *, timeout: float = 10) -> str:
    """The commit a remote branch points at."""
    out = await run_git("ls-remote", url, f"refs/heads/{branch}", timeout=timeout)
    if not out.strip():
        raise GitError(strip_userinfo(f"No branch {branch} in {url}")[:200])
    return out.split()[0]


async def clone(
    url: str, branch: str, into: Path, *, timeout: float, hide: Sequence[str] = ()
) -> str:
    """A shallow clone of one branch; returns its commit. Each text in `hide` (a local path)
    becomes `.` in an error line."""
    await run_git(
        "clone",
        "--quiet",
        "--depth",
        "1",
        "--branch",
        branch,
        "--",
        url,
        str(into),
        timeout=timeout,
        hide=hide,
    )
    return (await run_git("-C", str(into), "rev-parse", "HEAD", timeout=timeout, hide=hide)).strip()
