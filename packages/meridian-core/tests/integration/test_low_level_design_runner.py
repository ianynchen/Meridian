"""The low-level-design run against the real scratch store, with the scripted fake engine
(low-level TDD slice 2, Task 2): the note, the refusal, the one-suggestion check through the
repair loop, the system section and the migration."""

import asyncio
import copy
from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, nothing, prompts_used
from test_frd import change
from test_low_level_start import C1, C2, ratified_tdd
from test_review_runner import review
from test_revise_runner import turn
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants.actions.low_level import can_low_level_design
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineCapabilities, EngineTurn, WebScope
from meridian.application.assistants.prompts import low_level_design_note
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import CALLS_CLASS, AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem

GATED = EngineCapabilities(web_search="gated", fetch_url="gated")
ONE = "A low-level-design round makes at most one suggestion"
SUMMARY = change(
    "design-summary",
    {"summary": "Serves orders.", "realizes": ["REQ-ACME-001"], "follows": ["DD-ACME-01"]},
)
CONTRACT = change(
    "contract-details",
    {
        "contract": "CON-ACME-01",
        "operations": ["CON-ACME-01.read_orders"],
        "detail": "GET /orders.",
    },
)
DELTA = change(
    "architecture-delta",
    {"label": "X1", "parent_entry": "DELTA-ACME-001", "op": "add", "kind": "component",
     "subject": "Api", "driven_by": ["REQ-ACME-001"], "verification": "review-only"},
)  # fmt: skip
RISK = change("risks", {"risk": "Slow reads.", "mitigation": "A cache."})
STRUCTURE = change("internal-structure", {"module": "Reader", "responsibility": "Reads."})
#: A positive and a negative scenario of REQ-ACME-001 (Design Summary `realizes`), each with
#: a ref to the saved design 1 (CD-ACME1-01, EH-ACME1-01).
SCENARIO = change(
    "integration-scenarios",
    {"name": "Serves.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E.",
     "requirements": ["REQ-ACME-001"], "contracts": ["CD-ACME1-01"]},
)  # fmt: skip
NEGATIVE = change(
    "integration-scenarios",
    {"name": "Store down.", "kind": "negative", "given": "G.", "input": "I.", "expected": "503.",
     "requirements": ["REQ-ACME-001"], "errors": ["EH-ACME1-01"]},
)  # fmt: skip
ERROR = change(
    "error-handling", {"label": "E1", "failure": "The store is down.", "handling": "Return 503."}
)
#: The flow of CON-ACME-01.read_orders, whose error ending handles ERROR (low-level-flows §3).
FLOW = change(
    "flows",
    {"name": "read orders", "implements": "CON-ACME-01.read_orders", "inputs": ["page"],
     "steps": [{"step": "s1", "actor": "Api", "action": "reads a page", "uses": ["page"],
                "takes": ["connection"]}],
     "endings": [
         {"name": "served", "kind": "success", "after": "s1", "writes": "nothing",
          "releases": ["connection"], "returns": "orders"},
         {"name": "store_down", "kind": "error", "after": "s1", "handles": "E1",
          "writes": "nothing", "releases": ["connection"], "returns": "503"}]},
)  # fmt: skip
NFR = change(
    "nfr-conformance",
    {"nfr": "NFR-ACME-001", "how": "A 50-row page.", "verification": "Load test: p95 < 300 ms."},
)
#: A complete design 1 and design 2 of C1 ("Api", a party of CON-ACME-01).
DESIGN_1 = [SUMMARY, STRUCTURE, CONTRACT, ERROR, FLOW]
DESIGN_2 = [SCENARIO, NEGATIVE, NFR, RISK, DELTA]
QUESTION = {"kind": "question", "rating": "blocking", "section": "design-decisions", "note": "Q?"}
CALLS = {**QUESTION, "note": "The agent's calls: a, b."}


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def suggest(
    *suggestions: list[dict[str, Any]], items: list[dict[str, Any]] | None = None
) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "The design.", "changes": s} for s in suggestions],
            "review_items": items or [],
            "answered": [],
            "replies": [],
            # the self-check of a design phase: Design Summary is in the summary group, and a
            # design 2 scenario is in the group of each contract detail and error it names; the
            # design 1 error E1 is new, so its group has its label as its id
            "coherence": [
                {"group": g, "result": "ok", "note": "It agrees."}
                for g in ("summary", "CD-ACME1-01", "EH-ACME1-01", "EH-ACME2-01", "E1")
            ],
        }
    )


