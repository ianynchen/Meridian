"""The builder pass before the first low-level review (design-review-loop §5; R6, a trial): a
fresh planner session lists what a coding agent would have to guess, and the review that
follows sorts each question (`builder_sort`)."""

from typing import Any
from uuid import UUID

import pytest
from test_design_runner import detailing
from test_draft_runner import FakeEngine
from test_low_level_sources import low
from test_review_coherence import answers
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import quotable_texts
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

SUMMARY_OK = {"group": "summary", "result": "ok", "note": "It agrees."}
WHY = "The retry count changes the loop."


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def header(store: MeridianStore, doc_id: UUID, section: str) -> str:
    content = (await store.latest_revision(doc_id)).content  # type: ignore[union-attr]
    return str(content["section_headers"][section])


def built(*blocks: str) -> EngineTurn:
    """A builder turn with one question on each of `blocks`."""
    return turn(
        {
            "questions": [
                {"question": f"Question {n}?", "why": WHY, "block": b}
                for n, b in enumerate(blocks, 1)
            ]
        }
    )


def sort(n: int, pile: str, quote: str | None = None, call: str | None = None) -> dict[str, Any]:
    return {"n": n, "pile": pile, "quote": quote, "call": call}


def reviewed(*sorted_: dict[str, Any], **over: Any) -> EngineTurn:
    out = review(coherence=[SUMMARY_OK], **over)
    if sorted_:
        out["builder_sort"] = list(sorted_)
    return turn(out)


async def first_review(
    service: AuthoringService,
    store: MeridianStore,
    *script: Any,
    limits: dict[str, Limits] | None = None,
) -> tuple[UUID, FakeEngine, DraftRunner]:
    doc_id = await low(service, store)
    await service.request_review(doc_id, operator())
    fake = FakeEngine(list(script))
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(limits=limits or {})
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    return doc_id, fake, runs


async def runs_by_verb(service: AuthoringService, doc_id: UUID) -> dict[str, Any]:
    return {r.verb: r for r in await service.runs_for(doc_id)}


