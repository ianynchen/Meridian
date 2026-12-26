"""GEPA drives the loop that finds a better prompt text (MERIDIAN-259)."""

import asyncio
import logging
import subprocess
import sys
import threading
from collections.abc import Callable, Coroutine, Mapping, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

import pytest

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.learner import Judge, PromptLearner, Tried
from meridian.application.improvement.proposer import PromptProposer, Proposal, ProposalFailed
from meridian.application.improvement.replay import ReplayFailed
from meridian.application.improvement.score import Fault, ReviewScore
from meridian.application.improvement.to_its_end import to_its_end

ONE, TWO = (ReviewCase(name, (), {}, "learn") for name in ("one", "two"))
START = {"part.md": "start"}
RULES = ("rule-a", "rule-b", "rule-c")
LEARNER_LOG = "meridian.application.improvement.learner"


def score(value: float, *faults: Fault) -> ReviewScore:
    return ReviewScore(value, 0, 0, 0, 0, 0, frozenset(), faults, None)


async def by_rules(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
    """0.3 for each rule in the text; the fault names the case."""
    value = 0.3 * sum(rule in texts["part.md"] for rule in RULES)
    return score(value, Fault(f"a finding of {case.name}", "nothing", ""))


class Proposer:
    """Adds the first rule that the text does not have. `failures`: what each of the first calls
    raises, or None."""

    def __init__(self, *failures: Exception | None) -> None:
        self.failures = list(failures)
        self.calls: list[tuple[dict[str, str], dict[str, Sequence[Fault]]]] = []

    async def propose(
        self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
    ) -> Proposal:
        self.calls.append((dict(texts), dict(faults)))
        if self.failures and (failure := self.failures.pop(0)):
            raise failure
        new = next((rule for rule in RULES if rule not in texts["part.md"]), "no-rule")
        return Proposal({"part.md": f"{texts['part.md']} {new}"}, f"adds {new}")


async def learn(
    judge: Judge,
    proposer: object,
    *,
    cases: Sequence[ReviewCase] = (ONE, TWO),
    rounds: int = 3,
) -> list[Tried]:
    learner = PromptLearner(judge, cast(PromptProposer, proposer), cases, rounds)
    async with asyncio.timeout(10):
        return await learner.learn(START)


def threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("prompt-learner")]


async def test_it_finds_the_better_text() -> None:
    proposer = Proposer()
    tried = await learn(by_rules, proposer)
    assert tried[-1].texts == {"part.md": "start rule-a rule-b rule-c"}
    assert tried[-1].why == "adds rule-c"
    assert tried[-1].scores == pytest.approx({"one": 0.9, "two": 0.9})
    assert tried[-1].mean == pytest.approx(0.9)


async def test_the_start_text_is_first() -> None:
    first, *others = await learn(by_rules, Proposer())
    assert first == Tried(START, "", {"one": 0.0, "two": 0.0})
    assert [tried.why for tried in others] == ["adds rule-a", "adds rule-b", "adds rule-c"]


async def test_the_scores_are_those_of_their_case() -> None:
    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        return score(0.8 if case is ONE else 0.2)

    [start] = await learn(judge, Proposer())
    assert start.scores == {"one": 0.8, "two": 0.2}


async def test_the_proposer_gets_the_faults_of_the_text_by_case() -> None:
    proposer = Proposer()
    await learn(by_rules, proposer, rounds=1)
    faults = {name: (Fault(f"a finding of {name}", "nothing", ""),) for name in ("one", "two")}
    assert proposer.calls == [(START, faults)]


async def test_a_text_that_is_not_better_is_not_kept() -> None:
    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        return score(0.5)

    assert [tried.texts for tried in await learn(judge, Proposer())] == [START]


async def test_two_equal_texts_are_one_entry() -> None:
    values = iter(range(100))

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        return score(next(values) / 100)  # each review is better, so GEPA keeps each text

    answers = iter(["same", "start", "same"])

    class Repeating:
        async def propose(self, texts: object, faults: object) -> Proposal:
            return Proposal({"part.md": next(answers)}, "it is short")

    tried = await learn(judge, Repeating(), cases=[ONE])
    assert [(one.texts["part.md"], one.why) for one in tried] == [
        ("start", ""),
        ("same", "it is short"),
    ]


