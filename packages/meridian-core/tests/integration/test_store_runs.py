"""Agent runs and the per-document run lock against the real scratch store (journey §2)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from binnacle_core import Actor

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import NewRatification, RunInProgress
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem

AGENT = Actor("agent", "prd-assistant")
ENGINE = Actor("engine", "meridian")


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": [],
    }
    return {**base, **over}


async def new_prd(service: AuthoringService) -> UUID:
    doc = await service.create_document(
        doc_type="prd",
        title="Acme",
        prefix="ACME",
        brief_problem="Orders get lost.",
        brief_proposal="Track every order.",
        actor=operator(),
    )
    return doc.id


async def test_a_second_run_on_the_same_document_is_refused(service: AuthoringService):
    doc_id = await new_prd(service)
    first = await service.start_run(doc_id, "draft", None)
    assert first.state == "running"
    assert first.ended_at is None
    with pytest.raises(RunInProgress):
        await service.start_run(doc_id, "draft", None)
    assert [r.id for r in await service.runs_for(doc_id)] == [first.id]


async def test_runs_on_two_documents_do_not_block_each_other(service: AuthoringService):
    one, two = await new_prd(service), await new_prd(service)
    await service.start_run(one, "draft", None)
    other = await service.start_run(two, "draft", None)
    assert other.document_id == two
    assert other.state == "running"


async def test_operator_acts_are_refused_while_a_run_works(service: AuthoringService):
    doc_id = await new_prd(service)
    proposal = await service.submit_draft(doc_id, payload(), AGENT)
    await service.start_run(doc_id, "revise", None)
    with pytest.raises(RunInProgress):
        await service.reject_proposal(doc_id, "not this", operator())
    with pytest.raises(RunInProgress):
        await service.save(doc_id, base_seq=None, proposal_id=proposal.id, actor=operator())
    assert (await service.document_view(doc_id)).live_proposal == proposal


async def test_comments_settlements_and_reviews_are_refused_while_a_run_works(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The lock covers every write that takes the document lock, not only saves."""
    doc_id = await new_prd(service)
    proposal = await service.submit_draft(doc_id, payload(), AGENT)
    revision = await service.save(doc_id, base_seq=None, proposal_id=proposal.id, actor=operator())
    content = StoredContent.model_validate(revision.content)
    block = content.narrative["business-problem"][0].block_id
    assert block is not None
    comment = await service.comment(doc_id, block, "Which orders?", operator())
    question = ReviewItem.model_validate(
        {"kind": "question", "rating": "blocking", "section": "goals",
         "item": "GOAL-ACME-001", "note": "Per week or per month?"}
    )  # fmt: skip
    (item,) = await service.raise_items(doc_id, [question], AGENT)
    (request,) = await service.review_requests(doc_id)
    await service.start_run(doc_id, "review", revision.id)

    with pytest.raises(RunInProgress):
        await service.comment(doc_id, block, "And returns?", operator())
    with pytest.raises(RunInProgress):
        await service.raise_items(doc_id, [question], AGENT)
    with pytest.raises(RunInProgress):
        await service.reply(comment.id, "Only lost ones.", operator())
    with pytest.raises(RunInProgress):
        await service.close_comment(comment.id, operator())
    with pytest.raises(RunInProgress):
        await service.reject_item(item.id, "per week", operator())
    with pytest.raises(RunInProgress):
        await service.defer_item(item.id, "later", operator())
    with pytest.raises(RunInProgress):
        await service.complete_review(doc_id, request.id, actor=ENGINE)
    with pytest.raises(RunInProgress):
        await meridian_store.record_ratification(
            _ratification(doc_id, revision.id, revision.content_hash), {}
        )
    with pytest.raises(RunInProgress):
        await service.save(
            doc_id,
            base_seq=1,
            proposal_id=None,
            edits=[BlockEdit(block_id=block, markdown="Orders vanish.")],
            actor=operator(),
        )
    assert len(await meridian_store.open_threads(doc_id)) == 2


def _ratification(doc_id: UUID, revision_id: UUID, content_hash: str) -> NewRatification:
    return NewRatification(
        id=uuid4(),
        document_id=doc_id,
        revision_id=revision_id,
        content_hash=content_hash,
        ratified_by=operator().as_str(),
        ratified_at=datetime.now(UTC),
        items_snapshot=[],
    )


async def test_the_runs_own_submit_draft_is_allowed_and_finishes_the_run(
    service: AuthoringService,
):
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)
    proposal = await service.submit_draft(
        doc_id, payload(), AGENT, run_id=run.id, attempts=2, usage={"input_tokens": 10}
    )
    assert (await service.document_view(doc_id)).live_proposal == proposal
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert done.attempts == 2
    assert done.usage == {"input_tokens": 10}
    assert done.reason is None
    assert done.ended_at is not None
    assert (await service.start_run(doc_id, "revise", None)).state == "running"


async def test_another_runs_submit_draft_is_refused(service: AuthoringService):
    one, two = await new_prd(service), await new_prd(service)
    await service.start_run(one, "draft", None)
    elsewhere = await service.start_run(two, "draft", None)
    with pytest.raises(RunInProgress):
        await service.submit_draft(one, payload(), AGENT, run_id=elsewhere.id)
    assert (await service.document_view(one)).live_proposal is None
    assert (await service.get_run(elsewhere.id)).state == "running"


async def test_a_failed_runs_submit_draft_is_refused_and_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A run failed at a restart cannot deliver its result afterwards."""
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)
    await service.fail_running_runs("Meridian restarted")
    with pytest.raises(ValueError, match="not running"):
        await service.submit_draft(doc_id, payload(), AGENT, run_id=run.id)
    assert await meridian_store.live_proposal(doc_id) is None
    assert await meridian_store.open_threads(doc_id) == []
    assert (await service.get_run(run.id)).state == "failed"


async def test_a_failed_draft_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)
    bad = payload(
        structured={
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "a", "success_metric": "b"}] * 2,
        }
    )
    with pytest.raises(ChecksFailed):
        await service.submit_draft(doc_id, bad, AGENT, run_id=run.id)
    assert (await service.get_run(run.id)).state == "running"
    assert await meridian_store.live_proposal(doc_id) is None


async def test_fail_run_records_the_reason_and_releases_the_lock(service: AuthoringService):
    doc_id = await new_prd(service)
    run = await service.start_run(doc_id, "draft", None)
    failed = await service.fail_run(run.id, "max_tokens", 3, {"output_tokens": 99})
    assert (failed.state, failed.reason, failed.attempts) == ("failed", "max_tokens", 3)
    assert failed.usage == {"output_tokens": 99}
    assert failed.ended_at is not None
    retry = await service.start_run(doc_id, "draft", None)
    assert [r.id for r in await service.runs_for(doc_id)] == [retry.id, run.id]


async def test_fail_running_runs_releases_every_lock(service: AuthoringService):
    one, two = await new_prd(service), await new_prd(service)
    first = await service.start_run(one, "draft", None)
    await service.start_run(two, "draft", None)
    assert await service.fail_running_runs("Meridian restarted") == 2
    assert (await service.get_run(first.id)).reason == "Meridian restarted"
    assert (await service.start_run(one, "draft", None)).state == "running"
    assert await service.fail_running_runs("Meridian restarted") == 1


async def test_an_unknown_run_is_a_lookup_error(service: AuthoringService):
    with pytest.raises(LookupError):
        await service.get_run(uuid4())
