"""The starts of an appraisal (MERIDIAN-256), with the real runner on the real store: the next
review, the review of a fix loop and a start of Meridian. The engine is a fake."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
import logging
from contextvars import Context
from typing import Any
from uuid import UUID

import pytest
from test_appraisal import Answering, finding, kinds
from test_appraisal import review as reviewed
from test_draft_runner import FakeEngine
from test_low_level_state import Design, design, service  # noqa: F401 (fixtures)
from test_plan_fix_loop import LAYER, NO_QUESTION, answers, fix, written
from test_review_runner import review
from test_revise_runner import turn
from test_run_traces import recorded
from test_store_ratify import revision_one
from test_tdd_ratify import chain

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.run_scope import run_scope
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import RunInProgress
from meridian.application.request_cache import request_cache


class Judge(Answering):
    """An `Answering` whose sessions wait at `gate`, and that counts the open ones."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.opened = asyncio.Event()
        self.open = self.most = 0

    async def open_session(self, **given: Any) -> Any:
        self.open += 1
        self.most = max(self.most, self.open)
        self.opened.set()
        await self.gate.wait()
        self.open -= 1
        return await super().open_session(**given)


class WithJudge:
    """`fake` for the runs, `judge` for the appraisals."""

    def __init__(self, fake: FakeEngine, judge: Judge) -> None:
        self.fake, self.judge = fake, judge

    async def open_session(self, **given: Any) -> Any:
        engine: Any = self.judge if given["verb"] == "appraise" else self.fake
        return await engine.open_session(**given)

    def capabilities(self, verb: str) -> Any:
        return self.fake.capabilities(verb)


def appraising(
    service: AuthoringService, store: MeridianStore, *script: Any, **settings: Any
) -> tuple[Judge, RunCoordinator]:
    """A coordinator on a real runner whose runs play `script`."""
    judge = Judge()
    engine = recorded(WithJudge(FakeEngine(list(script)), judge), store)
    runs = DraftRunner(
        service, load_declaration(), engine,
        settings=RunnerSettings(**settings), appraisals=store,
    )  # fmt: skip
    return judge, RunCoordinator(runs)


async def round_of(store: MeridianStore, document_id: UUID) -> list[UUID | None]:
    """The runs of the judged rounds; no session of an appraisal counts as one of a run."""
    rows = await store.appraisals([document_id])
    sessions = await store.sessions_by_id([r.session_id for r in rows])
    assert {(s.verb, s.run_id) for s in sessions.values()} <= {("appraise", None)}
    return [r.run_id for r in rows if r.view == "round"]


