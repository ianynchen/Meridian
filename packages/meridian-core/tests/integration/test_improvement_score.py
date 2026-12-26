"""The score of a real replay (MERIDIAN-259): the review, the appraiser and the match, each with a
scripted session."""

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from test_draft_runner import FakeSession, nothing
from test_improvement_replay import FINDING, TEXTS, WRONG, Engine, attempts, case, dsn
from test_improvement_replay import replay as replay_of
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.replay import ReplayFailed, ReviewReplay
from meridian.application.improvement.score import Fault, ReviewScore, ReviewScorer

ON_PARENT = {**FINDING, "section": "features", "parent_item": "GOAL-PRI-002",
             "note": "The goal has no cheap measure."}  # fmt: skip


def judged(*items: dict[str, Any], not_asked: tuple[str, ...] = ()) -> EngineTurn:
    """The appraiser's answer: an entry for each item, `good` when it says nothing else."""
    entry = {"topic": "T.", "reason": "R.", "quote": "", "need": "decision", "document": "prd",
             "form": "good", "sure": True}  # fmt: skip
    asked = [{"question": q, "why": "W.", "quote": "Clerks", "items": []} for q in not_asked]
    return turn({
        "items": [{"n": n, **entry, **over} for n, over in enumerate(items, 1)],
        "not_asked": asked, "later_text": [],
    })  # fmt: skip


def matched(*defects: list[str]) -> EngineTurn:
    return turn({"findings": [{"n": n, "reason": "R.", "defects": d} for n, d in enumerate(defects, 1)]})  # fmt: skip


def costs(done: EngineTurn, usd: float) -> EngineTurn:
    return replace(done, cost_usd=usd)


@pytest.fixture(autouse=True)
def database(meridian_store: MeridianStore) -> None:
    """Each test needs the test database, or it skips."""


async def scored(
    engine: Engine, of: ReviewCase | None = None, settings: RunnerSettings | None = None
) -> ReviewScore:
    of, settings = of or case(), settings or RunnerSettings()
    async with replay_of(engine, settings).run(of, TEXTS) as done:
        return await ReviewScorer(load_declaration(), settings, engine.on).score(of, done)


async def test_the_score_of_a_review_has_its_faults_and_all_its_costs():
    second = {**FINDING, "section": "goals", "item": "GOAL-ACME-004", "note": "Clerks want blue."}
    engine = Engine([
        costs(turn(review(new_items=[FINDING, second])), 0.25),
        costs(judged({}, {"need": "nothing", "reason": "It is no problem."}, not_asked=("Who?",)), 0.5),
        costs(matched(["D1", "D3"], []), 0.125),
    ])  # fmt: skip
    score = await scored(engine)
    assert engine.verbs == ["review", "appraise", "match-defects"]
    assert (score.items, score.useful, score.bad, score.not_asked) == (2, 1, 1, 1)
    assert score.defects_found == {"D1", "D3"}
    assert score.value == pytest.approx(2 / (2 + 1 + 1 + 3))
    assert score.cost_usd == pytest.approx(0.875)
    defects = case().defects
    first, *others = score.faults
    assert (first.fault, first.reason) == ("nothing", "It is no problem.")
    for part in ("Clerks want blue.", "GOAL-ACME-004 of the prd", "success_metric:"):
        assert part in first.note
    assert others == [
        Fault("Who?", "not-asked", "W."),
        *(Fault(defects[d], "defect-not-found", "") for d in ("D2", "D4", "D5")),
    ]


async def test_no_known_cost_is_none():
    engine = Engine([turn(review(new_items=[FINDING])), judged({}), matched([])])
    assert (await scored(engine)).cost_usd is None


async def test_a_refused_answer_scores_zero_and_says_why():
    engine = Engine([costs(turn(WRONG), 0.25), costs(turn(WRONG), 0.25)])
    score = await scored(engine, settings=attempts(2))
    assert engine.verbs == ["review"]  # no judge and no match
    assert (score.value, score.items, score.defects_found) == (0.0, 0, frozenset())
    assert score.cost_usd == pytest.approx(0.5)
    [fault] = score.faults
    assert fault.fault == "refused" and "holds no items" in fault.note


