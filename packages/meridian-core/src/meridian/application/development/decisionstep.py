"""One check of a run's change against the promoted decisions (MERIDIAN-223): it gathers what the
check needs, asks, and gives the answer to the findings. Each caller of the check uses it."""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from meridian.application.decisions.links import LinkedDecision, joined_to
from meridian.application.development.coding import Job
from meridian.application.development.decisioncheck import CheckAnswer, DecisionCheck
from meridian.application.development.decisionfindings import DecisionFindings
from meridian.application.development.findings import lines_at
from meridian.application.development.ports import DevelopmentStore, DevRunRow, FindingRow
from meridian.application.development.report import clean
from meridian.application.development.reviewers import make_judge
from meridian.application.development.workspace import hide_of
from meridian.application.ports import RepoRow

Stage = Literal["pre_pr", "pr"]
#: The start of the reason of a check that failed.
NO_ANSWER = "The decision check gave no answer"


async def linked_decisions(job: Job, run: DevRunRow) -> list[LinkedDecision]:
    """All decisions of the run's work order, with the links among all of them; [] with no
    Binnacle."""
    if job.decisions is None or job.links is None:
        return []
    return await job.links.among(await job.decisions.for_work_order(run.tdd_id, run.component))


def full_left(run: DevRunRow) -> bool:
    """The full check of the PR review is still to do on the head: no review of the PR ended, and
    the loop before the PR checked another head."""
    return run.pr_review_sha is None and run.decisions_sha != run.head_sha


class DecisionStep:
    def __init__(
        self, store: DevelopmentStore, job: Job, run: DevRunRow, repo: RepoRow, *, brief: str,
        instructions: str,
    ) -> None:  # fmt: skip
        """`run` as it is now: the check is one tier above its coder."""
        self._store, self._job, self._run, self._repo = store, job, run, repo
        self._brief, self._instructions = brief, instructions
        self._hide = hide_of(job.workspaces.folder(run.id))

    async def full(self, package: str, head: str, *, round: int, stage: Stage) -> str | None:
        """All decisions of the work order; with none, no session, but the event of a check of
        zero decisions, so the page can say that none applies. With no Binnacle, nothing. Sets no
        field of the run: the caller writes `decisions_sha` with its own state change. Returns
        what `_check` does. Raises `ReviewFailed`."""
        linked = await linked_decisions(self._job, self._run)
        if not linked and self._job.links is not None:
            await self._findings().apply(
                self._run.id, CheckAnswer([], [], {}), [], head=head, round=round, stage=stage,
                actor="meridian", full=True,
            )  # fmt: skip
        return await self._check(linked, package, head, round=round, stage=stage, full=True)

    async def of_findings(
        self, findings: Sequence[FindingRow], package: str, head: str, *, round: int, stage: Stage,
        closing: list[UUID] | None = None,
    ) -> tuple[set[UUID], str | None]:  # fmt: skip
        """Only the decisions of these findings, with the decisions that links join to them.
        Returns the ids of `findings` that the check judged: one whose decision does not apply to
        the work order now is left out; and what `_check` returns. With `closing`, the ids to
        close go there and the caller closes them. Raises `ReviewFailed`."""
        if not (linked := await linked_decisions(self._job, self._run)):
            return set(), None
        given = {f.id for f in findings}
        earlier = await self._findings().earlier(self._run.id, linked)
        judged = {f.id: UUID(str(f.detail["decision_id"])) for f in earlier if f.id in given}
        decisions = joined_to(judged.values(), linked)
        missing = await self._check(
            decisions, package, head, round=round, stage=stage, full=False, closing=closing
        )
        return set(judged), missing

    async def _check(
        self, decisions: Sequence[LinkedDecision], package: str, head: str, *, round: int,
        stage: Stage, full: bool, closing: list[UUID] | None = None,
    ) -> str | None:  # fmt: skip
        """Returns why a decision or an unsettled finding has no answer; None when each has one."""
        if not decisions:
            return None
        job, run, repo = self._job, self._run, self._repo
        assert job.deferrals is not None  # as `job.decisions`
        ids = {d.decision.decision_id for d in decisions}
        check, actor = make_judge(
            DecisionCheck, job, repo, run, head, brief=self._brief,
            instructions=self._instructions,
        )  # fmt: skip
        found = self._findings()
        earlier = await found.earlier(run.id, decisions)
        answer = await check.ask(
            decisions, package, earlier,
            await job.deferrals.of_repo(repo.id, ids),
            lambda new: lines_at(job.workspaces, run, new, head),
        )  # fmt: skip
        unanswered = await found.apply(
            run.id, answer, decisions, head=head, round=round, stage=stage, actor=actor, full=full,
            closing=closing,
        )  # fmt: skip
        for r in answer.results:
            if r.result == "not_checked":
                return r.note
        return next(iter(unanswered.values()), None)

    def _findings(self) -> DecisionFindings:
        assert self._job.links is not None  # as `job.decisions`
        return DecisionFindings(self._store, self._job.links, self._clean)

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)