def runner(service: AuthoringService, *script: EngineTurn) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    return fake, DraftRunner(service, load_declaration(), fake)


async def low_level(
    service: AuthoringService, store: MeridianStore, component: str = C1, **tdd: Any
) -> tuple[UUID, UUID]:
    """(tdd_id, low_id): a ratified TDD (`ratified_tdd` with `tdd`) and the started
    low-level TDD of its `component`."""
    _, tdd_id = await ratified_tdd(service, store, **tdd)
    return tdd_id, (await service.start_child(tdd_id, operator(), component)).id


async def calls_raised(
    service: AuthoringService, store: MeridianStore, note: str = CALLS["note"], **child: Any
) -> tuple[UUID, UUID]:
    """(low_id, calls_id): as `low_level` with `child`, and a round raised the item "The
    agent's calls" with `note`; nobody acted on it yet."""
    _, low_id = await low_level(service, store, **child)
    _, runs = runner(service, suggest(items=[{**CALLS, "note": note}]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [thread] = await service.threads(low_id)
    return low_id, thread.id


async def designing(
    service: AuthoringService, store: MeridianStore, **child: Any
) -> tuple[UUID, UUID]:
    """(tdd_id, low_id) as `low_level` with `child`, with the agent's calls item raised and
    accepted by the owner: no question is open, so a run is in phase design 1."""
    low_id, calls = await calls_raised(service, store, **child)
    await service.accept_item(calls, operator())
    doc = (await service.document_view(low_id)).document
    assert doc.parent_id is not None
    return doc.parent_id, low_id


async def phase(service: AuthoringService, low_id: UUID) -> str:
    """The phase line of the next run's first prompt; the run fails, so the state stays."""
    fake, runs = runner(service, nothing())
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    return prompt[prompt.rindex("Phase: ") :].splitlines()[0]


def test_the_note_is_fixed_text():
    note = low_level_design_note()
    assert "$" not in note
    for word in ("Parent TDD link", "follows", "parent_entry", "The agent's calls"):
        assert word in note


def test_can_low_level_design_is_the_per_item_rule(service: AuthoringService):
    declaration = load_declaration()
    assert can_low_level_design(service, declaration.document_type("low-level-tdd"))
    for type_id in ("prd", "frd", "tdd"):
        assert not can_low_level_design(service, declaration.document_type(type_id))


async def test_start_refuses_on_a_tdd(service: AuthoringService, meridian_store: MeridianStore):
    tdd_id, _ = await low_level(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(
        ValueError, match="^Only a document that designs one item of its parent can draft this"
    ):
        await runs.start_low_level_design(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_a_run_fills_the_sections_in_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await designing(service, meridian_store)
    assert await service.unclaimed(tdd_id) == ["COMP-ACME-02", "CON-ACME-01", "DELTA-ACME-001"]
    _, runs = runner(service, suggest(DESIGN_1))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert run.verb == "low-level-design"
    assert (await service.get_run(run.id)).state == "succeeded"
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "low-level-design.md"} <= used
    [waiting] = [s for s in await service.suggestions(low_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    assert await service.unclaimed(tdd_id) == [
        "COMP-ACME-02",
        "DELTA-ACME-001",
    ]  # phase 2 claims it


async def repaired(service: AuthoringService, store: MeridianStore, first: EngineTurn) -> None:
    """A run whose `first` turn is not one suggestion succeeds on its repair turn."""
    _, low_id = await designing(service, store)
    fake, runs = runner(service, first, suggest(DESIGN_1))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert f"low-level-design-one — -/-/- — {ONE}" in session.prompts[1]
    assert len(await service.suggestions(low_id)) == 1


async def test_two_suggestions_get_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    await repaired(service, meridian_store, suggest([SUMMARY], [STRUCTURE]))


async def test_a_round_with_only_questions_is_valid(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    _, runs = runner(service, suggest(items=[QUESTION, QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert len(await service.suggestions(low_id)) == 0
    assert len([i for i in await service.threads(low_id) if i.kind == "question"]) == 2


async def test_the_calls_round_answers_the_summary_group(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    bare = suggest(items=[CALLS])
    bare.structured_output.pop("coherence")  # type: ignore[union-attr]
    fake, runs = runner(service, bare, suggest(items=[CALLS]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "- summary (summary):" in session.prompts[0]
    assert "coherence-unanswered" in session.prompts[1]


async def test_an_asking_round_that_writes_the_design_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    fake, runs = runner(service, suggest([STRUCTURE], items=[QUESTION]), suggest(items=[QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert (
        "low-level-round-scope — internal-structure/-/- — a round that asks" in (session.prompts[1])
    )


async def test_an_asking_round_may_write_design_decisions(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Cache?", "state": "pending", "alternatives": "None."},
    )
    _, runs = runner(service, suggest([decision], items=[QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)


async def test_an_empty_low_level_round_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    fake, runs = runner(service, suggest(), suggest(items=[QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "empty-round" in session.prompts[1]


async def test_a_round_that_asks_nothing_writes_every_section(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    _, runs = runner(service, suggest(DESIGN_1))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    assert len(await service.suggestions(low_id)) == 1


async def test_low_level_rounds_and_review_get_open_web(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    built = turn({"questions": []})  # the builder pass of a first low-level review (§5)
    fake = FakeEngine([suggest(DESIGN_1), built, turn(review())], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    chains = RunCoordinator(runs)
    await runs.start_low_level_design(low_id)
    await chains.wait_idle()
    await service.request_review(low_id, operator())
    await chains.start_review(low_id)
    await chains.wait_idle()
    assert fake.webs == [WebScope("open", ""), None, WebScope("open", "")]  # no web: builder


async def test_a_change_to_the_parent_tdd_link_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    link = change("parent-tdd-link", {"tdd": str(low_id), "component": "COMP-ACME-02"})
    fake, runs = runner(service, suggest([*DESIGN_1, link]), suggest(DESIGN_1))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "parent-tdd-link" in session.prompts[1]


async def test_start_refuses_a_designed_document(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    _, runs = runner(service, suggest(DESIGN_1))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(low_id)
    await service.accept_suggestion(waiting.row.id, operator())
    _, runs = runner(service, suggest(DESIGN_2))  # Design Summary alone: phase 2 follows
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = [s for s in await service.suggestions(low_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    with pytest.raises(ValueError, match="Integration Scenarios has an item; the design is"):
        await runs.start_low_level_design(low_id)


async def test_the_migration_accepts_the_verb(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    base = await meridian_store.latest_revision(low_id)
    assert base is not None
    run = await service.start_run(low_id, "low-level-design", base.id)
    await service.fail_run(run.id, "test", 0, None)


async def test_a_low_level_design_run_has_a_1800_second_time_cap(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
):
    _, low_id = await designing(service, meridian_store)
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    fake = FakeEngine([suggest(DESIGN_1)], caps=GATED)
    runs = DraftRunner(service, load_declaration(), fake, settings=RunnerSettings(web_lookups=True))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert delays == [1800.0]


async def with_summary(service: AuthoringService, store: MeridianStore) -> UUID:
    """A low-level TDD whose Design Summary (phase 1) is accepted."""
    _, low_id = await designing(service, store)
    _, runs = runner(service, suggest(DESIGN_1))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(low_id)
    await service.accept_suggestion(waiting.row.id, operator())
    return low_id


async def test_phase_1_refuses_a_phase_2_section(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    fake, runs = runner(service, suggest([SUMMARY, SCENARIO]), suggest(DESIGN_1))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "low-level-design-1-scope — integration-scenarios/-/-" in session.prompts[1]
    assert "Phase: design 1" in session.prompts[0]


async def test_phase_2_writes_a_rule_scenario(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id = await with_summary(service, meridian_store)
    rule = copy.deepcopy(SCENARIO)
    rule["item"] |= {"name": "The page is never too large.", "kind": "rule",
                     "input": "Any page size.", "expected": "At most 50 rows."}  # fmt: skip
    _, runs = runner(service, suggest([*DESIGN_2, rule]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)


async def test_phase_2_writes_scenarios_and_refuses_phase_1_sections(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id = await with_summary(service, meridian_store)
    fake, runs = runner(service, suggest(DESIGN_2))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 1
    assert "Phase: design 2" in fake.sessions[0][3].prompts[0]
    fake, runs = runner(service, suggest([SCENARIO, STRUCTURE]), suggest(DESIGN_2))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "low-level-design-2-scope — internal-structure/-/-" in fake.sessions[0][3].prompts[1]


@pytest.mark.parametrize("summary", [False, True])
async def test_a_design_phase_records_a_new_choice_in_design_decisions(
    service: AuthoringService, meridian_store: MeridianStore, summary: bool
):
    """A design phase asks no question: a choice the design needs is a decided Design
    Decision with its reason (spec §3)."""
    low_id = (
        await with_summary(service, meridian_store)
        if summary
        else (await designing(service, meridian_store))[1]
    )
    decision = change(
        "design-decisions",
        {"label": "D9", "question": "Page size?", "state": "decided", "choice": "50.",
         "alternatives": "100: slower.", "rationale": "NFR-ACME-001 time target."},
    )  # fmt: skip
    _, runs = runner(service, suggest([decision, *(DESIGN_2 if summary else DESIGN_1)]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)


async def test_a_round_that_asks_keeps_the_round_scope(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    fake, runs = runner(service, suggest([SUMMARY], items=[QUESTION]), suggest(items=[QUESTION]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert "low-level-round-scope — design-summary/-/-" in fake.sessions[0][3].prompts[1]


async def test_an_open_question_keeps_the_run_in_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    await service.raise_items(low_id, [ReviewItem.model_validate(QUESTION)], agent())
    fake, runs = runner(service, suggest([SUMMARY, STRUCTURE]), suggest(items=[QUESTION]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    assert "Phase: rounds" in session.prompts[0]
    assert "low-level-round-scope — design-summary/-/-" in session.prompts[1]


async def test_unkept_calls_keep_the_run_in_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, _ = await calls_raised(service, meridian_store)  # raised, no reply
    fake, runs = runner(service, suggest([SUMMARY]), suggest(items=[QUESTION]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    assert "low-level-round-scope — design-summary/-/-" in session.prompts[1]


@pytest.mark.parametrize("summary", [False, True])
async def test_a_design_phase_asks_no_question(
    service: AuthoringService, meridian_store: MeridianStore, summary: bool
):
    low_id = (
        await with_summary(service, meridian_store)
        if summary
        else (await designing(service, meridian_store))[1]
    )
    phase = 2 if summary else 1
    fake, runs = runner(
        service,
        suggest([STRUCTURE if not summary else SCENARIO], items=[QUESTION]),
        suggest(DESIGN_2 if summary else DESIGN_1),
    )
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    ((_, _, _, session),) = fake.sessions
    assert f"low-level-design-{phase}-scope" in session.prompts[1]


async def test_phase_2_scenarios_are_checked_against_the_summary(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The slice-3 ref check runs on a phase-2 suggestion: a scenario that names a requirement
    that the parent does not have is sent back. (Coverage, `ref-uncovered`, is read at the
    ratification gate, as `COMPLETENESS_CODES` says.)"""
    low_id = await with_summary(service, meridian_store)
    stray = change("integration-scenarios", {**SCENARIO["item"], "requirements": ["REQ-ACME-999"]})
    fake, runs = runner(service, suggest([stray, *DESIGN_2]), suggest(DESIGN_2))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "ref-unresolved" in fake.sessions[0][3].prompts[1]


async def test_an_owner_accept_of_the_calls_starts_design_1(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, calls = await calls_raised(service, meridian_store)
    assert await phase(service, low_id) == "Phase: rounds"
    await service.accept_item(calls, operator())
    assert await phase(service, low_id) == "Phase: design 1"


async def test_an_owner_reply_alone_keeps_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The owner names a call to ask in a reply; the next round asks it (owner ruling I-2)."""
    low_id, calls = await calls_raised(service, meridian_store)
    await service.reply(calls, "Keep all but b; ask b.", operator())
    assert await phase(service, low_id) == "Phase: rounds"


async def test_an_agent_reply_does_not_keep_the_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The reply is not from the actor that raised the item: a rule of "any later author
    keeps the list" would count it."""
    low_id, calls = await calls_raised(service, meridian_store)
    await service.reply(calls, "Keep them.", engine())
    assert await phase(service, low_id) == "Phase: rounds"


async def test_a_round_does_not_close_the_calls(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, calls = await calls_raised(service, meridian_store)
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Cache?", "state": "decided", "choice": "Use a cache.",
         "alternatives": "None.", "rationale": "Fast reads."},
    )  # fmt: skip
    _, runs = runner(service, suggest([decision]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(low_id)
    await service.accept_suggestion(waiting.row.id, operator())
    close = {"item": str(calls), "quote": "Use a cache."}
    round_ = turn(
        {"suggestions": [], "review_items": [QUESTION], "answered": [close], "replies": []}
    )
    _, runs = runner(service, round_)
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.thread(calls)).state == "open"
    usage = (await service.get_run(run.id)).usage or {}
    assert any("only the owner" in m for m in usage["skipped_closes"])  # type: ignore[union-attr]
    assert await phase(service, low_id) == "Phase: rounds"


@pytest.mark.parametrize("note", ["**Q4. The agent's calls** a, b.", "## The agent’s calls\na."])
async def test_the_code_marks_the_calls_item_whatever_its_label(
    service: AuthoringService, meridian_store: MeridianStore, note: str
):
    low_id, calls = await calls_raised(service, meridian_store, note)
    assert (await service.thread(calls)).class_ == CALLS_CLASS
    await service.accept_item(calls, operator())
    assert await phase(service, low_id) == "Phase: design 1"


async def test_a_calls_list_that_does_not_start_the_item_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    bad = {**CALLS, "note": "Q4. Keep the agent's calls: a, b."}
    fake, runs = runner(service, suggest(items=[bad]), suggest(items=[CALLS]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "low-level-calls" in fake.sessions[0][3].prompts[1]
    [thread] = await service.threads(low_id)
    assert thread.class_ == CALLS_CLASS


async def test_a_question_is_accepted_only_after_an_owner_reply(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Owner ruling B: Accept closes an answered question; code reads the item state."""
    _, low_id = await low_level(service, meridian_store)
    await service.raise_items(low_id, [ReviewItem.model_validate(CALLS)], agent())
    [thread] = await service.threads(low_id)  # raised outside a round: not the marked list
    with pytest.raises(ValueError, match="no owner reply"):
        await service.accept_item(thread.id, operator())
    await service.reply(thread.id, "Final: yes.", operator())
    assert (await service.thread(thread.id)).state == "open"  # a reply alone keeps it open
    with pytest.raises(ValueError, match="only a human"):
        await service.accept_item(thread.id, agent())
    await service.accept_item(thread.id, operator())
    assert (await service.thread(thread.id)).state == "accepted"


async def test_an_accepted_question_leaves_the_rounds(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, calls = await calls_raised(service, meridian_store)
    await service.accept_item(calls, operator())
    await service.raise_items(low_id, [ReviewItem.model_validate(QUESTION)], agent())
    question = next(t for t in await service.threads(low_id) if t.id != calls)
    await service.reply(question.id, "Final: yes.", operator())
    assert await phase(service, low_id) == "Phase: rounds"  # a reply alone keeps it open
    await service.accept_item(question.id, operator())
    assert await phase(service, low_id) == "Phase: design 1"


async def accepted_question(
    service: AuthoringService, low_id: UUID
) -> tuple[str, dict[str, object]]:
    """An owner-accepted question on `low_id`: its ref and the Design Decision that records it."""
    await service.raise_items(low_id, [ReviewItem.model_validate(QUESTION)], agent())
    question = next(t for t in await service.threads(low_id) if t.state == "open")
    await service.reply(question.id, "Yes. Final.", operator())
    await service.accept_item(question.id, operator())
    ref = str(question.id)[:8]
    decision = change(
        "design-decisions",
        {"label": "D1", "question": "Q?", "state": "decided", "choice": "Yes.",
         "alternatives": "No.", "rationale": f"{ref}: the owner chose yes."},
    )  # fmt: skip
    return ref, decision


async def test_a_design_run_must_record_an_owner_accepted_question(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Review fix: an accepted question closes at once, so the code makes the run write a
    Design Decision that names it (its first 8 characters in the rationale)."""
    low_id = (await designing(service, meridian_store))[1]
    ref, decision = await accepted_question(service, low_id)
    fake, runs = runner(service, suggest(DESIGN_1), suggest([decision, *DESIGN_1]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    assert "low-level-design-decision-missing" in fake.sessions[0][3].prompts[1]
    assert ref in fake.sessions[0][3].prompts[0]


async def test_accept_closes_an_answered_question_on_a_tdd(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await designing(service, meridian_store)
    await service.raise_items(tdd_id, [ReviewItem.model_validate(QUESTION)], agent())
    [question] = await service.threads(tdd_id)
    with pytest.raises(ValueError, match="no owner reply"):
        await service.accept_item(question.id, operator())
    await service.reply(question.id, "Final.", operator())
    await service.accept_item(question.id, operator())
    assert (await service.thread(question.id)).state == "accepted"


async def repair_prompt(
    service: AuthoringService,
    low_id: UUID,
    first: EngineTurn,
    then: list[dict[str, Any]] | None = None,
) -> str:
    """The repair prompt of a design-phase run whose `first` turn fails the checks; `then`
    (by default the complete design of C1 for the phase) follows and succeeds."""
    design_2 = bool((await latest(service, low_id)).structured.get("design-summary"))
    fallback = DESIGN_2 if design_2 else DESIGN_1
    fake, runs = runner(service, first, suggest(then if then is not None else fallback))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    return fake.sessions[0][3].prompts[1]


async def latest(service: AuthoringService, doc_id: UUID) -> StoredContent:
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    return StoredContent.model_validate(view.latest_revision.content)


ROUTED = {"kind": "finding", "rating": "blocking", "section": "design-decisions",
          "class": "conflict", "note": "CON-ACME-01 does not match the code.",
          "parent_item": "CON-ACME-01"}  # fmt: skip
RECOMMENDATION = {"kind": "recommendation", "rating": "advisory", "section": "data-model",
                  "note": "Confirm the choice of a 50-row page."}  # fmt: skip


async def test_design_2_with_only_items_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Trial run 9: design 2 wrote no suggestion, only findings, and succeeded."""
    low_id = await with_summary(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest(items=[ROUTED]))
    for section in ("integration-scenarios", "nfr-conformance", "risks", "architecture-delta"):
        assert f"low-level-design-2-missing — {section}/-/-" in prompt


async def test_design_1_missing_a_section_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest([SUMMARY, STRUCTURE, CONTRACT]))
    assert "low-level-design-1-missing — error-handling/-/-" in prompt
    assert "data-model" not in prompt  # not required by the declaration


async def test_design_1_without_flows_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """low-level-flows §3.2: design 1 writes Flows; its coverage is checked on the output."""
    _, low_id = await designing(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest([SUMMARY, STRUCTURE, CONTRACT, ERROR]))
    assert "low-level-design-1-missing — flows/-/-" in prompt
    assert "flow-error-unhandled — error-handling/E1/-" in prompt


async def test_design_1_with_an_unhandled_error_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Seed 2 of the design: the error ending is gone, so the error item has no ending."""
    _, low_id = await designing(service, meridian_store)
    flow = copy.deepcopy(FLOW)
    flow["item"]["endings"] = flow["item"]["endings"][:1]
    prompt = await repair_prompt(
        service, low_id, suggest([SUMMARY, STRUCTURE, CONTRACT, ERROR, flow])
    )
    assert "flow-error-unhandled — error-handling/E1/-" in prompt
    assert "low-level-design-1-missing" not in prompt


async def test_an_owner_save_of_error_handling_before_its_flow_is_not_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The coverage codes gate Ratify only: a save with an error item and no flow passes."""
    _, low_id = await designing(service, meridian_store)
    await add(service, meridian_store, low_id, "error-handling",
              {"failure": "The store is down.", "handling": "Return 503."})  # fmt: skip
    reasons = (await service.gate(low_id)).reasons
    assert any(r.startswith("Error Handling: no flow ending handles EH-ACME1-01") for r in reasons)


async def test_design_1_missing_a_contract_detail_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Trial run 8: the TDD contracts of the component stayed without detail."""
    _, low_id = await designing(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest([SUMMARY, STRUCTURE, ERROR]))
    assert "low-level-design-1-missing — contract-details/CON-ACME-01/-" in prompt


NO_REALIZES = change("design-summary", {**SUMMARY["item"], "realizes": []})
#: A design of C2 "Store": no TDD contract, NFR Conformance entry or delta entry names it.
#: An internal flow of C2 (no operation to implement), whose error ending handles ERROR.
STORE_FLOW = change(
    "flows",
    {"name": "compact the store", "inputs": ["batch"],
     "steps": [{"step": "s1", "actor": "Store", "action": "writes the batch", "uses": ["batch"]}],
     "endings": [
         {"name": "written", "kind": "success", "after": "s1", "writes": "the batch",
          "returns": "nothing"},
         {"name": "store_down", "kind": "error", "after": "s1", "handles": "E1",
          "writes": "nothing", "returns": "an error"}]},
)  # fmt: skip
STORE_1 = [NO_REALIZES, STRUCTURE, ERROR, STORE_FLOW]
STORE_2 = [
    change(
        "integration-scenarios",
        {"name": "Keeps.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E.",
         "errors": ["EH-ACME2-01"]},
    ),
    RISK,
    change(
        "architecture-delta",
        {"label": "X1", "op": "add", "kind": "component", "subject": "Store",
         "driven_by": ["REQ-ACME-001"], "verification": "review-only"},
    ),
]  # fmt: skip


async def test_design_1_with_empty_realizes_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The TDD's item of C2 realizes REQ-ACME-001, so its Design Summary names a REQ."""
    _, low_id = await designing(
        service, meridian_store, component=C2, store_realizes=["REQ-ACME-001"]
    )
    # C2 is no party of CON-ACME-01: its repaired design details no contract
    prompt = await repair_prompt(
        service, low_id, suggest(STORE_1), [SUMMARY, STRUCTURE, ERROR, STORE_FLOW]
    )
    assert "low-level-design-1-missing — design-summary/-/realizes" in prompt


async def test_design_1_prompt_lists_the_realized_ids(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(
        service, meridian_store, component=C2, store_realizes=["REQ-ACME-001", "REQ-ACME-002"]
    )
    fake, runs = runner(service, nothing())
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    assert "Phase: design 1" in prompt
    assert (
        f"The TDD's item {C2} realizes: REQ-ACME-001, REQ-ACME-002. Copy these ids into"
        " Design Summary realizes." in prompt
    )


async def test_design_2_without_a_negative_scenario_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id = await with_summary(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest([SCENARIO, NFR, RISK, DELTA]))
    assert "low-level-design-2-missing — integration-scenarios/REQ-ACME-001/kind" in prompt


async def test_design_2_without_the_tdd_delta_entry_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """DELTA-ACME-001 has the contract CON-ACME-01, whose parties hold C1."""
    low_id = await with_summary(service, meridian_store)
    own = change(
        "architecture-delta", {k: v for k, v in DELTA["item"].items() if k != "parent_entry"}
    )
    prompt = await repair_prompt(service, low_id, suggest([*DESIGN_2[:-1], own]))
    assert "low-level-design-2-missing — architecture-delta/DELTA-ACME-001/parent_entry" in prompt


async def test_a_component_that_the_tdd_gives_nothing_needs_none_of_it(
    service: AuthoringService, meridian_store: MeridianStore
):
    """C2 realizes no REQ, and no TDD contract or NFR Conformance entry names it: design 1
    needs no `realizes` and no contract detail, design 2 no NFR Conformance item."""
    _, low_id = await designing(service, meridian_store, component=C2)
    for design in (STORE_1, STORE_2):
        _, runs = runner(service, suggest(design))
        run = await runs.start_low_level_design(low_id)
        await runs.wait_idle()
        done = await service.get_run(run.id)
        assert (done.state, done.attempts) == ("succeeded", 1)
        [waiting] = [s for s in await service.suggestions(low_id) if s.row.state == "waiting"]
        await service.accept_suggestion(waiting.row.id, operator())


async def test_design_2_without_the_nfr_of_the_component_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The TDD's NFR Conformance entries name "Api" (C1) in `components`."""
    low_id = await with_summary(service, meridian_store)
    prompt = await repair_prompt(service, low_id, suggest([SCENARIO, NEGATIVE, RISK, DELTA]))
    assert "low-level-design-2-missing — nfr-conformance/-/-" in prompt


@pytest.mark.parametrize("summary", [False, True])
async def test_a_design_phase_raises_no_local_item(
    service: AuthoringService, meridian_store: MeridianStore, summary: bool
):
    """Trial run 8: design 1 asked the owner to confirm its choices as recommendations."""
    low_id = (
        await with_summary(service, meridian_store)
        if summary
        else (await designing(service, meridian_store))[1]
    )
    design = DESIGN_2 if summary else DESIGN_1
    prompt = await repair_prompt(service, low_id, suggest(design, items=[RECOMMENDATION]))
    assert f"low-level-design-{2 if summary else 1}-scope" in prompt


@pytest.mark.parametrize("summary", [False, True])
async def test_a_design_phase_routes_a_parent_finding(
    service: AuthoringService, meridian_store: MeridianStore, summary: bool
):
    low_id = (
        await with_summary(service, meridian_store)
        if summary
        else (await designing(service, meridian_store))[1]
    )
    tdd_id = (await service.document_view(low_id)).document.parent_id
    _, runs = runner(service, suggest(DESIGN_2 if summary else DESIGN_1, items=[ROUTED]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)
    assert tdd_id is not None
    assert any(t.origin_document_id == low_id for t in await service.threads(tdd_id))


#: A question of C1's round whose source is C2, another component (trial: ImportRunner
#: asked which PDF library the Text extractor uses).
OFF_LANE = {**QUESTION, "note": "Which parser C2 uses (from COMP-ACME-02 and DELTA-ACME-001)."}


async def test_a_question_from_another_component_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    fake, runs = runner(service, suggest(items=[OFF_LANE]), suggest(items=[QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert (
        "low-level-round-lane — design-decisions/-/note — a question of COMP-ACME-01"
        in (fake.sessions[0][3].prompts[1])
    )
    assert "COMP-ACME-02" in fake.sessions[0][3].prompts[1]


async def test_the_code_conflict_question_is_not_checked_for_its_lane(
    service: AuthoringService, meridian_store: MeridianStore
):
    """Final review M1: the question that code writes for a conflict answer starts with the
    model's note, which may name another component; the lane check reads the model's
    items only."""
    _, low_id = await low_level(service, meridian_store)
    two = [
        change("design-decisions", {"label": f"D{n}", "question": f"Q{n}?", "state": "decided",
               "choice": "One.", "alternatives": "None.", "rationale": why})
        for n, why in ((1, "Managed."), (2, "Known."))
    ]  # fmt: skip
    _, runs = runner(service, suggest(two))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(low_id)
    await service.accept_suggestion(waiting.row.id, operator())
    answer = {"group": "summary", "result": "conflict", "quotes": ["Managed.", "Known."],
              "note": "The two disagree (from COMP-ACME-02 and DELTA-ACME-001)."}  # fmt: skip
    conflict = turn({"suggestions": [], "review_items": [], "answered": [], "replies": [],
                     "coherence": [answer]})  # fmt: skip
    fake, runs = runner(service, conflict)
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), fake.sessions[0][3].prompts[-1]
    assert any(t.kind == "question" for t in await service.threads(low_id))


@pytest.mark.parametrize(
    "item",
    [
        {**QUESTION, "note": "The time limit of a call (from CON-ACME-01 and REQ-ACME-001)."},
        {**QUESTION, "note": "The page size (from COMP-ACME-01: this component)."},
        {**QUESTION, "note": "The limit (from CON-ACME-01: the contract of COMP-ACME-02)."},
        {
            **QUESTION,
            "note": "What C1 does when a call from COMP-ACME-02 times out (from CON-ACME-01).",
        },
        {**ROUTED, "note": "COMP-ACME-02 breaks CON-ACME-01 (from COMP-ACME-02)."},
        {**QUESTION, "note": "The agent's calls: the log field (from COMP-ACME-02)."},
    ],
)
async def test_a_question_in_its_lane_passes(
    service: AuthoringService, meridian_store: MeridianStore, item: dict[str, Any]
):
    _, low_id = await low_level(service, meridian_store)
    _, runs = runner(service, suggest(items=[item]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1), done.reason


async def test_the_lane_of_a_question_comes_before_the_scope(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    fake, runs = runner(service, suggest([STRUCTURE], items=[OFF_LANE]), suggest(items=[QUESTION]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    repair = fake.sessions[0][3].prompts[1]
    lane, scope = "low-level-round-lane — ", "low-level-round-scope — internal-structure/-/-"
    assert repair.index(lane) < repair.index(scope)


async def test_design_1_missing_an_operation_of_a_contract_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The contract has its detail, and the detail names none of its operations."""
    _, low_id = await designing(service, meridian_store)
    bare = change("contract-details", {**CONTRACT["item"], "operations": []})
    prompt = await repair_prompt(service, low_id, suggest([SUMMARY, STRUCTURE, bare, ERROR, FLOW]))
    assert (
        "low-level-design-1-missing — contract-details/CON-ACME-01/operations — name"
        " CON-ACME-01.read_orders in the operations of a Contracts (detail) item" in prompt
    )


async def test_design_2_with_a_scenario_of_no_contract_and_no_error_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id = await with_summary(service, meridian_store)
    bare = change(
        "integration-scenarios", {k: v for k, v in SCENARIO["item"].items() if k != "contracts"}
    )
    prompt = await repair_prompt(service, low_id, suggest([bare, *DESIGN_2[1:]]))
    assert (
        "low-level-design-2-scenario — integration-scenarios/Serves./- — name a contract detail"
        " in contracts or an error item in errors of Serves." in prompt
    )


async def test_the_sections_of_design_1_come_before_the_missing_decisions(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await designing(service, meridian_store)
    _, decision = await accepted_question(service, low_id)
    prompt = await repair_prompt(
        service, low_id, suggest([SUMMARY, STRUCTURE, CONTRACT, ERROR]), [decision, *DESIGN_1]
    )
    missing, decided = "low-level-design-1-missing — flows/-/-", "low-level-design-decision-missing"
    assert prompt.index(missing) < prompt.index(decided)
