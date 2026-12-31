"""The owner's answer "Change it" on a surprising example (MERIDIAN-295, part 5): the answer run
writes the new rule and its case as a criterion, or it gives a finding."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from test_answer_slice import run_answer
from test_draft_runner import FakeEngine
from test_example_answers import (  # noqa: F401 (fixtures)
    FEE,
    LEND,
    OUT_OF_DATE,
    Case,
    case,
    criterion,
    service,
)
from test_revise_runner import turn

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store.projects import ProjectTable
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import NewThread
from meridian.application.projects.service import ProjectsService
from meridian.application.projects.system import ProjectSystems

NO_CRITERION = (
    "The answer changes the rule, and no acceptance criterion has the case with its new result."
    " Add it, or change the one that has it."
)
UNCLEAR = {
    "kind": "finding", "rating": "advisory", "section": "functional-requirements", "item": FEE,
    "note": "The reply does not say which branches have a grace period.", "class": "ambiguous",
}  # fmt: skip


def suggests(*changes: dict[str, object]) -> EngineTurn:
    suggestion = {"reason": "Per the answer.", "changes": list(changes)}
    return turn({"suggestions": [suggestion], "review_items": []})


async def replied(case: Case, body: str = "Add a grace period of one hour.") -> UUID:
    """An example on the fee that the owner answered with `body`."""
    thread_id = await case.example()
    await case.service.reply(thread_id, body, operator())
    return thread_id


async def rewritten(case: Case, criterion_id: str) -> dict[str, object]:
    """The change that writes the new result into criterion `criterion_id`."""
    now = await case.item("acceptance-criteria", criterion_id)
    new: dict[str, Any] = criterion(str(now["requirement"]), "the fee is zero")
    new["item"] |= {"label": criterion_id}
    return new | {"action": "replace", "block_id": now["block_id"]}


async def waiting(case: Case) -> list[Any]:
    return [s for s in await case.service.suggestions(case.frd) if s.row.state == "waiting"]


async def test_a_new_rule_with_no_criterion_goes_back_for_repair(case: Case) -> None:
    thread_id = await replied(case)
    statement, added = await case.new_rule()

    fake, run_id = await run_answer(
        case.service, thread_id, suggests(statement), suggests(statement, added)
    )

    run = await case.service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 2)
    first, repair = fake.sessions[0][3].prompts
    assert NO_CRITERION not in first and NO_CRITERION in repair
    [suggestion] = await waiting(case)
    assert [c["section"] for c in suggestion.row.changes] == [
        "functional-requirements", "acceptance-criteria",
    ]  # fmt: skip


async def test_a_criterion_of_another_requirement_goes_back_for_repair(case: Case) -> None:
    thread_id = await replied(case)
    statement, added = await case.new_rule()
    other = criterion(LEND, "the fee is zero")

    fake, _ = await run_answer(
        case.service, thread_id, suggests(statement, other), suggests(statement, added)
    )

    assert NO_CRITERION in fake.sessions[0][3].prompts[1]


async def test_a_deleted_criterion_goes_back_and_a_changed_one_passes(case: Case) -> None:
    thread_id = await replied(case)
    statement, _ = await case.new_rule()
    changed = await rewritten(case, "AC-ACME-001.1")
    deleted = changed | {"action": "delete", "item": None}

    fake, run_id = await run_answer(
        case.service, thread_id, suggests(statement, deleted), suggests(statement, changed)
    )

    assert NO_CRITERION in fake.sessions[0][3].prompts[1]
    run = await case.service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 2)


async def test_an_unclear_answer_gives_a_finding_and_the_owner_answers_again(case: Case) -> None:
    thread_id = await replied(case, "It depends on the branch.")
    finding = turn({"suggestions": [], "review_items": [UNCLEAR]})

    _, run_id = await run_answer(case.service, thread_id, finding)

    run = await case.service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 1)
    assert await waiting(case) == []
    assert (await case.thread(thread_id)).state == "open"
    raised = [t for t in await case.service.threads(case.frd) if t.class_ == "ambiguous"]
    assert [t.state for t in raised] == ["open"]

    await case.service.reply(thread_id, "One free hour in each branch.", operator())
    _, second = await run_answer(case.service, thread_id, suggests(*await case.new_rule()))
    run = await case.service.get_run(second)
    assert (run.state, run.attempts, run.item_id) == ("succeeded", 1, thread_id)
    assert len(await waiting(case)) == 1


async def test_an_answer_on_another_item_needs_no_criterion(case: Case) -> None:
    block = str((await case.item("functional-requirements", FEE))["block_id"])
    [item] = await case.store.insert_threads(
        [NewThread(uuid4(), case.frd, block, "finding", "blocking", "weak")]
    )
    await case.service.reply(item.id, "One hour is free.", operator())
    statement, _ = await case.new_rule()

    _, run_id = await run_answer(case.service, item.id, suggests(statement))

    run = await case.service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 1)


async def test_an_example_that_is_out_of_date_starts_no_run(case: Case) -> None:
    thread_id = await replied(case)
    fix = await case.suggest([criterion(FEE, "one hour is free")], None)
    await case.service.accept_suggestion(fix, operator())
    before = await case.service.runs_for(case.frd)
    messages = await case.service.thread_messages(case.frd)

    with pytest.raises(ValueError, match=OUT_OF_DATE):
        await run_answer(case.service, thread_id)

    assert await case.service.runs_for(case.frd) == before
    assert await case.service.thread_messages(case.frd) == messages
    assert (await case.thread(thread_id)).state == "open"


async def test_reply_run_and_accept_through_the_routes(case: Case) -> None:
    thread_id = await case.example()
    fake = FakeEngine([suggests(*await case.new_rule())])
    declaration, store = load_declaration(), case.store
    chains = RunCoordinator(DraftRunner(case.service, declaration, fake))
    table, reads = ProjectTable(store), DocumentReads(store)
    systems = ProjectSystems(table, reads, store)
    deps = AppDeps(
        service=case.service, coordinator=chains, declaration=declaration, operator=operator(),
        portal_origin="http://localhost:3000",
        queue=WorkQueueService(case.service, store, declaration),
        projects=ProjectsService(table, reads, store, systems, None),  # type: ignore[arg-type]
    )  # fmt: skip
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        reply = {"body": "Add a grace period of one hour."}
        replied = await client.post(f"/items/{thread_id}/reply", json=reply)
        started = await client.post(f"/items/{thread_id}/suggest")
        await chains.wait_idle()
        [suggestion] = await waiting(case)
        accepted = await client.post(f"/suggestions/{suggestion.row.id}/accept")

    assert (replied.status_code, started.status_code) == (204, 202)
    assert accepted.is_success, accepted.text
    rule = await case.item("functional-requirements", FEE)
    assert rule["statement"] == "A late book has one free hour."
    added = await case.item("acceptance-criteria", "AC-ACME-001.3")
    assert (added["requirement"], added["criterion"]["then"]) == (FEE, "the fee is zero")
    assert await case.state(thread_id) == ("answered", f"Changed in revision {await case.seq()}")
