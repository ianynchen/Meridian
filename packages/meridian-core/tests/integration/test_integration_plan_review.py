"""The review of an integration plan (integration plan spec, "The review"): the review with the
four criteria of the type, the executor pass for each integration work order with the TDD as
its parent, and the review-fix loop, as for a component plan. The scripted fake engine."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

from test_draft_runner import FakeSession
from test_frd import latest
from test_integration_plan_runner import SYS, Ready, answer, components
from test_low_level_state import service  # noqa: F401 (fixtures)
from test_plan_runner import plan, runner
from test_review_runner import review
from test_revise_runner import turn
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.identity import operator

IWO_TITLE = "Read orders end to end"
NEW_GOAL = "The web shows the orders of one customer."
NO_QUESTION = turn({"questions": []})


async def written(service: AuthoringService, store: MeridianStore) -> tuple[Ready, UUID]:
    """An integration plan whose suggestion the owner accepted, with a review request open."""
    ready = await components(service, store)
    _, runs = runner(service, answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(run.document_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    return ready, run.document_id


async def reviewed(service: AuthoringService, plan_id: UUID, *script: Any) -> Any:
    """The owner's Review with `script`, to the end of its chain."""
    fake, runs = runner(service, *script)
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    return fake


def asked(ready: Ready, question: str = "Which customer has orders?") -> dict[str, Any]:
    return {"question": question, "why": "The test data differs.", "block": ready.key_flows[0]}


async def test_the_review_uses_the_four_criteria(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    _, plan_id = await written(service, meridian_store)
    fake = await reviewed(service, plan_id, NO_QUESTION, turn(review()))
    runs = list(reversed(await service.runs_for(plan_id)))[-2:]
    assert [(r.verb, r.state) for r in runs] == [("builder", "succeeded"), ("review", "succeeded")]
    system = fake.sessions[1][1]
    for criterion in ("end-to-end", "waits", "slice", "no-design"):
        assert f"- {criterion}: " in system
    assert "- size: " not in system  # a component plan's criterion


def fix(service: AuthoringService, plan_id: UUID) -> Any:
    """A turn of the fix run: it replaces the work order with a goal that names the customer."""

    async def step(_: FakeSession) -> EngineTurn:
        view = await service.document_view(plan_id)
        assert view.latest_revision is not None
        [order] = view.latest_revision.content["structured"]["integration-work-orders"]
        item = {"title": IWO_TITLE, "goal": NEW_GOAL, "proof": [SYS], "waits": [W1]}
        replace = {"section": "integration-work-orders", "action": "replace", "after": None,
                   "block_id": order["block_id"], "item": item}  # fmt: skip
        return plan([replace])

    return step


def answers(service: AuthoringService, plan_id: UUID) -> Any:
    """A turn of the review after the fix: the text now answers each open item."""

    async def step(_: FakeSession) -> EngineTurn:
        open_ = (await service.document_view(plan_id)).open_threads
        return turn(review(answered=[{"item": str(t.id), "quote": NEW_GOAL} for t in open_]))

    return step


async def test_the_fix_loop_runs_on_a_blocking_finding(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    _, plan_id = await written(service, meridian_store)
    before = len(await service.runs_for(plan_id)) + 1  # the executor pass comes first
    weak = {"kind": "finding", "rating": "blocking", "section": "integration-work-orders",
            "item": None, "class": "weak", "note": "The goal does not say whose orders.",
            "quote": "The web shows orders."}  # fmt: skip
    fake = await reviewed(
        service, plan_id,
        NO_QUESTION, turn(review(new_items=[weak])), fix(service, plan_id),
        answers(service, plan_id),
    )  # fmt: skip
    ran = [(r.verb, r.state) for r in list(reversed(await service.runs_for(plan_id)))[before:]]
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded"), ("review", "succeeded")]
    [order] = (await latest(meridian_store, plan_id)).structured["integration-work-orders"]
    assert (order["id"], order["goal"]) == ("IWO-ACME-01", NEW_GOAL)
    assert not (await service.document_view(plan_id)).open_threads
    # the fix run's note names the TDD as the parent
    note = " ".join(fake.sessions[2][3].prompts[0].split())
    assert "The goal does not say whose orders." in note and "Work as a surgeon" in note
    assert "The parent document is the TDD of the system." in note
    assert "Raise a finding on the TDD with `parent_item`" in note
    assert "for example `FLOW-LIB-02`" in note
    assert "This plan raised these items on the TDD" in note


async def test_the_executor_pass_runs_for_each_integration_work_order_with_the_tdd_as_parent(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready, plan_id = await written(service, meridian_store)
    sort = [{"n": 1, "pile": "parent", "parent_item": ready.key_flows[0],
             "call": "The customer of the first order.", "quote": None}]  # fmt: skip
    fake = await reviewed(
        service, plan_id, turn({"questions": [asked(ready)]}), turn(review(builder_sort=sort))
    )
    executor = (await service.runs_for(plan_id))[1]
    [question] = (executor.usage or {})["builder"]["questions"]  # type: ignore[index]
    assert question["work_order"] == "IWO-ACME-01"
    # one session, for the one work order: the work order with its scenarios, and the TDD
    prompt = fake.sessions[0][3].prompts[0]
    work_order, design = prompt.split("# The design")
    assert f'"title": "{IWO_TITLE}"' in work_order
    assert '"steps": "The web asks for it."' in work_order  # the scenario of `proof`
    assert "The TDD of the system" in design and "low-level TDD" not in prompt
    assert "Store asks Api for the orders." in design  # the key flow of the scenario, in full
    # the review sorts the question: a gap of the design is a finding on the TDD
    listed = fake.sessions[1][3].prompts[0]
    assert "# Findings on the TDD" in listed and "# Findings on the low-level TDD" not in listed
    assert '"work_order": "IWO-ACME-01"' in listed
    [routed] = await service.raised_on_parent(plan_id)
    assert (routed.document_id, routed.severity) == (ready.tdd, "blocking")
    assert not (await service.document_view(plan_id)).open_threads


async def test_the_executor_questions_raise_no_owner_question_on_the_plan(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """No owner question on this type: the plan has no Clarifications, so an `owner` entry is
    refused (a gap is a finding on the TDD), and an `agent-call` raises no item: the coding
    agent makes the call."""
    ready, plan_id = await written(service, meridian_store)
    questions = [asked(ready), asked(ready, "Which port does the web use?")]
    call = {"n": 2, "pile": "agent-call", "call": "Port 8080.", "quote": None,
            "parent_item": None}  # fmt: skip
    owner = {"n": 1, "pile": "owner", "call": None, "home": "design", "quote": None,
             "parent_item": None}  # fmt: skip
    parent = {"n": 1, "pile": "parent", "parent_item": ready.key_flows[0], "call": None,
              "quote": None}  # fmt: skip
    fake = await reviewed(
        service, plan_id,
        turn({"questions": questions}),
        turn(review(builder_sort=[owner, call])), turn(review(builder_sort=[parent, call])),
    )  # fmt: skip
    listed = " ".join(fake.sessions[1][3].prompts[0].split())
    assert "An integration plan has no Clarifications" in listed
    assert "the pile owner is not for this document" in fake.sessions[1][3].prompts[1]
    assert await service.threads(plan_id) == []  # no question and no calls list on the plan
    [routed] = await service.raised_on_parent(plan_id)
    assert routed.document_id == ready.tdd
