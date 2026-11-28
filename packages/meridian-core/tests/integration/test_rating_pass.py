"""The rating pass (rating-pass §3, MERIDIAN-91): after a review's output passes its checks, a
`rate` session rates the review's findings, and code stores the rater's rating."""

from typing import Any
from uuid import UUID

import pytest
from test_builder_pass import built, header, reviewed, sort
from test_draft_runner import FakeEngine
from test_low_level_sources import low
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import quotable_texts
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

WHY = "An outage while the page polls is probable."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def rated(*entries: tuple[int, str]) -> EngineTurn:
    return turn({"ratings": [{"n": n, "rating": r, "why": WHY} for n, r in entries]})


async def a_quote(store: MeridianStore, doc_id: UUID) -> str:
    """Words of the document, so that a finding's quote is found."""
    content = (await store.latest_revision(doc_id)).content  # type: ignore[union-attr]
    return quotable_texts(load_declaration(), StoredContent.model_validate(content))[0]


def finding(quote: str, rating: str = "advisory", note: str = "The flow has no error step."):
    return {"kind": "finding", "rating": rating, "section": "open-questions", "item": None,
            "note": note, "class": "missing", "quote": quote, "quote_other": None}  # fmt: skip


async def review_with(
    service: AuthoringService,
    store: MeridianStore,
    script: list[Any],
    *,
    on: bool = True,
    limits: dict[str, Limits] | None = None,
) -> tuple[UUID, FakeEngine, Any]:
    """The first review of a low-level TDD (the builder pass first) that plays `script`; its
    first entry is a function of (the open-questions block, a quote of the document)."""
    doc_id = await low(service, store)
    block, quote = await header(store, doc_id, "open-questions"), await a_quote(store, doc_id)
    await service.request_review(doc_id, operator())
    fake = FakeEngine(script[0](block, quote) + script[1:])
    runs = DraftRunner(service, load_declaration(), fake, rating_pass=on, limits=limits)
    await runs.start_review(doc_id)
    await runs.wait_idle()
    review = next(r for r in await service.runs_for(doc_id) if r.verb == "review")
    return doc_id, fake, review


async def stored(service: AuthoringService, doc_id: UUID) -> list[tuple[str, str]]:
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    return sorted((t.severity, bodies[t.id]) for t in await service.threads(doc_id))


async def test_with_the_switch_off_no_rater_session_opens(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote)])]

    doc_id, fake, review = await review_with(service, meridian_store, [first], on=False)

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert "rating" not in review.usage
    assert [s for s, _ in await stored(service, doc_id)] == ["advisory"]


async def test_the_rater_raises_an_advisory_finding_to_blocking(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote)])]

    doc_id, fake, review = await review_with(
        service, meridian_store, [first, rated((1, "blocking"))]
    )

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review", "rate"]  # the engine picks the rater's profile
    assert await stored(service, doc_id) == [
        ("blocking", f"The flow has no error step. (Rating pass: {WHY})")
    ]
    assert review.usage["new_blocking"] == 1  # counted after the pass
    rating = review.usage["rating"]
    assert rating["state"] == "ok" and rating["rated"] == 1
    assert rating["changes"] == [{"n": 1, "from": "advisory", "to": "blocking"}]
    assert {"rate-system.md", "rate.md"} <= set(review.usage["prompts"])
    _, system, _, session = fake.sessions[2]
    assert "You rate the findings of a review" in system
    assert session.tools == () and session.closed
    assert "The flow has no error step." in session.prompts[0]
    assert '"rating"' not in session.prompts[0]  # blind: the review's rating is not sent


async def test_an_unchanged_rating_keeps_its_note(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote, "blocking")])]

    doc_id, _, review = await review_with(service, meridian_store, [first, rated((1, "blocking"))])

    assert await stored(service, doc_id) == [("blocking", "The flow has no error step.")]
    assert review.usage["rating"]["changes"] == []


async def test_owner_quote_not_found_and_goals_fit_findings_are_not_sent(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Items 1 (goals-fit), 2 (quote not found) and 3 (owner) keep their rating; only item 4,
    the agent-call, goes to the rater."""

    def first(block: str, quote: str) -> list[Any]:
        return [
            built(block, block),
            reviewed(
                sort(1, "owner"),
                sort(2, "agent-call", call="Retry 3 times."),
                new_items=[
                    finding(quote, note="[goals-fit] It does not serve G1."),
                    finding("No such words.", "blocking"),
                ],
            ),
        ]

    doc_id, fake, review = await review_with(
        service, meridian_store, [first, rated((4, "blocking"))]
    )

    prompt = fake.sessions[2][3].prompts[0]
    assert '"n": 4' in prompt and "Question 2?" in prompt
    assert not any(f'"n": {n}' in prompt for n in (1, 2, 3))
    assert review.usage["rating"]["rated"] == 1
    got = [(s, b[:22]) for s, b in await stored(service, doc_id)]
    assert sorted(got) == [
        ("advisory", "(quote not found) The "),
        ("advisory", "[goals-fit] It does no"),
        ("blocking", "[plannable] Question 1"),
        ("blocking", "[plannable] Question 2"),
    ]


async def test_a_rater_output_with_a_missing_n_gets_one_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote), finding(quote)])]

    doc_id, fake, review = await review_with(
        service,
        meridian_store,
        [first, rated((1, "blocking")), rated((1, "blocking"), (2, "advisory"))],
    )

    session = fake.sessions[2][3]
    assert len(session.prompts) == 2 and "finding 2 has no entry" in session.prompts[1]
    assert review.usage["rating"]["state"] == "ok"
    assert [s for s, _ in await stored(service, doc_id)] == ["advisory", "blocking"]


async def test_a_rater_that_fails_twice_leaves_the_reviews_ratings(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote)])]

    doc_id, fake, review = await review_with(
        service, meridian_store, [first, rated((1, "urgent")), turn(None)]
    )

    assert review.state == "succeeded"
    assert len(fake.sessions[2][3].prompts) == 2  # at most 2 turns
    assert "'urgent' is not a rating" in fake.sessions[2][3].prompts[1]
    assert await stored(service, doc_id) == [("advisory", "The flow has no error step.")]
    rating = review.usage["rating"]
    assert rating["state"] == "failed" and rating["reason"] == "no structured output"
    assert review.usage["new_blocking"] == 0


async def test_a_why_with_a_control_character_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The service refuses such a note, and the review cannot repair a note it did not write."""

    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote)])]

    bad = turn({"ratings": [{"n": 1, "rating": "blocking", "why": "Probable.\r"}]})
    _, fake, review = await review_with(
        service, meridian_store, [first, bad, rated((1, "blocking"))]
    )

    assert "control character" in fake.sessions[2][3].prompts[1]
    assert review.usage["rating"]["state"] == "ok"


async def test_with_too_little_time_left_the_rater_does_not_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote)])]

    _, fake, review = await review_with(
        service, meridian_store, [first], limits={"review": Limits(time_cap_seconds=50)}
    )

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert review.usage["rating"]["state"] == "failed"
