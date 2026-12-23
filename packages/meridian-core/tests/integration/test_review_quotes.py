"""The quote rule of a review (design-review-loop §6): each new finding quotes the document; a
finding with no valid quote, or a conflict with one of two, is stored advisory with its note
starting "(quote not found) ". Code findings need no quote."""

from typing import Any

import pytest
from test_builder_pass import built, header, sort
from test_builder_pass import reviewed as builder_reviewed
from test_draft_runner import FakeEngine
from test_low_level_sources import low
from test_review_coherence import answers, conflict, reviewed, reviewing

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import quoted
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def finding(quote: str | None) -> dict[str, Any]:
    return {"kind": "finding", "rating": "blocking", "section": "key-flows", "item": None,
            "note": "The flow has no error step.", "class": "missing", "quote": quote}  # fmt: skip


async def stored(service: AuthoringService, run: Any) -> list[tuple[str, str]]:
    """(severity, first message body) of each thread of the run's document."""
    bodies = {m.thread_id: m.body for m in await service.thread_messages(run.document_id)}
    return [(t.severity, bodies[t.id]) for t in await service.threads(run.document_id)]


async def test_a_finding_with_a_bad_quote_is_stored_advisory(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, run = await reviewing(
        service, meridian_store, reviewed(answers(), finding("No such words."))
    )

    assert (run.state, run.attempts) == ("succeeded", 1)  # not a repair turn
    assert await stored(service, run) == [
        ("advisory", "(quote not found) The flow has no error step.")
    ]
    assert run.usage["new_blocking"] == 0


async def test_a_finding_with_no_quote_is_stored_advisory(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, run = await reviewing(service, meridian_store, reviewed(answers(), finding(None)))

    [(severity, body)] = await stored(service, run)
    assert (severity, body[:18]) == ("advisory", "(quote not found) ")


async def test_a_conflict_with_quote_other_from_the_parent_stays_blocking(
    service: AuthoringService, meridian_store: MeridianStore
):
    """ "It does 1." is in the FRD (the parent), not in the TDD."""
    _, run = await reviewing(
        service,
        meridian_store,
        reviewed(answers(), conflict("1. The web calls x.", "It does 1.")),
    )

    assert await stored(service, run) == [("blocking", "The flow and the contract disagree.")]


async def test_a_conflict_with_one_of_two_quotes_is_stored_advisory(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, run = await reviewing(
        service,
        meridian_store,
        reviewed(answers(), conflict("1. The web calls x.", "No such words.")),
    )

    [(severity, body)] = await stored(service, run)
    assert (severity, body) == ("advisory", "(quote not found) The flow and the contract disagree.")


async def test_a_quote_with_folded_white_space_and_emphasis_passes(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, run = await reviewing(
        service, meridian_store, reviewed(answers(), finding("The  *web*\ncalls **x**."))
    )

    assert await stored(service, run) == [("blocking", "The flow has no error step.")]


def test_a_quote_that_drops_the_backticks_of_a_code_span_passes():
    rules = load_declaration().normalization
    assert quoted("calls open_session once", ["It calls `open_session` once."], rules)
    assert not quoted("calls open_session twice", ["It calls `open_session` once."], rules)


async def test_a_code_finding_needs_no_quote(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The builder's owner pile is a code finding: blocking with no quote. The model's own
    finding, with no quote, beside it is advisory."""
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    model = {**finding(None), "section": "open-questions"}
    fake = FakeEngine([built(block), builder_reviewed(sort(1, "owner"), new_items=[model])])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    got = sorted((t.severity, bodies[t.id][:18]) for t in await service.threads(doc_id))
    assert got == [("advisory", "(quote not found) "), ("blocking", "[plannable] Questi")]


def routed(quote: str | None) -> dict[str, Any]:
    return {**finding(quote), "parent_item": "REQ-ACME-001", "note": "The REQ is wrong."}


async def parent_threads(service: AuthoringService, run: Any) -> list[tuple[str, str]]:
    """(severity, first message body) of each item the run routed onto the parent."""
    parent_id = (await service.document_view(run.document_id)).document.parent_id
    assert parent_id is not None
    bodies = {m.thread_id: m.body for m in await service.thread_messages(parent_id)}
    return [
        (t.severity, bodies[t.id])
        for t in await service.threads(parent_id)
        if t.origin_document_id == run.document_id
    ]


async def test_a_routed_finding_that_quotes_the_parent_stays_blocking(
    service: AuthoringService, meridian_store: MeridianStore
):
    """ "It does 1." is in the FRD (the parent)."""
    _, run = await reviewing(service, meridian_store, reviewed(answers(), routed("It does 1.")))

    assert (run.state, run.attempts) == ("succeeded", 1)
    assert await parent_threads(service, run) == [("blocking", "The REQ is wrong.")]


async def test_a_routed_finding_with_no_valid_quote_is_a_repair(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The cite rule (design-evidence §2.1) can make a routed item blocking: its quote is
    a repair, not a downgrade (owner ruling A)."""
    fake, run = await reviewing(
        service,
        meridian_store,
        reviewed(answers(), routed(None) | {"class": "conflict"}),
        reviewed(answers(), routed("It does 1.")),
    )

    assert (run.state, run.attempts) == ("succeeded", 2)
    assert "review-quote-missing" in fake.sessions[0][3].prompts[1]
    assert "or a decision that the prompt gives" in fake.sessions[0][3].prompts[1]
    assert await parent_threads(service, run) == [("blocking", "The REQ is wrong.")]
