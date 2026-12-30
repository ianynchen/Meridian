"""The promoted decisions a run reads: selected by its modules and systems (MERIDIAN-222)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID, uuid4

import pytest
from test_decisions_waiting import World, awaiting_design, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_draft_runner import FakeEngine, prompts_used
from test_extract_runner import prd as ratified_prd
from test_low_level_state import C1, C2, C3, Design, design, service  # noqa: F401 (fixtures)
from test_plan_fix_loop import LAYER, answers, fix, written
from test_review_decisions import review_prompt, severities
from test_review_runner import review
from test_revise_runner import saved_prd, turn
from test_work_queue_service import a_plan

from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.authoring.render import quotable_texts
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.queue import INTEGRATION
from meridian.application.identity import operator
from meridian.application.placement.step import PlacementStep
from meridian.application.systems.service import SystemsService
from meridian.domain.authoring import StoredContent


@pytest.fixture
async def placed(
    world: World, systems: SystemsService, service: AuthoringService
) -> dict[str, UUID]:
    """Decisions on module Api, module Store, system Shop, system Cart (lists Api) and one not
    pinned; the TDD is placed in Shop."""
    cart = await systems.create_system("Cart", None)
    await systems.add_modules(cart.id, [world.api.id])
    await PlacementStep(service, systems).try_now(world.design.tdd)
    return {
        "api": await world.long_term("api", ("module", world.api.id)),
        "store": await world.long_term("store", ("module", world.store_module.id)),
        "shop": await world.long_term("shop", ("system", world.shop.id)),
        "cart": await world.long_term("cart", ("system", cart.id)),
        "free": await world.long_term("free"),
    }


@pytest.fixture
def runs(world: World, systems: SystemsService, scopes: DocumentScopes) -> RunDecisions:
    awaiting = awaiting_design(world.store, world.meridian)
    return RunDecisions(DocumentReads(world.meridian), scopes, awaiting, systems, world.sweep)


def ids(found: list) -> set[UUID]:  # type: ignore[type-arg]
    return {d.decision_id for d in found}


async def test_a_low_level_tdd_gets_its_module_its_systems_and_the_not_pinned(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_document(world.design.low[C1])
    assert ids(got) == {placed[k] for k in ("api", "shop", "cart", "free")}


async def test_a_tdd_gets_its_system_and_the_modules_of_its_components(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_document(world.design.tdd)
    assert ids(got) == set(placed.values())


async def test_a_work_order_gets_the_module_of_its_component(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_work_order(world.design.tdd, C1)
    assert ids(got) == ids(await runs.for_document(world.design.low[C1]))
    assert placed["store"] not in ids(got)


async def test_an_integration_work_order_gets_the_scope_of_the_whole_tdd(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    got = await runs.for_work_order(world.design.tdd, INTEGRATION)
    assert {placed["api"], placed["store"]} <= ids(got)  # the modules of two components
    assert ids(got) == set(placed.values())


async def test_a_prd_with_no_design_gets_only_the_not_pinned(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    prd = await saved_prd(service)  # no FRD, no TDD below it
    assert ids(await runs.for_document(prd)) == {placed["free"]}


async def test_a_prd_gets_the_scope_of_its_ratified_tdd(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    docs = await world.meridian.list_documents()
    prd = next(d.id for d in docs if d.doc_type == "prd")
    assert ids(await runs.for_document(prd)) == set(placed.values())


async def test_more_than_fifty_decisions_of_a_module_are_all_read(
    world: World, runs: RunDecisions
) -> None:
    made = {await world.long_term(f"d{n}", ("module", world.api.id)) for n in range(51)}
    assert made <= ids(await runs.for_document(world.design.low[C1]))


async def test_a_discarded_decision_is_not_read(
    world: World, runs: RunDecisions, placed: dict[str, UUID]
) -> None:
    await Discarder(world.store).discard(placed["api"], "Not a decision.", operator())
    assert placed["api"] not in ids(await runs.for_document(world.design.low[C1]))


async def test_the_line_of_a_decision(world: World) -> None:
    did = await world.long_term("Use X")
    (d,) = await world.store.get_many([did])
    assert decision_line(d) == f"- {did}: Use X (context: s)"


async def test_a_tdd_review_reads_the_decisions_of_its_modules_only(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    other = await world.long_term("elsewhere", ("module", uuid4()))
    prompt = await review_prompt(service, world.sweep, world.design.tdd, runs)
    lines = {k: decision_line((await world.store.get_many([i]))[0]) for k, i in placed.items()}
    (far,) = await world.store.get_many([other])
    for key in ("api", "shop", "cart", "free", "store"):  # the TDD's system, modules and the rest
        assert lines[key] in prompt, key
    assert decision_line(far) not in prompt


async def authoring_prompt(
    service: AuthoringService, world: World, doc_id: UUID, decisions: RunDecisions | None
) -> str:
    """The first prompt of a revise run on `doc_id`."""
    fake = FakeEngine([turn({"suggestions": [], "review_items": []})])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=decisions)
    await runner.start_revise(doc_id, "Revise it.")
    await runner.wait_idle()
    return fake.sessions[0][3].prompts[0]


async def test_a_revise_run_on_a_tdd_gets_the_decisions_and_the_rule(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    other = await world.long_term("elsewhere", ("module", uuid4()))
    prompt = await authoring_prompt(service, world, world.design.tdd, runs)
    (shop,) = await world.store.get_many([placed["shop"]])
    (far,) = await world.store.get_many([other])
    assert decision_line(shop) in prompt and decision_line(far) not in prompt
    assert "The work must obey each decision." in prompt


async def test_a_revise_run_with_no_run_decisions_has_no_decisions_part(
    world: World, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    prompt = await authoring_prompt(service, world, world.design.tdd, None)
    assert "Decisions in force" not in prompt


async def lines_of(world: World, placed: dict[str, UUID]) -> dict[str, str]:
    return {k: decision_line((await world.store.get_many([i]))[0]) for k, i in placed.items()}


async def test_a_plan_gets_the_decisions_of_its_low_level_tdd(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    plan = (await service.start_child(world.design.low[C1], operator())).id
    got = await runs.for_document(plan)
    assert ids(got) == ids(await runs.for_document(world.design.low[C1]))
    assert placed["api"] in ids(got) and placed["store"] not in ids(got)


async def test_an_integration_plan_gets_the_decisions_of_its_tdd(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    store = world.meridian
    for component in (C1, C2, C3):
        await a_plan(service, store, world.design.low[component])
    plan = (
        await service.start_child(world.design.tdd, operator(), child_type="integration-plan")
    ).id
    assert ids(await runs.for_document(plan)) == ids(await runs.for_document(world.design.tdd))
    assert placed["store"] in ids(await runs.for_document(plan))


async def test_a_plan_run_gets_the_decisions_of_its_module_only(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    plan = (await service.start_child(world.design.low[C1], operator())).id
    fake = FakeEngine([turn({"suggestions": [], "review_items": []})])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    await runner.start_plan(plan)
    await runner.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    lines = await lines_of(world, placed)
    assert lines["api"] in prompt and lines["store"] not in prompt
    assert "The work must obey each decision." in prompt


async def test_a_plan_review_gets_the_decisions_and_not_the_lines_of_a_design(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    plan = (await service.start_child(world.design.low[C1], operator())).id
    prompt = await review_prompt(service, world.sweep, plan, runs)
    lines = await lines_of(world, placed)
    assert lines["api"] in prompt and lines["store"] not in prompt
    assert "What this review cannot check" not in prompt


async def test_a_plan_review_conflict_with_a_decision_blocks_the_low_level_tdd(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    low = world.design.low[C1]
    plan = (await service.start_child(low, operator())).id
    stored = StoredContent.model_validate((await world.meridian.latest_revision(low)).content)  # type: ignore[union-attr]
    own = quotable_texts(load_declaration(), stored)[0]
    rule = "Every call to the Api retries three times"  # a text of no other place
    await world.long_term(rule, ("module", world.api.id))
    found = {"kind": "finding", "rating": "blocking", "section": "work-orders", "item": None,
             "note": "The design breaks the decision.", "class": "conflict",
             "quote": own, "quote_other": rule,
             "parent_item": str(stored.structured["flows"][0]["id"])}  # fmt: skip
    fake = FakeEngine([turn(review(new_items=[found]))])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    chains = RunCoordinator(runner)
    await service.request_review(plan, operator())
    await chains.start_review(plan)
    await chains.wait_idle()
    run = next(r for r in await service.runs_for(plan) if r.verb == "review")
    assert (run.state, run.attempts) == ("succeeded", 1)  # no repair turn
    assert [s for s, _ in await severities(service, low)] == ["blocking"]
    assert (
        "The low-level TDD has 1 open item from this document" in (await service.gate(plan)).reasons
    )


async def test_a_plan_review_conflict_on_the_plans_own_text_blocks_the_plan(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    plan = await a_plan(service, world.meridian, world.design.low[C1], ratified=False)
    stored = StoredContent.model_validate((await world.meridian.latest_revision(plan)).content)  # type: ignore[union-attr]
    rule = "Every call to the Api retries three times"  # a text of no other place
    await world.long_term(rule, ("module", world.api.id))
    found = {"kind": "finding", "rating": "blocking", "section": "work-orders", "item": None,
             "note": "The plan breaks the decision.", "class": "conflict",
             "quote": quotable_texts(load_declaration(), stored)[0],
             "quote_other": rule, "parent_item": None}  # fmt: skip
    fake = FakeEngine(
        [turn({"questions": []}), turn(review(new_items=[found]))]
    )  # executor pass first
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    chains = RunCoordinator(runner)
    await service.request_review(plan, operator())
    await chains.start_review(plan)
    await chains.wait_idle()
    run = next(r for r in await service.runs_for(plan) if r.verb == "review")
    assert (run.state, run.attempts) == ("succeeded", 1)
    assert [s for s, _ in await severities(service, plan)] == ["blocking"]
    assert "1 blocking item open" in (await service.gate(plan)).reasons


async def test_a_plan_fix_run_gets_the_decisions_of_its_module_only(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    other = await world.long_term("elsewhere", ("module", uuid4()))
    plan = await written(service, world.design)
    script = [
        turn({"questions": []}),  # the executor pass
        turn(review(new_items=[LAYER])),
        fix(service, plan),
        answers(service, plan),
    ]
    fake = FakeEngine(script)
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    chains = RunCoordinator(runner)
    await chains.start_review(plan)
    await chains.wait_idle()
    fixing = next(r for r in await service.runs_for(plan) if r.verb == "plan-fix")
    assert "plan-fix.md" in await prompts_used(service, fixing.id)
    prompt = fake.sessions[2][3].prompts[0]
    lines = await lines_of(world, placed)  # the plan is the Web's: the Api and Store are not its
    (far,) = await world.store.get_many([other])
    assert lines["shop"] in prompt and lines["free"] in prompt
    assert lines["api"] not in prompt and decision_line(far) not in prompt


async def test_an_integration_plan_run_gets_the_decisions_of_its_tdd(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    for component in (C1, C2, C3):
        await a_plan(service, world.meridian, world.design.low[component])
    plan = (
        await service.start_child(world.design.tdd, operator(), child_type="integration-plan")
    ).id
    fake = FakeEngine([turn({"suggestions": [], "review_items": []})])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    await runner.start_plan(plan)
    await runner.wait_idle()
    lines = await lines_of(world, placed)
    assert lines["shop"] in fake.sessions[0][3].prompts[0]


async def test_an_extract_run_gets_the_not_pinned_decisions(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    from test_extract_runner import G1, G2, features

    prd = await ratified_prd(service)
    fake = FakeEngine([turn(await features(world.meridian, prd, (G1, G2)))])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    await runner.start_extract(prd, operator())
    await runner.wait_idle()
    (free,) = await world.store.get_many([placed["free"]])
    prompt = fake.sessions[0][3].prompts[0]
    assert decision_line(free) in prompt and "Decisions in force" in prompt


async def test_the_research_of_a_tdd_reads_the_decisions_of_its_module_only(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    from test_research_runner import SubjectEngine, found, nothing
    from test_research_runner import runner as research_runner

    other = await world.long_term("elsewhere", ("module", uuid4()))
    tdd = await draft_tdd(service, world, system="Shop", module="Api")  # a draft is researched
    fake = SubjectEngine({"decisions": [found(nothing())]})
    runs_ = research_runner(service, fake, sweep=world.sweep, decisions=runs)
    await runs_.start_research(tdd, [], ["decisions"])
    await runs_.wait_idle()
    prompt = fake.of("decisions").prompts[0]
    (api,) = await world.store.get_many([placed["api"]])
    (far,) = await world.store.get_many([other])
    assert decision_line(api) in prompt and decision_line(far) not in prompt


async def test_a_prd_draft_gets_the_not_pinned_decisions(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    from test_draft_runner import good, new_prd

    doc_id = await new_prd(service)
    fake = FakeEngine([good({})])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    await runner.run_prd_draft(await service.start_run(doc_id, "draft", None))
    (free,) = await world.store.get_many([placed["free"]])
    prompt = fake.sessions[0][3].prompts[0]
    assert decision_line(free) in prompt and "The work must obey each decision." in prompt


async def draft_tdd(service: AuthoringService, world: World, **place: str | None) -> UUID:
    """A TDD that is not ratified; `place` sets its `system`/`module` (None: leaves it out)."""
    from test_tdd_ratify import chain, complete_tdd

    _, _, tdd = await chain(service, world.meridian)
    await complete_tdd(service, world.meridian, tdd, **place)
    return tdd


async def test_a_draft_tdd_gets_the_scope_of_its_latest_revision(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    tdd = await draft_tdd(service, world, system="Shop", module="Api")
    got = await runs.for_document(tdd)
    assert ids(got) == {placed[k] for k in ("api", "shop", "cart", "free")}
    assert placed["store"] not in ids(got)


async def test_a_draft_tdd_that_names_no_system_and_no_module_gets_only_the_not_pinned(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    tdd = await draft_tdd(service, world, system=None, module=None, module_op=None)
    assert ids(await runs.for_document(tdd)) == {placed["free"]}


async def test_a_draft_tdd_whose_names_are_not_registered_gets_only_the_not_pinned(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    tdd = await draft_tdd(service, world, system="Ghost", module="Phantom")
    assert ids(await runs.for_document(tdd)) == {placed["free"]}


# -- who reads a decision (MERIDIAN-239)


@pytest.fixture
async def kinds(world: World, placed: dict[str, UUID]) -> dict[str, UUID]:
    """Three decisions on module Api: for design, for code, and for both."""
    api = ("module", world.api.id)
    return {
        "design": await world.long_term("Keep one port", api, ("work", "design")),
        "code": await world.long_term("Test first", api, ("work", "code")),
        "both": await world.long_term("Use UTC", api),
    }


def read_of(found: list, kinds: dict[str, UUID]) -> set[str]:  # type: ignore[type-arg]
    return {k for k, i in kinds.items() if i in ids(found)}


async def shown(world: World, prompt: str, kinds: dict[str, UUID]) -> set[str]:
    return {k for k, line in (await lines_of(world, kinds)).items() if line in prompt}


async def integration_plan(service: AuthoringService, world: World) -> UUID:
    for component in (C1, C2, C3):
        await a_plan(service, world.meridian, world.design.low[component])
    return (
        await service.start_child(world.design.tdd, operator(), child_type="integration-plan")
    ).id


async def test_a_tdd_and_a_low_level_tdd_read_design_and_both(
    world: World, runs: RunDecisions, kinds: dict[str, UUID]
) -> None:
    for doc in (world.design.tdd, world.design.low[C1]):
        assert read_of(await runs.for_document(doc), kinds) == {"design", "both"}


async def test_a_prd_does_not_read_a_code_only_principle(
    world: World, runs: RunDecisions, service: AuthoringService
) -> None:
    everything = ("everything", "everything")
    made = {
        "design": await world.long_term("Keep one port", everything, ("work", "design")),
        "code": await world.long_term("Test first", everything, ("work", "code")),
    }
    assert read_of(await runs.for_document(await saved_prd(service)), made) == {"design"}


async def test_a_plan_and_an_integration_plan_read_both_kinds(
    world: World, runs: RunDecisions, service: AuthoringService, kinds: dict[str, UUID]
) -> None:
    whole = await integration_plan(service, world)
    [plan] = await world.meridian.children_of(world.design.low[C1])
    for doc in (plan.id, whole):
        assert read_of(await runs.for_document(doc), kinds) == {"design", "code", "both"}


async def test_a_work_order_reads_code_and_both(
    world: World, runs: RunDecisions, kinds: dict[str, UUID]
) -> None:
    got = await runs.for_work_order(world.design.tdd, C1)
    assert read_of(got, kinds) == {"code", "both"}


async def test_a_plan_run_prompt_has_the_code_only_line_and_a_tdd_run_prompt_does_not(
    world: World, runs: RunDecisions, service: AuthoringService, kinds: dict[str, UUID]
) -> None:
    prompt = await authoring_prompt(service, world, world.design.tdd, runs)
    assert await shown(world, prompt, kinds) == {"design", "both"}
    plan = (await service.start_child(world.design.low[C1], operator())).id
    fake = FakeEngine([turn({"suggestions": [], "review_items": []})])
    runner = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=runs)
    await runner.start_plan(plan)
    await runner.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    assert await shown(world, prompt, kinds) == {"design", "code", "both"}


async def test_a_tdd_review_prompt_does_not_have_the_code_only_line(
    world: World, runs: RunDecisions, service: AuthoringService, kinds: dict[str, UUID]
) -> None:
    prompt = await review_prompt(service, world.sweep, world.design.tdd, runs)
    assert await shown(world, prompt, kinds) == {"design", "both"}


async def test_everything_is_read_by_a_run_with_no_scope(
    world: World, runs: RunDecisions, service: AuthoringService, placed: dict[str, UUID]
) -> None:
    rule = await world.long_term("Use SRP", ("everything", "everything"))
    got = await runs.for_document(await saved_prd(service))
    assert ids(got) == {rule, placed["free"]}
