"""The repo's check command on the base commit, before the first coding session of a run
(MERIDIAN-184): a check that is red before any change is not the agent's to repair. Also the run of
one command on a base commit, for this check and for a start check."""

import asyncio
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from meridian.application.development.report import clean
from meridian.application.development.sandbox import NO_CAP, Late, duration, exe, shell
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import NO_ACCESS, Access, Clone, Workspaces


@dataclass(frozen=True)
class RedBase:
    """`reason` is one clean line; `output` is the cleaned end of the output, "" after the time
    limit."""

    reason: str
    output: str


async def in_clone(
    clone: Clone,
    command: str,
    workspaces: Workspaces,
    settings: DevelopmentSettings,
    *,
    hide: Sequence[str],
    cap: float | None,
    access: Access,
    keep_output: bool = False,
) -> tuple[int | None, str]:
    """The exit code of `command` on the base commit of `clone` in the gate's sandbox, and the
    cleaned last 40 lines of its output. After the time limit `cap` (seconds) the code is None, and
    the output is "" without `keep_output`."""
    assert clone.base_sha is not None  # `prepare` gave it
    srt = exe("srt")
    permissions = await workspaces.permissions(
        clone, swift_temp=settings.swift_temp_folder, access=access
    )
    deadline = asyncio.get_running_loop().time() + (cap or NO_CAP)
    with tempfile.TemporaryDirectory() as tmp:  # outside every folder that srt lets a check write
        path = workspaces.srt_settings(
            clone, Path(tmp), allowed_domains=settings.allowed_domains, permissions=permissions
        )
        async with workspaces.scratch(clone, clone.base_sha, [], wait=deadline):
            try:
                return await shell(
                    command, srt=srt, settings=path, folder=workspaces.folder(clone.id), hide=hide,
                    deadline=deadline, lines=40, more_env=permissions.env,
                )  # fmt: skip
            except Late as late:
                return None, late.output if keep_output else ""


async def base_check(
    run: Clone,
    command: str,
    workspaces: Workspaces,
    settings: DevelopmentSettings,
    *,
    hide: Sequence[str],
    cap: float | None,
    access: Access = NO_ACCESS,
) -> RedBase | None:
    """None when `command` exits 0 on the base commit of `run`, in the gate's sandbox. `cap`: its
    time limit in seconds; `access`: what the switch for local services gives it. After a green
    check the clone is on the run's branch at the base commit; the files that git ignores stay, so
    the agent finds the dependencies installed."""
    assert run.base_sha is not None  # `prepare` gave it
    code, output = await in_clone(
        run, command, workspaces, settings, hide=hide, cap=cap, access=access
    )
    place = f"{run.base_ref} ({run.base_sha[:7]})"
    if code is None:
        return RedBase(f"The check command did not end in {duration(cap)} on {place}", output)
    if not code:
        await workspaces.put_back(run, run.base_sha)
        return None
    shown = clean(command, hide, limit=None)
    return RedBase(
        f"The check command is red on {place} before any change: `{shown}`, exit {code}", output
    )