async def test_the_reason_is_that_of_the_try_that_was_kept() -> None:
    values = iter([0.5, 0.5, 0.1, 0.5, 0.9, 0.9])  # start; parent and new text; again; kept

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        return score(next(values))

    whys = iter(["the refused try", "the kept try"])

    class Repeating:
        async def propose(self, texts: object, faults: object) -> Proposal:
            return Proposal({"part.md": "same"}, next(whys))

    tried = await learn(judge, Repeating(), cases=[ONE], rounds=2)
    assert [one.why for one in tried] == ["", "the kept try"]


@pytest.mark.parametrize("rounds", [1, 3])
async def test_it_makes_at_most_the_given_rounds(rounds: int) -> None:
    proposer = Proposer()
    await learn(by_rules, proposer, rounds=rounds)
    assert len(proposer.calls) == rounds


async def test_each_round_is_told_before_its_first_review() -> None:
    told: list[str] = []

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        told.append("review")
        return await by_rules(case, texts)

    async def on_round(number: int) -> None:
        told.append(f"round {number}")

    proposer = cast(PromptProposer, Proposer(None, ProposalFailed("too long")))
    await PromptLearner(judge, proposer, [ONE], 3, on_round).learn(START)
    # the second round loses its try; the others test the new text and then keep it
    assert told == [
        "review",
        "round 1", "review", "review", "review",
        "round 2", "review",
        "round 3", "review", "review", "review",
    ]  # fmt: skip


async def test_an_error_of_the_round_ends_the_search() -> None:
    async def on_round(number: int) -> None:
        raise OSError("the database is gone")

    learner = PromptLearner(by_rules, cast(PromptProposer, Proposer()), [ONE], 3, on_round)
    with pytest.raises(OSError, match="the database is gone"):
        await learner.learn(START)
    assert threads() == []


async def test_a_usage_limit_stops_it() -> None:
    calls = 0

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise ReplayFailed("usage limit")
        return await by_rules(case, texts)

    with pytest.raises(ReplayFailed, match="usage limit"):
        await learn(judge, Proposer(), cases=[ONE])
    assert calls == 3
    assert threads() == []


async def test_a_failed_case_stops_the_others_and_waits_for_them() -> None:
    ended: list[str] = []

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        if case is ONE:
            raise ReplayFailed("no connection")
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)  # a scratch schema is dropped here
            ended.append(case.name)
        raise AssertionError

    with pytest.raises(ReplayFailed, match="no connection"):
        await learn(judge, Proposer())
    assert ended == ["two"]


async def test_the_cases_of_one_evaluation_run_at_the_same_time() -> None:
    both = asyncio.Barrier(2)

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        await both.wait()
        return await by_rules(case, texts)

    assert len(await learn(judge, Proposer(), rounds=1)) == 2


async def test_a_failed_proposal_is_only_a_lost_try() -> None:
    proposer = Proposer(ProposalFailed("too long"))
    tried = await learn(by_rules, proposer)
    assert tried[-1].texts == {"part.md": "start rule-a rule-b"}
    assert len(proposer.calls) == 3  # GEPA repeats a proposal that raises; a lost try is one call


async def test_the_log_of_a_lost_try_has_no_title_of_a_document(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, LEARNER_LOG)
    await learn(by_rules, Proposer(ProposalFailed("it has the title of a document: `Loans`")))
    assert "a proposal is lost" in caplog.text and "Loans" not in caplog.text


async def test_a_failure_of_the_proposers_engine_stops_it() -> None:
    proposer = Proposer(None, ReplayFailed("usage limit"))
    with pytest.raises(ReplayFailed, match="usage limit"):
        await learn(by_rules, proposer)
    assert len(proposer.calls) == 2


async def test_a_cancel_ends_the_thread() -> None:
    at_work: set[str] = set()
    both_wait = asyncio.Event()

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        at_work.add(case.name)
        if len(at_work) == 2:
            both_wait.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            at_work.remove(case.name)
        raise AssertionError

    before = asyncio.all_tasks()
    learning = asyncio.create_task(learn(judge, Proposer()))
    await both_wait.wait()
    learning.cancel()
    async with asyncio.timeout(2):
        with pytest.raises(asyncio.CancelledError):
            await learning
    assert at_work == set()
    assert threads() == []
    assert asyncio.all_tasks() == before