async def test_the_next_review_starts_an_appraisal(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    first = await reviewed(service, meridian_store, doc_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store, turn(review()))
    await service.request_review(doc_id, operator())
    with request_cache():  # as in a request
        run = await asyncio.wait_for(chains.start_review(doc_id), 10)
    assert run.state == "running"
    await asyncio.wait_for(judge.opened.wait(), 10)
    assert await meridian_store.appraisals([doc_id]) == []
    judge.gate.set()
    await chains.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert kinds(await meridian_store.appraisals([doc_id])) == ["raised", "round"]
    assert await round_of(meridian_store, doc_id) == [first.id]  # not the review that ran


async def test_a_refused_review_starts_no_appraisal(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    first = await reviewed(service, meridian_store, doc_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store)
    await service.request_review(doc_id, operator())
    await service.start_run(doc_id, "review", first.base_revision_id)
    judge.gate.set()
    with pytest.raises(RunInProgress):
        await chains.start_review(doc_id)
    await chains.wait_idle()
    assert not judge.opened.is_set()


async def test_the_review_of_a_fix_loop_starts_an_appraisal(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    """At the start of the next review, so that review itself is not judged yet."""
    plan_id = await written(service, design)
    at_review = asyncio.Event()

    async def next_review(session: Any) -> Any:
        await asyncio.wait_for(judge.opened.wait(), 10)
        at_review.set()
        return await answers(service, plan_id)(session)

    judge, chains = appraising(
        service, meridian_store, NO_QUESTION, turn(review(new_items=[LAYER])),
        fix(service, plan_id), next_review,
    )  # fmt: skip
    await chains.start_review(plan_id)
    await asyncio.wait_for(at_review.wait(), 20)
    judge.gate.set()
    await chains.wait_idle()
    last, fixed, first = (await service.runs_for(plan_id))[:3]
    assert [r.verb for r in (first, fixed, last)] == ["review", "plan-fix", "review"]
    assert last.state == "succeeded"
    assert await round_of(meridian_store, plan_id) == [first.id]


async def test_a_fix_loop_whose_review_cannot_start_starts_no_appraisal(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    first = await reviewed(service, meridian_store, doc_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store)
    await service.start_run(doc_id, "review", first.base_revision_id)
    judge.gate.set()
    assert await chains._review_step(doc_id) is None
    await chains.wait_idle()
    assert not judge.opened.is_set()


async def test_an_appraisal_started_inside_a_run_is_not_a_session_of_the_run(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    first = await reviewed(service, meridian_store, doc_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store)
    judge.gate.set()
    async with run_scope(service, "document", first.id, doc_id, "run: review", step="review"):
        chains.appraise(doc_id)
        await chains.wait_idle()
    assert await round_of(meridian_store, doc_id) == [first.id]


async def test_an_appraisal_started_in_a_request_reads_fresh_data(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await revision_one(service)
    judge, chains = appraising(service, meridian_store)
    judge.gate.set()
    with request_cache():
        assert await service.runs_for(doc_id) == []
        # another request stores a review: this one's cache does not see it
        other = reviewed(service, meridian_store, doc_id, [finding("Who?")])
        run = await asyncio.create_task(other, context=Context())
        assert await service.runs_for(doc_id) == []
        chains.appraise(doc_id)
        await chains.wait_idle()
    assert await round_of(meridian_store, doc_id) == [run.id]


async def test_a_start_takes_the_ratified_documents_that_have_items_left(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """One document after the other; a draft waits for its next review."""
    prd_id, frd_id, tdd_id = await chain(service, meridian_store)
    left = {(await reviewed(service, meridian_store, d)).id: d for d in (prd_id, frd_id)}
    await reviewed(service, meridian_store, tdd_id)
    judge, chains = appraising(service, meridian_store)
    chains.appraise_left()
    await asyncio.wait_for(judge.opened.wait(), 10)
    judge.gate.set()
    await chains.wait_idle()
    rows = await meridian_store.appraisals([prd_id, frd_id, tdd_id])
    assert {r.run_id: r.document_id for r in rows} == left
    assert (len(judge.prompts), judge.most) == (2, 1)
    chains.appraise_left()
    await chains.wait_idle()
    assert len(judge.prompts) == 2  # nothing is left


async def test_with_the_switch_off_no_session_opens(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, _, _ = await chain(service, meridian_store)
    await reviewed(service, meridian_store, prd_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store, turn(review()), appraisal=False)
    judge.gate.set()
    chains.appraise(prd_id)
    chains.appraise_left()
    await service.request_review(prd_id, operator())
    await chains.start_review(prd_id)
    await chains.wait_idle()
    assert not judge.opened.is_set()


async def test_two_starts_close_together_judge_an_item_once(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, _, _ = await chain(service, meridian_store)
    await reviewed(service, meridian_store, prd_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store)
    chains.appraise(prd_id)
    chains.appraise(prd_id)
    chains.appraise_left()
    await asyncio.wait_for(judge.opened.wait(), 10)
    judge.gate.set()
    await chains.wait_idle()
    assert len(judge.prompts) == 1
    assert kinds(await meridian_store.appraisals([prd_id])) == ["raised", "round"]


async def test_a_stop_cancels_an_appraisal_and_nothing_is_saved_in_part(
    service: AuthoringService,
    meridian_store: MeridianStore,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The session closes, with its row, before the engine closes; a run is not cancelled."""
    doc_id = await revision_one(service)
    await reviewed(service, meridian_store, doc_id, [finding("Who?")])
    judge, chains = appraising(service, meridian_store)
    judge.gate.set()
    turning = asyncio.Event()
    closed: list[bool] = []

    async def turn_(_self: Any, _prompt: str) -> Any:
        turning.set()
        await asyncio.Event().wait()

    async def close(_self: Any) -> None:
        await asyncio.sleep(0.01)
        closed.append(True)

    monkeypatch.setattr(Answering._Session, "turn", turn_)
    monkeypatch.setattr(Answering._Session, "close", close)
    release = asyncio.Event()
    chain_ended: list[bool] = []

    async def work() -> None:
        await release.wait()
        chain_ended.append(True)

    chains.schedule(work(), chains.runner)  # type: ignore[arg-type]
    chains.appraise(doc_id)
    chains.appraise(doc_id)  # this one waits for the first
    await asyncio.wait_for(turning.wait(), 10)
    with caplog.at_level(logging.WARNING):
        await asyncio.wait_for(chains.stop_appraisals(), 5)
        assert closed == [True] and chain_ended == []
        release.set()
        await chains.wait_idle()
    assert chain_ended == [True]
    assert await meridian_store.appraisals([doc_id]) == []
    assert caplog.records == []
