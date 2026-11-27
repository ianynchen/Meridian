"""The self-check of a writing run (design-review-loop §3): design phases, details phases and
answer runs answer each coherence group that their output touches."""

from typing import Any
from uuid import UUID

import pytest
from test_answer_slice import run_answer
from test_design_runner import (
    CONTRACT,
    CONTRACT_CHANGE,
    DESIGN,
    DETAILS_1,
    RISK_CHANGE,
    answer,
    ask,
    designing,
    detailing,
    runner,
    tdd_with_choice,
)
from test_low_level_design_runner import DESIGN_2, SCENARIO, with_summary
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def ok(*groups: str) -> list[dict[str, str]]:
    return [{"group": g, "result": "ok", "note": "It agrees."} for g in groups]


def conflict(group: str) -> dict[str, str]:
    return {"group": group, "result": "conflict", "note": "DD-ACME-01 says the other way."}


RETRY = {"question": "Does COMP-ACME-01 retry?", "state": "decided", "choice": "Twice.",
         "alternatives": "None.", "rationale": "The owner said twice."}  # fmt: skip
CONFLICT_ITEM = {"kind": "finding", "rating": "blocking", "section": "design-decisions",
                 "item": "DD-ACME-02", "note": "'Twice.' and 'Which queue?' disagree.",
                 "class": "conflict"}  # fmt: skip


async def answering(service: AuthoringService, store: MeridianStore) -> tuple[UUID, str]:
    """(item_id, block): a designed TDD with a second Design Decision that names
    COMP-ACME-01 (so it is in the component group and in the choice group), and a comment
    on it that the owner answered."""
    tdd_id = await detailing(service, store)
    await add(service, store, tdd_id, "design-decisions",
              {"label": "D2", "question": "Does COMP-ACME-01 retry?", "state": "pending",
               "alternatives": "None."})  # fmt: skip
    latest = await store.latest_revision(tdd_id)
    assert latest is not None
    [block] = [
        str(i["block_id"])
        for i in latest.content["structured"]["design-decisions"]
        if i["id"] == "DD-ACME-02"
    ]
    thread = await service.comment(tdd_id, block, "Retry twice.", operator())
    return thread.id, block


def retry(block: str, coherence: list[dict[str, str]], items: list[Any] | None = None) -> Any:
    change = {"section": "design-decisions", "action": "replace", "block_id": block,
              "after": None, "item": RETRY}  # fmt: skip
    return turn(
        {
            "suggestions": [{"reason": "The answer.", "changes": [change]}],
            "review_items": items or [],
            "coherence": coherence,
        }
    )


async def test_answer_run_touching_two_groups_must_answer_both(
    service: AuthoringService, meridian_store: MeridianStore
):
    item_id, block = await answering(service, meridian_store)
    fake, run_id = await run_answer(
        service, item_id, retry(block, ok("choice")), retry(block, ok("choice", "COMP-ACME-01"))
    )

    run = await service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 2)
    session = fake.sessions[0][3]
    assert "- COMP-ACME-01 (component): " in session.prompts[0]
    assert "Answer each in `coherence`" in session.prompts[0]
    assert "coherence-unanswered" in session.prompts[1]
    assert "COMP-ACME-01" in session.prompts[1]
    assert "coherence" in fake.sessions[0][2]["properties"]  # type: ignore[operator]


async def test_answer_run_conflict_needs_a_conflict_item(
    service: AuthoringService, meridian_store: MeridianStore
):
    item_id, block = await answering(service, meridian_store)
    answers = [*ok("choice"), conflict("COMP-ACME-01")]
    fake, run_id = await run_answer(
        service, item_id, retry(block, answers), retry(block, answers, [CONFLICT_ITEM])
    )

    run = await service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "coherence-conflict" in repair
    assert "finding of class `conflict`" in repair


async def test_design_phase_conflict_is_a_repair(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    risk = {**RISK_CHANGE, "item": {"risk": "CON-ACME-01 lags.", "mitigation": "Alert."}}
    changes = [c for c in DETAILS_1 if c is not RISK_CHANGE] + [risk]
    fake, runs = runner(
        service,
        answer(*changes, coherence=[conflict("COMP-ACME-01")]),
        answer(*changes, coherence=ok("COMP-ACME-01")),
    )
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    session = fake.sessions[0][3]
    assert "- COMP-ACME-01 (component): " in session.prompts[0]
    assert "coherence-conflict" in session.prompts[1]
    assert "fix it in the suggestion, or route it with `parent_item`" in session.prompts[1]


async def test_design_phase_answers_the_group_of_a_new_item_by_its_label(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The groups come from the content after the output: the component and the contract
    that the design phase adds have groups, which it names by their labels."""
    tdd_id = await designing(service, meridian_store)
    fake, runs = runner(
        service,
        answer(*DESIGN, coherence=ok("choice")),
        answer(*DESIGN, coherence=ok("choice", "X", "C1")),
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "coherence-unanswered" in repair
    assert "the group X;" in repair and "the group C1;" in repair


async def test_design_phase_raises_every_stage_in_one_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Final review I1: a coherence miss and a save-level miss in one output come back in
    one repair turn, not one stage per turn."""
    tdd_id = await designing(service, meridian_store)
    cancel = {"name": "cancel", "input": "An order id.", "output": "None.", "errors": "none"}
    extra = {
        **CONTRACT_CHANGE,
        "item": {**CONTRACT, "operations": [*CONTRACT["operations"], cancel]},
    }
    both_wrong = [extra if c is CONTRACT_CHANGE else c for c in DESIGN]
    fake, runs = runner(
        service,
        answer(*both_wrong, coherence=ok("choice")),
        answer(*DESIGN, coherence=ok("choice", "X", "C1")),
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "coherence-unanswered" in repair
    assert "contract-op-unused" in repair


async def test_a_round_that_asks_answers_only_the_decision_group(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake, runs = runner(service, ask({"kind": "question", "rating": "blocking",
                                      "section": "design-decisions", "note": "Q?"}))  # fmt: skip
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, _, schema, session),) = fake.sessions
    assert "coherence" in schema["properties"]  # type: ignore[operator]
    assert "Coherence groups (" not in session.prompts[0]
    assert "- choice (choice):" in session.prompts[0]
    assert "- COMP-" not in session.prompts[0]


async def test_low_level_design_2_scenario_answers_the_group_of_its_contract_detail(
    service: AuthoringService, meridian_store: MeridianStore
):
    """A new scenario that refs an existing contract detail is in that detail's group."""
    low_id = await with_summary(service, meridian_store)
    scenario = {**SCENARIO, "item": {**SCENARIO["item"], "contracts": ["CD-ACME1-01"]}}  # type: ignore[dict-item]
    changes = [scenario, *(c for c in DESIGN_2 if c is not SCENARIO)]

    def design_2(coherence: list[dict[str, str]]) -> Any:
        return turn(
            {
                "suggestions": [{"reason": "Design 2.", "changes": changes}],
                "review_items": [],
                "answered": [],
                "replies": [],
                "coherence": coherence,
            }
        )

    # the negative scenario of DESIGN_2 refs EH-ACME1-01: both turns answer its group
    fake, runs = runner(
        service,
        design_2(ok("summary", "EH-ACME1-01")),
        design_2(ok("summary", "EH-ACME1-01", "CD-ACME1-01")),
    )
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    session = fake.sessions[0][3]
    assert "- CD-ACME1-01 (contract-detail): " in session.prompts[0]
    assert "the group CD-ACME1-01;" in session.prompts[1]
