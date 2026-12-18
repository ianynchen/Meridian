"""The review-fix loop of a plan against the real scratch store, with the scripted fake
engine (docs/components/plan.md §5.5): a review, a fix run whose suggestion Meridian applies
with no Accept, and a review again, until no blocking finding is open or a stop rule holds."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, FakeSession
from test_frd import change, latest
from test_low_level_state import Design, design, service  # noqa: F401 (fixtures)
from test_plan_runner import GATED, GOOD, ORDER, SCENARIO, plan, runner, started
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

#: The executor session of the one work order: the coding agent has no question.
NO_QUESTION = turn({"questions": []})
LAYER = {"kind": "finding", "rating": "blocking", "section": "work-orders", "item": None,
         "class": "weak", "note": "The goal does not say which page.",
         "quote": "The web serves a page."}  # fmt: skip
NEW_GOAL = "The web serves the orders page."


async def written(service: AuthoringService, design: Design) -> UUID:
    """A plan whose one work order the owner accepted, with a review request open."""
    plan_id = await started(service, design)
    _, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    return plan_id


def fix(service: AuthoringService, plan_id: UUID, **fields: object) -> Any:
    """A turn of the fix run: it replaces the work order with a goal that names the page, and
    with `fields`."""

    async def step(_: FakeSession) -> EngineTurn:
        view = await service.document_view(plan_id)
        assert view.latest_revision is not None
        [order] = view.latest_revision.content["structured"]["work-orders"]
        item = {k: v for k, v in ORDER.items() if k != "label"} | {"goal": NEW_GOAL} | fields
        replace = {"section": "work-orders", "action": "replace", "after": None,
                   "block_id": order["block_id"], "item": item}  # fmt: skip
        return plan([replace])

    return step


def answers(service: AuthoringService, plan_id: UUID) -> Any:
    """A turn of the review after the fix: the text now answers each open item."""

    async def step(_: FakeSession) -> EngineTurn:
        open_ = (await service.document_view(plan_id)).open_threads
        return turn(review(answered=[{"item": str(t.id), "quote": NEW_GOAL} for t in open_]))

    return step


async def looped(
    service: AuthoringService, plan_id: UUID, *script: Any
) -> tuple[FakeEngine, list[tuple[str, str]]]:
    """The owner's Review with `script`; the runs of the document since, oldest first."""
    before = len(await service.runs_for(plan_id)) + 1  # the executor pass comes first
    fake, runs = runner(service, NO_QUESTION, *script)
    chains = RunCoordinator(runs)
    await chains.start_review(plan_id)
    await chains.wait_idle()
    after = list(reversed(await service.runs_for(plan_id)))[before:]
    return fake, [(r.verb, r.state) for r in after]


async def last_result(service: AuthoringService, plan_id: UUID) -> str:
    run = (await service.runs_for(plan_id))[0]
    return str((run.usage or {}).get("result"))


