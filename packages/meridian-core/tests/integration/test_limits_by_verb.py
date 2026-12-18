"""The size limits of a run are the limits of its own verb (MERIDIAN-25, third part).

Intent (owner design, 2026-11-26): the owner sets `prompt_chars` and `read_chars` for each
agent type. So a reviewer can have a small read budget while a researcher has a large one.
Before, one value was for all runs. Each test goes through a real run with the scripted
engine: the limit of another verb must not act on this run."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any

import pytest
from test_answer_slice import EMPTY, answered
from test_answer_slice import reading as reading_items
from test_describe_runner import TOOL_LIMIT, reading, sources, tdd  # noqa: F401 (fixtures)
from test_draft_runner import FakeEngine
from test_revise_runner import output, problem_block, saved_prd, turn, unknown_block

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import BUDGET_USED, Limits, ToolLimits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


REVIEW = {"new_items": [], "replies": [], "answered": [], "judgements": []}


async def review_messages(
    service: AuthoringService,
    store: MeridianStore,
    sources: dict[str, Any],
    limits: dict[str, Limits],
) -> list[str]:
    """The item texts after a review that reads one source file, under `limits`."""
    doc_id = await tdd(service, store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([reading("app.py", turn(REVIEW))])
    paths = {name: path for name, (path, _) in sources.items()}
    runs = DraftRunner(
        service, load_declaration(), fake, paths, settings=RunnerSettings(limits=limits)
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    return [m.body for m in await service.thread_messages(doc_id)]


async def test_a_review_reads_with_the_read_budget_of_the_review_verb(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    small = {"review": Limits(read_chars=5)}
    assert await review_messages(service, meridian_store, sources, small) == [TOOL_LIMIT]


async def test_the_read_budget_of_another_verb_does_not_limit_a_review(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    other = {"revise": Limits(read_chars=5), "describe": Limits(read_chars=5)}
    assert await review_messages(service, meridian_store, sources, other) == []


async def answer_reads(
    service: AuthoringService, store: MeridianStore, limits: dict[str, Limits]
) -> list[str]:
    """What `read_items` gave an answer run for one block, under `limits`."""
    _, item_id, blocks = await answered(service, store)
    out: list[str] = []
    fake = FakeEngine([reading_items([max(blocks)], EMPTY, out)])
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(limits=limits))
    await runs.start_answer(item_id)
    await runs.wait_idle()
    return out


async def test_an_answer_run_reads_with_the_read_budget_of_the_revise_verb(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    assert await answer_reads(service, meridian_store, {"revise": Limits(read_chars=10)}) == [
        BUDGET_USED
    ]


async def test_the_read_budget_of_review_does_not_limit_an_answer_run(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    [given] = await answer_reads(service, meridian_store, {"review": Limits(read_chars=10)})
    assert given != BUDGET_USED


# Intent: a run that needs a tool that the owner did not allow for its verb refuses, with a
# reason that names the tool. It must not review the document without its reads.
async def test_a_review_refuses_when_a_tool_that_it_needs_is_not_allowed(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
) -> None:
    doc_id = await tdd(service, meridian_store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([reading("app.py", turn(REVIEW))])
    paths = {name: path for name, (path, _) in sources.items()}
    limits = {"review": Limits(allowed_tools=frozenset({"read_items"}))}
    runs = DraftRunner(
        service, load_declaration(), fake, paths, settings=RunnerSettings(limits=limits)
    )
    chains = RunCoordinator(runs)
    run = await chains.start_review(doc_id)
    await chains.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert "review needs the tool" in (done.reason or "")
    assert fake.sessions == []  # no session opened: no model call was made


async def test_the_limit_of_one_tool_acts_in_a_real_run(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    limits = {"revise": Limits(tool_limits={"read_items": ToolLimits(max_calls=0)})}
    assert await answer_reads(service, meridian_store, limits) == [
        "the limit of 0 calls of read_items is reached; use what you have"
    ]


# Intent (owner design): the token caps are soft: code checks them after each turn. A turn
# that passes a cap is kept when its output is good. But no more turn is sent after it: a
# repair turn would use more tokens, so the run stops and says why.
async def test_a_run_over_its_token_cap_sends_no_repair_turn(service: AuthoringService) -> None:
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine(
        [turn(unknown_block(block), {"output_tokens": 50}), turn(output(block))]  # 50 > 40
    )
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(limits={"revise": Limits(output_tokens=40)}),
    )
    run = await runs.start_revise(doc_id, "Say who loses orders.")
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("failed", 1)
    assert "token cap" in (done.reason or "") and "50 output tokens" in (done.reason or "")
    assert len(fake.sessions[0][3].prompts) == 1  # no repair turn was sent


async def test_a_good_turn_that_passes_the_cap_is_kept(service: AuthoringService) -> None:
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(output(block), {"input_tokens": 900})])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(limits={"revise": Limits(input_tokens=100)}),
    )
    run = await runs.start_revise(doc_id, "Say who loses orders.")
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_the_token_cap_of_another_verb_does_not_stop_a_run(
    service: AuthoringService,
) -> None:
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(unknown_block(block), {"output_tokens": 50}), turn(output(block))])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(limits={"review": Limits(output_tokens=40)}),
    )
    run = await runs.start_revise(doc_id, "Say who loses orders.")
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
