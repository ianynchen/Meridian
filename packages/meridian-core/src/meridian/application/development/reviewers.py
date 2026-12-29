"""The set-up of an agent that judges a change: one tier above the coder, with the read tools and
the runs of the run's clone. The reviewer and the decision check use it."""

from collections.abc import Callable
from typing import Protocol

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import DEFAULT_READ_CHARS, Limits, size_for
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.sources import SourceReads, normalize_remote
from meridian.application.development.coding import Job
from meridian.application.development.ports import DevRunRow
from meridian.application.development.review import Reviewer
from meridian.application.development.runs import Runs
from meridian.application.development.settings import reviewer_tier
from meridian.application.development.workspace import hide_of
from meridian.application.ports import RepoRow


class _Judge[T](Protocol):
    def __call__(
        self, engine: AgentEngine, profile: str, reads: SourceReads, /, *, brief: str,
        instructions: str, limits: Limits, runs: Callable[[], Runs],
    ) -> T: ...  # fmt: skip


def make_judge[T](
    judge: _Judge[T], job: Job, repo: RepoRow, run: DevRunRow, head: str, *, brief: str,
    instructions: str,
) -> tuple[T, str]:  # fmt: skip
    """A `judge` one tier above the coder of `run`, with its clone at `head`, and its actor."""
    profile = job.settings.coder[reviewer_tier(run.tier_now)]
    folder = job.workspaces.folder(run.id)
    reads = SourceReads(
        {repo.name: (folder.repo, head)},
        remotes={repo.name: normalize_remote(repo.url)},
        read_chars=size_for(job.limits, "code-review", "read_chars", DEFAULT_READ_CHARS),
    )
    made = judge(
        job.engine, profile, reads, brief=brief, instructions=instructions,
        limits=limits_for(job.limits, "code-review"),
        runs=lambda: Runs(
            job.workspaces, run, head, allowed_domains=job.settings.allowed_domains,
            swift_temp=job.settings.swift_temp_folder, hide=hide_of(folder), budget=reads.budget,
            access=lambda: job.access(run.id),
        ),
    )  # fmt: skip
    return made, f"agent:{profile}"


def make_reviewer(
    job: Job, repo: RepoRow, run: DevRunRow, head: str, *, brief: str, instructions: str
) -> tuple[Reviewer, str]:
    return make_judge(Reviewer, job, repo, run, head, brief=brief, instructions=instructions)