async def test_a_blocking_finding_is_fixed_applied_and_reviewed_again(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    plan_id = await written(service, design)
    fake, ran = await looped(
        service, plan_id,
        turn(review(new_items=[LAYER])), fix(service, plan_id), answers(service, plan_id),
    )  # fmt: skip
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded"), ("review", "succeeded")]
    # each run of the loop ended with its mark, and the loop cleared each one
    marks = [(r.usage or {}).get("fix_loop") for r in await service.runs_for(plan_id)][:3]
    assert marks == [{"state": "done"}] * 3
    # the fix is applied with no Accept, by the engine
    assert [s.row.state for s in await service.suggestions(plan_id)].count("waiting") == 0
    revision = await meridian_store.latest_revision(plan_id)
    assert revision is not None and revision.saved_by == "engine:meridian"
    [order] = (await latest(meridian_store, plan_id)).structured["work-orders"]
    assert (order["id"], order["goal"]) == ("WO-ACME3-01", NEW_GOAL)
    # the fix run got the finding by its id, and the rules of a fix
    note = fake.sessions[2][3].prompts[0]  # 0: the executor session, 1: the review
    assert "The goal does not say which page." in note and "Work as a surgeon" in note
    assert not (await service.document_view(plan_id)).open_threads
    assert await last_result(service, plan_id) == (
        "The fix loop is done after 1 fix round: no blocking finding is open."
        " Answer each question that is open. Read the document, then ratify it."
    )
    assert (await service.gate(plan_id)).reasons == ()  # the owner's turn: read and ratify


async def test_a_swap_during_a_review_fix_loop_runs_the_next_round_on_the_new_runner(
    service: AuthoringService, design: Design
) -> None:
    """The review works on the runner it started on; the fix round after it, and the review
    after the fix, run on the runner current when the review ends (run-coordinator spec).
    The old engine closes when the old review ends, while the loop goes on: not at its end."""
    plan_id = await written(service, design)
    new, runs = runner(service, fix(service, plan_id), answers(service, plan_id))
    closed_with: list[list[str]] = []  # the new runner's verbs when the old engine closes

    async def close_old() -> None:
        closed_with.append(list(new.verbs))

    async def close_new() -> None: ...

    async def swapped(_: FakeSession) -> EngineTurn:  # the owner saves new settings
        chains.swap(runs, close_new)
        return turn(review(new_items=[LAYER]))

    old, first = runner(service, NO_QUESTION, swapped)
    chains = RunCoordinator(first, close_old)
    await chains.start_review(plan_id)
    await chains.wait_idle()

    assert old.verbs == ["executor", "review"]
    assert new.verbs == ["plan-fix", "review"]
    assert len(closed_with) == 1 and closed_with[0] != new.verbs
    assert await last_result(service, plan_id) == (
        "The fix loop is done after 1 fix round: no blocking finding is open."
        " Answer each question that is open. Read the document, then ratify it."
    )


async def test_a_clean_review_starts_no_fix(service: AuthoringService, design: Design) -> None:
    plan_id = await written(service, design)
    _, ran = await looped(service, plan_id, turn(review()))
    assert ran == [("review", "succeeded")]


async def test_an_advisory_finding_starts_no_fix(service: AuthoringService, design: Design) -> None:
    plan_id = await written(service, design)
    _, ran = await looped(
        service, plan_id, turn(review(new_items=[LAYER | {"rating": "advisory"}]))
    )
    assert ran == [("review", "succeeded")]


async def test_the_loop_stops_when_the_count_of_findings_does_not_go_down(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    _, ran = await looped(
        service, plan_id,
        turn(review(new_items=[LAYER])), fix(service, plan_id), turn(review()),
    )  # fmt: skip
    # the review after the fix closed nothing: one fix round, then the owner decides
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded"), ("review", "succeeded")]
    assert await last_result(service, plan_id) == (
        "The fix loop stopped after 1 fix round: the count of blocking findings did not go"
        " down, and 1 blocking finding is open. Answer them, or change the document."
    )


async def test_a_fix_run_that_changes_nothing_ends_the_loop(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    _, ran = await looped(service, plan_id, turn(review(new_items=[LAYER])), plan())
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded")]
    assert (await last_result(service, plan_id)).startswith(
        "The fix run changed nothing, and 1 blocking finding is open."
    )


async def test_only_the_suggestion_of_a_fix_run_is_applied_with_no_accept(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await started(service, design)
    _, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(plan_id) if s.row.state == "waiting"]
    with pytest.raises(ValueError, match="only the suggestion of a plan-fix run"):
        await service.apply_fix(waiting.row.id)


@pytest.mark.parametrize(
    ("first", "said"),
    [
        (
            plan([change("work-orders", ORDER)], [change("work-orders", ORDER)]),
            "plan-one — -/-/- — A plan-fix run makes one suggestion: put every change in it",
        ),
        (
            plan(items=[LAYER]),
            (
                "plan-asks — -/-/- — A plan-fix run raises no item on the plan: raise a missing fact"
                " as a finding on the low-level TDD with parent_item"
            ),
        ),
    ],
)
async def test_a_refused_fix_is_repaired_in_the_next_turn(
    service: AuthoringService, design: Design, first: EngineTurn, said: str
) -> None:
    plan_id = await written(service, design)
    fake, ran = await looped(
        service, plan_id,
        turn(review(new_items=[LAYER])), first, fix(service, plan_id), answers(service, plan_id),
    )  # fmt: skip
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded"), ("review", "succeeded")]
    assert fake.verbs[2] == "plan-fix"
    repair = fake.sessions[2][3].prompts[1]
    assert said in repair, repair


async def test_a_fix_that_removes_a_proof_is_repaired_in_the_next_turn(
    service: AuthoringService, design: Design
) -> None:
    """A save does not read this gap: without the check only the Ratify gate would name it."""
    plan_id = await written(service, design)
    gap = fix(service, plan_id, proof=[], no_proof="None.")
    fake, ran = await looped(
        service, plan_id,
        turn(review(new_items=[LAYER])), gap, fix(service, plan_id), answers(service, plan_id),
    )  # fmt: skip
    assert ran == [("review", "succeeded"), ("plan-fix", "succeeded"), ("review", "succeeded")]
    assert f"no work-orders.proof names {SCENARIO}" in fake.sessions[2][3].prompts[1]


async def test_a_fix_run_gets_no_web(service: AuthoringService, design: Design) -> None:
    plan_id = await written(service, design)
    fake = FakeEngine([fix(service, plan_id)], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.run_fix_step(plan_id, [])
    assert (fake.verbs, fake.webs) == (["plan-fix"], [None])


async def test_a_fix_run_with_a_suggestion_ends_with_the_mark_of_the_loop(
    service: AuthoringService, design: Design
) -> None:
    """The step alone, with no loop after it: the loop writes over the mark and the line."""
    plan_id = await written(service, design)
    _, runs = runner(service, fix(service, plan_id))
    done = await runs.run_fix_step(plan_id, [])
    assert done is not None and done.usage is not None
    assert done.usage["fix_loop"] == {"state": "running"}
    assert "result" not in done.usage


async def test_a_fix_run_with_no_suggestion_says_so_and_has_no_mark(
    service: AuthoringService, design: Design
) -> None:
    plan_id = await written(service, design)
    _, runs = runner(service, plan())
    done = await runs.run_fix_step(plan_id, [])
    assert done is not None and done.usage is not None
    assert done.usage["result"] == "The fix run changed nothing."
    assert "fix_loop" not in done.usage
