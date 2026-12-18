"""The rating pass (rating-pass §3, MERIDIAN-91): after a review's output passes its checks, a
`rate` session rates the review's findings, and code stores the rater's rating."""

import asyncio
import json
from typing import Any
from uuid import UUID

import pytest
from test_builder_pass import SUMMARY_OK, built, header, reviewed, sort
from test_draft_runner import FakeEngine
from test_low_level_sources import low
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import passes as passes_module
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.passes import _rate_items
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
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
    engine: type[FakeEngine] = FakeEngine,
) -> tuple[UUID, FakeEngine, Any]:
    """The first review of a low-level TDD (the builder pass first) that plays `script`; its
    first entry is a function of (the open-questions block, a quote of the document)."""
    doc_id = await low(service, store)
    block, quote = await header(store, doc_id, "open-questions"), await a_quote(store, doc_id)
    await service.request_review(doc_id, operator())
    fake = engine(script[0](block, quote) + script[1:])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(rating_pass=on, limits=limits or {}),
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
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


def one_finding(block: str, quote: str) -> list[Any]:
    return [built(), reviewed(new_items=[finding(quote)])]


async def test_a_rater_past_its_time_cap_fails_and_the_review_keeps_its_ratings(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(passes_module, "_RATE_SECONDS", 0.05)

    async def hang(session: Any) -> EngineTurn:
        await asyncio.sleep(5)
        return rated((1, "blocking"))

    doc_id, fake, review_run = await review_with(service, meridian_store, [one_finding, hang])

    assert review_run.state == "succeeded"
    assert review_run.usage["rating"]["state"] == "failed"
    assert "time cap of 0.05 seconds" in review_run.usage["rating"]["reason"]
    assert fake.sessions[2][3].closed
    assert [s for s, _ in await stored(service, doc_id)] == ["advisory"]


@pytest.mark.parametrize("error", [TimeoutError("control request"), RuntimeError("socket")])
async def test_an_engine_error_in_a_turn_fails_only_the_rating(
    service: AuthoringService, meridian_store: MeridianStore, error: Exception
):
    """An engine's own TimeoutError is not the rater's cap: it fails the pass, not the review."""
    doc_id, fake, review_run = await review_with(service, meridian_store, [one_finding, error])

    assert review_run.state == "succeeded"
    rating = review_run.usage["rating"]
    assert rating["state"] == "failed" and str(error) in rating["reason"]
    assert fake.sessions[2][3].closed
    assert [s for s, _ in await stored(service, doc_id)] == ["advisory"]


class NoRater(FakeEngine):
    async def open_session(self, **kwargs: Any) -> Any:
        if kwargs.get("verb") == "rate":
            raise TimeoutError("the SDK did not start")
        return await super().open_session(**kwargs)


class BadClose(FakeEngine):
    async def open_session(self, **kwargs: Any) -> Any:
        session = await super().open_session(**kwargs)
        if kwargs.get("verb") == "rate":

            async def close() -> None:
                raise RuntimeError("close failed")

            session.close = close
        return session


async def test_an_open_session_error_fails_only_the_rating(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, review_run = await review_with(service, meridian_store, [one_finding], engine=NoRater)

    assert review_run.state == "succeeded"
    assert fake.verbs == ["builder", "review"]  # the rater's open raised before it opened
    rating = review_run.usage["rating"]
    assert rating["state"] == "failed" and "the SDK did not start" in rating["reason"]


async def test_a_close_error_does_not_fail_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, review_run = await review_with(
        service, meridian_store, [one_finding, rated((1, "blocking"))], engine=BadClose
    )

    assert review_run.state == "succeeded"
    assert review_run.usage["rating"]["state"] == "ok"
    assert [s for s, _ in await stored(service, doc_id)] == ["blocking"]


async def test_an_empty_why_is_repaired(service: AuthoringService, meridian_store: MeridianStore):
    empty = turn({"ratings": [{"n": 1, "rating": "blocking", "why": "  "}]})
    _, fake, review_run = await review_with(
        service, meridian_store, [one_finding, empty, rated((1, "blocking"))]
    )

    assert "finding 1: why is empty" in fake.sessions[2][3].prompts[1]
    assert review_run.usage["rating"]["state"] == "ok"


async def test_the_raters_tokens_stay_out_of_the_runs_totals(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        out = review(coherence=[SUMMARY_OK], new_items=[finding(quote)])
        return [built(), turn(out, {"input_tokens": 7})]

    rater = turn({"ratings": [{"n": 1, "rating": "blocking", "why": WHY}]}, {"input_tokens": 100})
    _, _, review_run = await review_with(service, meridian_store, [first, rater])

    assert review_run.usage["input_tokens"] == 7
    assert review_run.usage["rating"]["tokens"] == {"input_tokens": 100}


async def test_a_code_finding_is_not_sent_to_the_rater(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The tool-limit finding (item 2) is the code's; only the review's item 1 is rated."""

    def first(block: str, quote: str) -> list[Any]:
        async def limited(session: Any) -> EngineTurn:
            session.tool_limit_reached = True
            return reviewed(new_items=[finding(quote)])

        return [built(), limited]

    doc_id, fake, review_run = await review_with(
        service, meridian_store, [first, rated((1, "blocking"))]
    )

    assert review_run.state == "succeeded"
    prompt = fake.sessions[2][3].prompts[0]
    assert '"n": 1' in prompt and '"n": 2' not in prompt
    assert review_run.usage["rating"]["rated"] == 1
    assert len(await stored(service, doc_id)) == 2


async def contents(service: AuthoringService, store: MeridianStore) -> tuple[Any, Any]:
    """The stored content of a low-level TDD and of its parent, the TDD."""
    doc_id = await low(service, store)
    content = (await store.latest_revision(doc_id)).content  # type: ignore[union-attr]
    parent = next(iter((await service.ancestors(doc_id)).values()))
    return StoredContent.model_validate(content), parent


async def test_a_routed_item_gets_the_parent_items_text(
    service: AuthoringService, meridian_store: MeridianStore
):
    stored_now, parent = await contents(service, meridian_store)
    section, entries = next((s, e) for s, e in parent.structured.items() if e and "id" in e[0])
    item = {**finding("q"), "parent_item": entries[0]["id"]}

    [entry] = json.loads(_rate_items([item], [0], stored_now, [parent], None))

    assert entry["parent"]["section"] == section
    assert entry["parent"]["id"] == entries[0]["id"]
    assert "block_id" not in entry["parent"] and "on" not in entry


async def test_a_section_finding_gets_the_item_lines_and_the_size_rule_cuts_them_first(
    service: AuthoringService, meridian_store: MeridianStore
):
    stored_now, parent = await contents(service, meridian_store)
    section = next(s for s, e in stored_now.structured.items() if e)
    item = {**finding("q"), "section": section}

    full = _rate_items([item], [0], stored_now, [parent], None)
    [entry] = json.loads(full)
    assert entry["on"]["section"] == section
    assert len(entry["on"]["items"]) == len(stored_now.structured[section])

    [cut] = json.loads(_rate_items([item], [0], stored_now, [parent], 1))
    assert "items" not in cut["on"] and cut["note"] == item["note"]
