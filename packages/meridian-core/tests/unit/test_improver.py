"""The steps of one improvement (MERIDIAN-259), with stand-ins for the replay and the scorer."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

import pytest

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.final_check import Verdict
from meridian.application.improvement.improver import Limits, PromptImprover
from meridian.application.improvement.judge import ReviewJudge
from meridian.application.improvement.learner import Proposer as AnyProposer
from meridian.application.improvement.proposer import Proposal, ProposalFailed
from meridian.application.improvement.replay import ReplayFailed
from meridian.application.improvement.report import (
    ImprovementReport,
    ReviewCounts,
    report_from_json,
    report_to_json,
)
from meridian.application.improvement.score import Fault, ReviewScore

CASES = (
    ReviewCase("one", (), {"D1": "Orders get lost."}, "learn"),
    ReviewCase("two", (), {}, "learn"),
    ReviewCase("three", (), {"D2": "No owner."}, "check"),
)
START = {"part.md": "start"}
SMALL = Limits(rounds=1, repeats=2, runs=10)


def score(value: float, bad: int = 0) -> ReviewScore:
    return ReviewScore(value, 4 + bad, 4, bad, 1, 0, frozenset({"D"}), (), 0.25)


def by_rule(_: ReviewCase, text: str) -> ReviewScore:
    return score(0.9, bad=1) if "better" in text else score(0.5, bad=6)


class Reviews:
    """The replay and the scorer. `answers` gives the score of a case and a text, or raises."""

    def __init__(self, answers: Callable[[ReviewCase, str], ReviewScore]) -> None:
        self.answers = answers
        self.done: list[tuple[str, str]] = []
        self.now = self.most = 0

    @asynccontextmanager
    async def run(self, case: ReviewCase, texts: Mapping[str, str]) -> AsyncIterator[Any]:
        self.now += 1
        self.most = max(self.most, self.now)
        try:
            await asyncio.sleep(0)
            self.done.append((case.name, texts["part.md"]))
            yield texts["part.md"]
        finally:
            self.now -= 1

    async def score(self, case: ReviewCase, replayed: Any) -> ReviewScore:
        return self.answers(case, replayed)


class Proposer:
    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Proposal({"part.md": answer}, f"why {answer}", 0.5)


async def improve(
    reviews: Reviews, proposer: AnyProposer, limits: Limits = SMALL
) -> tuple[Verdict, list[ImprovementReport]]:
    told: list[ImprovementReport] = []
    return await improver(reviews, proposer, limits).improve(START, keeps(told)), told


def improver(reviews: Reviews, proposer: AnyProposer, limits: Limits = SMALL) -> PromptImprover:
    judge = ReviewJudge(reviews.run, reviews.score, limits.at_once)
    return PromptImprover(judge, proposer, CASES, limits)


def keeps(told: list[ImprovementReport]) -> Callable[[ImprovementReport], Any]:
    async def progress(report: ImprovementReport) -> None:
        told.append(report)

    return progress


async def test_the_whole_way_to_clearly_better() -> None:
    reviews = Reviews(by_rule)
    found, told = await improve(reviews, Proposer("better"))
    last = told[-1]
    assert (found.outcome, last.verdict) == ("clearly-better", found)
    assert found.fewer_bad == pytest.approx(5 / 6)
    # learn: start, start again and the new text two times; repeat: 2 texts x 2; check: 2 x 2 x 10
    # no rule of the check reads "two": it is for learning and has no known defects
    assert len(reviews.done) == 2 * 4 + 2 * 2 * 2 + 2 * 2 * 10 == last.reviews
    assert last.cost_usd == pytest.approx(0.25 * last.reviews + 0.5)
    start, new = last.tried
    assert (start.texts, start.why, start.repeated) == (START, "", 0.5)
    assert (new.texts, new.why) == ({"part.md": "better"}, "why better")
    assert new.scores == {"one": 0.9, "two": 0.9} and new.repeated == pytest.approx(0.9)
    assert last.best == 1
    assert [(c.case, c.use, c.defects) for c in last.checked] == [
        ("one", "learn", 1), ("three", "check", 1),
    ]  # fmt: skip
    three = last.checked[1]
    assert three.old == ReviewCounts(10, 10, 4, 6, 1, 1, 0, 0.5)
    assert three.new == ReviewCounts(10, 5, 4, 1, 1, 1, 0, 0.9)
    steps = [(r.step, r.round) for r in told]
    assert list(dict.fromkeys(steps)) == [("learn", 0), ("learn", 1), ("repeat", 1), ("check", 1)]


async def test_the_report_comes_back_from_json() -> None:
    _, told = await improve(Reviews(by_rule), Proposer("better"))
    assert all(report_from_json(report_to_json(report)) == report for report in told)


async def test_no_better_text_ends_with_no_final_check() -> None:
    reviews = Reviews(lambda *_: score(0.5))
    found, told = await improve(reviews, Proposer("other"))
    assert found.outcome == "no-gain-shown" and found.reasons
    # the new text is not kept, so there is nothing to compare
    assert len(reviews.done) == 2 * 3
    assert "three" not in {case for case, _ in reviews.done}
    assert (told[-1].checked, told[-1].best, told[-1].verdict) == ((), 0, found)
    assert [t.texts["part.md"] for t in told[-1].tried] == ["start", "other"]


async def test_a_lucky_text_loses_in_the_repeats() -> None:
    seen: list[str] = []

    def lucky(_: ReviewCase, text: str) -> ReviewScore:
        seen.append(text)
        return score(0.5 if text == "start" else 1.0 if seen.count(text) <= 4 else 0.1)

    reviews = Reviews(lucky)
    found, told = await improve(reviews, Proposer("lucky"))
    assert found.outcome == "no-gain-shown"
    assert "three" not in {case for case, _ in reviews.done}
    start, new = told[-1].tried
    assert new.scores["one"] == 1.0 and new.repeated == pytest.approx(0.1)
    assert start.repeated == 0.5


async def test_the_best_three_and_the_start_text_are_repeated() -> None:
    values = {"start": 0.1, "a": 0.2, "b": 0.3, "c": 0.4, "d": 0.5}
    reviews = Reviews(lambda _, text: score(values[text]))
    limits = Limits(rounds=4, repeats=1, runs=1)
    _, told = await improve(reviews, Proposer("a", "b", "c", "d"), limits)
    repeated = {t.texts["part.md"]: t.repeated for t in told[-1].tried}
    assert repeated == {"start": 0.1, "a": None, "b": 0.3, "c": 0.4, "d": 0.5}


async def test_a_start_text_of_the_best_three_is_repeated_one_time() -> None:
    values = {"start": 0.1, "a": 0.2, "b": 0.3}
    reviews = Reviews(lambda _, text: score(values[text]))
    _, told = await improve(reviews, Proposer("a", "b"), Limits(rounds=2, repeats=1, runs=1))
    assert {t.texts["part.md"]: t.repeated for t in told[-1].tried} == values
    before = next(report for report in told if report.step == "repeat")
    after = next(report for report in told if report.best is not None)
    assert after.reviews - before.reviews == 3 * 2  # three texts, two learning documents


@pytest.mark.parametrize("step", ["learn", "repeat", "check"])
async def test_one_failure_is_repeated_and_two_end_it(
    step: str, caplog: pytest.LogCaptureFixture
) -> None:
    first = {"learn": 0, "repeat": 8, "check": 16}[step]  # the reviews before the step

    def run(failures: int) -> Reviews:
        calls: list[ReviewCase] = []
        failed: list[ReviewCase] = []

        def answer(case: ReviewCase, text: str) -> ReviewScore:
            calls.append(case)
            if len(calls) > first and case.name == "one" and len(failed) < failures:
                failed.append(case)
                raise ReplayFailed("usage limit")
            return by_rule(case, text)

        return Reviews(answer)

    limits = Limits(rounds=1, repeats=2, runs=10, at_once=1)
    found, _ = await improve(run(1), Proposer("better"), limits)
    assert found.outcome == "clearly-better"
    [line] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "one" in line.getMessage() and "usage limit" in line.getMessage()
    reviews = run(2)
    with pytest.raises(ReplayFailed, match="^usage limit$"):
        await improve(reviews, Proposer("better"), limits)
    assert reviews.now == 0


async def test_any_error_of_a_review_is_a_failed_replay_with_no_dsn() -> None:
    def answer(case: ReviewCase, text: str) -> ReviewScore:
        raise OSError("no connection to postgresql://someone:secret-word@host/db")

    with pytest.raises(ReplayFailed) as failed:
        await improve(Reviews(answer), Proposer())
    assert str(failed.value) == "OSError: no connection to postgresql://host/db"


async def test_a_failure_of_the_proposers_engine_is_repeated_too() -> None:
    down = ReplayFailed("usage limit")
    found, _ = await improve(Reviews(by_rule), Proposer(down, "better"))
    assert found.outcome == "clearly-better"
    with pytest.raises(ReplayFailed, match="usage limit"):
        await improve(Reviews(by_rule), Proposer(down, down, "better"))


async def test_a_lost_proposal_is_not_repeated_and_its_cost_counts() -> None:
    lost = ProposalFailed("too long", 0.125)
    found, told = await improve(Reviews(lambda *_: score(0.5)), Proposer(lost, "better"))
    assert found.outcome == "no-gain-shown"
    assert told[-1].cost_usd == pytest.approx(0.25 * told[-1].reviews + 0.125)


async def test_not_more_than_four_replays_at_a_time() -> None:
    reviews = Reviews(by_rule)
    await improve(reviews, Proposer("better"))
    assert reviews.most == 4


async def test_the_report_of_a_failed_improvement_has_what_it_tried() -> None:
    reviews = Reviews(by_rule)

    def fails_in_the_check(case: ReviewCase, text: str) -> ReviewScore:
        if case.name == "three":
            raise ReplayFailed("usage limit")
        return by_rule(case, text)

    reviews.answers = fails_in_the_check
    told: list[ImprovementReport] = []
    with pytest.raises(ReplayFailed):
        await improver(reviews, Proposer("better")).improve(START, keeps(told))
    assert (told[-1].step, told[-1].best, told[-1].verdict) == ("check", 1, None)
    assert [t.why for t in told[-1].tried] == ["", "why better"]
    assert told[-1].tried[1].repeated == pytest.approx(0.9)


@pytest.mark.parametrize("after", [0, 1, 3, 12, 20])
async def test_an_error_of_the_progress_ends_it(after: int) -> None:
    """Also in the thread of GEPA, which hides an error of a callback."""
    told = 0

    async def progress(_: ImprovementReport) -> None:
        nonlocal told
        told += 1
        if told > after:
            raise OSError("the database is gone")

    reviews = Reviews(by_rule)
    with pytest.raises(OSError, match="the database is gone"):
        await improver(reviews, Proposer("better")).improve(START, progress)
    assert reviews.now == 0


async def test_each_step_and_round_has_a_line_with_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, "meridian")
    await improve(Reviews(by_rule), Proposer("better"))
    lines = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert [line.split(":")[0] for line in lines] == ["Learn", "Round 1 of 1", "Repeat", "Final check"]  # fmt: skip
    assert "2 reviews" in lines[1] and "0.500" in lines[1]
    assert "better" not in "".join(lines).replace("a better text", "")
