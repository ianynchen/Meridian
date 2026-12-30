"""The check of an open PR after a decision changed, or that the owner asked for again
(MERIDIAN-223): only the decisions of the unsettled decision findings, as they are now, against the
whole change of the run. All decisions when the PR review ended with no full check on the head."""

from meridian.application.development.coding import CodingRun, first_line
from meridian.application.development.decisionfindings import unsettled
from meridian.application.development.decisionstep import NO_ANSWER, DecisionStep, full_left
from meridian.application.development.integration import at_head
from meridian.application.development.ports import NewEvent
from meridian.application.development.prstep import PrStep, Stop
from meridian.application.development.reviewsession import ReviewFailed


class PrDecisions(PrStep):
    STATE = "pr_decisions"
    KEY = "decisions"
    NOUN = "decision check"
    LOG = "decision check"

    async def _run_step(self) -> None:
        run, ws, head = self._run, self._ws, self._head
        repo = await self._read_repo()
        if (tip := await ws.reset(run, repo, head)) != head:
            # the owner pushed after the take, which cleared the ask: the next take checks the
            # new head
            event = NewEvent("meridian", "push", tip, {"outside": True})
            await self._end(event, head_sha=tip, check_asked=True, **at_head(run, tip))
            return
        coder = CodingRun(
            self._store, self._documents, self._declaration, run, repo, self._job,
            state="pr_decisions",
        )  # fmt: skip
        brief = await coder.read_brief(decisions=False)
        step = DecisionStep(
            self._store, self._job, run, repo, brief=brief.text,
            instructions=await ws.instructions(run),
        )  # fmt: skip
        package = await ws.package(run, await ws.fork(run, repo), head, limit=self._prompt_chars)
        full = full_left(run)
        try:
            async with self._app_tests():
                if full:
                    missing = await step.full(package, head, round=run.rounds_post, stage="pr")
                else:
                    rows = [f for f in await self._store.findings(run.id) if unsettled(f)]
                    _, missing = await step.of_findings(
                        rows, package, head, round=run.rounds_post, stage="pr"
                    )
        except ReviewFailed as error:
            raise Stop(f"{NO_ANSWER}: {first_line(error)}") from error
        if missing:  # after the event of the check, so the owner can ask for another one
            raise Stop(f"{NO_ANSWER}: {missing}")
        await self._end(None, **({"decisions_sha": head} if full else {}))  # the event is written

    async def _end(self, event: NewEvent | None, **fields: object) -> None:
        """Also after a failure the check can have closed a finding: the next poll judges again."""
        await super()._end(event, verdict_sha=None, **fields)
