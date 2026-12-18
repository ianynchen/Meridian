"""The completeness pass (completeness-pass §3, MERIDIAN-91): in a full review of a low-level TDD,
after the review's output passes its checks, a `complete` session looks for what the document
does not say. Its gaps become findings of the same review: rated, stored and explained like the
review's own, so the owner can reject a wrong one."""

import asyncio
from typing import Any
from uuid import UUID

import pytest
from test_builder_pass import built, reviewed
from test_design_runner import detailing
from test_draft_runner import FakeEngine
from test_explain_pass import explained, part
from test_low_level_sources import low
from test_rating_pass import a_quote, finding, rated
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import passes as passes_module
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.review import _Marker, _ReviewRuns
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.evidence import parse_cite
from meridian.application.identity import operator
from meridian.domain.docmodel import DocFinding

NAMES = "[complete: names] The step uses Loan.due, but the Loan entity has no field due."
ENDINGS = "[complete: endings] The time-out ending does not release the copy."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def gap(quote: str | None, note: str = NAMES, item: str | None = None) -> dict[str, Any]:
    return {"section": "open-questions", "item": item, "note": note, "quote": quote,
            "rating": "blocking"}  # fmt: skip


def completed(*gaps: dict[str, Any]) -> EngineTurn:
    return turn({"gaps": list(gaps)})


async def review_with(
    service: AuthoringService,
    store: MeridianStore,
    script: list[Any],
    *,
    on: bool = True,
    rating: bool = False,
    explain: bool = False,
    limits: dict[str, Limits] | None = None,
) -> tuple[UUID, FakeEngine, Any]:
    """The first review of a low-level TDD (full; the builder pass first) that plays `script`;
    its first entry is a function of a quote of the document."""
    doc_id = await low(service, store)
    quote = await a_quote(store, doc_id)
    await service.request_review(doc_id, operator())
    fake = FakeEngine(script[0](quote) + script[1:])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(
            rating_pass=rating, explain_pass=explain, completeness_pass=on, limits=limits or {}
        ),
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    run = next(r for r in await service.runs_for(doc_id) if r.verb == "review")
    return doc_id, fake, run


async def notes(service: AuthoringService, doc_id: UUID) -> list[tuple[str, str, str]]:
    """Each stored item's severity, class and note, sorted by note (one transaction stores
    them all, so they have no order to compare)."""
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    threads = await service.threads(doc_id)
    return sorted(((t.severity, str(t.class_), bodies[t.id]) for t in threads), key=lambda r: r[2])


def one_finding(quote: str) -> list[Any]:
    return [built(), reviewed(new_items=[finding(quote)])]


