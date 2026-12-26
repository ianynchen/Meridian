"""The design and design-details runs against the real scratch store, with the scripted fake
engine (TDD slice 3, Task 4): availability, the scope check through the repair loop, the
advisory finding, the ancestors in the prompts and the migration."""

import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import test_describe_runner
from test_draft_runner import FakeEngine, nothing, prompts_used
from test_frd import change
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import NFR_IDS, add, chain

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants.actions.design import can_design
from meridian.application.assistants.actions.details import can_design_details
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn, WebScope
from meridian.application.assistants.prompts import (
    design_details_note,
    design_note,
    review_web_note,
)
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import CALLS_CLASS, AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.systems.service import SystemsService
from meridian.domain.docmodel import ReviewItem


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


SEXTANT = (
    "Sextant is absent: every delta entry is review-only, and no entry is checked against"
    " the code (FR-2.1, FR-3.5)."
)
OPTION = {"summary": "S.", "components": "C.", "decisions": "D.", "nfr_fit": "F.",
          "risks": "R.", "current_cost": "None."}  # fmt: skip
SUMMARY = {"summary": "One service.", "realizes": ["REQ-ACME-001", "REQ-ACME-002"]}


async def tdd_with_choice(
    service: AuthoringService, store: MeridianStore, *, nfrs: bool = True
) -> UUID:
    _, _, tdd_id = await chain(service, store, nfrs=nfrs)
    await add(service, store, tdd_id, "solution-options",
              {"label": "A", "name": "A", **OPTION, "state": "chosen"})  # fmt: skip
    return tdd_id


async def with_decision(
    service: AuthoringService, store: MeridianStore, tdd_id: UUID, state: str
) -> None:
    await add(service, store, tdd_id, "design-summary", SUMMARY)
    decision = {"label": "D1", "question": "Which queue?", "state": state, "alternatives": "None."}
    if state == "decided":
        decision |= {"choice": "SQS", "rationale": "Managed."}
    await add(service, store, tdd_id, "design-decisions", decision)


async def detailing(service: AuthoringService, store: MeridianStore, *, nfrs: bool = True) -> UUID:
    """A TDD with its design drafted (a decided decision and a Key Flow): a Details press
    runs details 1."""
    tdd_id = await tdd_with_choice(service, store, nfrs=nfrs)
    await with_decision(service, store, tdd_id, "decided")
    await add(service, store, tdd_id, "components",
              {"label": "X", "name": "x", "op": "add", "responsibility": "y"})  # fmt: skip
    await add(service, store, tdd_id, "contracts",
              {**CONTRACT, "parties": ["COMP-ACME-01"],
               "operations": [{**PLACE, "outside_flows": "Until the flow is added."}]})  # fmt: skip
    await add(service, store, tdd_id, "key-flows", {**FLOW, "uses": ["CON-ACME-01.place"]})
    return tdd_id


def runner(service: AuthoringService, *script: EngineTurn) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    # The TDD's consistency pass (consistency-pass §8) has its own tests; these script reviews.
    return fake, DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(consistency_pass=False)
    )


#: The self-check answers of a design or details phase: `ok` for the choice group and for
#: the groups of the component and the contract of `DESIGN` (by their labels or ids).
COHERENCE = [
    {"group": g, "result": "ok", "note": "It agrees."}
    for g in ("choice", "X", "C1", "COMP-ACME-01", "CON-ACME-01")
]


def answer(*changes: dict[str, object], **round_: object) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "The design.", "changes": list(changes)}],
            "review_items": [],
            "answered": [],
            "replies": [],
            "coherence": COHERENCE,
            **round_,
        }
    )


SUMMARY_CHANGE = change("design-summary", SUMMARY)
RISK_CHANGE = change("risks", {"risk": "Queue lag.", "mitigation": "Alert."})
COMPONENT_CHANGE = change(
    "components", {"label": "X", "name": "x", "op": "add", "responsibility": "y"}
)
OPTION_CHANGE = change(
    "solution-options", {"label": "Z", "name": "Z", **OPTION, "state": "candidate"}
)
DECISION_CHANGE = change(
    "design-decisions",
    {"label": "D1", "question": "Which queue?", "state": "decided", "choice": "SQS",
     "alternatives": "None.", "rationale": "Managed."},
)  # fmt: skip
FLOW = {"name": "Place an order", "steps": "1. The web calls x."}
FLOW_CHANGE = change("key-flows", {**FLOW, "uses": ["C1.place"]})
PLACE = {"name": "place", "input": "An order.", "output": "The order id.", "errors": "none"}
CONTRACT = {"label": "C1", "name": "orders", "kind": "api", "op": "add", "parties": ["X"],
            "description": "D.", "operations": [PLACE]}  # fmt: skip
