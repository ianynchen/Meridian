"""The review of all plans' run (MERIDIAN-132, "The run"): the start rule, the input in the
prompt, the stored findings, the repair turn, and the end of the run (the wait for another
run on a home document, a document changed while the run worked). The scripted fake engine
of `test_draft_runner.py`, the real service and store."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_decisions_waiting import World, awaiting_design, world  # noqa: F401 (fixture)
from test_document_scopes import scopes, systems  # noqa: F401 (fixtures)
from test_draft_runner import FakeEngine, FakeSession, prompts_used
from test_frd import accept_all, latest
from test_integration_plan_checks import IWO, Integration, design, reviewed_all  # noqa: F401
from test_integration_plan_runner import components
from test_low_level_state import C1, C2, C3, READ, edit, service  # noqa: F401 (fixtures)
from test_revise_runner import turn
from test_system_review_service import finding as review_item
from test_system_review_service import item_of
from test_tdd_ratify import ratify
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import system_review
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.schema import system_review_schema
from meridian.application.identity import agent, operator
from meridian.application.placement.step import PlacementStep
from meridian.application.systems.service import SystemsService

W1B = "WO-ACME1-02"
NOT_READY = "The integration plan needs a ratified plan of each component. Not ready: "
WAITS = "The integration plan has a suggestion that waits on you: accept or reject it first"
CHANGED = "A document changed while the review ran: review all plans again"
NOTE = "Store sends the order id as a number; Api reads it as a text."


def finding(item: str, call: str | None = None) -> dict[str, Any]:
    return {"item": item, "rating": "blocking", "class": "conflict", "note": NOTE, "call": call}


def out(*findings: dict[str, Any]) -> EngineTurn:
    return turn({"findings": list(findings)})


def runner(
    service: AuthoringService, *script: Any, limits: dict[str, Limits] | None = None
) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    return fake, DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(limits=limits or {})
    )


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system_review, "POLL_SECONDS", 0.01)


async def refused(runs: DraftRunner, tdd_id: UUID, said: str) -> None:
    """Both the refusal and the start give `said`; nothing starts."""
    assert await runs.system_review_refusal(tdd_id) == said
    with pytest.raises(ValueError) as refusal:
        await runs.start_system_review(tdd_id)
    assert str(refusal.value) == said


async def test_the_start_rule_refuses_with_each_reason_in_order(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    _, runs = runner(service)
    assert await runs.system_review_refusal(design.tdd) is None

    # 5: a run works on a document under the TDD
    rev = await meridian_store.latest_revision(design.low[C2])
    assert rev is not None
    other = await service.start_run(design.low[C2], "review", rev.id)
    await refused(runs, design.tdd, "A run works on the Store low-level TDD; wait for it to finish")
    await service.fail_run(other.id, "Stopped.", 0, None)

    # 4: a suggestion of the integration plan waits on the owner
    base = await meridian_store.latest_revision(design.plan)
    assert base is not None
    revise = await service.start_run(design.plan, "revise", base.id)
    order = (await latest(meridian_store, design.plan)).structured["integration-work-orders"][0]
    retitle = {"section": "integration-work-orders", "action": "replace",
               "block_id": order["block_id"],
               "item": {k: v for k, v in order.items() if k not in ("id", "block_id",
                                                                    "authored_by")}
               | {"title": "Read the orders"}}  # fmt: skip
    await service.submit_suggestions(
        design.plan, [("Clearer.", [retitle])], [], agent(), run_id=revise.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await refused(runs, design.tdd, WAITS)
    [waiting] = await service.suggestions(design.plan)
    await service.reject_suggestion(waiting.row.id, "No.", operator())

    # 6: a review of all plans is current
    await reviewed_all(service, design.plan)
    await refused(runs, design.tdd, "Nothing changed since this review")

    # 1: the parts of the integration plan's start rule (before 2 to 6); a draft of a
    # low-level TDD makes its plan a draft (the 0006 state rule), so rule 1 names it first
    await edit(service, meridian_store, design.low[C3], "design-summary", 0, summary="It shows.")
    await refused(runs, design.tdd, NOT_READY + "Web: the plan is not ratified")


async def test_a_dropped_components_draft_neither_holds_the_start_nor_is_read(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    """The review reads the components of the TDD's latest ratified revision, as the work
    queue does: the low-level TDD of a component that the TDD no longer has, with a draft,
    does not hold the start (rule 2) and is not in what the run reads."""
    tdd = await latest(meridian_store, design.tdd)
    web = next(c for c in tdd.structured["components"] if c["id"] == C3)
    base = await meridian_store.latest_revision(design.tdd)
    assert base is not None
    revise = await service.start_run(design.tdd, "revise", base.id)
    drop = {"section": "components", "action": "delete", "block_id": web["block_id"]}
    await service.submit_suggestions(
        design.tdd, [("The Web goes.", [drop])], [], agent(), run_id=revise.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await accept_all(service, design.tdd)
    await ratify(service, meridian_store, design.tdd)
    await edit(service, meridian_store, design.low[C3], "design-summary", 0, summary="It shows.")
    _, runs = runner(service)
    assert await runs.system_review_refusal(design.tdd) is None
    web_plan = [c.id for c in await meridian_store.children_of(design.low[C3])]
    sources = await service.plan_review.review_sources(design.tdd)
    assert design.low[C3] not in sources
    assert not set(web_plan) & set(sources)
    assert design.low[C2] in sources and design.plan in sources


async def test_a_failed_run_after_a_current_review_lets_the_review_start(
    service: AuthoringService, design: Integration
) -> None:
    """The spec ("The last run failed ... and the button on"): rule 6 does not refuse while a
    failed run is newer than the last succeeded review."""
    await reviewed_all(service, design.plan)
    sources = await service.plan_review.review_sources(design.tdd)
    failed = await service.start_run(
        design.plan, "system-review", sources[design.plan],
        sources={"documents": {}, "dependencies": 0, "scenarios": 0},
    )  # fmt: skip
    await service.fail_run(failed.id, "The agent stopped.", 1, None)
    _, runs = runner(service)
    assert await runs.system_review_refusal(design.tdd) is None


async def test_the_start_needs_an_integration_plan_with_a_work_order(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    ready = await components(service, meridian_store)
    _, runs = runner(service)
    await refused(runs, ready.tdd, "Write the integration plan first")
    await service.start_child(ready.tdd, operator(), child_type="integration-plan")
    await refused(runs, ready.tdd, "The integration plan has no work order yet")


async def test_the_prompt_has_each_dependency_the_work_orders_and_the_scenarios(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    api_cd, _ = await item_of(meridian_store, design.low[C1], "CD-")
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    api_flow, _ = await item_of(meridian_store, design.low[C1], "LF-")
    store_flow, _ = await item_of(meridian_store, design.low[C2], "LF-")
    key_flow, _ = await item_of(meridian_store, design.tdd, "FLOW-")
    fake, runs = runner(service, out())
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.document_id) == ("system-review", "succeeded", design.plan)
    assert "system-review.md" in await prompts_used(service, run.id)
    prompt = fake.sessions[0][3].prompts[0]
    # one block for the one dependency, with both sides and the waves
    assert prompt.count("### Store uses ") == 1
    assert f"### Store uses {READ}, which Api builds" in prompt
    for words in (api_cd, store_cd, api_flow, store_flow, '"name": "read_orders"'):
        assert words in prompt, words
    assert f"Store's work orders that need it: {W2} (wave 2)" in prompt
    assert f"Api's work orders that build it: {W1} (wave 1), {W1B} (wave 1)" in prompt
    # each work order in short, and the scenario with its key flow
    for order in (W1, W1B, W2, W3):
        assert f"- {order} (" in prompt
    assert f"- {W1B} (Api, wave 1): Set up. Goal: The Api runs." in prompt
    assert "SYS-ACME-01" in prompt and key_flow in prompt and "Store asks Api" in prompt
    # the rules
    text = " ".join(prompt.split())
    for words in (
        "A wrong use of another component's contract",
        "A dependency that the other side does not give, or gives too late",
        "A system scenario that expects a behaviour that no component's design promises",
        "Ask no question. A gap is a finding on the document that must give the fact.",
        "raise it again only when its reject reason no longer holds for the current text",
    ):
        assert words in text, words
    assert "no earlier finding" in text


def run_decisions(world: World, systems: SystemsService) -> RunDecisions:
    reads = DocumentReads(world.meridian)
    return RunDecisions(
        reads,
        DocumentScopes(reads, systems),
        awaiting_design(world.store, world.meridian),
        systems,
        world.sweep,
    )


async def test_the_prompt_has_the_decisions_of_the_tdd(
    service: AuthoringService, world: World, systems: SystemsService, design: Integration
) -> None:
    await PlacementStep(service, systems).try_now(design.tdd)
    mine = await world.long_term("Use the Shop queue", ("system", world.shop.id))
    other = await world.long_term("Elsewhere", ("system", uuid4()))
    fake = FakeEngine([out()])
    decisions = run_decisions(world, systems)
    runs = DraftRunner(service, load_declaration(), fake, decisions=decisions)
    await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    (a,) = await world.store.get_many([mine])
    (b,) = await world.store.get_many([other])
    assert decision_line(a) in prompt and decision_line(b) not in prompt
    assert "An item that does not obey a decision in force" in prompt


async def test_the_review_of_all_plans_reads_both_kinds(
    service: AuthoringService, world: World, systems: SystemsService, design: Integration
) -> None:
    await PlacementStep(service, systems).try_now(design.tdd)
    shop = ("system", world.shop.id)
    made = [
        await world.long_term("Keep one port", shop, ("work", "design")),
        await world.long_term("Test first", shop, ("work", "code")),
        await world.long_term("Use UTC", shop),
    ]
    fake = FakeEngine([out()])
    decisions = run_decisions(world, systems)
    runs = DraftRunner(service, load_declaration(), fake, decisions=decisions)
    await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    for d in await world.store.get_many(made):
        assert decision_line(d) in prompt, d.outcome


async def test_the_text_of_a_code_only_rule_reaches_the_fix_of_the_tdd(
    service: AuthoringService, world: World, systems: SystemsService, design: Integration
) -> None:
    """The fix run of the TDD does not have the rule in its list, so the finding gives it."""
    await PlacementStep(service, systems).try_now(design.tdd)
    shop = ("system", world.shop.id)
    code = await world.long_term("Retry three times", shop, ("work", "code"))
    other = await world.long_term("Keep one port", shop, ("work", "design"))
    flow, _ = await item_of(world.meridian, design.tdd, "FLOW-")
    note = f"{flow} retries one time. Decision {code}: Retry three times."
    fake = FakeEngine(
        [out(finding(flow) | {"note": note}), turn({"suggestions": [], "review_items": []})]
    )
    decisions = run_decisions(world, systems)
    runs = DraftRunner(service, load_declaration(), fake, sweep=world.sweep, decisions=decisions)
    await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    [thread] = await service.plan_review.system_review_threads(design.plan)
    assert thread.document_id == design.tdd
    await service.reply(thread.id, "Correct the flow.", operator())
    await runs.start_answer(thread.id)
    await runs.wait_idle()
    review, fix = (s[3].prompts[0] for s in fake.sessions[:2])
    (rule,) = await world.store.get_many([code])
    (kept,) = await world.store.get_many([other])
    assert decision_line(rule) in review
    assert note in fix and decision_line(rule) not in fix
    assert decision_line(kept) in fix


async def test_with_no_decision_store_the_prompt_says_so(
    service: AuthoringService, design: Integration
) -> None:
    fake, runs = runner(service, out())
    await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    assert "No decision store is configured" in fake.sessions[0][3].prompts[0]


async def test_a_good_output_stores_each_finding_on_its_home(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    store_cd, block = await item_of(meridian_store, design.low[C2], "CD-")
    frd_id = (await service.document_view(design.tdd)).document.parent_id
    assert frd_id is not None
    criterion, _ = await item_of(meridian_store, frd_id, "AC-")
    read: list[str] = []

    async def reads_then_answers(session: FakeSession) -> EngineTurn:
        tool = next(t for t in session.tools if t.name == "read_items")
        read.append(tool.description)
        read.append(await tool.handler(ids=[store_cd, W1, IWO, criterion]))
        return out(finding(store_cd, "Read the order id as a text."), finding(IWO))

    _, runs = runner(service, reads_then_answers)
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason
    # read_items names each document by its component and type, a plan as a plan
    assert "Store low-level TDD: " in read[0] and "Store plan: " in read[0]
    # read_items reaches every document under the TDD and the TDD's ancestors
    assert "Unknown ids" not in read[1]
    for words in (store_cd, W1, IWO, criterion):
        assert words in read[1], words
    sources = await service.plan_review.review_sources(design.tdd)
    assert done.sources == {
        "documents": {str(k): str(v) for k, v in sources.items()},
        "dependencies": 1,
        "scenarios": 1,
    }
    meta = {"raised_by": "system-review", "run": str(run.id)}
    [home] = [t for t in await service.threads(design.low[C2]) if t.anchor_meta == meta]
    assert (UUID(home.block_id), home.origin_document_id, home.severity, home.class_) == (
        block, design.plan, "blocking", "conflict",
    )  # fmt: skip
    [body] = [
        m.body for m in await service.thread_messages(design.low[C2]) if m.thread_id == home.id
    ]
    assert body == NOTE + "\n\nProposed change: Read the order id as a text."
    [own] = [t for t in await service.threads(design.plan) if t.anchor_meta == meta]
    [own_body] = [
        m.body for m in await service.thread_messages(design.plan) if m.thread_id == own.id
    ]
    assert own_body == NOTE  # no call: the note alone
    assert (await service.plan_review.system_review_status(design.plan)).current


async def test_the_prompt_has_the_earlier_findings_with_their_reasons(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    await reviewed_all(service, design.plan, [(store_cd, review_item())])
    [earlier] = await service.plan_review.system_review_threads(design.plan)
    await service.reject_item(earlier.id, "The Api takes both forms.", operator())
    # a change, so the review is not current
    await edit(service, meridian_store, design.plan, "integration-work-orders", 0,
               title="Read all orders end to end")  # fmt: skip
    fake, runs = runner(service, out())
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    prompt = fake.sessions[0][3].prompts[0]
    assert f'"item": "{store_cd}"' in prompt
    assert '"state": "rejected"' in prompt
    assert '"reason": "The Api takes both forms."' in prompt
    assert "Store calls read_orders with a field that Api does not take." in prompt


async def test_an_unknown_id_gets_one_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    limits = {"system-review": Limits(max_attempts=2)}
    fake, runs = runner(service, out(finding("CD-ACME9-99")), out(finding(store_cd)), limits=limits)
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2), done.reason
    repair = fake.sessions[0][3].prompts[1]
    assert "review-anchor-unresolved" in repair and "CD-ACME9-99" in repair
    assert len(await service.plan_review.system_review_threads(design.plan)) == 1


async def test_a_second_bad_output_fails_the_run(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    limits = {"system-review": Limits(max_attempts=2)}
    _, runs = runner(
        service, out(finding("CD-ACME9-99")), out(finding("CD-ACME9-98")), limits=limits
    )
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("failed", 2)
    assert "no document has item CD-ACME9-98" in (done.reason or "")
    assert await service.plan_review.system_review_threads(design.plan) == []


async def test_a_run_on_a_home_document_at_the_end_is_waited_for(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    """Review Focus 3: a coordinator's review starts on a home document while the review
    runs; the review waits, then stores."""
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    rev = await meridian_store.latest_revision(design.low[C2])
    assert rev is not None
    other: list[UUID] = []

    async def another_run_starts(session: FakeSession) -> EngineTurn:
        other.append((await service.start_run(design.low[C2], "review", rev.id)).id)
        return out(finding(store_cd))

    _, runs = runner(service, another_run_starts)
    run = await runs.start_system_review(design.tdd)
    while not other:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)  # many polls
    assert (await service.get_run(run.id)).state == "running"
    assert await service.plan_review.system_review_threads(design.plan) == []
    await service.fail_run(other[0], "Stopped.", 0, None)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "succeeded", done.reason
    [stored] = await service.plan_review.system_review_threads(design.plan)
    assert stored.document_id == design.low[C2]


async def test_the_wait_ends_at_the_time_cap(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    rev = await meridian_store.latest_revision(design.low[C2])
    assert rev is not None

    async def another_run_starts(session: FakeSession) -> EngineTurn:
        await service.start_run(design.low[C2], "review", rev.id)
        return out(finding(store_cd))

    limits = {"system-review": Limits(time_cap_seconds=1.0)}
    _, runs = runner(service, another_run_starts, limits=limits)
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert f"is working on document {design.low[C2]}" in (done.reason or "")
    assert await service.plan_review.system_review_threads(design.plan) == []


async def test_a_home_changed_while_the_run_worked_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    """Review Focus 3: a home document gets a new revision during the run."""
    store_cd, _ = await item_of(meridian_store, design.low[C2], "CD-")

    async def the_home_changes(session: FakeSession) -> EngineTurn:
        await edit(service, meridian_store, design.low[C2], "design-summary", 0, summary="New.")
        return out(finding(store_cd))

    _, runs = runner(service, the_home_changes)
    run = await runs.start_system_review(design.tdd)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.reason) == ("failed", CHANGED)
    assert await service.plan_review.system_review_threads(design.plan) == []


async def test_the_coordinator_starts_the_review(
    service: AuthoringService, design: Integration
) -> None:
    _, runs = runner(service, out())
    coordinator = RunCoordinator(runs)
    run = await coordinator.start_system_review(design.tdd)
    await coordinator.wait_idle()
    assert (run.verb, (await service.get_run(run.id)).state) == ("system-review", "succeeded")


def test_the_output_schema_has_the_finding_fields() -> None:
    schema = system_review_schema(load_declaration())
    item = schema["properties"]["findings"]["items"]  # type: ignore[index]
    assert item["required"] == ["item", "rating", "class", "note", "call"]
    assert item["properties"]["rating"]["enum"] == ["blocking", "advisory"]
    assert item["properties"]["call"] == {"type": ["string", "null"]}
