"""The executor pass of a plan against the real scratch store, with the scripted fake engine
(docs/components/plan.md §5.3): before a review that the owner starts, one session for each
work order lists what a coding agent would have to guess, and the review sorts each
question."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import prompts_used
from test_frd import change, latest
from test_low_level_state import C3, Design, design, edit, service  # noqa: F401 (fixtures)
from test_plan_fix_loop import written
from test_plan_runner import FLOW, ORDER, SUMMARY, plan, runner, started
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.authoring import AuthoringService
from meridian.application.identity import agent, operator

ASKED = {"question": "Which page does the web serve first?", "why": "The route differs.",
         "block": FLOW}  # fmt: skip


async def reviewed(
    service: AuthoringService, plan_id: UUID, questions: list[dict[str, Any]], sort: list[Any]
) -> Any:
    # a review with no question to sort has no `builder_sort` in its output
    output = review(builder_sort=sort) if questions else review()
    fake, runs = runner(service, turn({"questions": questions}), turn(output))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    return fake


async def test_the_executor_session_gets_one_work_order_and_the_design(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    fake = await reviewed(service, plan_id, [], [])
    runs = list(reversed(await service.runs_for(plan_id)))[-2:]
    assert [(r.verb, r.state) for r in runs] == [("builder", "succeeded"), ("review", "succeeded")]
    assert {"executor-system.md", "executor.md"} <= await prompts_used(service, runs[0].id)
    assert (runs[0].usage or {})["builder"] == {"questions": [], "failed": []}
    _, system, _, session = fake.sessions[0]
    assert "You are the coding agent" in system
    prompt = session.prompts[0]
    assert '"title": "Serve a page"' in prompt and "scripts/check.sh" in prompt
    # the design, with the flow that the work order builds in full (its ending is in it)
    assert "# The design" in prompt and "served" in prompt.split("# The design")[1]
    # no question: the review gets no list to sort
    assert "# The coding agent's questions" not in fake.sessions[1][3].prompts[0]


async def test_the_executor_session_does_not_see_the_tier(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    """`small` can make the session expect no open question."""
    plan_id = await written(service, design)
    await edit(service, meridian_store, plan_id, "work-orders", 0,
               tier="small", tier_reason="One more refusal.")  # fmt: skip
    session = (await reviewed(service, plan_id, [], [])).sessions[0][3]
    [read_items] = session.tools
    read = await read_items.handler(ids=["WO-ACME3-01"])
    for text in (session.prompts[0], read):
        assert "Serve a page" in text
        assert "tier" not in text and "One more refusal." not in text


async def test_a_gap_of_the_design_goes_to_the_design_and_holds_the_plan(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    sort = [{"n": 1, "pile": "parent", "parent_item": FLOW, "call": "The orders page.",
             "quote": None}]  # fmt: skip
    fake = await reviewed(service, plan_id, [ASKED], sort)
    listed = fake.sessions[1][3].prompts[0]
    assert "# The coding agent's questions" in listed and '"work_order": "WO-ACME3-01"' in listed
    [routed] = await service.raised_on_parent(plan_id)
    assert (routed.document_id, routed.severity) == (design.low[C3], "blocking")
    assert not (await service.document_view(plan_id)).open_threads  # nothing on the plan
    assert (await service.gate(plan_id)).reasons == (
        "The low-level TDD has 1 open item from this document",
    )
    # no blocking finding on the plan itself: the fix loop has nothing to fix
    assert [r.verb for r in await service.runs_for(plan_id)][:2] == ["review", "builder"]


async def test_a_gap_is_a_question_for_the_owner_and_starts_no_fix_round(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    sort = [{"n": 1, "pile": "owner", "call": "The orders page.", "home": "design",
             "quote": None, "parent_item": None}]  # fmt: skip
    await reviewed(service, plan_id, [ASKED], sort)
    [item] = (await service.document_view(plan_id)).open_threads
    assert (item.kind, item.severity) == ("question", "blocking")
    assert await service.raised_on_parent(plan_id) == []  # the design is not opened again
    # the question holds the plan, and no fix run tries to answer it
    assert [r.verb for r in await service.runs_for(plan_id)][:2] == ["review", "builder"]
    assert (await service.gate(plan_id)).reasons == ("1 blocking item open",)
    # the next pass asks it in other words: the review names the open item, nothing is raised
    again = [{"n": 1, "pile": "asked", "item": str(item.id), "call": None, "quote": None,
              "parent_item": None}]  # fmt: skip
    await service.request_review(plan_id, operator())
    await reviewed(service, plan_id, [{**ASKED, "question": "Which page is first?"}], again)
    assert [t.id for t in (await service.document_view(plan_id)).open_threads] == [item.id]
    # an answer that is only in the thread does not reach the coding agent: the gate holds
    await service.reply(item.id, "The orders page.", operator())
    await service.accept_item(item.id, operator())
    [reason] = (await service.gate(plan_id)).reasons
    assert reason.startswith("Clarifications: 1 accepted question has no entry")


async def test_the_calls_of_the_coding_agent_are_one_list_that_the_owner_keeps(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    plan_id = await written(service, design)
    sort = [{"n": 1, "pile": "agent-call", "call": "The orders page.", "quote": None,
             "parent_item": None}]  # fmt: skip
    await reviewed(service, plan_id, [ASKED], sort)
    [item] = (await service.document_view(plan_id)).open_threads
    assert (item.kind, item.severity, item.class_) == ("question", "advisory", "agent-calls")
    assert (await service.gate(plan_id)).reasons == ()
    assert item.explanation is None  # the list is not explained: Accept is its answer

    # the owner keeps the list: code writes each call, and the work order names it
    await service.accept_item(item.id, operator())
    content = await latest(meridian_store, plan_id)
    [entry] = content.structured["clarifications"]
    assert (entry["id"], entry["about"], entry["source"], entry["home"]) == (
        "PC-ACME3-01", "WO-ACME3-01", "call", "plan",
    )  # fmt: skip
    assert entry["question"] == ASKED["question"] and entry["answer"] == "The orders page."
    assert content.structured["work-orders"][0]["keeps"] == ["PC-ACME3-01"]
    revision = await meridian_store.latest_revision(plan_id)
    assert revision is not None and revision.note == "Kept calls: 1 clarification added"
    assert (await service.gate(plan_id)).reasons == ()  # no new review for it

    # a second Accept (after a close that failed) writes nothing more
    await service._keep_calls(item, operator())
    assert len((await latest(meridian_store, plan_id)).structured["clarifications"]) == 1

    # the next pass asks it in other words: the plan answers it now, and nothing is raised
    again = [{"n": 1, "pile": "answered", "quote": "The orders page.", "call": None,
              "parent_item": None}]  # fmt: skip
    await service.request_review(plan_id, operator())
    await reviewed(service, plan_id, [{**ASKED, "question": "Which page is first?"}], again)
    assert not (await service.document_view(plan_id)).open_threads


async def test_a_line_that_cannot_be_kept_does_not_stop_the_other_calls(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    """Intent: the owner presses Accept on the list one time, and each call that can be kept
    is kept. A call cannot be kept when its work order was removed after the review, or when
    its text names an id that no item has. Such a line must not refuse the Accept."""
    plan_id = await started(service, design)
    first = ORDER | {"label": "NEW-1"}
    second = ORDER | {"label": "NEW-2", "title": "Prove it", "depends_on": ["NEW-1"]}
    _, runs = runner(service, plan([SUMMARY, change("work-orders", first),
                                    change("work-orders", second)]))  # fmt: skip
    chains = RunCoordinator(runs)
    await runs.start_plan(plan_id)
    await chains.wait_idle()
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())

    # the review: each of the two sessions asks two questions; the sort gives four calls
    asks = turn({"questions": [ASKED, {**ASKED, "question": "Which port does the web use?"}]})
    calls = ["The orders page.", "The port of WO-ACME3-77.", "The orders page.", "Port 8080."]
    sort = [{"n": n, "pile": "agent-call", "call": call, "quote": None, "parent_item": None}
            for n, call in enumerate(calls, 1)]  # fmt: skip
    _, runs = runner(service, asks, asks, turn(review(builder_sort=sort)))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    [item] = (await service.document_view(plan_id)).open_threads
    assert item.class_ == "agent-calls"

    # after the review, the second work order is removed (as a fix run can do)
    gone = (await latest(meridian_store, plan_id)).structured["work-orders"][1]
    assert gone["id"] == "WO-ACME3-02"
    drop = {"section": "work-orders", "action": "delete", "block_id": gone["block_id"],
            "after": None, "item": None}  # fmt: skip
    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    [row] = await service.submit_suggestions(
        plan_id, [("One work order.", [drop])], [], agent(), run_id=run.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await service.accept_suggestion(row.id, operator())

    await service.accept_item(item.id, operator())  # one Accept, not refused

    content = await latest(meridian_store, plan_id)
    [entry] = content.structured["clarifications"]  # only the one call that can be kept
    assert (entry["about"], entry["answer"]) == ("WO-ACME3-01", "The orders page.")
    [order] = content.structured["work-orders"]
    assert order["keeps"] == [entry["id"]]
    revision = await meridian_store.latest_revision(plan_id)
    assert revision is not None and revision.note == (
        "Kept calls: 1 clarification added; 3 not kept (the work order is gone, or the text"
        " names an id of no item)"
    )
    assert not (await service.document_view(plan_id)).open_threads  # the list is closed


async def test_a_failed_executor_session_does_not_stop_the_review(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    bad = turn(None)  # no structured output, two times: the session gives no list
    _, runs = runner(service, bad, bad, turn(review()))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    newest, executor = (await service.runs_for(plan_id))[:2]
    assert (newest.verb, newest.state, executor.state) == ("review", "succeeded", "succeeded")
    [failed] = (executor.usage or {})["builder"]["failed"]  # type: ignore[index]
    assert failed["work_order"] == "WO-ACME3-01"
    # the page says it on the review, the latest run
    assert str((newest.usage or {})["result"]).startswith(
        "The executor pass gave no questions for WO-ACME3-01: its session failed."
    )


async def test_a_second_review_does_not_raise_the_same_question_again(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    parent = [{"n": 1, "pile": "parent", "parent_item": FLOW, "call": None, "quote": None}]
    call = [{"n": 1, "pile": "agent-call", "call": "The orders page.", "quote": None,
             "parent_item": None}]  # fmt: skip
    other = {**ASKED, "question": "Which port does the web use?"}
    await reviewed(service, plan_id, [ASKED], parent)
    await service.request_review(plan_id, operator())
    await reviewed(service, plan_id, [ASKED], parent)  # the same question, the same pile
    assert len(await service.raised_on_parent(plan_id)) == 1
    await service.request_review(plan_id, operator())
    await reviewed(service, plan_id, [other], call)
    await service.request_review(plan_id, operator())
    await reviewed(service, plan_id, [other], call)
    assert len((await service.document_view(plan_id)).open_threads) == 1


async def test_each_work_order_gets_its_own_session_and_what_it_depends_on(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await started(service, design)
    first = ORDER | {"label": "NEW-1", "proof": [], "no_proof": "The next work order proves it."}
    second = ORDER | {"label": "NEW-2", "title": "Prove it", "depends_on": ["NEW-1"]}
    changes = [SUMMARY, change("work-orders", first), change("work-orders", second)]
    _, runs = runner(service, plan(changes))
    chains = RunCoordinator(runs)
    await runs.start_plan(plan_id)
    await chains.wait_idle()
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())

    asks = turn({"questions": [ASKED]})
    sort = [{"n": n, "pile": "agent-call", "call": "The orders page.", "quote": None,
             "parent_item": None} for n in (1, 2)]  # fmt: skip
    fake, runs = runner(service, asks, asks, turn(review(builder_sort=sort)))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    executor = (await service.runs_for(plan_id))[1]
    questions = (executor.usage or {})["builder"]["questions"]  # type: ignore[index]
    assert [q["work_order"] for q in questions] == ["WO-ACME3-01", "WO-ACME3-02"]
    prompts = [fake.sessions[k][3].prompts[0] for k in (0, 1)]
    second_prompt = next(p for p in prompts if '"title": "Prove it"' in p)
    depends = second_prompt.split("# The work orders that this one depends on")[1]
    assert '"id": "WO-ACME3-01"' in depends.split("# The design")[0]
    assert sum('"title": "Serve a page"' in p.split("# The plan summary")[0] for p in prompts) == 1


async def test_the_owner_keeps_only_the_selected_calls(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    """Intent (owner, 2026-12-01): the list shows one check box for each call, and the owner
    keeps the calls that are selected, not all of them. A call that is not selected is not
    written, and no work order names it."""
    plan_id = await written(service, design)
    asks = turn({"questions": [ASKED, {**ASKED, "question": "Which port does the web use?"}]})
    sort = [{"n": n, "pile": "agent-call", "call": call, "quote": None, "parent_item": None}
            for n, call in enumerate(["The orders page.", "Port 8080."], 1)]  # fmt: skip
    _, runs = runner(service, asks, turn(review(builder_sort=sort)))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    [item] = (await service.document_view(plan_id)).open_threads

    # a number that is not in the list refuses the accept, and nothing is written
    with pytest.raises(ValueError, match="the list has no call 3"):
        await service.accept_item(item.id, operator(), calls=[2, 3])
    with pytest.raises(ValueError, match="select the calls to keep"):
        await service.accept_item(item.id, operator(), calls=[])
    assert not (await latest(meridian_store, plan_id)).structured.get("clarifications")
    assert [t.id for t in (await service.document_view(plan_id)).open_threads] == [item.id]

    await service.accept_item(item.id, operator(), calls=[2])

    content = await latest(meridian_store, plan_id)
    [entry] = content.structured["clarifications"]
    assert (entry["question"], entry["answer"]) == ("Which port does the web use?", "Port 8080.")
    assert content.structured["work-orders"][0]["keeps"] == [entry["id"]]
    revision = await meridian_store.latest_revision(plan_id)
    assert revision is not None
    assert revision.note == "Kept calls: 1 clarification added; 1 not selected"
    assert not (await service.document_view(plan_id)).open_threads  # the list is closed
