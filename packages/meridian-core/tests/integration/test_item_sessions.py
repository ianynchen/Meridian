"""Each item knows the agent session that wrote it (`thread.session_id`, MERIDIAN-256): the
appraisal counts the items by the prompts of that session, so a wrong id makes a wrong count.
An item that code writes has no session."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

from test_builder_pass import built, reviewed, sort
from test_completeness_pass import completed, gap, one_finding, review_with
from test_describe_runner import tdd
from test_draft_runner import FakeEngine, FakeSession, new_prd, payload
from test_draft_runner import runner as drafting
from test_explain_pass import explained, part
from test_extract_runner import features
from test_frd import G1, G2, prd
from test_integration_plan_checks import Integration
from test_integration_plan_checks import design as integration  # noqa: F401
from test_low_level_sources import low
from test_low_level_state import C2, Design, design, service  # noqa: F401
from test_narrow_review import fixed, hand_edit, narrow
from test_plan_executor import ASKED, FLOW
from test_plan_fix_loop import written
from test_rating_pass import a_quote, finding, rated
from test_research_runner import SubjectEngine, claim, found, joined
from test_research_runner import runner as research_runner
from test_review_runner import review
from test_revise_runner import output, problem_block, saved_prd, turn
from test_routing import routed
from test_run_traces import recorded
from test_session_prompts import LOST
from test_system_review_runner import finding as plan_finding
from test_system_review_runner import out
from test_system_review_service import item_of
from test_tdd_ratify import chain

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.sessions import signed
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

QUOTE_LINE = "The flow has no error step."


async def sessions_of(service: AuthoringService, doc_id: UUID) -> dict[str, str | None]:
    """The session of each item of the document, by the item's note."""
    notes: dict[UUID, str] = {}
    for message in await service.thread_messages(doc_id):
        notes.setdefault(message.thread_id, message.body)
    return {notes[t.id]: t.session_id for t in await service.threads(doc_id)}


async def run_id(service: AuthoringService, doc_id: UUID, verb: str) -> str:
    return next(str(r.id) for r in await service.runs_for(doc_id) if r.verb == verb)


def test_only_the_items_of_an_output_are_signed() -> None:
    given = {"new_items": [{"note": "a"}], "questions": ["text"], "coherence": [{"group": "g"}]}
    assert signed(given, "s-1") == {
        "new_items": [{"note": "a", "session": "s-1"}],
        "questions": ["text"],
        "coherence": [{"group": "g"}],
    }
    assert given["new_items"] == [{"note": "a"}]  # a copy


