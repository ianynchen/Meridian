"""The explain session (readable-items §3, MERIDIAN-91): after a review stores its items, an
`explain` session writes four readable parts for each finding, and code checks the quotes and
stores them on the item's thread."""

import asyncio
import json
from typing import Any
from uuid import UUID

import pytest
from test_builder_pass import built, header, reviewed, sort
from test_draft_runner import FakeEngine
from test_low_level_sources import low
from test_narrow_review import ADVISORY, CHOICE_OK, fixed
from test_rating_pass import a_quote, contents, finding, rated
from test_review_coherence import reviewed as reviewed_coherence
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import passes as passes_module
from meridian.application.assistants import sessions as sessions_module
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.passes import _explain_items
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import quotable_places
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

DROPPED = "(a quote was dropped: not in the text)"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def part(n: int, *says: tuple[str | None, str], absent: str | None = None) -> dict[str, Any]:
    return {"n": n, "background": f"Background {n}.", "plain": f"Plain {n}.",
            "says": [{"id": i, "quote": q} for i, q in says], "absent": absent,
            "effect": f"Effect {n}."}  # fmt: skip


def explained(*entries: dict[str, Any]) -> EngineTurn:
    return turn({"items": list(entries)})


async def an_item_quote(service: AuthoringService, doc_id: UUID) -> tuple[str, str]:
    """An item id of the parent (the low-level TDD has no item with an id yet) and words of one
    of that item's fields."""
    parent = next(iter((await service.ancestors(doc_id)).values()))
    ids = {str(e["block_id"]): str(e["id"]) for es in parent.structured.values() for e in es
           if "id" in e}  # fmt: skip
    block, _, text = next(p for p in quotable_places(load_declaration(), parent) if p[0] in ids)
    return ids[block], text


