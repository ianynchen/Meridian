"""The one start of the writing actions (MERIDIAN-200): `DraftRunner.start_action` asks the
entry of the action whether it may start, then for the note. The tests with a `start_*` method
hold the order of the refusals: which reason the owner reads when two of them hold."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from test_describe_runner import tdd
from test_design_runner import tdd_with_choice
from test_integration_plan_runner import W1, answer, components
from test_low_level_state import C3, Design, design, service  # noqa: F401 (fixtures)
from test_plan_runner import ASK, GOOD, plan, runner, started
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants.actions.base import WritingAction
from meridian.application.assistants.actions.table import ACTIONS
from meridian.application.authoring import AuthoringService
from meridian.application.identity import agent, operator
from meridian.domain.docmodel import ReviewItem

NO_REVISION = "the document has no revision; draft it first"


async def refused(runs: Any, start: str, document_id: UUID) -> str:
    """The reason that the method `start` of `runs` gives; no run starts."""
    before = await runs.service.runs_for(document_id)
    with pytest.raises(ValueError) as err:
        await getattr(runs, start)(document_id)
    assert await runs.service.runs_for(document_id) == before
    return str(err.value)


async def test_the_type_comes_before_the_content(
    service: AuthoringService,
    design: Design,
) -> None:
    """On an FRD every reason of an action holds; the one on the type leads."""
    _, runs = runner(service)
    assert {
        start: await refused(runs, start, design.frd)
        for start in (
            "start_options", "start_design", "start_design_details", "start_low_level_design",
            "start_plan",
        )
    } == {
        "start_options": "Only a document with a choice section can have options",
        "start_design": "Only a document with a choice section can be designed",
        "start_design_details": "Only a document with a choice section can have details",
        "start_low_level_design": "Only a document that designs one item of its parent can draft"
        " this design",
        "start_plan": "Only a plan can be planned",
    }  # fmt: skip


async def test_a_chosen_option_comes_before_the_research(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    tdd_id = await tdd_with_choice(service, meridian_store)
    _, runs = runner(service)
    said = await refused(runs, "start_options", tdd_id)
    assert said == "Solution Options has a chosen item; options are closed"


async def test_an_open_question_comes_before_the_drafted_plan(
    service: AuthoringService,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    _, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(plan_id)
    await service.accept_suggestion(waiting.row.id, operator())
    assert (await refused(runs, "start_plan", plan_id)).endswith("the plan is drafted")
    await service.raise_items(plan_id, [ReviewItem.model_validate(ASK)], agent())
    assert (await refused(runs, "start_plan", plan_id)).startswith("The plan has open questions")


async def test_an_open_question_comes_before_a_waiting_suggestion(
    service: AuthoringService,
    design: Design,
) -> None:
    plan_id = await started(service, design)
    _, runs = runner(service, GOOD)
    await runs.start_plan(plan_id)
    await runs.wait_idle()
    assert "a suggestion that waits on you" in await refused(runs, "start_plan", plan_id)
    await service.raise_items(plan_id, [ReviewItem.model_validate(ASK)], agent())
    assert (await refused(runs, "start_plan", plan_id)).startswith("The plan has open questions")


async def test_the_start_rule_comes_before_the_drafted_integration_plan(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    ready = await components(service, meridian_store)
    _, runs = runner(service, answer(ready, [W1]))
    plan_id = (await runs.start_integration_plan(ready.tdd, operator())).document_id
    await runs.wait_idle()
    [waiting] = await service.suggestions(plan_id)
    await service.accept_suggestion(waiting.row.id, operator())
    assert (await refused(runs, "start_plan", plan_id)).endswith("the plan is drafted")
    risk = {"risk": "Disk.", "mitigation": "Space."}
    await add(service, meridian_store, ready.tdd, "risks", risk)
    assert (
        await refused(runs, "start_plan", plan_id)
        == "Start the integration plan needs the TDD's latest revision ratified"
    )


async def test_the_reason_of_the_action_comes_before_the_missing_revision(
    service: AuthoringService,
    design: Design,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The action sees empty content; when it has no reason, the missing revision is one."""
    plan_id = await started(service, design)
    real = service.document_view

    async def no_revision(document_id: UUID) -> Any:
        return replace(await real(document_id), latest_revision=None)

    monkeypatch.setattr(service, "document_view", no_revision)
    _, runs = runner(service)
    research = "Run the research or skip it first: the next step rests on its claims"
    assert await refused(runs, "start_options", design.tdd) == research
    said = await refused(runs, "start_design", design.tdd)
    assert said == "Solution Options has no chosen item"
    said = await refused(runs, "start_design_details", design.tdd)
    assert said == "Design Summary has no item"
    assert await refused(runs, "start_low_level_design", design.low[C3]) == NO_REVISION
    assert await refused(runs, "start_plan", plan_id) == NO_REVISION


async def test_the_integration_plan_starts_in_one_prompt_record(
    service: AuthoringService,
    meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ready = await components(service, meridian_store)
    opened: list[int] = []
    real = runner_module.open_prompt_record
    monkeypatch.setattr(runner_module, "open_prompt_record", lambda: (opened.append(1), real())[1])
    _, runs = runner(service, answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    assert len(opened) == 1
    await runs.wait_idle()
    used = ((await service.get_run(run.id)).usage or {})["prompts"]
    assert isinstance(used, dict) and "integration-plan.md" in used


async def test_start_action_gives_the_reason_of_the_entry(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    tdd_id = await tdd(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Solution Options has no chosen item$"):
        await runs.start_action(tdd_id, "design")
    assert await service.runs_for(tdd_id) == []


@pytest.mark.parametrize("name", ["revise", "detail", "describe", "plan-fix"])
async def test_an_action_that_the_caller_gives_its_note_does_not_start_by_name(
    service: AuthoringService,
    design: Design,
    name: str,
) -> None:
    _, runs = runner(service)
    with pytest.raises(ValueError, match=f"^{name} needs a note$"):
        await runs.start_action(design.tdd, name)
    assert await service.runs_for(design.tdd) == []


async def test_start_action_refuses_a_name_that_is_no_writing_action(
    service: AuthoringService,
    design: Design,
) -> None:
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^review is not a writing action$"):
        await runs.start_action(design.tdd, "review")
    assert await service.runs_for(design.tdd) == []


async def test_an_entry_with_a_note_starts_with_no_change_of_the_runner(
    service: AuthoringService,
    design: Design,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    simplify = WritingAction(
        name="simplify", agent_type="editor", note=lambda: "Make each text short."
    )
    monkeypatch.setitem(ACTIONS, "simplify", simplify)
    fake, runs = runner(service, plan())
    run = await runs.start_action(design.low[C3], "simplify")
    assert run.verb == "simplify"
    await runs.wait_idle()
    assert "Make each text short." in fake.sessions[0][3].prompts[0]