async def test_with_the_switch_off_no_complete_session_opens(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, fake, run = await review_with(service, meridian_store, [one_finding], on=False)

    assert run.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    assert "complete" not in run.usage


async def test_the_gaps_come_after_the_reviews_items_and_are_rated_and_explained(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A gap is a finding like the review's own: the rater and the explain session see it, and
    it counts in `new_blocking`, so the next review is full."""
    seen: dict[str, str] = {}

    def first(quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(quote)

    async def gaps(session: Any) -> EngineTurn:
        return completed(gap(seen["quote"]), gap(seen["quote"], ENDINGS))

    doc_id, fake, run = await review_with(
        service,
        meridian_store,
        [
            first,
            gaps,
            rated((1, "advisory"), (2, "blocking"), (3, "advisory")),
            explained(part(1), part(2), part(3)),
        ],
        rating=True,
        explain=True,
    )

    assert run.state == "succeeded", (run.reason, run.usage.get("attempt_log"))
    assert fake.verbs == ["builder", "review", "complete", "rate", "explain"]
    rate_prompt = fake.sessions[3][3].prompts[0]
    # the review's item is 1; the gaps come after it, in their order
    at = [rate_prompt.index(n) for n in ('"n": 1', "no error step", '"n": 2', "Loan.due", '"n": 3')]
    assert at == sorted(at)
    assert run.usage["rating"]["rated"] == 3 and run.usage["explain"]["explained"] == 3
    # the rater set the endings gap advisory: its note ends with the rater's why
    [own, endings, names] = await notes(service, doc_id)
    assert names == ("blocking", "missing", NAMES)
    assert endings[:2] == ("advisory", "missing")
    assert endings[2].startswith(ENDINGS + " (Rating pass: ")
    assert own == ("advisory", "missing", "The flow has no error step.")
    assert run.usage["new_blocking"] == 1
    usage = run.usage["complete"]
    assert usage["state"] == "ok" and usage["gaps"] == 2 and usage["dropped"] == []
    assert usage["by_check"] == {"names": 1, "endings": 1}
    assert {"complete-system.md", "complete.md"} <= set(run.usage["prompts"])
    _, system, _, session = fake.sessions[2]
    assert "You find what is missing" in system and "1. **Endings.**" in system
    assert [t.name for t in session.tools] == ["read_items"] and session.closed
    prompt = session.prompts[0]
    assert "# The document" in prompt and "The flow has no error step." in prompt
    assert "# The open items" in prompt


async def test_a_narrow_review_does_not_run_the_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The four checks need the whole document: a narrow re-check reads a slice."""
    doc_id = await low(service, meridian_store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(), reviewed(), completed(), turn(review())])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(completeness_pass=True)
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    await service.request_review(doc_id, operator())
    second = await chains.start_review(doc_id)
    await chains.wait_idle()
    second = await service.get_run(second.id)

    assert second.state == "succeeded" and second.usage["review_scope"] == "narrow"
    assert fake.verbs == ["builder", "review", "complete", "review"]
    assert "complete" not in second.usage


async def test_a_tdd_review_does_not_run_the_pass(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The four checks are about operations, flows and their endings: a low-level TDD only."""
    tdd_id = await detailing(service, meridian_store)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([turn(review(coherence=answers()))])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(completeness_pass=True)
    )
    chains = RunCoordinator(runs)
    run = await chains.start_review(tdd_id)
    await chains.wait_idle()
    run = await service.get_run(run.id)

    assert run.state == "succeeded" and run.usage["review_scope"] == "full"
    assert fake.verbs == ["review"] and "complete" not in run.usage


async def test_a_gap_that_fails_a_check_is_repaired_once_and_then_dropped_alone(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Gap 1 is repaired; gap 2 still names no block after its repair and is dropped; gap 3
    passed from the start. A bad gap never makes `apply_review` refuse the review."""
    seen: dict[str, str] = {}

    def first(quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(quote)

    async def bad(session: Any) -> EngineTurn:
        q = seen["quote"]
        return completed(gap(q, item="NOPE-01"), gap(q, item="NOPE-02"), gap(q, ENDINGS))

    async def repaired(session: Any) -> EngineTurn:
        q = seen["quote"]
        return completed(gap(q), gap(q, item="NOPE-02"), gap(q, ENDINGS))

    doc_id, fake, run = await review_with(service, meridian_store, [first, bad, repaired])

    assert run.state == "succeeded"
    session = fake.sessions[2][3]
    assert len(session.prompts) == 2
    assert "gap 1: " in session.prompts[1] and "gap 2: " in session.prompts[1]
    assert "gap 3: " not in session.prompts[1]
    usage = run.usage["complete"]
    assert usage["state"] == "ok" and usage["gaps"] == 2
    assert [d["n"] for d in usage["dropped"]] == [2] and usage["dropped"][0]["problems"]
    assert usage["by_check"] == {"names": 1, "endings": 1}
    assert [n for _, _, n in await notes(service, doc_id)] == sorted(
        ["The flow has no error step.", NAMES, ENDINGS]
    )


async def test_a_gap_whose_quote_is_not_in_the_text_is_stored_advisory(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The quote rule of the review applies: the owner sees that no words back the gap."""
    doc_id, _, run = await review_with(
        service, meridian_store, [one_finding, completed(gap("No such words."))]
    )

    assert run.state == "succeeded" and run.usage["complete"]["gaps"] == 1
    assert ("advisory", "missing", f"(quote not found) {NAMES}") in await notes(service, doc_id)


async def test_the_evidence_rows_stay_linked_to_their_threads_when_gaps_are_added(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """The rows link by position to the items `_evidence_output` saw; a gap after them must not
    shift the link (or break it)."""
    cite = "binnacle:DEC-0001"

    async def markers(self: Any, *args: Any) -> list[_Marker]:
        note = f"The code did not read {cite}."
        return [_Marker(parse_cite(cite), "open-questions", None, "hash", note=note)]

    monkeypatch.setattr(_ReviewRuns, "_markers", markers)
    seen: dict[str, str] = {}

    def first(quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(quote)

    async def gaps(session: Any) -> EngineTurn:
        return completed(gap(seen["quote"]))

    doc_id, _, run = await review_with(service, meridian_store, [first, gaps])

    assert run.state == "succeeded" and run.usage["complete"]["gaps"] == 1
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    [row] = await service.evidence.latest_evidence_checks(doc_id)
    assert row.result == "finding" and row.thread_id is not None
    assert bodies[row.thread_id] == f"The code did not read {cite}."
    assert len(bodies) == 3


async def test_a_repeated_attempt_does_not_run_the_pass_again(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    """When `apply_review` refuses the review's own output, the next attempt appends the gaps
    of the first: the run lock keeps the document the same, so the pass runs once."""
    apply = service.apply_review
    calls: list[int] = []

    async def refuse_once(*args: Any, **kwargs: Any) -> list[UUID]:
        calls.append(1)
        if len(calls) == 1:
            message = "the reply is blank"
            raise ChecksFailed(
                [
                    DocFinding(
                        code="door-blank", section=None, item=None, field=None, message=message
                    )
                ]
            )
        return await apply(*args, **kwargs)

    monkeypatch.setattr(service, "apply_review", refuse_once)
    seen: dict[str, str] = {}

    def first(quote: str) -> list[Any]:
        seen["quote"] = quote
        return [*one_finding(quote), completed(gap(quote)), reviewed(new_items=[finding(quote)])]

    doc_id, fake, run = await review_with(service, meridian_store, [first])

    assert run.state == "succeeded" and run.attempts == 2
    assert fake.verbs == ["builder", "review", "complete"]
    assert [n for _, _, n in await notes(service, doc_id)] == sorted(
        [NAMES, "The flow has no error step."]
    )
    assert run.usage["complete"]["gaps"] == 1


async def test_two_failed_turns_leave_the_review_succeeded_with_its_own_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, run = await review_with(
        service, meridian_store, [one_finding, turn(None), turn(None)]
    )

    assert run.state == "succeeded"
    assert len(fake.sessions[2][3].prompts) == 2  # at most 2 turns
    assert run.usage["complete"]["state"] == "failed" and run.usage["complete"]["gaps"] == 0
    assert [n for _, _, n in await notes(service, doc_id)] == ["The flow has no error step."]


async def test_a_session_past_its_time_cap_leaves_the_review_its_own_items(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(passes_module, "_COMPLETE_SECONDS", 0.05)

    async def hang(session: Any) -> EngineTurn:
        await asyncio.sleep(5)
        return completed()

    doc_id, fake, run = await review_with(service, meridian_store, [one_finding, hang])

    assert run.state == "succeeded"
    assert "time cap of 0.05 seconds" in run.usage["complete"]["reason"]
    assert fake.sessions[2][3].closed
    assert len(await notes(service, doc_id)) == 1


@pytest.mark.parametrize("error", [TimeoutError("control request"), RuntimeError("socket")])
async def test_an_engine_error_leaves_the_review_its_own_items(
    service: AuthoringService, meridian_store: MeridianStore, error: Exception
):
    doc_id, _, run = await review_with(service, meridian_store, [one_finding, error])

    assert run.state == "succeeded"
    usage = run.usage["complete"]
    assert usage["state"] == "failed" and str(error) in usage["reason"]
    assert len(await notes(service, doc_id)) == 1


async def test_after_a_turn_with_no_output_a_failing_gap_is_still_dropped_alone(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Turn 2 is the first output to check and no turn is left: the good gap stays (§3.4)."""
    seen: dict[str, str] = {}

    def first(quote: str) -> list[Any]:
        seen["quote"] = quote
        return one_finding(quote)

    async def second(session: Any) -> EngineTurn:
        return completed(gap(seen["quote"], ENDINGS), gap(seen["quote"], item="NOPE-01"))

    doc_id, fake, run = await review_with(service, meridian_store, [first, turn(None), second])

    assert run.state == "succeeded"
    assert len(fake.sessions[2][3].prompts) == 2
    usage = run.usage["complete"]
    assert usage["state"] == "ok" and usage["gaps"] == 1
    assert [d["n"] for d in usage["dropped"]] == [2]
    assert ENDINGS in [n for _, _, n in await notes(service, doc_id)]


async def test_with_too_little_time_left_the_complete_session_does_not_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The pass leaves the rating pass its least time: with 100 s of cap it does not start."""
    doc_id, fake, run = await review_with(
        service, meridian_store, [one_finding], limits={"review": Limits(time_cap_seconds=100)}
    )

    assert run.state == "succeeded"
    assert fake.verbs == ["builder", "review"]
    usage = run.usage["complete"]
    assert usage["state"] == "failed" and "seconds left of the run's time cap" in usage["reason"]
    assert len(await notes(service, doc_id)) == 1
