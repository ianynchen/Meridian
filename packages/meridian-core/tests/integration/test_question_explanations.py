"""The questions of a revise run or a design round get the explain session too (readable-items
§3.8, MERIDIAN-101): after the run stores them, each question that the run raised on its own
document gets the four parts; the list "The agent's calls" does not."""

from typing import Any
from uuid import UUID

import pytest
from test_design_runner import CALLS, QUESTION, ask, tdd_with_choice
from test_draft_runner import FakeEngine
from test_explain_pass import explained, explanations, part
from test_revise_runner import NOTE, output, problem_block, saved_prd, turn, unknown_block
from test_routing import cited

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def revised(
    service: AuthoringService, *script: Any, on: bool = True
) -> tuple[UUID, FakeEngine, Any]:
    """A revise run of a PRD that raises the question "Which clerks?", then plays `script`."""
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(output(block)), *script])
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(explain_pass=on))
    run = await runs.start_revise(doc_id, NOTE)
    await runs.wait_idle()
    return doc_id, fake, await service.get_run(run.id)


async def test_a_question_of_a_revise_run_is_explained(service: AuthoringService):
    doc_id, fake, run = await revised(service, explained(part(1)))

    assert run.state == "succeeded"
    assert fake.verbs == ["revise", "explain"]
    prompt = fake.sessions[1][3].prompts[0]
    assert '"kind": "question"' in prompt and "Which clerks?" in prompt
    assert run.usage["explain"]["state"] == "ok" and run.usage["explain"]["explained"] == 1
    found = await explanations(service, doc_id)
    assert found["Which clerks?"] == {k: v for k, v in part(1).items() if k != "n"}
    assert sum(e is not None for e in found.values()) == 1  # an older item: not this run's


async def test_with_the_switch_off_a_revise_run_opens_no_explain_session(
    service: AuthoringService,
):
    doc_id, fake, run = await revised(service, on=False)

    assert run.state == "succeeded"
    assert fake.verbs == ["revise"]
    assert "explain" not in run.usage
    assert (await explanations(service, doc_id))["Which clerks?"] is None


async def test_a_failed_explain_session_keeps_the_run_and_its_question(
    service: AuthoringService,
):
    doc_id, _, run = await revised(service, turn(None), turn(None))

    assert run.state == "succeeded"
    assert run.usage["explain"]["state"] == "failed"
    assert (await explanations(service, doc_id))["Which clerks?"] is None


async def test_a_refused_attempt_with_a_question_leaves_no_explain_mark(
    service: AuthoringService,
):
    """Attempt 1 asks and is refused; attempt 2 asks nothing: the page must not wait."""
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(unknown_block(block)), turn(output(block, review_items=[]))])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(explain_pass=True)
    )
    run = await runs.start_revise(doc_id, NOTE)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert fake.verbs == ["revise"]
    assert "explain" not in done.usage


async def test_a_question_on_an_operation_is_explained(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The store writes the operation's name in the note; the match uses that note."""
    tdd_id, _ = await cited(service, meridian_store)
    ask_op = {"kind": "question", "rating": "blocking", "section": "contracts",
              "item": "CON-ACME-01.read_orders", "note": "Page size?", "class": None}  # fmt: skip
    fake = FakeEngine([turn({"suggestions": [], "review_items": [ask_op]}), explained(part(1))])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(explain_pass=True)
    )
    run = await runs.start_revise(tdd_id, NOTE)
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    assert fake.verbs == ["revise", "explain"]
    found = await explanations(service, tdd_id)
    assert found["Operation read_orders:"] == {k: v for k, v in part(1).items() if k != "n"}


async def designed(
    service: AuthoringService, store: MeridianStore, *script: Any
) -> tuple[UUID, FakeEngine, Any]:
    tdd_id = await tdd_with_choice(service, store)
    fake = FakeEngine(list(script))
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(explain_pass=True)
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    return tdd_id, fake, await service.get_run(run.id)


async def test_a_question_of_a_design_round_is_explained(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, fake, run = await designed(service, meridian_store, ask(QUESTION), explained(part(1)))

    assert run.state == "succeeded"
    assert fake.verbs == ["design", "explain"]
    found = await explanations(service, tdd_id)
    assert found["Q?"] == {k: v for k, v in part(1).items() if k != "n"}


async def test_the_list_of_the_agents_calls_is_not_explained(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, fake, run = await designed(service, meridian_store, ask(CALLS))

    assert run.state == "succeeded"
    assert fake.verbs == ["design"]
    assert "explain" not in run.usage
    assert list((await explanations(service, tdd_id)).values()) == [None]