async def review_with(
    service: AuthoringService,
    store: MeridianStore,
    script: list[Any],
    *,
    on: bool = True,
    rating: bool = False,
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
        settings=RunnerSettings(rating_pass=rating, explain_pass=on, limits=limits or {}),
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    review = next(r for r in await service.runs_for(doc_id) if r.verb == "review")
    return doc_id, fake, review


async def explanations(service: AuthoringService, doc_id: UUID) -> dict[str, Any]:
    """Each item's note (its first 22 characters) with its stored explanation."""
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    return {bodies[t.id][:22]: t.explanation for t in await service.threads(doc_id)}


def one_finding(block: str, quote: str) -> list[Any]:
    return [built(), reviewed(new_items=[finding(quote)])]


async def test_with_the_switch_off_no_explain_session_opens(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, review = await review_with(service, meridian_store, [one_finding], on=False)

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert "explain" not in review.usage
    assert list((await explanations(service, doc_id)).values()) == [None]


async def test_an_explanation_is_stored_on_the_items_thread(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The owner reads the four parts under the note; the quote is the document's own words."""
    seen: dict[str, str] = {}

    def first(block: str, quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(block, quote)

    async def answer(session: Any) -> EngineTurn:
        return explained(part(1, (None, seen["quote"]), absent="It does not say X."))

    doc_id, fake, review = await review_with(service, meridian_store, [first, answer])

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review", "explain"]  # the engine picks its profile
    quote = seen["quote"]
    assert list((await explanations(service, doc_id)).values()) == [
        {
            "background": "Background 1.",
            "plain": "Plain 1.",
            "says": [{"id": None, "quote": quote}],
            "absent": "It does not say X.",
            "effect": "Effect 1.",
        }
    ]
    usage = review.usage["explain"]
    assert usage["state"] == "ok" and usage["explained"] == 1 and usage["dropped"] == []
    assert {"explain-system.md", "explain.md"} <= set(review.usage["prompts"])
    _, system, _, session = fake.sessions[2]
    assert "You explain the items of a review" in system
    assert [t.name for t in session.tools] == ["read_items"] and session.closed
    prompt = session.prompts[0]
    assert "# The document" in prompt and "The flow has no error step." in prompt
    assert '"rating"' not in prompt  # facts only: the rating is not sent


async def test_owner_and_goals_fit_items_are_explained_but_not_quote_not_found_or_code_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Item 1 (goals-fit), 3 (owner) and 4 (agent-call) are explained; item 2 (quote not found)
    and item 5 (the code's tool-limit finding) are not."""

    def first(block: str, quote: str) -> list[Any]:
        async def limited(session: Any) -> EngineTurn:
            session.tool_limit_reached = True
            return reviewed(
                sort(1, "owner"),
                sort(2, "agent-call", call="Retry 3 times."),
                new_items=[
                    finding(quote, note="[goals-fit] It does not serve G1."),
                    finding("No such words."),
                ],
            )

        return [built(block, block), limited]

    doc_id, fake, review = await review_with(
        service, meridian_store, [first, explained(part(1), part(3), part(4))]
    )

    prompt = fake.sessions[2][3].prompts[0]
    assert all(f'"n": {n}' in prompt for n in (1, 3, 4))
    assert not any(f'"n": {n}' in prompt for n in (2, 5))
    assert '"quote": null' in prompt  # a builder item has no quote
    assert review.usage["explain"]["explained"] == 3
    got = sorted((note, e is not None) for note, e in (await explanations(service, doc_id)).items())
    assert got == sorted(
        [
            ("[goals-fit] It does no", True),
            ("(quote not found) The ", False),
            ("[plannable] Question 1", True),
            ("[plannable] Question 2", True),
            (sessions_module._TOOL_LIMIT_NOTE[:22], False),
        ]
    )


async def test_a_quote_in_no_text_is_dropped_with_a_note(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Only the quotes are checked by code: a quote the owner cannot find is never shown."""
    doc_id, _, review = await review_with(
        service,
        meridian_store,
        [one_finding, explained(part(1, (None, "Words that no document has.")))],
    )

    [explanation] = (await explanations(service, doc_id)).values()
    assert explanation["says"] == [] and explanation["absent"] == DROPPED
    assert review.usage["explain"]["dropped"] == [{"n": 1, "quote": "Words that no document has."}]


async def test_a_quote_keeps_its_id_only_when_it_is_in_that_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    seen: dict[str, str] = {}

    def first(block: str, quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(block, quote)

    async def answer(session: Any) -> EngineTurn:
        doc = next(d for d in await service.list_documents() if d.doc_type == "low-level-tdd")
        item_id, words = await an_item_quote(service, doc.id)
        seen["item"], seen["words"] = item_id, words
        # the low-level TDD's words under the parent item's id, and that item's own words
        return explained(part(1, (item_id, seen["quote"]), (item_id, words)))

    doc_id, _, _ = await review_with(service, meridian_store, [first, answer])

    [explanation] = (await explanations(service, doc_id)).values()
    assert explanation["says"] == [
        {"id": None, "quote": seen["quote"]},
        {"id": seen["item"], "quote": seen["words"]},
    ]
    assert explanation["absent"] is None


async def test_a_missing_n_gets_one_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    def first(block: str, quote: str) -> list[Any]:
        return [built(), reviewed(new_items=[finding(quote), finding(quote)])]

    doc_id, fake, review = await review_with(
        service, meridian_store, [first, explained(part(1)), explained(part(1), part(2))]
    )

    session = fake.sessions[2][3]
    assert len(session.prompts) == 2 and "item 2 has no entry" in session.prompts[1]
    assert review.usage["explain"]["state"] == "ok"
    assert all(e is not None for e in (await explanations(service, doc_id)).values())


async def test_a_text_with_a_control_character_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    bad = {**part(1), "plain": "Plain.\r"}
    _, fake, review = await review_with(
        service, meridian_store, [one_finding, explained(bad), explained(part(1))]
    )

    assert "control character" in fake.sessions[2][3].prompts[1]
    assert review.usage["explain"]["state"] == "ok"


async def test_two_failed_turns_leave_the_review_succeeded_with_no_explanation(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, review = await review_with(
        service, meridian_store, [one_finding, explained(), turn(None)]
    )

    assert review.state == "succeeded"
    assert len(fake.sessions[2][3].prompts) == 2  # at most 2 turns
    assert review.usage["explain"]["state"] == "failed"
    assert list((await explanations(service, doc_id)).values()) == [None]


async def test_an_explain_session_past_its_time_cap_fails_only_the_explanation(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(passes_module, "_RATE_SECONDS", 0.05)

    async def hang(session: Any) -> EngineTurn:
        await asyncio.sleep(5)
        return explained(part(1))

    doc_id, fake, review = await review_with(service, meridian_store, [one_finding, hang])

    assert review.state == "succeeded"
    assert "time cap of 0.05 seconds" in review.usage["explain"]["reason"]
    assert fake.sessions[2][3].closed
    assert list((await explanations(service, doc_id)).values()) == [None]


@pytest.mark.parametrize("error", [TimeoutError("control request"), RuntimeError("socket")])
async def test_an_engine_error_fails_only_the_explanation(
    service: AuthoringService, meridian_store: MeridianStore, error: Exception
):
    doc_id, _, review = await review_with(service, meridian_store, [one_finding, error])

    assert review.state == "succeeded"
    usage = review.usage["explain"]
    assert usage["state"] == "failed" and str(error) in usage["reason"]
    assert list((await explanations(service, doc_id)).values()) == [None]


async def test_with_too_little_time_left_the_explain_session_does_not_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, review = await review_with(
        service, meridian_store, [one_finding], limits={"review": Limits(time_cap_seconds=50)}
    )

    assert review.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert review.usage["explain"]["state"] == "failed"


async def test_the_explain_session_runs_after_the_rating_pass_and_sees_its_note(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The explanation must describe the stored item, so it sees the rater's final note."""
    doc_id, fake, review = await review_with(
        service,
        meridian_store,
        [one_finding, rated((1, "blocking")), explained(part(1))],
        rating=True,
    )

    assert fake.verbs == ["builder", "review", "rate", "explain"]
    assert "(Rating pass: " in fake.sessions[3][3].prompts[0]
    assert review.usage["rating"]["state"] == "ok" and review.usage["explain"]["state"] == "ok"
    assert all(e is not None for e in (await explanations(service, doc_id)).values())


async def test_a_failed_write_leaves_the_review_succeeded_and_records_failed(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    async def refuse(rows: Any) -> None:
        raise RuntimeError("the store is down")

    monkeypatch.setattr(service, "set_explanations", refuse)
    doc_id, _, review = await review_with(
        service, meridian_store, [one_finding, explained(part(1))]
    )

    assert review.state == "succeeded"
    usage = review.usage["explain"]
    assert usage["state"] == "failed" and "the store is down" in usage["reason"]
    assert list((await explanations(service, doc_id)).values()) == [None]


async def test_the_size_rule_drops_the_items_blocks_first(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Over the budget the item keeps its note and quotes; only its block goes."""
    stored_now, parent = await contents(service, meridian_store)
    section = next(s for s, e in stored_now.structured.items() if e)
    items = [{**finding("q"), "section": section}, {**finding("q"), "section": section}]

    full = json.loads(_explain_items(items, [0, 1], stored_now, [parent], None))
    assert all("on" in e for e in full)

    cut = json.loads(_explain_items(items, [0, 1], stored_now, [parent], 1))
    assert [sorted(e) for e in cut] == [["class", "kind", "n", "note", "quote", "quote_other"]] * 2


async def test_a_narrow_review_sends_the_whole_document(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The review's own prompt holds a slice; the explanation needs the whole text."""
    tdd_id, _ = await fixed(service, meridian_store)
    finding_ = {**ADVISORY, "quote": "the team runs it already"}
    fake = FakeEngine([reviewed_coherence(CHOICE_OK, finding_), explained(part(1))])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(explain_pass=True, consistency_pass=False),
    )
    chains = RunCoordinator(runs)
    run = await chains.start_review(tdd_id)
    await chains.wait_idle()
    run = await service.get_run(run.id)

    assert run.state == "succeeded" and run.usage["review_scope"] == "narrow"
    assert fake.verbs == ["review", "explain"]
    assert "An order." not in fake.sessions[0][3].prompts[0]  # the review's slice
    assert "An order." in fake.sessions[1][3].prompts[0]  # the whole document
    assert run.usage["explain"]["state"] == "ok"
