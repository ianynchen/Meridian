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
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import BUDGET_USED, Limits
from meridian.application.assistants.runner import DraftRunner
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
    runs = DraftRunner(service, load_declaration(), fake, paths, limits=limits)
    await runs.start_review(doc_id)
    await runs.wait_idle()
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
    runs = DraftRunner(service, load_declaration(), fake, limits=limits)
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
