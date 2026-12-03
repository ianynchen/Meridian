"""A low-level TDD run reads the sources (low-level TDD slice 2, Task 1; owner decision 6)."""

from typing import Any
from uuid import UUID

import pytest
import test_describe_runner
from test_describe_runner import reading, runner
from test_draft_runner import FakeEngine
from test_low_level_start import C1, ratified_tdd
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

SOURCES = "# The source repositories"  # the parent TDD above it has the section
EMPTY = turn({"suggestions": [], "review_items": []})
#: A low-level TDD review: the summary group is its one coherence group (design-review-loop §3).
SUMMARY_OK = {"group": "summary", "result": "ok", "note": "It agrees."}
REVIEW = turn(
    {"new_items": [], "replies": [], "answered": [], "judgements": [], "coherence": [SUMMARY_OK]}
)
LIMIT = (
    "The tool limit was reached before the agent read all the files it asked for. "
    "Run it again, or add the missing parts by hand."
)

sources = test_describe_runner.sources  # the fixture of two Git sources, shared


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def low(service: AuthoringService, store: MeridianStore) -> UUID:
    _, tdd_id = await ratified_tdd(service, store)
    return (await service.start_child(tdd_id, operator(), C1)).id


async def test_a_low_level_revise_run_reads_the_sources(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await low(service, meridian_store)
    fake = FakeEngine([EMPTY])
    runs = runner(service, fake, sources)

    run = await runs.start_revise(doc_id, "Tidy it.")
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, _, _, session),) = fake.sessions
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    assert f"app@{sources['app'][1]}" in session.prompts[0]
    assert SOURCES in session.prompts[0]
    assert "Current Architecture" not in session.prompts[0].split(SOURCES)[1]


async def test_a_low_level_review_run_reads_the_sources(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await low(service, meridian_store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([turn({"questions": []}), REVIEW])  # the builder pass first (§5)
    runs = runner(service, fake, sources)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    assert {r.verb: r.state for r in await service.runs_for(doc_id)} == {
        "builder": "succeeded",
        "review": "succeeded",
    }
    (_, _, _, builder), (_, _, _, session) = fake.sessions
    assert [t.name for t in builder.tools] == ["list_files", "read_file", "search", "read_items"]
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    assert SOURCES in session.prompts[0]
    assert "Current Architecture" not in session.prompts[0].split(SOURCES)[1]


async def test_a_low_level_run_without_sources_names_no_current_architecture(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    fake = FakeEngine([EMPTY])
    runs = DraftRunner(service, load_declaration(), fake)

    await runs.start_revise(doc_id, "Tidy it.")
    await runs.wait_idle()

    ((_, _, _, session),) = fake.sessions
    assert [t.name for t in session.tools] == ["read_items"]  # every design-stream run
    assert "you cannot read the code" in " ".join(session.prompts[0].split())
    assert "Current Architecture" not in session.prompts[0].split(SOURCES)[1]


async def test_the_tool_limit_on_a_low_level_tdd_lands_on_open_questions(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await low(service, meridian_store)
    fake = FakeEngine([reading("app.py", EMPTY, limit=True)])
    runs = runner(service, fake, sources)

    run = await runs.start_revise(doc_id, "Tidy it.")
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    [thread] = await service.threads(doc_id)
    assert (thread.kind, thread.class_, thread.severity) == ("finding", "missing", "advisory")
    header = (await meridian_store.latest_revision(doc_id)).content["section_headers"]  # type: ignore[union-attr]
    assert thread.block_id == header["open-questions"]
    [message] = await service.thread_messages(doc_id)
    assert message.body == LIMIT


async def test_a_low_level_prompt_labels_the_prd_the_grandparent(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    fake = FakeEngine([EMPTY])
    runs = DraftRunner(service, load_declaration(), fake)

    await runs.start_revise(doc_id, "Tidy it.")
    await runs.wait_idle()

    ((_, _, _, session),) = fake.sessions
    prompt = session.prompts[0]
    assert "## The FRD, the parent's parent" in prompt
    assert "## The PRD, the parent's grandparent" in prompt
    assert prompt.index("the parent's parent") < prompt.index("the parent's grandparent")
