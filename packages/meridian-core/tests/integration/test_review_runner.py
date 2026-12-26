"""The review run against the real scratch store, with the scripted fake engine (journey
§3: the review row, when a review runs, full context; §4: findings, closing answered
items, the balance of DEC-0019)."""

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_draft_runner import FakeEngine, prompts_used
from test_frd import latest, reviewed
from test_parent_changes import delete_g2, ratify_prd
from test_revise_runner import saved_prd, turn
from test_store_parent_state import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.prompts import REVIEW_PARTS
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def runner(service: AuthoringService, fake: FakeEngine) -> DraftRunner:
    return DraftRunner(service, load_declaration(), fake)


async def two_settled(service: AuthoringService, doc_id: UUID) -> tuple[str, str, str]:
    """The question of `saved_prd`, and two blocking items: one rejected, one deferred (each
    writes a review request)."""
    (question,) = (await service.document_view(doc_id)).open_threads
    raised = await service.raise_items(
        doc_id,
        [
            ReviewItem(kind="assumption", rating="blocking", section="business-problem",
                       note="Orders are lost in the warehouse."),
            ReviewItem(kind="recommendation", rating="blocking", section="personas",
                       note="Add a manager persona."),
        ],
        agent(),
    )  # fmt: skip
    await service.reject_item(raised[0].id, "Not important.", operator())
    await service.defer_item(raised[1].id, "Later.", operator())
    return str(question.id), str(raised[0].id), str(raised[1].id)


def review(**over: Any) -> dict[str, Any]:
    return {"new_items": [], "replies": [], "answered": [], "judgements": [], **over}


FINDING = {"kind": "finding", "rating": "blocking", "section": "business-problem", "item": None,
           "note": "It does not say who loses orders.", "class": "missing",
           "quote": "Orders get lost."}  # fmt: skip


async def test_a_review_raises_replies_closes_and_completes_every_request(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    question, rejected, deferred = await two_settled(service, doc_id)
    assert "Review needed" in (await service.gate(doc_id)).reasons
    output = review(
        new_items=[FINDING],
        replies=[{"item": question, "body": "The goal says zero."}],
        answered=[{"item": question, "quote": "0 per week"}],
        judgements=[
            {"item": rejected, "verdict": "reason_answers", "evidence": "It is minor."},
            {"item": deferred, "verdict": "reason_answers", "evidence": "It can wait."},
        ],
    )
    fake = FakeEngine([turn(output, {"input_tokens": 7})])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts) == ("review", "succeeded", 1)
    assert fake.verbs == ["review"]
    expected = {"ste.md", "review-system.md", "review.md", *REVIEW_PARTS}
    assert expected <= await prompts_used(service, run.id)
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None and done.base_revision_id == latest.id
    threads = {str(t.id): t for t in await service.threads(doc_id)}
    assert (threads[question].state, threads[question].state_reason) == (
        "answered", "Answered by: “0 per week”"
    )  # fmt: skip
    assert threads[question].decided_on_revision == latest.id
    assert (threads[rejected].state, threads[deferred].state) == ("rejected", "deferred")
    header = StoredContent.model_validate(latest.content).section_headers["business-problem"]
    (found,) = [t for t in threads.values() if t.kind == "finding"]
    assert (found.block_id, found.class_, found.severity, found.raised_on_revision) == (
        header, "missing", "blocking", latest.id
    )  # fmt: skip
    replies = [m for m in await service.thread_messages(doc_id) if str(m.thread_id) == question]
    assert (replies[-1].body, replies[-1].author) == ("The goal says zero.", "agent:meridian")
    requests = await service.review_requests(doc_id)
    assert all(r.completed_by == "engine:meridian" for r in requests)
    assert "Review needed" not in (await service.gate(doc_id)).reasons

    ((_, system, schema, session),) = fake.sessions
    assert "Reopen an item at most once" in system
    new_item = schema["properties"]["new_items"]["items"]  # type: ignore[index]
    assert new_item["properties"]["kind"] == {"const": "finding"}
    assert new_item["properties"]["class"] == {
        "enum": ["ambiguous", "conflict", "missing", "weak", "redundant", "out-of-lane"]
    }
    (prompt,) = session.prompts
    assert f"<!-- mdid:{header} -->" in prompt
    # A PRD under v30 decides, so its review prompt has the decisions part after the list.
    open_requests, _ = json.JSONDecoder().raw_decode(
        prompt.split("# The open review requests")[1].split("\n\n", 2)[2]
    )
    assert open_requests == [
        {"reason": "rejection", "item": rejected},
        {"reason": "deferral", "item": deferred},
    ]
    assert session.closed