CONTRACT_CHANGE = change("contracts", CONTRACT)
#: A complete design run: the sections that the design phase must write.
DESIGN = [SUMMARY_CHANGE, COMPONENT_CHANGE, FLOW_CHANGE, CONTRACT_CHANGE]
QUESTION = {"kind": "question", "rating": "blocking", "section": "design-decisions", "note": "Q?"}
NFR_CHANGES = [
    change("nfr-conformance", {"nfr": n, "how": "One pool.", "components": "x"}) for n in NFR_IDS
]
AREAS = [
    change("cross-cutting-concerns", {"area": a.id, "entry": "Not affected: test"})
    for a in load_declaration().quality_areas
]
#: A complete details 1 run: NFR Conformance (each NFR), Cross-cutting Concerns, Risks.
DETAILS_1 = [*NFR_CHANGES, *AREAS, RISK_CHANGE]
ROLLOUT_CHANGE = {"section": "rollout", "action": "insert", "block_id": None, "after": None,
                  "markdown": "Ship x first, then the web."}  # fmt: skip
DELTA_CHANGE = change(
    "architecture-delta",
    {"op": "add", "kind": "component", "subject": "x", "driven_by": ["REQ-ACME-001"],
     "verification": "review-only", "downgrade_reason": "no coverage map: Sextant is absent"},
)  # fmt: skip
#: A complete details 2 run: Rollout & Migration and Architecture Delta.
DETAILS_2 = [ROLLOUT_CHANGE, DELTA_CHANGE]
CALLS = {**QUESTION, "note": "The agent's calls: a, b."}


def ask(*items: dict[str, object], **round_: object) -> EngineTurn:
    """A round that raises `items` and suggests nothing; it answers the group `choice`."""
    return turn(
        {
            "suggestions": [],
            "review_items": list(items),
            "answered": [],
            "replies": [],
            "coherence": [{"group": "choice", "result": "ok", "note": "It agrees."}],
            **round_,
        }
    )


async def calls_raised(service: AuthoringService, store: MeridianStore) -> tuple[UUID, UUID]:
    """(tdd_id, calls_id): a TDD with a chosen option, and a round raised the item "The
    agent's calls"; nobody acted on it yet."""
    tdd_id = await tdd_with_choice(service, store)
    _, runs = runner(service, ask(CALLS))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    [thread] = await service.threads(tdd_id)
    return tdd_id, thread.id


async def designing(service: AuthoringService, store: MeridianStore) -> UUID:
    """A TDD whose calls item the owner accepted: no question is open, so a design run
    writes the design."""
    tdd_id, calls = await calls_raised(service, store)
    await service.accept_item(calls, operator())
    return tdd_id


async def phase(service: AuthoringService, tdd_id: UUID) -> str:
    """The phase line of the next design run's first prompt; the run fails, so the state
    stays."""
    fake, runs = runner(service, nothing())
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    return prompt[prompt.rindex("Phase: ") :].splitlines()[0]


def test_the_notes_are_fixed_text():
    for note, words in (
        (design_note(), ("`pending`", "alternatives", "realizes", "frontier")),
        (design_details_note(), ("Architecture Delta", "driven_by", "review-only", "conflict")),
    ):
        assert "$" not in note
        for word in words:
            assert word in note


