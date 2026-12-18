"""Code stores the checked claims of a research run (docs/components/research.md §4.5): one
attached revision by Meridian, with the id of each claim; no hand can change a claim."""

import re
from uuid import UUID

import pytest
from test_describe_runner import tdd

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import engine, operator
from meridian.domain.authoring import IllegalOp, StoredContent

PUSH = {
    "subject": "libraries",
    "claim": "push_all is deprecated since version 4.0.",
    "status": "cited",
    "url": "https://docs.example.com/queue",
    "quote": "push_all is deprecated since 4.0",
    "use": "Use push_many.",
}
NONE = {"subject": "pitfalls", "claim": "Looked for known faults of queues.", "status": "nothing-found"}  # fmt: skip


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def research(service: AuthoringService, doc_id: UUID) -> list[dict[str, object]]:
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    return list(StoredContent.model_validate(view.latest_revision.content).structured["research"])


async def stored(
    service: AuthoringService,
    doc_id: UUID,
    claims: list[dict[str, object]],
    subjects: list[str],
) -> None:
    latest = (await service.document_view(doc_id)).latest_revision
    assert latest is not None
    run = await service.start_run(doc_id, "research", latest.id)
    await service.research.store_research(doc_id, run.id, claims, subjects)
    await service.succeed_run(run.id, doc_id, 1, {})


async def test_code_stores_the_claims_with_their_ids_in_one_attached_revision(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    before = (await service.document_view(doc_id)).latest_revision
    assert before is not None
    requests = await service.review_requests(doc_id)

    await stored(service, doc_id, [PUSH, NONE], ["libraries", "pitfalls"])

    after = (await service.document_view(doc_id)).latest_revision
    assert after is not None
    assert (after.seq, after.saved_by) == (before.seq + 1, engine().as_str())
    assert after.note == "Research: 2 claims (libraries, pitfalls)"
    assert await service.review_requests(doc_id) == requests  # code checked each claim
    first, second = await research(service, doc_id)
    assert re.fullmatch(r"RS-[A-Z0-9]+-01", str(first["id"]))
    assert str(second["id"]).endswith("-02")
    assert {k: first[k] for k in PUSH} == PUSH
    assert (second["subject"], second["status"]) == ("pitfalls", "nothing-found")


async def test_a_second_run_of_one_subject_replaces_only_its_claims_and_uses_no_old_id(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    await stored(service, doc_id, [PUSH, NONE], ["libraries", "pitfalls"])

    await stored(service, doc_id, [{**PUSH, "claim": "push_all is removed in 5.0."}], ["libraries"])

    claims = await research(service, doc_id)
    assert [(str(c["id"])[-3:], c["subject"]) for c in claims] == [
        ("-02", "pitfalls"),
        ("-03", "libraries"),
    ]
    assert claims[1]["claim"] == "push_all is removed in 5.0."


async def test_no_hand_changes_a_claim_and_a_claim_is_stored_only_in_its_run(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    await stored(service, doc_id, [PUSH], ["libraries"])
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    (claim,) = await research(service, doc_id)

    with pytest.raises(IllegalOp, match="research"):
        await service.save(
            doc_id,
            base_seq=view.latest_revision.seq,
            proposal_id=None,
            edits=[BlockEdit(block_id=str(claim["block_id"]), fields={**PUSH, "claim": "Mine."})],
            actor=operator(),
        )
    # only the research run of the document stores a claim, and only while it runs
    (ended,) = await service.runs_for(doc_id)
    with pytest.raises(ValueError, match="is not a running research run"):
        await service.research.store_research(doc_id, ended.id, [PUSH], ["libraries"])
    assert await research(service, doc_id) == [claim]


async def test_a_research_skip_run_row_can_be_started(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    run = await service.start_run(doc_id, "research-skip", None)
    assert run.verb == "research-skip"
