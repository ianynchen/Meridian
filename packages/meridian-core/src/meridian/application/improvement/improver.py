"""The steps of one improvement (MERIDIAN-259): learn, repeat the best texts, and the final check. It
knows nothing of how a text is reviewed."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from statistics import fmean
from typing import Any

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.final_check import Verdict, verdict
from meridian.application.improvement.judge import JudgeOfStep
from meridian.application.improvement.learner import PromptLearner, Proposer
from meridian.application.improvement.proposer import Proposal, ProposalFailed
from meridian.application.improvement.replay import once_more
from meridian.application.improvement.report import (
    CheckedCase,
    ImprovementReport,
    Progress,
    TriedText,
    first_report,
    review_counts,
)
from meridian.application.improvement.score import Fault, ReviewScore

logger = logging.getLogger(__name__)

_BEST = 3  # the texts of the search that are repeated


@dataclass(frozen=True)
class Limits:
    """`rounds`: the most new texts. `repeats`: more reviews of the best texts, for each learning
    case. `runs`: the reviews of each case and text in the final check. `at_once`: the reviews at
    the same time."""

    rounds: int = 12
    repeats: int = 5
    runs: int = 10
    at_once: int = 4


class PromptImprover:
    """Improves the texts of a prompt. It keeps no state between calls."""

    def __init__(
        self, judge: JudgeOfStep, proposer: Proposer, cases: Sequence[ReviewCase], limits: Limits
    ) -> None:
        self._judge = judge
        self._proposer = proposer
        self._cases = cases
        self._learning = [case for case in cases if case.use == "learn"]
        self._limits = limits

    async def improve(self, texts: Mapping[str, str], progress: Progress) -> Verdict:
        """The best text that it finds against the start `texts`; the last report has both. Raises
        `ReplayFailed` when a review or a new text fails two times. When it returns, raises or is
        cancelled, nothing of it is still at work."""
        record = _Record(first_report(texts, self._limits.rounds), progress)
        contenders = await self._learn(record, texts)
        best = await self._repeat(record, contenders) if len(contenders) > 1 else 0
        await record.change(best=best)
        if best == 0:
            reason = "No new text had a better average score on the learning documents."
            found = Verdict("no-gain-shown", (reason,), 0.0, 1.0)
        else:
            found = await self._check(record, record.report.tried[best].texts)
        await record.change(verdict=found)
        return found

    async def _learn(self, record: "_Record", texts: Mapping[str, str]) -> list[int]:
        """The indexes in the report of the start text and of the best new ones."""
        logger.info(
            "Learn: %d rounds at most, %d documents", self._limits.rounds, len(self._learning)
        )

        async def judge(case: ReviewCase, tested: Mapping[str, str]) -> ReviewScore:
            score = await self._judge(case, tested, f"round {record.report.round}")
            await record.reviewed(score, learned=(tested, case.name))
            return score

        async def on_round(number: int) -> None:
            best = max(fmean(t.scores.values()) for t in record.report.tried if t.scores)
            logger.info(
                "Round %d of %d: %d reviews so far, the best score is %.3f",
                number, self._limits.rounds, record.report.reviews, best,
            )  # fmt: skip
            await record.change(round=number)

        proposals = _Proposals(self._proposer, record)
        rounds = self._limits.rounds
        kept = await PromptLearner(judge, proposals, self._learning, rounds, on_round).learn(texts)
        for tried in kept:
            await record.change_text(tried.texts, scores=tried.scores)
        ranked = sorted(kept, key=lambda tried: tried.mean, reverse=True)[:_BEST]
        return sorted({0, *(record.index(tried.texts) for tried in ranked)})

    async def _repeat(self, record: "_Record", contenders: Sequence[int]) -> int:
        """The one of `contenders` with the best average; the start text wins against an equal one."""
        logger.info("Repeat: the best %d texts, %s", len(contenders), record.numbers())
        await record.change(step="repeat")
        texts = [record.report.tried[n].texts for n in contenders]
        found = await self._reviews(record, texts, self._learning, self._limits.repeats, "repeat")
        average: dict[int, float] = {}
        for n, runs in zip(contenders, found, strict=True):
            average[n] = fmean(score.value for scores in runs.values() for score in scores)
            await record.change_text(record.report.tried[n].texts, repeated=average[n])
        return max(contenders, key=lambda n: average[n])

    async def _check(self, record: "_Record", best: Mapping[str, str]) -> Verdict:
        # no rule reads another case, and a failure in one would end the improvement
        cases = [case for case in self._cases if case.use == "check" or case.defects]
        logger.info(
            "Final check: %d documents, %d reviews of each with both texts, %s",
            len(cases), self._limits.runs, record.numbers(),
        )  # fmt: skip
        await record.change(step="check")
        both = [record.report.tried[0].texts, best]
        old, new = await self._reviews(record, both, cases, self._limits.runs, "final check")
        checked = tuple(
            CheckedCase(
                case.name, case.use, len(case.defects),
                review_counts(old[case.name]), review_counts(new[case.name]),
            )
            for case in cases
        )  # fmt: skip
        await record.change(checked=checked)
        return verdict(old, new, cases)

    async def _reviews(
        self,
        record: "_Record",
        texts: Sequence[Mapping[str, str]],
        cases: Sequence[ReviewCase],
        times: int,
        step: str,
    ) -> list[dict[str, list[ReviewScore]]]:
        """For each of `texts`, the scores of `times` reviews of each case, by its name."""
        found: list[dict[str, list[ReviewScore]]] = [{c.name: [] for c in cases} for _ in texts]

        async def one(at: int, case: ReviewCase) -> None:
            score = await self._judge(case, texts[at], step)
            found[at][case.name].append(score)
            await record.reviewed(score)

        try:
            async with asyncio.TaskGroup() as group:  # a failure cancels the others
                for _ in range(times):  # the texts take turns, so a slow hour is no difference
                    for case in cases:
                        for at in range(len(texts)):
                            group.create_task(one(at, case))
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        return found


class _Record:
    """The report of an improvement as it grows. Each change is told."""

    def __init__(self, report: ImprovementReport, progress: Progress) -> None:
        self.report = report
        self._progress = progress

    async def change(self, **changes: Any) -> None:
        self.report = replace(self.report, **changes)
        await self._progress(self.report)

    async def change_text(self, texts: Mapping[str, str], **changes: Any) -> None:
        await self.change(tried=self._with(texts, **changes))

    async def reviewed(
        self, score: ReviewScore, learned: tuple[Mapping[str, str], str] | None = None
    ) -> None:
        """One more review. `learned`: its texts and the name of its case, in the learning."""
        tried = self.report.tried
        if learned is not None:
            texts, case = learned
            scores = {**tried[self.index(texts)].scores, case: score.value}
            tried = self._with(texts, scores=scores)
        cost = self._cost_with(score.cost_usd)
        await self.change(reviews=self.report.reviews + 1, cost_usd=cost, tried=tried)

    async def proposed(self, proposal: Proposal) -> None:
        tried = self.report.tried
        if all(one.texts != proposal.texts for one in tried):
            tried = (*tried, TriedText(proposal.texts, proposal.why, {}, None))
        await self.change(tried=tried, cost_usd=self._cost_with(proposal.cost_usd))

    async def spent(self, cost_usd: float | None) -> None:
        await self.change(cost_usd=self._cost_with(cost_usd))

    def index(self, texts: Mapping[str, str]) -> int:
        return next(n for n, one in enumerate(self.report.tried) if one.texts == texts)

    def numbers(self) -> str:
        """For a log line."""
        cost = self.report.cost_usd
        spent = "no known cost" if cost is None else f"{cost:.2f} USD"
        return f"{self.report.reviews} reviews so far, {spent}"

    def _with(self, texts: Mapping[str, str], **changes: Any) -> tuple[TriedText, ...]:
        at, tried = self.index(texts), self.report.tried
        return (*tried[:at], replace(tried[at], **changes), *tried[at + 1 :])

    def _cost_with(self, more: float | None) -> float | None:
        known = self.report.cost_usd
        return known if more is None else (known or 0.0) + more


class _Proposals:
    """The proposer for the learner: a failure of its engine is repeated one time, and the record
    gets each new text."""

    def __init__(self, proposer: Proposer, record: _Record) -> None:
        self._proposer = proposer
        self._record = record

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        try:
            proposal = await once_more(
                lambda: self._proposer.propose(texts, faults), "the session for a new text"
            )
        except ProposalFailed as lost:
            await self._record.spent(lost.cost_usd)
            raise
        await self._record.proposed(proposal)
        return proposal