async def test_a_review_item_has_the_session_of_the_review(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id, _, run = await review_with(service, meridian_store, [one_finding], on=False)
    assert await sessions_of(service, doc_id) == {QUOTE_LINE: str(run.id)}


async def test_after_a_lost_session_the_item_has_the_new_session(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    def script(quote: str) -> list[Any]:
        return [built(), LOST, reviewed(new_items=[finding(quote)])]

    doc_id, fake, run = await review_with(service, meridian_store, [script], on=False)
    _, first, second = [session[0] for session in fake.sessions]
    assert first == str(run.id) != second
    assert await sessions_of(service, doc_id) == {QUOTE_LINE: second}


async def test_one_review_run_stores_items_of_several_sessions(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await low(service, meridian_store)
    quote = await a_quote(meridian_store, doc_id)
    own = reviewed(sort(1, "owner"), new_items=[finding(quote)])
    fake = FakeEngine([built("none"), own, completed(gap(quote))])
    runs = DraftRunner(
        service, load_declaration(), recorded(fake, meridian_store),
        settings=RunnerSettings(completeness_pass=True),
    )  # fmt: skip
    chains = RunCoordinator(runs)
    await service.request_review(doc_id, operator())
    await chains.start_review(doc_id)
    await chains.wait_idle()

    items = await sessions_of(service, doc_id)
    by_verb = {}
    for verb in ("builder", "review"):
        for row in await meridian_store.agent_sessions(UUID(await run_id(service, doc_id, verb))):
            by_verb[row.verb] = row.session_id
    assert len(set(by_verb.values())) == 3
    of = {start: next(s for n, s in items.items() if n.startswith(start))
          for start in (QUOTE_LINE, "[plannable]", "[complete: names]")}  # fmt: skip
    assert len(items) == 3
    assert of == {
        QUOTE_LINE: by_verb["review"],
        "[plannable]": by_verb["builder"],
        "[complete: names]": by_verb["complete"],
    }


async def test_a_coding_agents_question_has_the_session_of_its_work_order(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    """The gap that the owner answers and the fault of the parent have the executor's session;
    the list of the agent's calls, which code joins, has none."""
    plan_id = await written(service, design)
    asks = turn({"questions": [{**ASKED, "question": f"{q}?"} for q in ("A", "B", "C")]})
    entry = {"call": None, "quote": None, "parent_item": None, "home": None}
    sorted_ = [
        {**entry, "n": 1, "pile": "owner", "home": "plan"},
        {**entry, "n": 2, "pile": "parent", "parent_item": FLOW},
        {**entry, "n": 3, "pile": "agent-call", "call": "The orders page."},
    ]
    fake = FakeEngine([asks, turn(review(builder_sort=sorted_))])
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake))
    await chains.start_review(plan_id)
    await chains.wait_idle()

    executor = fake.sessions[0][0]
    own = await sessions_of(service, plan_id)
    assert {note[:15]: session for note, session in own.items()} == {
        "[plannable] A? ": executor,
        "The agent's cal": None,
    }
    assert [t.session_id for t in await service.raised_on_parent(plan_id)] == [executor]
    assert not any(executor in p for p in fake.sessions[1][3].prompts)


async def test_an_item_that_code_writes_has_no_session(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    tdd_id, item_id = await fixed(service, meridian_store)
    await hand_edit(service, meridian_store, tdd_id, "design-decisions", rationale="Managed.")
    _, run = await narrow(service, tdd_id, turn(review()))
    assert run.state == "succeeded"
    [landed] = [t for t in await service.threads(tdd_id) if t.id != item_id]
    assert landed.session_id is None


async def test_the_finding_at_the_tool_limit_has_no_session(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    async def limited(session: FakeSession) -> EngineTurn:
        session.tool_limit_reached = True
        quote = await a_quote(meridian_store, doc_id)
        return reviewed(new_items=[finding(quote)])

    doc_id = await low(service, meridian_store)
    await service.request_review(doc_id, operator())
    chains = RunCoordinator(
        DraftRunner(service, load_declaration(), FakeEngine([built(), limited]))
    )
    await chains.start_review(doc_id)
    await chains.wait_idle()
    items = await sessions_of(service, doc_id)
    assert items.pop(QUOTE_LINE) == await run_id(service, doc_id, "review")
    assert list(items.values()) == [None]


async def test_a_routed_item_keeps_its_session(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id, frd_id, _ = await chain(service, meridian_store)
    item = routed("NFR-ACME-001", section="features")
    fake = FakeEngine([turn({"suggestions": [], "review_items": [item]})])
    runs = drafting(service, fake)
    run = await runs.start_revise(frd_id, "Look at the NFRs.")
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    [thread] = [t for t in await service.threads(prd_id) if t.origin_document_id == frd_id]
    assert thread.session_id == str(run.id)


async def test_a_drafting_question_has_its_session(service: AuthoringService) -> None:
    doc_id = await new_prd(service)
    asked = {"kind": "question", "rating": "blocking", "section": "goals", "item": "G1",
             "note": "Is zero the right target?", "class": None}  # fmt: skip
    run = await service.start_run(doc_id, "draft", None)
    done = await drafting(service, FakeEngine([turn(payload(review_items=[asked]))])).run_prd_draft(
        run
    )
    assert done.state == "succeeded"
    assert await sessions_of(service, doc_id) == {"Is zero the right target?": str(run.id)}


async def test_a_question_of_a_revise_run_has_its_session(service: AuthoringService) -> None:
    doc_id = await saved_prd(service)
    runs = drafting(service, FakeEngine([turn(output(await problem_block(service, doc_id)))]))
    run = await runs.start_revise(doc_id, "Say who loses orders.")
    await runs.wait_idle()
    assert (await sessions_of(service, doc_id))["Which clerks?"] == str(run.id)


async def test_an_item_of_an_extraction_has_its_session_and_the_gap_report_has_none(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    prd_id = await prd(service)
    asked = {"kind": "question", "rating": "advisory", "section": "features", "item": None,
             "note": "One feature or two?", "class": None}  # fmt: skip
    given = await features(meridian_store, prd_id, (G1, G2)) | {"review_items": [asked]}
    runs = drafting(service, FakeEngine([turn(given)]))
    run = await runs.start_extract(prd_id, operator())
    await runs.wait_idle()
    [frd] = await meridian_store.children_of(prd_id)
    items = await sessions_of(service, frd.id)
    assert items.pop("One feature or two?") == str(run.id)
    assert list(items.values()) == [None]


async def test_a_research_question_has_the_session_of_its_subject(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The join session joins A and B: the item has the session that asked the first one."""
    doc_id = await tdd(service, meridian_store)
    a, b, c = ({"question": f"{q}?", "rating": "advisory"} for q in "ABC")
    fake = SubjectEngine(
        {
            "libraries": [found(claim(), ask=[a])],
            "pitfalls": [found(claim("Another."), ask=[b, c])],
            "join": [joined([[1, 2]])],
        }
    )
    runs = research_runner(service, recorded(fake, meridian_store))
    run = await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    rows = await meridian_store.agent_sessions(run.id)
    of = {row.step: row.session_id for row in rows}
    assert await sessions_of(service, doc_id) == {
        "1. A?\n2. B?": of["subject: libraries"],
        "C?": of["subject: pitfalls"],
    }
    assert not any(i in p for i in of.values() for p in fake.of("join").prompts)


async def test_a_finding_of_the_review_of_all_plans_has_its_session(
    service: AuthoringService, meridian_store: MeridianStore, integration: Integration
) -> None:
    store_cd, _ = await item_of(meridian_store, integration.low[C2], "CD-")
    runs = drafting(service, FakeEngine([out(plan_finding(store_cd))]))
    run = await runs.start_system_review(integration.tdd)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    [item] = await service.plan_review.system_review_threads(integration.plan)
    assert (item.document_id, item.session_id) == (integration.low[C2], str(run.id))


async def test_no_prompt_shows_a_session_id(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await low(service, meridian_store)
    quote = await a_quote(meridian_store, doc_id)
    own = reviewed(sort(1, "agent-call", call="Retry."), new_items=[finding(quote)])
    fake = FakeEngine([
        built("none"), own, completed(gap(quote)),
        rated((1, "advisory"), (2, "advisory"), (3, "advisory")),
        explained(part(1), part(2), part(3)),
    ])  # fmt: skip
    settings = RunnerSettings(rating_pass=True, explain_pass=True, completeness_pass=True)
    chains = RunCoordinator(DraftRunner(service, load_declaration(), fake, settings=settings))
    await service.request_review(doc_id, operator())
    await chains.start_review(doc_id)
    await chains.wait_idle()

    assert fake.verbs == ["builder", "review", "complete", "rate", "explain"]
    done = await service.get_run(UUID(await run_id(service, doc_id, "review")))
    assert (done.usage or {})["explain"]["explained"] == 3  # type: ignore[index]
    ids = [session[0] for session in fake.sessions]
    texts = [t for _, system, _, s in fake.sessions for t in (system, *s.prompts)]
    assert [(i, t) for i in ids for t in texts if i in t] == []
    assert not any('"session"' in t for t in texts)
