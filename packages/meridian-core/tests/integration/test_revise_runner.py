"""The revise run against the real scratch store, with the scripted fake engine (journey
§2: the repair loop, the run records and the lock; §3: the revise row and full context)."""

import json
from typing import Any
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb
from test_draft_runner import FakeEngine, payload, prompts_used, tokens

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import check_document, load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem

NO_CHANGE = (
    "No change: this answer run found nothing to change for the reply. If the document"
    " already says it, accept the item. Otherwise reply again with the change spelled out."
)
NOTE = "Say who loses orders — and cost: $5 {per} order."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def runner(service: AuthoringService, fake: FakeEngine) -> DraftRunner:
    return DraftRunner(service, load_declaration(), fake)


async def saved_prd(service: AuthoringService) -> UUID:
    """A PRD with one saved revision, one answered item and the save's review complete."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    item = {"kind": "question", "rating": "blocking", "section": "goals", "item": "G1",
            "note": "Is zero the right target?", "class": None}  # fmt: skip
    proposal = await service.submit_draft(doc.id, payload(review_items=[item]), agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    for request in await service.review_requests(doc.id):
        await service.complete_review(doc.id, request.id, actor=engine())
    (thread,) = (await service.document_view(doc.id)).open_threads
    await service.reply(thread.id, "Yes, zero.", operator())
    return doc.id


async def problem_block(service: AuthoringService, doc_id: UUID) -> str:
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    return str(
        StoredContent.model_validate(latest.content).narrative["business-problem"][0].block_id
    )


def change(section: str, action: str, **rest: object) -> dict[str, object]:
    return {"section": section, "action": action, "block_id": None, "after": None, **rest}


def output(block: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "suggestions": [
            {
                "reason": "The note asks who loses orders.",
                "changes": [
                    change("business-problem", "replace", block_id=block, markdown="Clerks lose orders.")
                ],
            },
            {
                "reason": "The note asks for the cost.",
                "changes": [
                    change(
                        "goals", "insert",
                        item={"label": "G2", "outcome": "Cheap orders", "success_metric": "$5"},
                    )
                ],
            },
        ],
        "review_items": [
            {"kind": "question", "rating": "advisory", "section": "business-problem",
             "item": None, "note": "Which clerks?", "class": None}
        ],
    }  # fmt: skip
    return {**base, **over}


def turn(structured: dict[str, Any] | None, usage: dict[str, object] | None = None) -> EngineTurn:
    return EngineTurn(
        ok=structured is not None,
        structured_output=structured,
        reason=None if structured is not None else "no structured output",
        usage=usage or {},
    )


def unknown_block(block: str) -> dict[str, Any]:
    wrong = output(block)
    wrong["suggestions"][0]["changes"][0]["block_id"] = "no-such-block"
    return wrong


async def test_a_good_revise_stores_the_suggestions_and_the_item(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(output(block), {"input_tokens": 9})])
    revises = runner(service, fake)

    run = await revises.start_revise(doc_id, NOTE)
    await revises.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts, tokens(done.usage)) == (
        "revise", "succeeded", 1, {"input_tokens": 9}
    )  # fmt: skip
    assert {"ste.md", "revise-system.md", "revise.md"} <= await prompts_used(service, run.id)
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None and done.base_revision_id == latest.id
    rows = [view.row for view in await service.suggestions(doc_id)]
    assert [(r.reason, r.state, r.run_id, r.ordinal) for r in rows] == [
        ("The note asks who loses orders.", "waiting", run.id, 0),
        ("The note asks for the cost.", "waiting", run.id, 1),
    ]
    assert rows[0].read_hashes.keys() == {block}
    assert rows[1].changes[0]["item"]["label"] == "G2"  # stored as written
    header = StoredContent.model_validate(latest.content).section_headers["business-problem"]
    raised = [t for t in (await service.document_view(doc_id)).open_threads if t.block_id == header]
    assert [(t.kind, t.severity, t.raised_on_revision) for t in raised] == [
        ("question", "advisory", latest.id)
    ]
    ((session_id, system, schema, session),) = fake.sessions
    assert session_id == str(run.id)
    assert "a split or merge is one suggestion" in system
    assert "suggestions" in schema["properties"]
    (prompt,) = session.prompts
    assert NOTE in prompt
    assert (
        "its own heading.\n\nThis document has no parent.\n\n# The items on the document" in prompt
    )
    assert f"<!-- mdid:{block} -->" in prompt
    items_json = prompt.split("Do not raise again an item that is already settled.\n\n")[1]
    (item,) = json.loads(items_json.split("\n\n# ")[0])
    keys = ("kind", "rating", "class", "state", "state_reason", "reopened_at", "block_changed")
    assert {k: item[k] for k in keys} == {
        "kind": "question", "rating": "blocking", "class": None, "state": "open",
        "state_reason": None, "reopened_at": None, "block_changed": False,
    }  # fmt: skip
    assert [m["body"] for m in item["messages"]] == ["Is zero the right target?", "Yes, zero."]
    assert "Do not suggest these again.\n\n[]\n" in prompt
    assert session.closed


async def test_an_answer_starts_a_revise_whose_note_names_the_item(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    (thread,) = (await service.document_view(doc_id)).open_threads

    async def read_then_answer(session: Any) -> EngineTurn:
        # the item is on G1: the problem block is an outline line until read_items reads it
        await next(t for t in session.tools if t.name == "read_items").handler(ids=[block])
        return turn(output(block))

    fake = FakeEngine([read_then_answer])
    revises = runner(service, fake)

    run = await revises.start_answer(thread.id)
    await revises.wait_idle()

    done = await service.get_run(run.id)
    assert (done.document_id, done.verb, done.state) == (doc_id, "revise", "succeeded")
    prompt = fake.sessions[0][3].prompts[0]
    assert f"The owner answered item {thread.id} in its replies" in prompt
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "revise-answer.md"} <= used


async def test_the_waiting_suggestions_reach_the_prompt(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(output(block)), turn(output(block, suggestions=[]))])
    revises = runner(service, fake)
    await revises.start_revise(doc_id, "first")
    await revises.wait_idle()

    await revises.start_revise(doc_id, "second")
    await revises.wait_idle()

    prompt = fake.sessions[-1][3].prompts[0]
    waiting = prompt.split("Do not suggest these again.\n\n")[1].split("\n\n# ")[0]
    assert json.loads(waiting) == [
        {"reason": "The note asks who loses orders."},
        {"reason": "The note asks for the cost."},
    ]


async def test_an_unknown_block_goes_back_and_the_second_attempt_succeeds(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    fake = FakeEngine([turn(unknown_block(block)), turn(output(block))])
    run = await service.start_run(doc_id, "revise", None)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert "suggestion 1" in session.prompts[1]
    assert "no-such-block" in session.prompts[1]
    assert len(await service.suggestions(doc_id)) == 2


async def test_an_unresolved_item_anchor_goes_back_as_a_finding(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    wrong = output(block)
    wrong["review_items"][0] |= {"section": "goals", "item": "GOAL-ACME-009"}
    fake = FakeEngine([turn(wrong), turn(output(block))])
    run = await service.start_run(doc_id, "revise", None)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("succeeded", 2)
    assert "review-anchor-unresolved" in fake.sessions[0][3].prompts[1]


async def test_a_failure_the_base_already_has_does_not_count(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    latest = await meridian_store.latest_revision(doc_id)
    assert latest is not None
    broken = StoredContent.model_validate(latest.content).model_dump(mode="json")
    del broken["structured"]["goals"][0]["success_metric"]
    base_findings = check_document(
        load_declaration(), StoredContent.model_validate(broken).as_document_content()
    )
    assert "field-missing" in {f.code for f in base_findings}  # a save-level failure
    async with meridian_store._tx() as conn:
        await conn.execute(
            meridian_store._q("UPDATE {s}.revision SET content = %s WHERE id = %s"),
            (Jsonb(broken), latest.id),
        )
    fake = FakeEngine([turn(output(block, suggestions=output(block)["suggestions"][:1]))])
    run = await service.start_run(doc_id, "revise", latest.id)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("succeeded", 1)
    assert len(await service.suggestions(doc_id)) == 1


async def test_a_suggestion_with_no_changes_goes_back(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    empty = output(block)
    empty["suggestions"][1]["changes"] = []
    fake = FakeEngine([turn(empty), turn(output(block))])
    run = await service.start_run(doc_id, "revise", None)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("succeeded", 2)
    assert "change-illegal" in fake.sessions[0][3].prompts[1]
    assert "suggestion 2: it has no changes" in fake.sessions[0][3].prompts[1]


async def test_labels_that_do_not_resolve_go_back_as_findings(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    twice = output(block)
    twice["suggestions"][1]["changes"] *= 2  # two inserts with the label G2
    fake = FakeEngine([turn(twice), turn(output(block))])
    run = await service.start_run(doc_id, "revise", None)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "id-duplicate" in repair and "suggestion 2: " in repair


async def test_three_failures_fail_the_run_and_store_nothing(service: AuthoringService):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    threads_before = (await service.document_view(doc_id)).open_threads
    fake = FakeEngine([turn(unknown_block(block)), turn(None), turn(unknown_block(block))])
    run = await service.start_run(doc_id, "revise", None)

    done = await runner(service, fake).run_revise(run, NOTE)

    assert (done.state, done.attempts) == ("failed", 3)
    assert done.reason is not None
    assert done.reason.startswith("The revise failed after 3 attempts. Last problem: ")
    assert await service.suggestions(doc_id) == []
    assert (await service.document_view(doc_id)).open_threads == threads_before
    assert fake.sessions[0][3].closed
    assert (await service.start_run(doc_id, "revise", None)).state == "running"


async def test_revise_needs_a_revision_and_a_note(service: AuthoringService):
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    revises = runner(service, FakeEngine([]))
    with pytest.raises(ValueError, match="revision"):
        await revises.start_revise(doc.id, NOTE)
    doc_id = await saved_prd(service)
    with pytest.raises(ValueError, match="note"):
        await revises.start_revise(doc_id, "  \n")
    assert await service.runs_for(doc.id) == await service.runs_for(doc_id) == []


async def test_an_answer_run_on_an_item_with_no_owner_reply_is_refused(service: AuthoringService):
    """MERIDIAN-99: the run puts the owner's answer into the document; with none it could
    only succeed and change nothing."""
    doc_id = await saved_prd(service)
    raised = await service.raise_items(
        doc_id,
        [ReviewItem(kind="question", rating="blocking", section="goals", note="Which goal?")],
        agent(),
    )
    fake = FakeEngine([])
    with pytest.raises(ValueError, match="no owner reply"):
        await runner(service, fake).start_answer(raised[0].id)
    await service.reply(raised[0].id, "No change: an engine note.", engine())  # not the owner's
    with pytest.raises(ValueError, match="no owner reply"):
        await runner(service, fake).start_answer(raised[0].id)
    assert fake.sessions == []
    assert not [r for r in await service.runs_for(doc_id) if r.verb == "revise"]


async def test_an_answer_run_that_changes_nothing_says_so_on_the_item(service: AuthoringService):
    doc_id = await saved_prd(service)
    (thread,) = (await service.document_view(doc_id)).open_threads
    fake = FakeEngine([turn({"suggestions": [], "review_items": []})])
    revises = runner(service, fake)

    run = await revises.start_answer(thread.id)
    await revises.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert done.usage["result"] == NO_CHANGE
    bodies = [m for m in await service.thread_messages(doc_id) if m.thread_id == thread.id]
    assert bodies[-1].body == NO_CHANGE
    assert bodies[-1].author == engine().as_str()


async def test_a_revise_run_gets_no_web(service: AuthoringService):
    doc_id = await saved_prd(service)
    fake = FakeEngine(
        [turn(output(await problem_block(service, doc_id)))],
        caps=EngineCapabilities(web_search="gated", fetch_url="gated"),
    )
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_revise(doc_id, NOTE)
    await runs.wait_idle()
    assert (fake.verbs, fake.webs) == (["revise"], [None])


async def test_a_revise_adds_a_decisions_item_and_a_pending_one_blocks_ratification(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    item = {"label": "PD1", "question": "Refuse an empty order?", "state": "pending",
            "alternatives": "Refuse: clean data. Accept: fewer errors.", "choice": None,
            "rationale": None}  # fmt: skip
    suggestion = {"reason": "The owner chose to refuse.",
                  "changes": [change("decisions", "insert", item=item)]}  # fmt: skip
    fake = FakeEngine([turn(output(block, suggestions=[suggestion]))])
    revises = runner(service, fake)

    await revises.start_revise(doc_id, "Record the choice.")
    await revises.wait_idle()

    (view,) = await service.suggestions(doc_id)
    assert view.row.changes[0]["section"] == "decisions"
    await service.accept_suggestion(view.row.id, operator())
    reasons = (await service.gate(doc_id)).reasons
    assert any("PD-ACME-01 is pending" in r for r in reasons)