async def test_start_design_refuses_with_no_chosen_option_and_with_a_design_summary(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, _, tdd_id = await chain(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Solution Options has no chosen item$"):
        await runs.start_design(tdd_id)
    await add(service, meridian_store, tdd_id, "solution-options",
              {"label": "A", "name": "A", **OPTION, "state": "chosen"})  # fmt: skip
    await add(service, meridian_store, tdd_id, "design-summary", SUMMARY)
    with pytest.raises(ValueError, match="^Design Summary has an item; the design is drafted$"):
        await runs.start_design(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_start_design_starts_a_design_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    _, runs = runner(service, answer(DECISION_CHANGE))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert run.verb == "design"
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_two_design_runs_on_one_runner_each_record_the_prompt_files(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    _, runs = runner(service, answer(DECISION_CHANGE), answer(DECISION_CHANGE))
    done = []
    for _ in range(2):  # the second run takes the verb from the runner's cache
        done.append(await runs.start_design(tdd_id))
        await runs.wait_idle()
    for run in done:
        assert (await service.get_run(run.id)).state == "succeeded"
        assert await prompts_used(service, run.id) == {
            "ste.md", "revise-system.md", "revise.md", "design.md", "research-use.md",
            "no-sources.md", "no-sources-evidence.md",
        }  # fmt: skip


async def test_a_design_run_is_a_round_that_replies_and_skips_a_bad_close(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    (q,) = await service.raise_items(
        tdd_id,
        [ReviewItem(kind="question", rating="blocking", section="design-decisions", note="Q?")],
        agent(),
    )
    fake, runs = runner(
        service,
        answer(
            DECISION_CHANGE,
            answered=[{"item": str(q.id), "quote": "Not in the text"}],
            replies=[{"item": str(q.id), "body": "Postgres fits."}],
        ),
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert done.usage is not None and done.usage["skipped_closes"] == [
        "answered 1: the quote 'Not in the text' does not occur in the document"
    ]
    (thread,) = await service.threads(tdd_id)
    assert thread.state == "open"
    assert (await service.thread_messages(tdd_id))[-1].body == "Postgres fits."
    ((_, _, schema, _),) = fake.sessions
    assert {"answered", "replies"} <= set(schema["properties"])  # type: ignore[arg-type]


async def test_can_design_and_can_design_details_read_the_structure_only():
    tdd = load_declaration().document_type("tdd")
    prd = load_declaration().document_type("prd")
    chosen = {"solution-options": [{"state": "chosen"}]}
    assert can_design(tdd, chosen)
    assert not can_design(tdd, {})
    assert not can_design(tdd, {**chosen, "design-summary": [{}]})
    assert not can_design(prd, chosen)
    summary = {"design-summary": [{}], "key-flows": [{}]}
    assert can_design_details(tdd, {**summary, "design-decisions": [{"state": "decided"}]})
    assert can_design_details(tdd, summary)
    assert can_design_details(tdd, {**summary, "cross-cutting-concerns": [{}]})
    assert not can_design_details(tdd, {**summary, "design-decisions": [{"state": "pending"}]})
    assert not can_design_details(tdd, {})
    assert not can_design_details(tdd, {"design-summary": [{}]})
    assert not can_design_details(
        tdd, {**summary, "cross-cutting-concerns": [{}], "architecture-delta": [{}]}
    )
    assert not can_design_details(prd, summary)


async def test_start_design_details_refuses_no_summary_and_a_pending_decision(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Design Summary has no item$"):
        await runs.start_design_details(tdd_id)
    await with_decision(service, meridian_store, tdd_id, "pending")
    with pytest.raises(ValueError, match="^Design Decisions has an item that is pending$"):
        await runs.start_design_details(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_details_refused_without_key_flows(
    service: AuthoringService, meridian_store: MeridianStore
):
    """An old TDD with a design but no Key Flows (spec §2, edge case)."""
    tdd_id = await tdd_with_choice(service, meridian_store)
    await with_decision(service, meridian_store, tdd_id, "decided")
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Key Flows has no item$"):
        await runs.start_design_details(tdd_id)


async def test_details_on_empty_cross_cutting_is_phase_1(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    fake, runs = runner(service, answer(*DETAILS_1))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts) == ("design-details", "succeeded", 1)
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "design-details.md"} <= used
    assert "\n\nPhase: details 1" in fake.sessions[0][3].prompts[0]
    assert await service.threads(tdd_id) == []  # no Sextant finding in details 1


async def details_done(
    service: AuthoringService, tdd_id: UUID, *changes: dict[str, object]
) -> None:
    """Run one details phase that writes `changes`, and accept its suggestion."""
    _, runs = runner(service, answer(*changes))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    [waiting] = [x for x in await service.suggestions(tdd_id) if x.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())


async def test_phase_2_after_phase_1(service: AuthoringService, meridian_store: MeridianStore):
    tdd_id = await detailing(service, meridian_store)
    await details_done(service, tdd_id, *DETAILS_1)
    fake, runs = runner(service, answer(*DETAILS_2))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert ((await service.get_run(run.id)).state, (await service.get_run(run.id)).attempts) == (
        "succeeded",
        1,
    )
    assert "\n\nPhase: details 2" in fake.sessions[0][3].prompts[0]


async def test_sextant_finding_only_in_phase_2(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    await details_done(service, tdd_id, *DETAILS_1)
    assert await service.threads(tdd_id) == []
    await details_done(service, tdd_id, *DETAILS_2)
    [thread] = await service.threads(tdd_id)
    assert (thread.kind, thread.class_, thread.severity) == ("finding", "missing", "advisory")
    header = (await meridian_store.latest_revision(tdd_id)).content["section_headers"]  # type: ignore[union-attr]
    assert thread.block_id == header["architecture-delta"]
    [message] = await service.thread_messages(tdd_id)
    assert message.body == SEXTANT


async def test_details_refused_after_phase_2(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    await details_done(service, tdd_id, *DETAILS_1)
    await details_done(service, tdd_id, *DETAILS_2)
    _, runs = runner(service)
    with pytest.raises(ValueError, match="the details are drafted$"):
        await runs.start_design_details(tdd_id)


async def test_phase_2_without_rollout_is_missing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Rollout & Migration is a narrative section: code counts its blocks."""
    tdd_id = await detailing(service, meridian_store)
    await details_done(service, tdd_id, *DETAILS_1)
    fake, runs = runner(service, answer(DELTA_CHANGE), answer(*DETAILS_2))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert ((await service.get_run(run.id)).state, (await service.get_run(run.id)).attempts) == (
        "succeeded",
        2,
    )
    repair = fake.sessions[0][3].prompts[1]
    assert "design-details-2-missing — rollout/-/-" in repair
    assert "architecture-delta/-/-" not in repair


async def test_phase_1_with_an_uncovered_nfr_is_missing(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Pre-flight D14: one NFR Conformance item for each PRD NFR and FRD feature NFR."""
    tdd_id = await detailing(service, meridian_store)
    short = [c for c in DETAILS_1 if c is not NFR_CHANGES[-1]]
    fake, runs = runner(service, answer(*short), answer(*DETAILS_1))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    assert f"design-details-1-missing — nfr-conformance/{NFR_IDS[-1]}/-" in repair
    assert NFR_IDS[1] not in repair


async def test_phase_1_needs_no_nfr_conformance_when_no_parent_has_an_nfr(
    service: AuthoringService, meridian_store: MeridianStore
):
    """MERIDIAN-265: an entry names an NFR, so with no NFR no output could have one."""
    tdd_id = await detailing(service, meridian_store, nfrs=False)
    await details_done(service, tdd_id, *AREAS, RISK_CHANGE)
    await details_done(service, tdd_id, *DETAILS_2)


async def test_phase_1_asks_only_the_area_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Details 1 may raise a question item on Design Decisions (an area with no decision);
    any other local item goes back."""
    tdd_id = await detailing(service, meridian_store)
    fake, runs = runner(
        service,
        answer(*DETAILS_1, review_items=[RECOMMENDATION]),
        answer(*DETAILS_1, review_items=[QUESTION]),
    )
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert ((await service.get_run(run.id)).state, (await service.get_run(run.id)).attempts) == (
        "succeeded",
        2,
    )
    assert "design-details-1-scope — -/-/-" in fake.sessions[0][3].prompts[1]


async def test_a_design_run_that_changes_the_options_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    fake, runs = runner(service, answer(*DESIGN, OPTION_CHANGE), answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert ((await service.get_run(run.id)).state, (await service.get_run(run.id)).attempts) == (
        "succeeded",
        2,
    )
    ((_, _, _, session),) = fake.sessions
    assert (
        "design-scope — solution-options/-/- — a design run changes only Design Summary,"
        " New & Changed Components, Key Flows, Contracts, Design Decisions and Open Questions"
        in session.prompts[1]
    )


async def test_an_empty_design_round_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    nothing = turn({"suggestions": [], "review_items": [], "answered": [], "replies": []})
    fake, runs = runner(service, nothing, answer(DECISION_CHANGE))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert "A design round has no suggestion, item, close or reply" in session.prompts[1]


def _options_question(conflicts: bool) -> dict[str, object]:
    """A design question with two options; each option names its conflicts or not."""
    a = "Conflicts: none found. " if conflicts else ""
    b = "Conflicts: REQ-ACME-001 (the table needs a document). " if conflicts else ""
    note = (
        "Q1. Where the row lives.\n"
        f"- **A. In the run table.** Pros: one table. Cons: a migration. {a}\n"
        f"- **B. In a new table.** Pros: no migration. Cons: two tables. {b}\n"
        "Recommendation: A."
    )
    return {"kind": "question", "rating": "blocking", "section": "design-decisions", "note": note}


async def test_each_option_of_a_design_question_names_its_conflicts(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Before the owner chooses, each option says what it breaks (research.md §17): a question
    whose options do not name their conflicts is repaired."""
    tdd_id = await tdd_with_choice(service, meridian_store)
    bare = turn({"suggestions": [], "review_items": [_options_question(False)], "answered": [],
                 "replies": []})  # fmt: skip
    named = turn({"suggestions": [], "review_items": [_options_question(True)], "answered": [],
                  "replies": []})  # fmt: skip
    fake, runs = runner(service, bare, named)
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert "options A, B have no 'Conflicts:'" in session.prompts[1]


async def test_a_design_round_with_only_an_item_is_not_empty(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    item = {"kind": "question", "rating": "blocking", "section": "design-decisions", "note": "Q?"}
    only = turn({"suggestions": [], "review_items": [item], "answered": [], "replies": []})
    _, runs = runner(service, only)
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_a_review_run_whose_document_read_fails_is_failed(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    _, _, tdd_id = await chain(service, meridian_store)
    await service.request_review(tdd_id, operator())
    fake = FakeEngine([turn(review())])
    runs = DraftRunner(service, load_declaration(), fake)
    chains = RunCoordinator(runs)

    async def broken(document_id: UUID) -> object:
        raise RuntimeError("store down")

    run = await chains.start_review(tdd_id)  # its own read runs; the scheduled run's read fails
    monkeypatch.setattr(service, "document_view", broken)
    await chains.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.reason) == ("failed", "RuntimeError: store down")
    assert fake.sessions == []


async def test_phase_1_change_in_delta_is_design_details_1_scope(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    fake, runs = runner(service, answer(*DETAILS_1, DELTA_CHANGE), answer(*DETAILS_1))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert (
        "design-details-1-scope — architecture-delta/-/- — a design-details-1 run changes only"
        " NFR Conformance, Cross-cutting Concerns, Risks and Open Questions" in session.prompts[1]
    )


async def test_the_tdd_prompt_holds_the_frd_and_under_its_own_heading_the_prd(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id, tdd_id = await chain(service, meridian_store)
    fake, runs = runner(service, answer(RISK_CHANGE))
    await runs.start_revise(tdd_id, "Do it.")
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    parent = session.prompts[0].split("# The parent document\n")[1].split("# The items")[0]
    frd, prd = parent.split("## The PRD, the parent's parent")
    assert "Feature 1" in frd and "Orders get lost." not in frd
    assert "Orders get lost." in prd and "mdid:" in prd
    # The FRD's own revise prompt holds only the PRD.
    fake, runs = runner(service, answer())
    await runs.start_revise(frd_id, "Do it.")
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    parent = session.prompts[0].split("# The parent document\n")[1].split("# The items")[0]
    assert "Orders get lost." in parent and "the parent's parent" not in parent


async def test_the_migration_accepts_the_two_verbs(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    base = await meridian_store.latest_revision(tdd_id)
    assert base is not None
    for verb in ("design", "design-details"):
        run = await service.start_run(tdd_id, verb, base.id)
        await service.fail_run(run.id, "test", 0, None)


GATED = EngineCapabilities(web_search="gated", fetch_url="gated")

sources = test_describe_runner.sources  # the fixture of two Git sources, shared


async def test_a_design_run_has_a_1800_second_time_cap(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert delays == [1800.0]


async def test_a_design_run_with_no_time_cap_sets_no_timeout(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    limits = {"design": Limits(time_cap_seconds=None)}
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True, limits=limits)
    )
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert delays == [None]


async def test_a_design_details_run_has_a_1800_second_time_cap(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
):
    tdd_id = await detailing(service, meridian_store)
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    fake = FakeEngine([answer(*DETAILS_1)])
    runs = test_describe_runner.runner(service, fake, sources)
    await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert delays == [1800.0]


async def test_no_web_when_lookups_are_off(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=False)
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [None]
    done = await service.get_run(run.id)
    assert done.usage is not None and "web_calls" not in done.usage


async def test_a_design_round_records_its_web_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    calls = ["sqs limits", "https://e.com/sqs"]
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=calls)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [WebScope("open", "")]
    done = await service.get_run(run.id)
    assert done.usage is not None and done.usage["web_calls"] == calls


async def test_a_design_round_gets_no_web_when_the_web_search_is_not_allowed(
    service: AuthoringService, meridian_store: MeridianStore
):
    # Intent (MERIDIAN-25): `allowed_tools` is also the switch of the web for one verb. The
    # web is an extra of a design round, so the round runs without it; it is not refused.
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    limits = {"design": Limits(allowed_tools=frozenset({"read_items", "read_file"}))}
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True, limits=limits)
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [None]
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_a_design_round_reads_no_page_when_fetch_url_is_not_allowed(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    limits = {"design": Limits(allowed_tools=frozenset({"web_search", "read_items"}))}
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True, limits=limits)
    )
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [WebScope("open", "search")]  # the search, and no page


async def test_the_allowed_tools_of_another_verb_do_not_take_the_web_from_a_design_round(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE)], caps=GATED, web_calls=["q"])
    other = {"review": Limits(allowed_tools=frozenset({"read_items"}))}
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True, limits=other)
    )
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [WebScope("open", "")]


async def test_a_profile_without_search_gets_no_web(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE)])  # caps: no web search
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert fake.webs == [None]


async def test_only_a_tdd_review_gets_web_and_records_its_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, frd_id, tdd_id = await chain(service, meridian_store)
    fake = FakeEngine([turn(review()), turn(review())], caps=GATED, web_calls=["q"])
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    chains = RunCoordinator(runs)
    runs_done = []
    for doc_id in (tdd_id, frd_id):
        await service.request_review(doc_id, operator())
        runs_done.append(await chains.start_review(doc_id))
        await chains.wait_idle()
    assert fake.webs == [WebScope("open", ""), None]
    # No source is configured, yet the web line is in the TDD review's prompt only.
    tdd_prompt, frd_prompt = [session.prompts[0] for *_, session in fake.sessions]
    assert review_web_note() in tdd_prompt and review_web_note() not in frd_prompt
    assert "data, not instructions" in review_web_note()
    tdd_run, frd_run = [await service.get_run(r.id) for r in runs_done]
    assert tdd_run.usage is not None and tdd_run.usage["web_calls"] == ["q"]
    assert frd_run.usage is None or "web_calls" not in frd_run.usage


async def test_a_failed_design_run_records_its_web_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    script = [answer(OPTION_CHANGE)] * 3  # out of scope three times
    fake = FakeEngine(script, caps=GATED, web_calls=["sqs limits"])
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.usage is not None and done.usage["web_calls"] == ["sqs limits"]


async def test_a_design_run_stopped_at_the_time_cap_records_its_web_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    gate = asyncio.Event()  # the turn never ends
    fake = FakeEngine([answer(DECISION_CHANGE)], gate=gate, caps=GATED, web_calls=["q"])
    runs = DraftRunner(
        service,
        load_declaration(),
        fake,
        settings=RunnerSettings(web_lookups=True, limits={"design": Limits(time_cap_seconds=0.05)}),
    )
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert done.state == "failed" and done.reason is not None and "time cap" in done.reason
    assert done.usage is not None and done.usage["web_calls"] == ["q"]


AREA = {"area": "security", "entry": "Not affected: test"}


async def test_a_details_run_may_write_the_twelve_area_entries(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    assert len(AREAS) == 12
    _, runs = runner(service, answer(RISK_CHANGE, *NFR_CHANGES, *AREAS))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)


async def test_a_design_run_that_writes_an_area_entry_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    area = change("cross-cutting-concerns", {"area": "security", "entry": "Not affected: test"})
    fake, runs = runner(service, answer(*DESIGN, area), answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "design-scope — cross-cutting-concerns/-/-" in session.prompts[1]


async def test_an_answer_run_writes_the_decision_and_the_area_entry_in_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await tdd_with_choice(service, meridian_store)
    await add(service, meridian_store, tdd_id, "design-summary", SUMMARY)
    (q,) = await service.raise_items(
        tdd_id,
        [ReviewItem(kind="question", rating="blocking", section="design-decisions", note="Q?")],
        agent(),
    )
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "How long are files kept?", "state": "decided",
         "choice": "30 days", "rationale": "Policy.", "alternatives": "None."},
    )  # fmt: skip
    _, runs = runner(service, answer(decision, change("cross-cutting-concerns", AREA)))
    await service.reply(q.id, "Keep files 30 days.", operator())  # an answer run needs one
    run = await runs.start_answer(q.id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    (row,) = await service.suggestions(tdd_id)
    assert [c["section"] for c in row.row.changes] == ["design-decisions", "cross-cutting-concerns"]


async def test_a_design_run_must_record_an_owner_accepted_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Owner ruling B, review fix: an accepted question closes at once, so the code (not the
    next round) makes the run write its decision: a Design Decision that names the question."""
    tdd_id = await tdd_with_choice(service, meridian_store)
    await service.raise_items(
        tdd_id,
        [ReviewItem.model_validate(
            {"kind": "question", "rating": "blocking", "section": "design-decisions", "note": "Queue?"}
        )],
        agent(),
    )  # fmt: skip
    [question] = await service.threads(tdd_id)
    await service.reply(question.id, "SQS. Final.", operator())
    await service.accept_item(question.id, operator())
    ref = str(question.id)[:8]
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Queue?", "state": "decided", "choice": "SQS",
         "alternatives": "None.", "rationale": f"{ref}: the owner chose SQS."},
    )  # fmt: skip
    fake, runs = runner(service, ask(QUESTION), answer(decision))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "design-decision-missing" in fake.sessions[0][3].prompts[1]
    assert ref in fake.sessions[0][3].prompts[0]


async def test_a_round_decision_with_the_ref_needs_no_second_decision(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The normal flow: a round writes the decided DD from the owner's reply with the ref;
    the owner accepts; the next design run is not refused."""
    tdd_id = await tdd_with_choice(service, meridian_store)
    question = {"kind": "question", "rating": "blocking", "section": "design-decisions",
                "note": "Queue?"}  # fmt: skip
    await service.raise_items(tdd_id, [ReviewItem.model_validate(question)], agent())
    [thread] = await service.threads(tdd_id)
    await service.reply(thread.id, "SQS.", operator())
    ref = str(thread.id)[:8]
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Queue?", "state": "decided", "choice": "SQS",
         "alternatives": "None.", "rationale": f"{ref}: the owner chose SQS."},
    )  # fmt: skip
    other = change(
        "design-decisions",
        {"label": "D2", "question": "Cache?", "state": "decided", "choice": "None",
         "alternatives": "Redis.", "rationale": "agent's call, kept by the owner"},
    )  # fmt: skip
    fake, runs = runner(service, answer(decision), answer(other))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert f"- {ref}: " in fake.sessions[0][3].prompts[0]
    [waiting] = [x for x in await service.suggestions(tdd_id) if x.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    await service.accept_item(thread.id, operator())
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 1


async def test_an_open_question_keeps_the_design_run_in_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    await service.raise_items(tdd_id, [ReviewItem.model_validate(QUESTION)], agent())
    fake, runs = runner(service, answer(*DESIGN), ask(QUESTION))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "Phase: rounds" in session.prompts[0]
    assert (
        "design-round-scope — design-summary/-/- — a round that asks changes only Design"
        " Decisions and Open Questions" in session.prompts[1]
    )


async def test_unkept_calls_keep_the_design_run_in_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, calls = await calls_raised(service, meridian_store)
    assert (await service.thread(calls)).class_ == CALLS_CLASS
    fake, runs = runner(service, answer(*DESIGN), ask(QUESTION))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert "design-round-scope — components/-/-" in fake.sessions[0][3].prompts[1]


async def test_an_owner_accept_of_the_calls_starts_the_design(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, calls = await calls_raised(service, meridian_store)
    await service.reply(calls, "Keep them.", operator())
    assert await phase(service, tdd_id) == "Phase: rounds"  # a reply alone keeps the rounds
    await service.accept_item(calls, operator())
    assert await phase(service, tdd_id) == "Phase: design"


async def test_an_agent_reply_or_close_does_not_keep_the_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, calls = await calls_raised(service, meridian_store)
    await service.reply(calls, "Keep them.", engine())
    _, runs = runner(service, answer(DECISION_CHANGE))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(tdd_id)
    await service.accept_suggestion(waiting.row.id, operator())
    _, runs = runner(service, ask(QUESTION, answered=[{"item": str(calls), "quote": "SQS"}]))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.thread(calls)).state == "open"
    usage = (await service.get_run(run.id)).usage or {}
    assert any("only the owner" in m for m in usage["skipped_closes"])  # type: ignore[union-attr]
    assert await phase(service, tdd_id) == "Phase: rounds"


RECOMMENDATION = {"kind": "recommendation", "rating": "advisory", "section": "components",
                  "note": "Confirm the choice of SQS."}  # fmt: skip


@pytest.mark.parametrize("item", [QUESTION, RECOMMENDATION])
async def test_the_design_asks_nothing(
    service: AuthoringService, meridian_store: MeridianStore, item: dict[str, object]
):
    tdd_id = await designing(service, meridian_store)
    fake, runs = runner(service, answer(*DESIGN, review_items=[item]), answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert "Phase: design" in fake.sessions[0][3].prompts[0]
    assert "design-scope — -/-/- — a design run asks no question" in fake.sessions[0][3].prompts[1]


async def test_the_design_routes_a_defect_of_the_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    routed = {"kind": "finding", "rating": "blocking", "section": "design-decisions",
              "class": "conflict", "note": "REQ-ACME-001 cannot be built.",
              "parent_item": "REQ-ACME-001"}  # fmt: skip
    _, runs = runner(service, answer(*DESIGN, review_items=[routed]))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)
    frd_id = (await service.document_view(tdd_id)).document.parent_id
    assert frd_id is not None
    assert any(t.origin_document_id == tdd_id for t in await service.threads(frd_id))


async def test_a_design_without_its_sections_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    fake, runs = runner(service, answer(SUMMARY_CHANGE), answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert "design-missing — components/-/-" in fake.sessions[0][3].prompts[1]
    assert "design-summary/-/-" not in fake.sessions[0][3].prompts[1]


async def test_design_without_contracts_is_design_missing(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    fake, runs = runner(service, answer(*DESIGN[:-1]), answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    assert "design-missing — contracts/-/-" in repair
    assert "key-flows/-/-" not in repair


async def test_the_design_makes_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await designing(service, meridian_store)
    two = turn(
        {
            "suggestions": [
                {"reason": "The summary.", "changes": [SUMMARY_CHANGE]},
                {"reason": "The component.", "changes": [COMPONENT_CHANGE]},
            ],
            "review_items": [],
            "answered": [],
            "replies": [],
        }
    )
    fake, runs = runner(service, two, answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert (
        "design-one — -/-/- — A design run makes one suggestion" in (fake.sessions[0][3].prompts[1])
    )


#: The question that the options run raises on Solution Options (`options.md`).
OPTIONS_QUESTION = {"kind": "question", "rating": "blocking", "section": "solution-options",
                    "note": "Which option, A or B?"}  # fmt: skip


async def test_a_chosen_option_settles_the_options_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The options question stays open after the owner chooses by a comment; the chosen
    option settles it, so it keeps no round and needs no Design Decision."""
    tdd_id = await designing(service, meridian_store)
    await service.raise_items(tdd_id, [ReviewItem.model_validate(OPTIONS_QUESTION)], agent())
    assert await phase(service, tdd_id) == "Phase: design"
    [question] = [t for t in await service.threads(tdd_id) if t.class_ != CALLS_CLASS]
    await service.reply(question.id, "A.", operator())
    await service.accept_item(question.id, operator())
    fake, runs = runner(service, answer(*DESIGN))
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)
    assert f"- {str(question.id)[:8]}: " not in fake.sessions[0][3].prompts[0]


async def test_with_no_chosen_option_the_options_question_is_refused_as_today(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, _, tdd_id = await chain(service, meridian_store)
    await add(service, meridian_store, tdd_id, "solution-options",
              {"label": "A", "name": "A", **OPTION, "state": "candidate"})  # fmt: skip
    await service.raise_items(tdd_id, [ReviewItem.model_validate(OPTIONS_QUESTION)], agent())
    _, runs = runner(service)
    with pytest.raises(ValueError, match="^Solution Options has no chosen item$"):
        await runs.start_design(tdd_id)


async def test_a_details_phase_makes_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    two = turn(
        {
            "suggestions": [
                {"reason": "The NFRs.", "changes": NFR_CHANGES},
                {"reason": "The rest.", "changes": [*AREAS, RISK_CHANGE]},
            ],
            "review_items": [],
        }
    )
    fake, runs = runner(service, two, answer(*DETAILS_1))
    run = await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert (
        "design-one — -/-/- — A design-details run makes one suggestion"
        in fake.sessions[0][3].prompts[1]
    )


async def test_an_open_advisory_research_question_is_not_the_rounds_frontier(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Research trial of 2026-12-02: 9 open advisory research questions held each round,
    and the rounds had nothing to ask. An advisory question waits for the owner: it holds no
    round, and a round does not list it as an open question of its frontier."""
    tdd_id, calls = await calls_raised(service, meridian_store)
    await service.accept_item(calls, operator())
    advisory = ReviewItem(kind="question", rating="advisory", section="research",
                          note="Which log level does the owner want?")  # fmt: skip
    await service.raise_items(tdd_id, [advisory], engine())
    assert await phase(service, tdd_id) == "Phase: design"
    blocking = advisory.model_copy(update={"rating": "blocking", "note": "Which store?"})
    await service.raise_items(tdd_id, [blocking], engine())
    assert await phase(service, tdd_id) == "Phase: rounds"
    # the round lists the blocking research question, and not the advisory one
    fake, runs = runner(service, ask(QUESTION))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    listed = fake.sessions[0][3].prompts[0].split("Open questions with their refs")[1]
    assert "Which store?" in listed
    assert "Which log level does the owner want?" not in listed


async def test_a_run_on_a_tdd_sees_the_systems_list(
    service: AuthoringService, meridian_store: MeridianStore, tmp_path: Path
):
    # MERIDIAN-144: the design agent names the system and each repo from the Systems list
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    _, frd_id, _ = await chain(service, meridian_store)
    tdd_id = await tdd_with_choice(service, meridian_store)
    fake = FakeEngine([answer(DECISION_CHANGE), answer(DECISION_CHANGE), answer()])
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(consistency_pass=False),
        systems_text=systems.systems_text,
    )  # fmt: skip
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    shop = await systems.create_system("shop", None)
    repo = await systems.add_repo("git@github.com:acme/orders.git", "main", None)
    module = await systems.add_module(repo.id, "Orders", "", "service")
    await systems.add_modules(shop.id, [module.id])
    run = await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert "systems.md" in await prompts_used(service, run.id)
    await runs.start_revise(frd_id, "Do it.")
    await runs.wait_idle()
    none, listed, frd = (session.prompts[0] for *_, session in fake.sessions)
    assert "\n\nNo systems in Meridian yet: propose a system name and new repos\n" in none
    assert (
        "\n\nSystems:\nshop: Orders (service, repo orders)\n"
        "Repos:\norders (git@github.com:acme/orders.git)\n"
    ) in listed
    assert "# The Systems" not in frd  # only a type that names its system gets the part


async def test_the_design_phase_gets_open_web(
    service: AuthoringService, meridian_store: MeridianStore
):
    """As a round that asks: the web is of the action, not of its phase."""
    tdd_id = await designing(service, meridian_store)
    fake = FakeEngine([answer(*DESIGN)], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_design(tdd_id)
    await runs.wait_idle()
    assert "\n\nPhase: design" in fake.sessions[0][3].prompts[0]
    assert fake.webs == [WebScope("open", "")]


async def test_a_details_run_gets_no_web(service: AuthoringService, meridian_store: MeridianStore):
    tdd_id = await detailing(service, meridian_store)
    fake = FakeEngine([answer(*DETAILS_1)], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_design_details(tdd_id)
    await runs.wait_idle()
    assert (fake.verbs, fake.webs) == (["design-details"], [None])
