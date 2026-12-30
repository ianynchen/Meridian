"""The integration plan's run (integration plan spec, "The run"): the start rule through both
entry points, the note and its input, the run's scope, the repair loop with the checks I1 to
I7, and no owner question on this type. The scripted fake engine of `test_plan_runner.py`."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, FakeSession, prompts_used
from test_frd import change, latest
from test_low_level_start import ratified_tdd
from test_low_level_state import C1, C2, C3, READ, edit, service  # noqa: F401 (fixtures)
from test_plan_runner import plan, runner
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add, ratify
from test_work_queue_service import W1, W2, W3, a_plan, three

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, ChecksFailed
from meridian.application.authoring.service import DECISIONS_PENDING
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import InsertAfter
from meridian.domain.docmodel import ReviewItem

SYS, IWO = "SYS-ACME-01", "IWO-ACME-01"
REASON = "Only the whole system shows it."
NOT_WRITTEN = (
    "The integration plan is not written: the TDD lacks what a work order needs. The run"
    " raised its findings on the TDD. Close them there, then write the plan again."
)
NOT_READY = "The integration plan needs a ratified plan of each component. Not ready: "


@dataclass
class Ready:
    tdd: UUID
    key_flows: list[str]
    criterion: str  # in `proven_elsewhere` of the Web (C3)


async def components(
    service: AuthoringService,
    store: MeridianStore,
    *,
    plans: tuple[str, ...] = (C1, C2, C3),
    ratified: tuple[str, ...] = (C1, C2, C3),
) -> Ready:
    """Api (C1) provides READ, Store (C2) calls it, Web (C3); a key flow of the TDD uses READ.
    The Web's low-level TDD says that a criterion is proven elsewhere. Each component in
    `plans` has a plan (one work order: W1, W2, W3), ratified when in `ratified`."""
    queue = await three(service, store)
    await add(service, store, queue.tdd, "key-flows",
              {"name": "Read orders", "uses": [READ], "steps": "Store asks Api for the orders."})  # fmt: skip
    await ratify(service, store, queue.tdd)
    frd = (await service.ancestors(queue.tdd))["frd"]
    criterion = str(frd.structured["acceptance-criteria"][0]["id"])
    await edit(service, store, queue.low[C3], "design-summary", 0, proven_elsewhere=[
        {"entry": "e1", "criterion": criterion, "reason": REASON},
    ])  # fmt: skip
    await ratify(service, store, queue.low[C3])
    for component in plans:
        await a_plan(service, store, queue.low[component], ratified=component in ratified)
    flows = [str(f["id"]) for f in (await latest(store, queue.tdd)).structured["key-flows"]]
    return Ready(queue.tdd, flows, criterion)


SUMMARY = change(
    "integration-summary",
    {"goal": "The system reads orders.", "environment": "Local.", "checks": ["make e2e"]},
)


def answer(ready: Ready, waits: list[str], criteria: list[str] | None = None) -> Any:
    """One suggestion: the summary, one scenario of every key flow, one work order."""
    scenario = {
        "label": "S1", "name": "Read orders", "flows": ready.key_flows,
        "criteria": [ready.criterion] if criteria is None else criteria,
        "components": [C1, C2, C3], "given": "An order.", "steps": "The web asks for it.",
        "expected": "The order.",
    }  # fmt: skip
    order = {"label": "I1", "title": "Read orders end to end", "goal": "The web shows orders.",
             "proof": ["S1"], "waits": waits}  # fmt: skip
    return plan(
        [SUMMARY, change("system-scenarios", scenario), change("integration-work-orders", order)]
    )


async def test_the_start_is_refused_until_each_plan_is_ratified(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    # no low-level TDD yet: the route refuses and makes no child
    _, tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(ValueError) as refused:
        await runs.start_integration_plan(tdd_id, operator())
    assert str(refused.value) == NOT_READY + "Api: no low-level TDD; Store: no low-level TDD"
    assert await service.integration_plan_of(tdd_id) is None


async def test_the_start_names_each_component_that_is_not_ready(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    """Review Focus 4: the rule is in `start_plan` too, so the document page refuses alike."""
    ready = await components(service, meridian_store, plans=(C1, C2), ratified=(C1,))
    _, runs = runner(service)
    said = NOT_READY + "Store: the plan is not ratified; Web: no plan"
    with pytest.raises(ValueError) as refused:
        await runs.start_integration_plan(ready.tdd, operator())
    assert str(refused.value) == said
    assert await service.integration_plan_of(ready.tdd) is None
    child = await service.start_child(ready.tdd, operator(), child_type="integration-plan")
    with pytest.raises(ValueError) as refused:
        await runs.start_plan(child.id)
    assert str(refused.value) == said
    assert await service.runs_for(child.id) == []
    # the TDD's latest revision must be ratified too
    await add(
        service, meridian_store, ready.tdd, "risks", {"risk": "Disk.", "mitigation": "Space."}
    )
    with pytest.raises(
        ValueError, match="^Start the integration plan needs the TDD's latest revision ratified$"
    ):
        await runs.start_plan(child.id)


WAITS = "The integration plan has a suggestion that waits on you: accept or reject it first"


async def test_a_waiting_suggestion_refuses_a_second_start(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    """A run stores the plan as a suggestion and leaves the plan empty; a second start while
    it waits would run the agent again over it (final review 1). Both entry points refuse."""
    ready = await components(service, meridian_store)
    _, runs = runner(service, answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    assert await runs.integration_refusal(ready.tdd) == WAITS
    with pytest.raises(ValueError, match=f"^{WAITS}$"):
        await runs.start_integration_plan(ready.tdd, operator())
    with pytest.raises(ValueError, match=f"^{WAITS}$"):
        await runs.start_plan(run.document_id)
    assert len(await service.runs_for(run.document_id)) == 1
    [waiting] = await service.suggestions(run.document_id)
    await service.reject_suggestion(waiting.row.id, "Not yet.", operator())
    assert await runs.integration_refusal(ready.tdd) is None


async def test_the_start_waits_for_the_tdds_decisions(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    """The one start rule (final review 2) holds `start_child`'s rule too: the TDD's
    decisions are recorded. So the page knows it, and a plan that exists is held alike."""
    ready = await components(service, meridian_store)
    child = await service.start_child(ready.tdd, operator(), child_type="integration-plan")

    async def left(document_id: UUID) -> bool:
        return document_id == ready.tdd

    service.on_decisions_pending(left)
    _, runs = runner(service)
    assert await runs.integration_refusal(ready.tdd) == DECISIONS_PENDING
    with pytest.raises(ValueError, match=f"^{DECISIONS_PENDING}$"):
        await runs.start_plan(child.id)
    assert await service.runs_for(child.id) == []


async def test_the_run_gets_its_note_and_input(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    ready = await components(service, meridian_store)
    fake, runs = runner(service, answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    plan_doc = await service.integration_plan_of(ready.tdd)
    assert plan_doc is not None and run.document_id == plan_doc.id
    assert run.verb == "plan"
    used = await prompts_used(service, run.id)
    assert "integration-plan.md" in used and "plan.md" not in used
    prompt = fake.sessions[0][3].prompts[0]
    # the note, its check list and the table of the operations' builders
    assert "One scenario runs a key flow from end to end" in " ".join(prompt.split())
    assert "Home: design" not in prompt
    assert "each id in waits is a work order of a ratified plan of a component" in prompt
    assert f"{READ}: {W1}" in prompt
    # each component's input: its proven-elsewhere entries and its ratified plan's work orders
    assert ready.criterion in prompt and REASON in prompt
    for order in (W1, W2, W3):
        assert f'"id": "{order}"' in prompt
    assert '"title": "Serve"' in prompt and '"builds": [' in prompt
    assert '"depends_on": []' in prompt


async def test_a_suggestion_that_writes_system_scenarios_is_in_scope(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    ready = await components(service, meridian_store)
    _, runs = runner(service, answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason
    [waiting] = [s for s in await service.suggestions(run.document_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    content = (await latest(meridian_store, run.document_id)).structured
    assert [s["id"] for s in content["system-scenarios"]] == [SYS]
    [order] = content["integration-work-orders"]
    assert (order["id"], order["proof"], order["waits"]) == (IWO, [SYS], [W1])
    with pytest.raises(
        ValueError, match="^Integration Work Orders has an item; the plan is drafted$"
    ):
        await runs.start_plan(run.document_id)


@pytest.mark.parametrize(
    ("waits", "criteria", "said"),
    [
        # I6: the Web's work order does not build READ, which the key flow uses; the text
        # names the labels of the suggestion, as a cycle of a component plan does
        ([W3], None, f"I1 proves S1, which uses {READ}; no work order in its waits"),
        # I5: a failure that the empty plan had before, which a save does not refuse
        ([W1], [], "(proven elsewhere by the Web) is in no system scenario"),
    ],
)
async def test_the_repair_loop_gets_a_wait_misses_operation_finding(
    service: AuthoringService,
    meridian_store: MeridianStore,
    waits: list[str],
    criteria: list[str] | None,
    said: str,
) -> None:
    ready = await components(service, meridian_store)
    fake, runs = runner(service, answer(ready, waits, criteria), answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    repair = fake.sessions[0][3].prompts[1]
    assert said in repair, repair
    assert repair.count(said) == 1


async def test_no_owner_question_parts_run_for_the_type(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    ready = await components(service, meridian_store)
    ask = {"kind": "question", "rating": "blocking", "section": "system-scenarios",
           "note": "Which test data? Options: A, B. I recommend A.\n\nHome: design"}  # fmt: skip
    finding = {"kind": "finding", "rating": "blocking", "section": "system-scenarios",
               "class": "missing", "note": "The flow names no test data.",
               "parent_item": ready.key_flows[0]}  # fmt: skip
    fake, runs = runner(service, plan(items=[ask]), plan(items=[finding]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    assert "plan-asks — " in fake.sessions[0][3].prompts[1]
    assert "finding on the TDD with parent_item" in fake.sessions[0][3].prompts[1]
    assert (done.usage or {})["result"] == NOT_WRITTEN
    assert await service.threads(run.document_id) == []
    [routed] = await service.raised_on_parent(run.document_id)
    assert routed.document_id == ready.tdd
    # an open question on the plan does not hold the next run
    await service.raise_items(
        run.document_id,
        [ReviewItem.model_validate(ask | {"note": "Which data?"})],
        agent(),
    )
    _, runs = runner(service, answer(ready, [W1]))
    await runs.start_plan(run.document_id)
    await runs.wait_idle()


async def test_an_agent_proposal_keeps_an_integration_failure_that_its_base_has(
    service: AuthoringService,
    meridian_store: MeridianStore,
) -> None:
    """Revision 1 already fails I5 (the Web's criterion is in no scenario): an agent's change
    list that leaves it is stored, as an owner's save is; a new failure is refused."""
    ready = await components(service, meridian_store)
    child = await service.start_child(ready.tdd, operator(), child_type="integration-plan")
    fields = {"goal": "The system reads orders.", "environment": "Local.", "checks": ["make e2e"]}
    await service.submit_changes(
        child.id, [InsertAfter(section_id="integration-summary", fields=fields)], [], agent()
    )
    scenario = {"id": SYS, "name": "Read orders", "flows": ready.key_flows,
                "components": [C1], "given": "An order.", "steps": "Ask.", "expected": "It."}  # fmt: skip
    order = {"id": IWO, "title": "Read", "goal": "Reads.", "proof": [SYS], "waits": ["WO-X1-01"]}
    with pytest.raises(ChecksFailed) as refused:
        await service.submit_changes(
            child.id,
            [
                InsertAfter(section_id="system-scenarios", fields=scenario),
                InsertAfter(section_id="integration-work-orders", fields=order),
            ],
            [],
            agent(),
        )
    assert "wait-unknown" in [f.code for f in refused.value.findings]
    assert "criterion-not-proven" not in [f.code for f in refused.value.findings]


@pytest.mark.parametrize(
    ("suggestions", "said"),
    [
        (
            2,
            (
                "plan-one — -/-/- — An integration plan run makes one suggestion: put the Integration"
                " Summary, every system scenario and every integration work order in it"
            ),
        ),
        (
            0,
            (
                "plan-empty — -/-/- — An integration plan run has no suggestion and no item: write the"
                " plan, or raise with parent_item the findings on the TDD that say why it cannot be"
                " written"
            ),
        ),
    ],
)
async def test_an_output_without_one_suggestion_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore, suggestions: int, said: str
) -> None:
    ready = await components(service, meridian_store)
    fake, runs = runner(service, plan(*[[SUMMARY]] * suggestions), answer(ready, [W1]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    repair = fake.sessions[0][3].prompts[1]
    assert said in repair, repair


REPOS = {C1: "shop", C2: "shop", C3: "mobile"}
MIXES = (
    "proves scenarios in one repo and scenarios in more repos ({}: shop; {}: mobile, shop):"
    " make a work order for each kind"
)


def repo_runner(
    service: AuthoringService, tdd: UUID, repos: Mapping[str, str], *script: Any
) -> tuple[FakeEngine, DraftRunner]:
    async def component_repos(tdd_id: UUID) -> Mapping[str, str]:
        assert tdd_id == tdd
        return repos

    fake = FakeEngine(list(script))
    return fake, DraftRunner(service, load_declaration(), fake, component_repos=component_repos)


def two_scenarios(ready: Ready, *proofs: list[str]) -> EngineTurn:
    """S1 needs Api and Store, S2 needs each component; one work order for each of `proofs`."""
    texts = {"given": "An order.", "steps": "Ask for it.", "expected": "The order."}
    scenarios = [
        {"label": "S1", "name": "Store reads", "flows": ready.key_flows, "components": [C1, C2]},
        {"label": "S2", "name": "Web reads", "flows": ready.key_flows,
         "criteria": [ready.criterion], "components": [C1, C2, C3]},
    ]  # fmt: skip
    summary = {"goal": "The system reads.", "environment": "Local.", "checks": ["not given"]}
    return plan([
        change("integration-summary", summary),
        *(change("system-scenarios", s | texts) for s in scenarios),
        *(change("integration-work-orders",
                 {"label": f"I{n}", "title": "Read orders", "goal": "Reads.", "proof": proof,
                  "waits": [W1]})
          for n, proof in enumerate(proofs, 1)),
    ])  # fmt: skip


async def test_a_plan_that_mixes_repos_goes_back_to_the_agent(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    mixed, split = two_scenarios(ready, ["S1", "S2"]), two_scenarios(ready, ["S1"], ["S2"])
    fake, runs = repo_runner(service, ready.tdd, REPOS, mixed, split)
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    first, repair = fake.sessions[0][3].prompts
    assert [first.count(f'"repo": "{r}"') for r in ("shop", "mobile", "not known")] == [2, 1, 0]
    assert "I1 " + MIXES.format("S1", "S2") in repair, repair
    [waiting] = await service.suggestions(run.document_id)
    await service.accept_suggestion(waiting.row.id, operator())
    content = (await latest(meridian_store, run.document_id)).structured
    assert [o["proof"] for o in content["integration-work-orders"]] == [[SYS], ["SYS-ACME-02"]]


async def test_a_component_with_no_known_repo_gives_no_finding(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    mixed = two_scenarios(ready, ["S1", "S2"])
    fake, runs = repo_runner(service, ready.tdd, {C1: "shop", C2: "shop"}, mixed)
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason
    assert fake.sessions[0][3].prompts[0].count('"repo": "not known"') == 1


async def test_a_runner_without_the_repos_stores_a_mixed_plan(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    fake, runs = runner(service, two_scenarios(ready, ["S1", "S2"]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason
    assert '"repo":' not in fake.sessions[0][3].prompts[0]


async def test_a_fix_run_that_mixes_repos_gets_the_finding(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    _, runs = repo_runner(service, ready.tdd, REPOS, two_scenarios(ready, ["S1"], ["S2"]))
    run = await runs.start_integration_plan(ready.tdd, operator())
    await runs.wait_idle()
    [waiting] = await service.suggestions(run.document_id)
    await service.accept_suggestion(waiting.row.id, operator())
    order = (await latest(meridian_store, run.document_id)).structured["integration-work-orders"][0]
    goal = "The Store reads the orders of the Api."

    def fix(proof: list[str]) -> EngineTurn:
        item = {k: v for k, v in order.items() if k not in ("id", "block_id")}
        return plan([{"section": "integration-work-orders", "action": "replace", "after": None,
                      "block_id": order["block_id"],
                      "item": item | {"goal": goal, "proof": proof}}])  # fmt: skip

    async def answered(_: FakeSession) -> EngineTurn:
        threads = (await service.document_view(run.document_id)).open_threads
        return turn(review(answered=[{"item": str(t.id), "quote": goal} for t in threads]))

    finding = {"kind": "finding", "rating": "blocking", "section": "integration-work-orders",
               "item": None, "class": "weak", "note": "The goal does not say what reads.",
               "quote": "Reads."}  # fmt: skip
    fake, runs = repo_runner(
        service, ready.tdd, REPOS,
        *[turn({"questions": []})] * 2,  # the executor session of each work order
        turn(review(new_items=[finding])),
        fix([SYS, "SYS-ACME-02"]), fix([SYS]), answered,
    )  # fmt: skip
    chains = RunCoordinator(runs)
    await chains.start_review(run.document_id)
    await chains.wait_idle()
    [fixed] = [r for r in await service.runs_for(run.document_id) if r.verb == "plan-fix"]
    assert (fixed.state, fixed.attempts) == ("succeeded", 2), fixed.reason
    [repair] = [p for s in fake.sessions for p in s[3].prompts if "integration-order-mixes" in p]
    assert f"{IWO} " + MIXES.format(SYS, "SYS-ACME-02") in repair
