"""Git calls for Systems that never wait for a person: no password prompt, no SSH prompt."""

import asyncio
import os
from pathlib import Path

from meridian.application.systems.model import one_line, strip_userinfo

# Meridian keeps no secret: a remote that needs a login fails at once. The SSH agent stays.
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}


class GitError(Exception):
    """A Git call failed; the message is one line, with no `user:password@` part."""


async def _git(*args: str, timeout: float) -> str:
    process = await asyncio.create_subprocess_exec(
        "git",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, **GIT_ENV},
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise GitError(f"git {args[0]} timed out") from None
    if process.returncode != 0:
        text = err.decode("utf-8", "replace")
        raise GitError(one_line(text) if text.strip() else f"git {args[0]} failed")
    return out.decode("utf-8", "replace")


async def remote_head(url: str, branch: str, *, timeout: float = 10) -> str:
    """The commit a remote branch points at."""
    out = await _git("ls-remote", url, f"refs/heads/{branch}", timeout=timeout)
    if not out.strip():
        raise GitError(strip_userinfo(f"No branch {branch} in {url}")[:200])
    return out.split()[0]


async def clone(url: str, branch: str, into: Path, *, timeout: float) -> str:
    """A shallow clone of one branch; returns its commit."""
    await _git(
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
    )
    return (await _git("-C", str(into), "rev-parse", "HEAD", timeout=timeout)).strip()