async def test_a_finding_on_the_parent_counts():
    frd = case("import-frd")
    prd_text = next(
        goal["success_metric"]
        for goal in frd.documents[0].content["structured"]["goals"]  # type: ignore[index]
        if goal["id"] == "GOAL-PRI-002"
    )
    engine = Engine([
        turn(review(new_items=[{**ON_PARENT, "quote": prd_text}])), judged({}), matched(["D3"]),
    ])  # fmt: skip
    score = await scored(engine, frd)
    assert (score.items, score.useful) == (1, 1)
    assert '"raised_on": "prd"' in engine.sessions[1][3].prompts[0]
    assert score.defects_found == {"D3"}
    [prompt] = engine.sessions[2][3].prompts
    for text in (ON_PARENT["note"], '"document": "prd"', '"item": "GOAL-PRI-002"', prd_text):
        assert text in prompt


async def test_a_case_with_no_defects_and_no_findings_needs_no_match():
    engine = Engine([turn(review()), judged()])
    score = await scored(engine, replace(case(), defects={}))
    assert engine.verbs == ["review", "appraise"]
    assert (score.value, score.faults) == (1.0, ())


async def test_an_appraiser_that_fails_two_times_gives_no_score():
    # one judgement of the appraiser has two turns
    engine = Engine([turn(review(new_items=[FINDING])), *[nothing("usage limit reached")] * 4])
    with pytest.raises(ReplayFailed, match="usage limit reached"):
        await scored(engine)
    assert engine.verbs == ["review", "appraise", "appraise"]


async def test_one_failure_of_each_judge_is_repeated_and_its_cost_counts():
    engine = Engine([
        turn(review(new_items=[FINDING])),
        costs(nothing(), 0.25), costs(nothing(), 0.25), costs(judged({}), 0.25),
        costs(nothing(), 0.25), costs(matched(["D1"]), 0.25),
    ])  # fmt: skip
    score = await scored(engine)
    assert engine.verbs == ["review", "appraise", "appraise", "match-defects", "match-defects"]
    assert (score.useful, score.defects_found) == (1, {"D1"})
    assert score.cost_usd == pytest.approx(1.25)


async def test_a_match_that_fails_two_times_gives_no_score():
    engine = Engine([
        turn(review(new_items=[FINDING])), judged({}), *[nothing("usage limit reached")] * 2,
    ])  # fmt: skip
    with pytest.raises(ReplayFailed, match="usage limit reached"):
        await scored(engine)
    assert all(session.closed for *_, session in engine.sessions)


async def test_the_match_has_a_time_limit():
    async def never(_: FakeSession) -> object:
        return await asyncio.Event().wait()

    settings = RunnerSettings(limits={"match-defects": Limits(time_cap_seconds=0.05)})
    engine = Engine([turn(review(new_items=[FINDING])), judged({}), never, never])
    with pytest.raises(ReplayFailed, match="longer than 0.05 s"):
        await scored(engine, settings=settings)
    assert all(session.closed for *_, session in engine.sessions)


async def test_there_is_exactly_one_full_round():
    """A review with no recorded session has no round to judge: that is no perfect review."""
    engine = Engine([turn(review())])
    not_recorded = ReviewReplay(
        ScratchSchemas(dsn()), lambda _: engine, load_declaration(), RunnerSettings()
    )
    scorer = ReviewScorer(load_declaration(), RunnerSettings(), engine.on)
    with pytest.raises(AssertionError, match="one full review"):
        async with not_recorded.run(case(), TEXTS) as done:
            await scorer.score(case(), done)


async def test_the_appraiser_does_not_get_the_text_under_test():
    engine = Engine([turn(review(new_items=[FINDING])), judged({}), matched([])])
    await scored(engine)
    _, *judges = engine.sessions
    assert "blue bicycle" in engine.sessions[0][1]
    for _, system, _, session in judges:
        assert "blue bicycle" not in system + "".join(session.prompts)