async def test_a_quote_not_in_the_text_goes_back_and_the_second_attempt_succeeds(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    (question,) = (await service.document_view(doc_id)).open_threads
    await service.request_review(doc_id, operator())
    wrong = review(answered=[{"item": str(question.id), "quote": "one per week"}])
    right = review(answered=[{"item": str(question.id), "quote": "0  per\nweek"}])
    fake = FakeEngine([turn(wrong), turn(right)])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert ((await service.get_run(run.id)).state, (await service.get_run(run.id)).attempts) == (
        "succeeded", 2
    )  # fmt: skip
    repair = fake.sessions[0][3].prompts[1]
    assert "review-quote-missing" in repair and "answered 1" in repair
    assert (await service.threads(doc_id))[0].state == "answered"


async def test_reopen_reopens_a_rejected_blocking_item_with_the_evidence(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    _, rejected, deferred = await two_settled(service, doc_id)
    evidence = "FR-1.10 needs a measurable condition; 'not important' gives none."
    output = review(judgements=[{"item": rejected, "verdict": "reopen", "evidence": evidence}])
    reviews = runner(service, FakeEngine([turn(output)]))
    chains = RunCoordinator(reviews)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    threads = {str(t.id): t for t in await service.threads(doc_id)}
    assert threads[rejected].state == "open"
    assert threads[rejected].reopened_at is not None
    assert threads[rejected].reopened_reason == "Not important."
    assert threads[deferred].state == "deferred"
    messages = [m for m in await service.thread_messages(doc_id) if str(m.thread_id) == rejected]
    assert (messages[-1].body, messages[-1].author) == (evidence, "agent:meridian")
    # the reopened item gates again, beside the open question of `saved_prd`
    assert (await service.gate(doc_id)).reasons == ("2 blocking items open",)


async def test_a_second_judgement_and_an_unrequested_judgement_are_findings(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    question, rejected, _ = await two_settled(service, doc_id)
    twice = review(
        judgements=[
            {"item": rejected, "verdict": "reopen", "evidence": "No measure."},
            {"item": rejected, "verdict": "reopen", "evidence": "Still no measure."},
            {"item": question, "verdict": "reopen", "evidence": "Open it."},
            {"item": str(uuid4()), "verdict": "reason_answers", "evidence": "?"},
        ]
    )
    once = review(judgements=twice["judgements"][:1])
    fake = FakeEngine([turn(twice), turn(once)])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    assert "judgement 2" in repair and "judged twice" in repair and "at most once" in repair
    assert "judgement 3" in repair and "review-target-illegal" in repair
    assert "judgement 4" in repair and "review-target-unknown" in repair
    messages = [m for m in await service.thread_messages(doc_id) if str(m.thread_id) == rejected]
    assert [m.body for m in messages][-1] == "No measure."  # the first attempt wrote nothing


async def test_answered_on_a_closed_item_or_a_comment_is_a_finding_and_nothing_is_written(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    question, rejected, _ = await two_settled(service, doc_id)
    header = (await service.threads(doc_id))[1].block_id
    comment = await service.comment(doc_id, header, "Name the warehouse.", operator())
    before = await service.thread_messages(doc_id)
    wrong = review(
        replies=[{"item": question, "body": "See the goal."}],
        answered=[
            {"item": rejected, "quote": "Orders get lost."},
            {"item": str(comment.id), "quote": "Orders get lost."},
        ],
    )
    fake = FakeEngine([turn(wrong), turn(review())])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    assert "answered 1: item " in repair and "is not open" in repair
    assert "answered 2: a comment is closed by the operator" in repair
    assert await service.thread_messages(doc_id) == before  # the reply was not written
    threads = {t.id: t for t in await service.threads(doc_id)}
    assert (threads[comment.id].state, threads[UUID(rejected)].state) == ("open", "rejected")


@pytest.mark.parametrize("quote", ["Business Problem", "GOAL-ACME-001", "mdid"])
async def test_a_quote_that_is_only_a_heading_an_id_or_a_marker_is_refused(
    service: AuthoringService, quote: str
):
    doc_id = await saved_prd(service)
    (question,) = (await service.document_view(doc_id)).open_threads
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    (goal,) = StoredContent.model_validate(latest.content).structured["goals"]
    assert goal["id"] == "GOAL-ACME-001"
    await service.request_review(doc_id, operator())
    fake = FakeEngine([turn(review(answered=[{"item": str(question.id), "quote": quote}]))] * 3)

    run = await runner(service, fake).run_review(
        await service.start_run(doc_id, "review", latest.id)
    )

    assert (run.state, run.attempts) == ("failed", 3)
    assert "review-quote-missing" in fake.sessions[0][3].prompts[1]
    assert (await service.threads(doc_id))[0].state == "open"


async def test_block_changed_says_whether_a_settled_items_block_changed_since(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    raised = await service.raise_items(
        doc_id,
        [
            ReviewItem(kind="assumption", rating="advisory", section="goals",
                       item="GOAL-ACME-001", note="Zero is reachable."),
            ReviewItem(kind="assumption", rating="advisory", section="personas", item="#1",
                       note="Clerks pack."),
            # On section headings: the item is about the whole section.
            ReviewItem(kind="assumption", rating="blocking", section="business-problem",
                       note="Orders are lost in transit."),
            ReviewItem(kind="assumption", rating="blocking", section="product-description",
                       note="It is a web page."),
        ],
        agent(),
    )  # fmt: skip
    for thread in raised:
        await service.reject_item(thread.id, "Fine as it is.", operator())
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    stored = StoredContent.model_validate(latest.content)
    goal = stored.structured["goals"][0]
    paragraph = stored.narrative["business-problem"][0].block_id
    assert {raised[2].block_id, raised[3].block_id} == {
        stored.section_headers["business-problem"],
        stored.section_headers["product-description"],
    }
    await service.save(
        doc_id, base_seq=latest.seq, proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(goal["block_id"]),
                         fields={"outcome": "No lost orders", "success_metric": "1 per week"}),
               BlockEdit(block_id=str(paragraph), markdown="Orders get lost in transit.")],
    )  # fmt: skip
    fake = FakeEngine([turn(review())])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)

    await chains.start_review(doc_id)  # the save requested a review
    await chains.wait_idle()

    items_json = fake.sessions[0][3].prompts[0].split("the others are replies.\n\n")[1]
    items = {i["id"]: i for i in json.loads(items_json.split("\n\n# ")[0])}
    changed = {i["id"]: i["block_changed"] for i in items.values()}
    assert changed[str(raised[0].id)] is True  # its goal was edited after the rejection
    assert changed[str(raised[1].id)] is False  # its persona is as it was
    assert changed[str(raised[2].id)] is True  # a paragraph of its section was edited
    assert changed[str(raised[3].id)] is False  # its section is as it was
    # The question closed with the edit, so it was decided on the latest revision.
    assert [i["block_changed"] for i in items.values() if i["kind"] == "question"] == [False]


async def test_a_request_written_after_the_run_started_stays_open(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await saved_prd(service)
    first = await service.request_review(doc_id, operator())
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    run = await service.start_run(doc_id, "review", latest.id)
    late = uuid4()
    async with meridian_store._tx() as conn:
        await conn.execute(
            meridian_store._q(
                "INSERT INTO {s}.review_request (id, document_id, revision_id, reason,"
                " requested_at) VALUES (%s, %s, %s, 'save', clock_timestamp())"
            ),
            (late, doc_id, latest.id),
        )

    done = await runner(service, FakeEngine([turn(review())])).run_review(run)

    assert done.state == "succeeded"
    by_id = {r.id: r for r in await service.review_requests(doc_id)}
    assert by_id[first.id].completed_at is not None
    assert by_id[late].completed_at is None


async def test_review_needs_an_open_request(service: AuthoringService):
    doc_id = await saved_prd(service)
    with pytest.raises(ValueError, match="no review request is open"):
        await RunCoordinator(runner(service, FakeEngine([]))).start_review(doc_id)
    assert await service.runs_for(doc_id) == []


async def test_an_frd_review_reads_the_prd_diff_on_parent_changed(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    await delete_g2(service, meridian_store, prd_id)
    await ratify_prd(service, meridian_store, prd_id)
    fake = FakeEngine([turn(review())])

    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)
    await chains.start_review(frd_id)
    await chains.wait_idle()

    assert "Review criteria:" in fake.sessions[0][1] and "- testable:" in fake.sessions[0][1]
    prompt = fake.sessions[0][3].prompts[0]
    assert "--- PRD revision 1" in prompt and "+++ PRD revision 2" in prompt
    assert any(l.startswith("-") and "GOAL-ACME-002" in l for l in prompt.splitlines())
    assert "No review request asks about a change" not in prompt
    assert all(r.completed_at for r in await service.review_requests(frd_id))


async def test_a_tdd_review_reads_the_frd_diff_on_parent_changed(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id = await ratified_frd(service, meridian_store)
    tdd = await service.start_child(frd_id, operator())
    feat = (await latest(meridian_store, frd_id)).structured["features"][0]
    fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
    seq = (await service.save(
        frd_id, base_seq=(await meridian_store.latest_revision(frd_id)).seq, proposal_id=None,  # type: ignore[union-attr]
        actor=operator(),
        edits=[BlockEdit(block_id=str(feat["block_id"]), fields={**fields, "name": "Late alerts"})],
    )).seq  # fmt: skip
    await reviewed(service, frd_id)
    await service.ratify(frd_id, revision_seq=seq, actor=operator())
    fake = FakeEngine([turn(review())])

    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)
    run = await chains.start_review(tdd.id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    prompt = fake.sessions[0][3].prompts[0]
    assert f"--- FRD revision {seq - 1}" in prompt and f"+++ FRD revision {seq}" in prompt
    assert any(l.startswith("+") and "Late alerts" in l for l in prompt.splitlines())
    assert all(r.completed_at for r in await service.review_requests(tdd.id))


async def test_a_prd_review_says_no_parent_changed(service: AuthoringService):
    doc_id = await saved_prd(service)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([turn(review())])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    assert "No review request asks about a change in the parent." in fake.sessions[0][3].prompts[0]


async def test_a_review_reply_on_a_comment_thread_is_stored(service: AuthoringService):
    from test_revise_runner import problem_block

    doc_id = await saved_prd(service)
    block = await problem_block(service, doc_id)
    comment = await service.comment(doc_id, block, "Why this?", operator())
    fake = FakeEngine([turn(review(replies=[{"item": str(comment.id), "body": "Because."}]), {})])
    reviews = runner(service, fake)
    chains = RunCoordinator(reviews)
    await service.request_review(doc_id, operator())

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    stored = [m for m in await service.thread_messages(doc_id) if m.thread_id == comment.id]
    assert [(m.body, m.author) for m in stored][-1] == ("Because.", "agent:meridian")