async def test_first_review_of_a_low_level_tdd_runs_the_builder_first(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(block), reviewed(sort(1, "agent-call", call="Retry 3 times."))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    started = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert started.verb == "builder"
    assert fake.verbs == ["builder", "review"]
    done = await runs_by_verb(service, doc_id)
    assert done["builder"].state == "succeeded" and done["review"].state == "succeeded"
    (_, system, _, builder), (_, _, _, reviewer) = fake.sessions
    assert "You are the planner" in system
    assert [t.name for t in builder.tools] == ["read_items"]  # D6
    assert "<!-- mdid:" in builder.prompts[0]  # the document
    assert "# The items on the document" not in builder.prompts[0]  # no item threads
    assert done["builder"].usage["builder"]["questions"] == [
        {"question": "Question 1?", "why": WHY, "block": block, "session": fake.sessions[0][0]}
    ]
    assert "The planner's questions" in reviewer.prompts[0]
    assert "Question 1?" in reviewer.prompts[0]


async def test_the_review_starts_after_the_builder_run_ends(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, _ = await first_review(service, meridian_store, built(), reviewed())

    done = await runs_by_verb(service, doc_id)
    assert done["builder"].ended_at is not None
    assert done["builder"].ended_at <= done["review"].started_at  # the run lock


async def test_a_failed_builder_run_still_starts_the_review(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, fake, _ = await first_review(
        service, meridian_store, turn(None), reviewed(), limits={"builder": Limits(max_attempts=1)}
    )

    done = await runs_by_verb(service, doc_id)
    assert done["builder"].state == "failed"
    assert done["review"].state == "succeeded"
    assert "The planner's questions" not in fake.sessions[1][3].prompts[0]
    assert "builder pass failed" in done["review"].usage["result"]  # the page shows it


async def test_a_second_review_runs_no_builder(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id, _, _ = await first_review(service, meridian_store, built(), reviewed())
    await service.request_review(doc_id, operator(), full=True)
    fake = FakeEngine([reviewed()])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    started = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]
    assert (await service.get_run(started.id)).state == "succeeded"


async def test_a_tdd_review_runs_no_builder(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([turn(review(coherence=answers()))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    started = await chains.start_review(tdd_id)
    await chains.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]
    assert (await service.get_run(started.id)).state == "succeeded"


async def test_an_unsorted_question_is_a_repair(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    call = "Retry 3 times."
    fake = FakeEngine(
        [
            built(block, block),
            reviewed(sort(1, "agent-call", call=call)),
            reviewed(sort(1, "agent-call", call=call), sort(2, "agent-call", call=call)),
        ]
    )
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["review"].state == "succeeded" and done["review"].attempts == 2
    repair = fake.sessions[1][3].prompts[1]
    assert "builder-unsorted" in repair and "question 2" in repair


async def test_owner_pile_raises_a_blocking_plannable_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    fake = FakeEngine(
        [
            built(block, block),
            reviewed(sort(1, "owner"), sort(2, "agent-call", call="Retry 3 times.")),
        ]
    )
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    threads = {t.severity: t for t in await service.threads(doc_id)}
    assert set(threads) == {"blocking", "advisory"}
    assert threads["blocking"].block_id == block
    bodies = {m.thread_id: m.body for m in await service.thread_messages(doc_id)}
    assert bodies[threads["blocking"].id].startswith("[plannable] Question 1?")
    assert WHY in bodies[threads["blocking"].id]
    assert bodies[threads["advisory"].id].startswith("[plannable] Question 2?")
    assert "Retry 3 times." in bodies[threads["advisory"].id]
    assert "Proposed call" not in bodies[threads["blocking"].id]


async def test_an_owner_entry_with_a_call_shows_the_proposed_call(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(block), reviewed(sort(1, "owner", call="Use the loop clock."))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    (thread,) = await service.threads(doc_id)
    assert thread.severity == "blocking"
    (body,) = [m.body for m in await service.thread_messages(doc_id)]
    assert body.endswith("Proposed call: Use the loop clock.")


async def test_answered_pile_with_a_bad_quote_is_a_repair(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    fake = FakeEngine(
        [
            built(block),
            reviewed(sort(1, "answered", quote="Words that are not in the document.")),
            reviewed(sort(1, "owner")),
        ]
    )
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["review"].state == "succeeded" and done["review"].attempts == 2
    assert "builder-quote" in fake.sessions[1][3].prompts[1]


async def test_builder_counts_by_pile_in_usage(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    quote = "COMP-ACME-01"  # the parent-tdd-link item names its component
    fake = FakeEngine(
        [
            built(block, block, block),
            reviewed(
                sort(1, "answered", quote=quote),
                sort(2, "agent-call", call="Retry 3 times."),
                sort(3, "owner"),
            ),
        ]
    )
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["review"].state == "succeeded"
    assert done["builder"].usage["builder"]["piles"] == {
        "answered": 1,
        "agent-call": 1,
        "owner": 1,
        "parent": 0,  # the pile of a plan's review
        "asked": 0,  # an item of the document asks it already
    }
    assert len(await service.threads(doc_id)) == 2  # an answered question raises no item


async def test_a_failed_review_reuses_the_builder_run_of_the_same_revision(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(block), turn(None)])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(limits={"review": Limits(max_attempts=1)}),
    )
    chains = RunCoordinator(runs)
    await chains.start_review(doc_id)
    await chains.wait_idle()
    assert (await runs_by_verb(service, doc_id))["review"].state == "failed"
    await service.request_review(doc_id, operator())
    fake = FakeEngine([reviewed(sort(1, "owner"))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    started = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert started.verb == "review" and fake.verbs == ["review"]
    assert "Question 1?" in fake.sessions[0][3].prompts[0]
    assert (await service.get_run(started.id)).state == "succeeded"
    assert sum(r.verb == "builder" for r in await service.runs_for(doc_id)) == 1


async def test_an_answered_quote_may_come_from_any_ancestor(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    block = await header(meridian_store, doc_id, "open-questions")
    await service.request_review(doc_id, operator())
    declaration = load_declaration()
    parent, *grand = (await service.ancestors(doc_id)).values()
    near = set(quotable_texts(declaration, parent))
    quote = next(t for a in grand for t in quotable_texts(declaration, a) if t not in near)
    fake = FakeEngine([built(block), reviewed(sort(1, "answered", quote=quote))])
    runs = DraftRunner(service, declaration, fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    done = await runs_by_verb(service, doc_id)
    assert done["review"].state == "succeeded" and done["review"].attempts == 1


@pytest.mark.parametrize("by", ["block_id", "id"])  # final review M4: the item id too
async def test_a_question_on_a_structured_entry_is_on_that_item(
    service: AuthoringService, meridian_store: MeridianStore, by: str
):
    doc_id = await low(service, meridian_store)
    await add(service, meridian_store, doc_id, "design-decisions",
              {"question": "Which queue?", "state": "pending", "alternatives": "Alternatives."})  # fmt: skip
    content = (await meridian_store.latest_revision(doc_id)).content  # type: ignore[union-attr]
    [entry] = content["structured"]["design-decisions"]
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(str(entry[by])), reviewed(sort(1, "owner"))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    [thread] = await service.threads(doc_id)
    assert thread.block_id == entry["block_id"]


async def test_a_question_on_a_parent_block_goes_to_open_questions(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await low(service, meridian_store)
    parent, *_ = (await service.ancestors(doc_id)).values()
    parent_block = next(iter(parent.section_headers.values()))
    await service.request_review(doc_id, operator())
    fake = FakeEngine([built(parent_block), reviewed(sort(1, "owner"))])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    await chains.start_review(doc_id)
    await chains.wait_idle()

    [thread] = await service.threads(doc_id)
    assert thread.block_id == await header(meridian_store, doc_id, "open-questions")


async def test_a_builder_at_its_tool_limit_says_so(
    service: AuthoringService, meridian_store: MeridianStore
):
    async def limited(session: Any) -> EngineTurn:
        session.tool_limit_reached = True
        return built()

    doc_id, _, _ = await first_review(service, meridian_store, limited, reviewed())

    builder = (await runs_by_verb(service, doc_id))["builder"]
    assert builder.usage["builder"]["tool_limit"] is True
