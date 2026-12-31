"""One start check, from its row to its result: the clone, the start command and the clean-up
(MERIDIAN-293). The service holds the row."""

from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.development.basecheck import in_clone
from meridian.application.development.coding import VERB, Job, first_line
from meridian.application.development.portcheck import used_port
from meridian.application.development.ports import StartCheckRow
from meridian.application.development.report import clean
from meridian.application.development.sandbox import GateUnavailable, clean_output, duration
from meridian.application.development.whole import whole
from meridian.application.development.workspace import hide_of
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError

SWITCH_OFF = "Docker and local services in runs is off (Settings)."


@dataclass(frozen=True)
class StartResult:
    """`sha`: the commit of `main` that the check ran on, None when no clone was made. `reason`: one
    clean line of a red check. `output`: the cleaned last lines."""

    state: Literal["passed", "red"]
    sha: str | None
    reason: str | None
    output: str


@dataclass(frozen=True)
class _Clone:
    id: UUID
    base_ref: str
    base_sha: str | None
    branch: str


async def run_start(check: StartCheckRow, repo: RepoRow, job: Job) -> StartResult:
    """The start command of `repo` on its present base branch, in a new clone. The containers and
    the folder are gone at the end, also after an error or a cancel."""
    assert repo.start_command is not None  # else no check is due
    ws, settings = job.workspaces, job.settings
    clone = _Clone(check.id, repo.branch, None, f"meridian/start-{str(check.id)[:8]}")
    hide = hide_of(ws.folder(check.id))
    try:
        clone = replace(clone, base_sha=await ws.prepare(clone, repo))
        access = await job.access(check.id)
        # read before the command, which can change the clone
        permissions = await ws.permissions(
            clone, swift_temp=settings.swift_temp_folder, access=access
        )
        switch = "" if permissions.local_ports else f". {SWITCH_OFF}"
        if (port := await used_port(repo.start_command)) is not None:
            reason = f"another program uses port {port}. Stop it, or start the app on another port"
            return StartResult("red", clone.base_sha, reason + switch, "")
        cap = limits_for(job.limits, VERB).time_cap_seconds
        code, output = await in_clone(
            clone, repo.start_command, ws, settings,
            hide=hide, cap=cap, access=access, keep_output=True,
        )  # fmt: skip
        if code == 0:
            return StartResult("passed", clone.base_sha, None, output)
        reason = f"it did not end in {duration(cap)}" if code is None else f"exit {code}"
        logs = "" if job.services is None else await job.services.logs(check.id)
        output = "\n".join(x for x in (output, clean_output(logs, hide)) if x)
        return StartResult("red", clone.base_sha, reason + switch, output)
    except (GitError, OSError, GateUnavailable) as error:
        return StartResult("red", clone.base_sha, clean(first_line(error), hide), "")
    finally:
        await whole(_clean_up(check.id, job))


async def _clean_up(check_id: UUID, job: Job) -> None:
    await job.clean(check_id)
    await job.workspaces.remove(check_id)
