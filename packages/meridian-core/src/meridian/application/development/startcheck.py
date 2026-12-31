"""Which repos of a TDD need a start check, and why the next wave waits for one (MERIDIAN-293).
Pure: the service reads the rows."""

from collections.abc import Sequence
from dataclasses import dataclass

from meridian.application.development.ports import DevRunRow, StartCheckRow
from meridian.application.development.readiness import Order
from meridian.application.docmodel.placement import Step
from meridian.application.ports import RepoRow


@dataclass(frozen=True)
class RepoStart:
    """`check`: the last row of the TDD and repo, None when it was never made. `due`: Meridian
    makes a new one."""

    repo: RepoRow
    check: StartCheckRow | None
    due: bool


def barrier_open(orders: Sequence[Order], lowest: int | None) -> bool:
    """No wave holds, or no work order of the lowest wave that holds has a run."""
    return lowest is None or all(o.run is None for o in orders if o.wave == lowest)


def unrecorded(orders: Sequence[Order], lowest: int | None) -> str | None:
    """Why the next wave waits for the end of a pull request whose ticket is done: the ticket is
    completed before the run is `merged`, and GitHub can close it too. Without this the wave is
    complete, and no check of the repo is due yet. None while the barrier is closed."""
    if not barrier_open(orders, lowest):
        return None
    for order in orders:
        run, repo = order.run, order.repo
        over = order.wave is not None and (lowest is None or order.wave < lowest)
        if not (over and order.done and isinstance(repo, RepoRow) and repo.start_command):
            continue
        if run is not None and run.pr_number is not None and run.state not in ("merged", "closed"):
            return f"The pull request of {order.work_order} is not merged or closed yet"
    return None


def repo_starts(
    repos: Sequence[RepoRow],
    runs: Sequence[DevRunRow],
    checks: Sequence[StartCheckRow],
    *,
    open: bool,
) -> tuple[RepoStart, ...]:
    """Each repo with a start command that has a check or needs one. `checks`: oldest first. A repo
    is due only with the barrier `open`."""
    last = {c.repo_id: c for c in checks}
    found = []
    for repo in repos:
        if repo.start_command is None:
            continue
        check = last.get(repo.id)
        due = open and (_interrupted(check) or _merged_after(repo, check, runs))
        if check is not None or due:
            found.append(RepoStart(repo, check, due))
    return tuple(found)


def _interrupted(check: StartCheckRow | None) -> bool:
    return check is not None and check.state == "interrupted"


def _merged_after(repo: RepoRow, check: StartCheckRow | None, runs: Sequence[DevRunRow]) -> bool:
    """A run was merged after the confirmation of the start command and after `check` was made."""
    times = (repo.start_confirmed_at, None if check is None else check.created_at)
    since = [t for t in times if t is not None]
    return any(
        r.repo_id == repo.id
        and r.state == "merged"
        and r.ended_at is not None
        and all(r.ended_at > t for t in since)
        for r in runs
    )


def wait_reason(starts: Sequence[RepoStart]) -> str | None:
    """Why the next wave waits, with the `starts` of an open barrier; a `Step` when a check is red
    and Meridian makes no new one: the owner acts."""
    for start in starts:
        if start.check is not None and start.check.state == "red" and not start.due:
            place = f" ({start.check.sha[:7]})" if start.check.sha else ""
            return Step(f"{start.repo.name} does not start on {start.repo.branch}{place}")
    for start in starts:
        if start.due or (start.check is not None and start.check.state in ("waiting", "running")):
            return f"Meridian starts {start.repo.name} on {start.repo.branch} first"
    return None