async def cancel_each_task_two_times() -> None:
    """As a shutdown does, the newest task first. The review protects its cleanup, as a replay."""
    at_work = asyncio.Event()

    async def cleanup() -> None:
        for _ in range(20):
            await asyncio.sleep(0)
        print("the review has ended")

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        at_work.set()
        try:
            await asyncio.Event().wait()
        finally:
            await to_its_end(cleanup())
        raise AssertionError

    learning = asyncio.create_task(PromptLearner(judge, cast(Any, None), [ONE], 1).learn(START))
    await at_work.wait()
    tasks = asyncio.all_tasks() - {cast(asyncio.Task[Any], asyncio.current_task())}
    newest_first = sorted(tasks, key=lambda t: int(t.get_name().split("-")[1]), reverse=True)
    for task in newest_first:
        task.cancel()
    for _ in range(5):
        await asyncio.sleep(0)
    learning.cancel()
    try:
        await learning
    except asyncio.CancelledError:
        print(f"cancelled, threads: {threads()}")


async def leave_it_at_work() -> None:
    """The end of the loop can cancel the review two times, in an order that changes."""
    at_work = asyncio.Event()

    async def cleanup() -> None:
        await asyncio.sleep(0)
        print("the review has ended")

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        at_work.set()
        try:
            await asyncio.Event().wait()
        finally:
            await to_its_end(cleanup())
        raise AssertionError

    learner = PromptLearner(judge, cast(Any, None), [ONE], 1)
    _left = asyncio.create_task(learner.learn(START))
    await at_work.wait()


@pytest.mark.parametrize(
    ("main", "printed"),
    [
        (cancel_each_task_two_times, "the review has ended\ncancelled, threads: []\n"),
        (leave_it_at_work, "the review has ended\n"),  # `asyncio.run` cancels it
    ],
)
def test_a_shutdown_does_not_hang(
    main: Callable[[], Coroutine[Any, Any, None]], printed: str
) -> None:
    """In a process of its own: a deadlock holds the event loop, so only a kill ends it."""
    name = main.__name__
    code = f"import asyncio, {__name__} as t; asyncio.run(t.{name}())"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parent,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, printed, "")


async def test_nothing_starts_after_a_cancel_between_two_evaluations() -> None:
    """The thread is held in GEPA's own code while the cancel arrives, then it goes on."""
    held, go_on = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    calls: list[str] = []

    class Hold(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            loop.call_soon_threadsafe(held.set)
            go_on.wait(10)

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        calls.append(case.name)
        return await by_rules(case, texts)

    log, hold = logging.getLogger(LEARNER_LOG), Hold()
    level = log.level
    log.addHandler(hold)
    log.setLevel(logging.DEBUG)
    try:
        learning = asyncio.create_task(learn(judge, Proposer()))
        await held.wait()
        learning.cancel()
        for _ in range(10):  # the cancel goes through the tasks; no time passes
            await asyncio.sleep(0)
        assert not learning.done()  # the thread still works
        go_on.set()
        with pytest.raises(asyncio.CancelledError):
            await learning
    finally:
        go_on.set()
        log.removeHandler(hold)
        log.setLevel(level)
    assert sorted(calls) == ["one", "two"]  # the start text only
    assert threads() == []


async def test_the_judge_and_the_proposer_have_the_context_of_the_caller() -> None:
    span: ContextVar[str] = ContextVar("span", default="none")
    seen: set[str] = set()

    async def judge(case: ReviewCase, texts: Mapping[str, str]) -> ReviewScore:
        seen.add(span.get())
        span.set(case.name)  # stays inside this review
        return await by_rules(case, texts)

    class Seeing(Proposer):
        async def propose(
            self, texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]
        ) -> Proposal:
            seen.add(span.get())
            return await super().propose(texts, faults)

    span.set("the improvement")
    await learn(judge, Seeing())
    assert seen == {"the improvement"}
    assert span.get() == "the improvement"


async def test_gepa_prints_nothing_and_writes_no_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG, logger=LEARNER_LOG)
    await learn(by_rules, Proposer())
    assert capfd.readouterr() == ("", "")
    assert list(tmp_path.iterdir()) == []
    gepas = [r for r in caplog.records if r.name == LEARNER_LOG]
    assert gepas and {r.levelno for r in gepas} == {logging.DEBUG}
