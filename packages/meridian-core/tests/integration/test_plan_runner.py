"""The plan run against the real scratch store, with the scripted fake engine
(docs/components/plan.md §4): the note, the refusals, the checks of its output through the
repair loop, and a finding on the low-level TDD."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, prompts_used
from test_frd import change, latest
from test_low_level_state import C3, Design, design, service  # noqa: F401 (fixtures)
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn
from meridian.application.assistants.prompts import plan_note
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator

GATED = EngineCapabilities(web_search="gated", fetch_url="gated")
SUMMARY = change("plan-summary", {"goal": "The web serves a page.", "checks": ["scripts/check.sh"]})
FLOW, SCENARIO = "LF-ACME3-01", "IS-ACME3-01"  # of the low-level TDD of C3 (the `design` fixture)
ORDER = {
    "label": "W1", "title": "Serve a page", "goal": "The web serves a page.",
    "builds": [FLOW], "proof": [SCENARIO],
}  # fmt: skip
FINDING = {"kind": "finding", "rating": "blocking", "section": "work-orders",
           "class": "missing", "note": "The design does not say which."}  # fmt: skip
#: The two result lines of a run that writes no plan.
WAITS = (
    "The plan is not written: the planner has questions. Answer and accept each question,"
    " and accept the list of the agent's calls. Then write the plan again."
)
NOT_WRITTEN = (
    "The plan is not written: the low-level TDD lacks what a work order needs. The run"
    " raised its findings on the low-level TDD. Close them there, then write the plan again."
)


def plan(
    *suggestions: list[dict[str, Any]], items: list[dict[str, Any]] | None = None
) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "The plan.", "changes": s} for s in suggestions],
            "review_items": items or [],
        }
    )


GOOD = plan([SUMMARY, change("work-orders", ORDER)])


def runner(service: AuthoringService, *script: EngineTurn) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    return fake, DraftRunner(service, load_declaration(), fake)


async def started(service: AuthoringService, design: Design) -> UUID:
    """The started plan of the ratified low-level TDD of C3: one flow, one scenario."""
    return (await service.start_child(design.low[C3], operator())).id


def test_the_note_has_the_checks_and_the_routed_items() -> None:
    note = plan_note("- the checks", "[the items]")
    assert "$" not in note
    for words in (
        "- the checks",
        "[the items]",
        "A plan makes no silent choice",
        "Home: design",
        "not a layer",
    ):
        assert words in note


async def test_start_refuses_a_document_that_is_no_plan(
    service: AuthoringService,
    design: Design,
) -> None:
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Only a plan can be planned$"):
        await runs.start_plan(design.low[C3])
    assert await service.runs_for(design.low[C3]) == []


async def test_a_run_writes_the_plan_in_one_suggestion(
    service: AuthoringService,
    meridian_store: MeridianStore,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    fake, runs = runner(service, GOOD)
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (run.verb, done.state, done.attempts) == ("plan", "succeeded", 1)
    assert {"ste.md", "revise-system.md", "revise.md", "plan.md"} <= await prompts_used(
        service, run.id
    )
    prompt = fake.sessions[0][3].prompts[0]
    # the generated check list, and the parent with the ids that the plan names
    assert "- work-orders: an item has proof, or no_proof with text; not both" in prompt
    assert FLOW in prompt and SCENARIO in prompt
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    [order] = (await latest(meridian_store, plan_id)).structured["work-orders"]
    assert (order["id"], order["builds"], order["proof"]) == ("WO-ACME3-01", [FLOW], [SCENARIO])
    assert (await service.gate(plan_id)).reasons == ("Review needed",)
    with pytest.raises(ValueError, match="^Work Orders has an item; the plan is drafted$"):
        await runs.start_plan(plan_id)
    # a fix suggestion waits on the drafted plan: the drafted reason still leads (review M2)
    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    fix = await service.start_run(plan_id, "revise", base.id)
    new = {"section": "work-orders", "action": "insert", "block_id": None, "after": None,
           "item": ORDER | {"label": "NEW-1", "proof": [], "no_proof": "Set-up."}}  # fmt: skip
    await service.submit_suggestions(
        plan_id, [("One more.", [new])], [], agent(), run_id=fix.id, attempts=1, usage=None
    )
    with pytest.raises(ValueError, match="^Work Orders has an item; the plan is drafted$"):
        await runs.start_plan(plan_id)


async def test_a_waiting_suggestion_holds_a_second_run(
    service: AuthoringService,
    design: Design,
) -> None:
    """MERIDIAN-134: the run stores the plan as a suggestion, so the Work Orders section is
    empty while it waits; a second run would spend the budget and leave the first stale."""
    plan_id = await started(service, design)
    _, runs = runner(service, GOOD, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    with pytest.raises(
        ValueError, match="^The plan has a suggestion that waits on you: accept or reject it first$"
    ):
        await runs.start_plan(plan_id)
    assert len(await service.runs_for(plan_id)) == 1
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.reject_suggestion(waiting.row.id, "Not yet.", operator())
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert len(await service.runs_for(plan_id)) == 2


@pytest.mark.parametrize(
    ("first", "said"),
    [
        (plan([SUMMARY], [change("work-orders", ORDER)]), "plan-one — "),
        (plan(), "plan-empty — "),
        (plan([SUMMARY, change("work-orders", ORDER)], items=[FINDING]), "plan-asks — "),
        (plan([change("risks", {"risk": "R.", "mitigation": "M."})]), "plan-scope — "),
        # a coverage gap, which a save does not read: the scenario is in no work order
        (
            plan([SUMMARY, change("work-orders", ORDER | {"proof": [], "no_proof": "None."})]),
            f"no work-orders.proof names {SCENARIO}",
        ),
        # a save-level check of a work order, in the same repair turn
        (
            plan(
                [SUMMARY, change("work-orders", {k: v for k, v in ORDER.items() if k != "proof"})]
            ),
            "work-order-proof — ",
        ),
    ],
)
async def test_a_refused_output_is_repaired_in_the_next_turn(
    service: AuthoringService,
    design: Design,
    first: EngineTurn,
    said: str,
) -> None:
    plan_id = await started(service, design)
    fake, runs = runner(service, first, GOOD)
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    ((_, _, _, session),) = fake.sessions
    assert said in session.prompts[1], session.prompts[1]
    assert len(await service.suggestions(plan_id)) == 1


async def test_a_finding_on_the_low_level_tdd_goes_to_it_and_needs_no_plan(
    service: AuthoringService,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    finding = {"kind": "finding", "rating": "blocking", "section": "work-orders",
               "class": "missing", "note": "The flow names no module.", "parent_item": FLOW}  # fmt: skip
    _, runs = runner(service, plan(items=[finding]))
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    # no plan and no item on the plan: the result line says why
    assert (done.usage or {})["result"] == NOT_WRITTEN
    assert await service.threads(plan_id) == []
    [routed] = await service.raised_on_parent(plan_id)
    assert routed.document_id == design.low[C3]
    # the next run's note lists it, so the planner does not raise it again
    fake, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert "The flow names no module." in fake.sessions[0][3].prompts[0]


async def test_a_review_of_a_plan_lists_what_the_plan_raised_on_the_low_level_tdd(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await started(service, design)
    finding = {"kind": "finding", "rating": "advisory", "section": "work-orders",
               "class": "missing", "note": "The flow names no module.", "parent_item": FLOW}  # fmt: skip
    _, runs = runner(service, plan([SUMMARY, change("work-orders", ORDER)], items=[finding]))
    chains = RunCoordinator(runs)
    await runs.start_plan(plan_id)
    await chains.wait_idle()
    await service.request_review(plan_id, operator())
    # the plan's suggestion waits, so the plan has no work order and no executor session
    fake, runs = runner(service, turn(review()))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    assert "# Findings on the low-level TDD" in prompt
    assert "The flow names no module." in prompt


async def closed_on_the_design(service: AuthoringService, design: Design) -> UUID:
    """A plan that raised three findings on its low-level TDD; the owner rejected the blocking
    one, deferred the second one and accepted the third one."""
    plan_id = await started(service, design)
    raised = {"kind": "finding", "section": "work-orders", "class": "missing", "parent_item": FLOW}
    items = [
        raised | {"rating": "blocking", "note": "The flow names no module."},
        raised | {"rating": "advisory", "note": "The flow has no time limit."},
        raised | {"rating": "advisory", "note": "The flow has a long name."},
    ]
    _, runs = runner(service, plan(items=items))
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    bodies = {m.thread_id: m.body for m in await service.thread_messages(design.low[C3])}
    ids = {bodies[t.id]: t.id for t in await service.raised_on_parent(plan_id)}
    await service.reject_item(ids[items[0]["note"]], "One module serves all flows.", operator())
    await service.defer_item(ids[items[1]["note"]], "The proxy sets the limit.", operator())
    await service.accept_item(ids[items[2]["note"]], operator())
    return plan_id


def shows_the_owners_reasons(prompt: str) -> None:
    listed = prompt.split("# Findings on the low-level TDD")[1]
    assert "The flow names no module." in listed
    assert '"state": "rejected"' in listed and "One module serves all flows." in listed
    assert "The flow has no time limit." in listed
    assert '"state": "deferred"' in listed and "The proxy sets the limit." in listed
    assert "The flow has a long name." not in listed  # accepted: nothing to tell
    assert "raise it again only when that reason no longer holds" in " ".join(listed.split())


async def test_a_plan_run_gets_the_owners_reason_for_a_finding_that_he_rejected_on_the_design(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await closed_on_the_design(service, design)
    fake, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    shows_the_owners_reasons(fake.sessions[0][3].prompts[0])


async def test_a_review_of_a_plan_gets_the_owners_reason_and_the_gate_does_not_count_the_item(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await closed_on_the_design(service, design)
    assert await service.raised_on_parent(plan_id) == []
    assert not any("from this document" in r for r in (await service.gate(plan_id)).reasons)
    await service.request_review(plan_id, operator())
    fake, runs = runner(service, turn(review()))
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    shows_the_owners_reasons(fake.sessions[0][3].prompts[0])


async def test_work_orders_name_each_other_by_label(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    # One flow in two work orders: the second one names the first by its label.
    plan_id = await started(service, design)
    first = ORDER | {"label": "NEW-1", "proof": [], "no_proof": "The next work order proves it."}
    second = ORDER | {"label": "NEW-2", "title": "Prove it", "depends_on": ["NEW-1"]}
    _, runs = runner(
        service, plan([SUMMARY, change("work-orders", first), change("work-orders", second)])
    )
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    one, two = (await latest(meridian_store, plan_id)).structured["work-orders"]
    assert (one["id"], two["id"], two["depends_on"]) == (
        "WO-ACME3-01", "WO-ACME3-02", ["WO-ACME3-01"],
    )  # fmt: skip


ASK = {"kind": "question", "rating": "blocking", "section": "clarifications",
       "note": "Which level has the log line? Options: info, debug. I recommend info.\n\nHome: design"}  # fmt: skip
CALLS = {"kind": "question", "rating": "advisory", "section": "clarifications",
         "note": "The agent's calls\n\n1. The port is one file. Home: plan."}  # fmt: skip


def clarification(label: str, home: str, source: str = "owner") -> dict[str, Any]:
    return change("clarifications", {
        "label": label, "about": FLOW, "question": "Which level?", "answer": "info.",
        "source": source, "home": home,
    })  # fmt: skip


async def test_a_run_asks_and_the_next_run_writes_the_answers_as_clarifications(
    service: AuthoringService,
    meridian_store: MeridianStore,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    _, runs = runner(service, plan(items=[ASK, CALLS]))
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert (done.usage or {})["result"] == WAITS
    question, calls = await service.threads(plan_id)
    assert (question.kind, calls.class_) == ("question", "agent-calls")
    # the plan waits for its owner
    with pytest.raises(ValueError, match="^The plan has open questions"):
        await runs.start_plan(plan_id)
    await service.reply(question.id, "info", operator())
    await service.accept_item(question.id, operator())
    await service.accept_item(calls.id, operator())

    q, c = str(question.id)[:8], str(calls.id)[:8]
    order = change("work-orders", ORDER | {"keeps": [q, f"{c}-1"]})
    recorded = [clarification(q, "design"), clarification(f"{c}-1", "plan", "call")]
    fake, runs = runner(
        service,
        plan([SUMMARY, clarification(q, "design"), order]),  # the kept call is not recorded
        plan([SUMMARY, *recorded, order]),
    )
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    first, repair = fake.sessions[0][3].prompts
    assert f"- {q}:" in first and "human:" in first and "info" in first
    assert "plan-clarification-missing — " in repair
    assert f"the owner accepted the question {c}" in repair
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    content = await latest(meridian_store, plan_id)
    assert [(e["id"], e["home"]) for e in content.structured["clarifications"]] == [
        ("PC-ACME3-01", "design"), ("PC-ACME3-02", "plan"),
    ]  # fmt: skip
    assert content.structured["work-orders"][0]["keeps"] == ["PC-ACME3-01", "PC-ACME3-02"]


async def test_a_question_with_no_home_is_repaired(
    service: AuthoringService,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    fake, runs = runner(
        service, plan(items=[ASK | {"note": "Which level has the log line?"}]), plan(items=[ASK])
    )
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "plan-home — " in fake.sessions[0][3].prompts[1]


async def test_an_output_that_asks_and_writes_keeps_the_questions_only(
    service: AuthoringService,
    design: Design,
) -> None:
    # A refusal of the mix made the planner drop its questions (plan trial, 2026-12-01).
    plan_id = await started(service, design)
    _, runs = runner(service, plan([SUMMARY, change("work-orders", ORDER)], items=[ASK]))
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)
    assert (done.usage or {})["result"] == WAITS
    assert await service.suggestions(plan_id) == []
    [question] = await service.threads(plan_id)
    assert question.kind == "question"


async def test_the_findings_of_a_plan_come_before_its_scope(
    service: AuthoringService,
    design: Design,
) -> None:
    """A finding on the plan keeps the suggestion of the output (questions alone drop it), so
    one output can have a question with no home and a change outside the scope."""
    plan_id = await started(service, design)
    asks = [FINDING, ASK | {"note": "Which level has the log line?"}]
    risk = change("risks", {"risk": "R.", "mitigation": "M."})
    fake, runs = runner(
        service, plan([SUMMARY, change("work-orders", ORDER), risk], items=asks), GOOD
    )
    run = await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    codes = ("plan-asks — ", "plan-home — ", "plan-scope — risks/-/- — ")
    places = [repair.index(code) for code in codes]
    assert places == sorted(places), repair


async def test_a_plan_run_gets_no_web(service: AuthoringService, design: Design) -> None:
    plan_id = await started(service, design)
    fake = FakeEngine([GOOD], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert (fake.verbs, fake.webs) == (["plan"], [None])
