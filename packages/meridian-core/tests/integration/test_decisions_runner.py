"""The decisions run against the real scratch stores (Meridian and Binnacle), with the scripted
fake engine (TDD slice 4, Task 2): start rules, the repair loop over the three checks, the
recorded drafts, the ratified markdown in the prompt and the sources."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

import pytest
from binnacle_core import Binnacle, NewDecision, Ref
from test_coordinator import FakeClose
from test_describe_runner import repo
from test_draft_runner import FakeEngine, prompts_used
from test_revise_runner import turn
from test_tdd_ratify import add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import ste_system
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, RatificationRefused
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import ScopeProposal
from meridian.application.sweep import DecisionSweep, Draft, sweep_items
from meridian.application.systems.service import SystemsService

CHOSEN, REJECTED, SETTLED = "OPT-ACME-01", "OPT-ACME-02", "DD-ACME-01"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
async def sweep(store: Binnacle, meridian_store: MeridianStore) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)


def draft(item: str, domain: str = "architecture", extra: str = "") -> str:
    """One record in the output format of decisions-system.md."""
    return (
        f"RECORD: {item}\nSCENARIO: Scenario of {item}.\nDECISION: Decision {item}.\n"
        "RATIONALE: Because.\nALTERNATIVE: Other\nREJECTED BECAUSE: Slower.\nCONSEQUENCES: Some.\n"
        f"DOMAIN: {domain}" + extra
    )


def records(*items: str, domain: str = "architecture", extra: str = "") -> EngineTurn:
    return turn({"records": "\n\n".join(draft(i, domain, extra) for i in items)})


def runner(
    service: AuthoringService,
    sweep: DecisionSweep | None,
    *script: EngineTurn,
    sources: dict[str, Path] | None = None,
    scopes: DocumentScopes | None = None,
) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    runs = DraftRunner(service, load_declaration(), fake, sources, sweep=sweep, scopes=scopes)
    RunCoordinator(runs)  # it wires the service's decisions check to the runner
    return fake, runs


async def ratified_tdd(service: AuthoringService, store: MeridianStore) -> UUID:
    _, _, tdd_id = await chain(service, store)
    await complete_tdd(service, store, tdd_id)
    await ratify(service, store, tdd_id)
    return tdd_id


async def test_a_run_records_both_drafts_and_succeeds(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, store: Binnacle
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    assert await runs.can_record_decisions(tdd_id)
    run = await runs.start_decisions(tdd_id)
    assert run is not None and run.verb == "decisions"
    await runs.wait_idle()
    assert (await service.get_run(run.id)).state == "succeeded"
    used = await prompts_used(service, run.id)
    assert {"ste.md", "decisions-system.md", "decisions.md"} <= used
    assert sorted((d.item, d.status) for d in await sweep.listing(tdd_id)) == [
        (SETTLED, "waiting"),
        (CHOSEN, "waiting"),
    ]
    # MERIDIAN-86: the record's scenario and alternatives come from the renamed fields.
    assert {d.scenario for d in await sweep.listing(tdd_id)} == {
        f"Scenario of {CHOSEN}.",
        f"Scenario of {SETTLED}.",
    }
    assert not await runs.can_record_decisions(tdd_id)
    # The same ratification has nothing left.
    assert await runs.start_decisions(tdd_id) is None
    (_, system, schema, _) = fake.sessions[0]
    assert "decision record" in system
    assert system.startswith(ste_system())  # every verb's system prompt starts with it
    # MERIDIAN-86: an array of objects in the output makes the API refuse the turn
    # (`reasoning_extraction`); the output is one text field that code parses.
    assert schema["required"] == ["records"]
    assert schema["properties"] == {"records": {"type": "string", "minLength": 1}}
    assert "array" not in json.dumps(schema)


async def test_the_repair_turn_names_a_missing_record(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN), records(CHOSEN, SETTLED))
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    prompts = fake.sessions[0][3].prompts
    assert "decisions-missing" in prompts[1] and f"{SETTLED} has no record" in prompts[1]
    log = (done.usage or {})["attempt_log"]  # a repaired run keeps its failed attempt too
    assert [(e["attempt"], e["outcome"]) for e in log] == [(1, "checks-failed")]


@pytest.mark.parametrize(
    ("first", "message"),
    [
        ((CHOSEN, SETTLED, "DD-ACME-02"), "DD-ACME-02 is not a decision to record"),
        ((CHOSEN, CHOSEN, SETTLED), f"{CHOSEN} has more than one record"),
    ],
)
async def test_the_repair_turn_names_an_unknown_and_a_repeated_item(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    first: tuple[str, ...],
    message: str,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(*first), records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert message in fake.sessions[0][3].prompts[1]
    assert len(await sweep.listing(tdd_id)) == 2


async def test_three_bad_turns_fail_the_run_and_record_nothing(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, *[records(CHOSEN)] * 3)
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert done.state == "failed" and f"{SETTLED} has no record" in (done.reason or "")
    assert await sweep.listing(tdd_id) == []
    # Every failed attempt is recorded with its findings, so a failed run can be read later.
    log = (done.usage or {})["attempt_log"]
    assert [e["attempt"] for e in log] == [1, 2, 3]
    assert {e["outcome"] for e in log} == {"checks-failed"}
    assert log[0]["findings"] == [
        {"code": "decisions-missing", "section": None, "item": SETTLED, "field": None,
         "message": f"{SETTLED} has no record"}
    ]  # fmt: skip


async def test_an_unratified_tdd_raises_and_an_frd_gives_none(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    _, frd_id, tdd_id = await chain(service, meridian_store)
    _, runs = runner(service, sweep)
    with pytest.raises(ValueError, match="^The document is not ratified$"):
        await runs.start_decisions(tdd_id)
    assert await runs.start_decisions(frd_id) is None
    assert not await runs.can_record_decisions(tdd_id)
    assert not await runs.can_record_decisions(frd_id)
    _, no_sweep = runner(service, None)
    assert not await no_sweep.can_record_decisions(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_the_first_prompt_holds_the_ratified_markdown_and_the_items(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    await add(
        service, meridian_store, tdd_id, "risks", {"risk": "Edited later.", "mitigation": "x"}
    )
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    assert "Edited later." not in prompt
    assert "Which queue?" in prompt
    items, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("[\n") :])
    assert [i["item"] for i in items] == [CHOSEN, SETTLED]
    assert items[0]["alternatives"] == [{"item": REJECTED, "why_rejected": "Slower."}]
    assert items[1]["alternatives"] == []


async def test_a_second_run_sends_only_the_items_not_yet_recorded(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    # As if an earlier run recorded one item and then failed.
    doc = (await service.document_view(tdd_id)).document
    ratification = await service.latest_ratification(tdd_id)
    assert ratification is not None
    stored = await service.stored_revision(ratification.revision_id)
    items = sweep_items(load_declaration().document_type(doc.doc_type), stored.structured)
    first = next(i for i in items if i.item_id == CHOSEN)
    await sweep.record(
        document_id=tdd_id,
        title=doc.title,
        run_id=UUID(int=1),
        items=items,
        drafts=[Draft(first.item_id, "c", "d", "r", (), "q")],
    )
    fake, runs = runner(service, sweep, records(SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    prompt = fake.sessions[0][3].prompts[0]
    section = prompt[prompt.index("# The items to record") :]
    sent, _ = json.JSONDecoder().raw_decode(section[section.index("[\n") :])
    assert [i["item"] for i in sent] == [SETTLED]
    assert (await service.runs_for(tdd_id))[-1].state == "succeeded"
    assert sorted((d.item, d.status) for d in await sweep.listing(tdd_id)) == [
        (SETTLED, "waiting"),
        (CHOSEN, "waiting"),
    ]


async def test_the_run_gets_the_read_tools_when_sources_are_configured(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, tmp_path: Path
):
    tdd_id = await ratified_tdd(service, meridian_store)
    repo(tmp_path / "app", {"a.py": "x = 1\n"})
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED), sources={"app": tmp_path / "app"})
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    session = fake.sessions[0][3]
    assert {t.name for t in session.tools} == {"list_files", "read_file", "search", "read_items"}


UNFINISHED = "Ratify is not finished: the decisions are not recorded"
COMPONENT = "COMP-ACME-01"


async def test_a_failed_decisions_run_leaves_ratify_unfinished(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, *[records(CHOSEN)] * 3)
    assert await service.decisions_pending(tdd_id)  # ratified, nothing recorded yet
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert await service.decisions_pending(tdd_id)
    assert await runs.can_record_decisions(tdd_id)  # the owner retries


async def test_the_decisions_callback_uses_the_current_runner(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    """The coordinator wires the service's decisions check to its current runner: a swap
    reaches it (run-coordinator spec)."""
    tdd_id = await ratified_tdd(service, meridian_store)
    with_sweep = DraftRunner(service, load_declaration(), FakeEngine([]), sweep=sweep)
    chains = RunCoordinator(DraftRunner(service, load_declaration(), FakeEngine([])))
    assert not await service.decisions_pending(tdd_id)  # the current runner has no sweep
    chains.swap(with_sweep, FakeClose())
    assert await service.decisions_pending(tdd_id)
    await chains.wait_idle()


async def test_child_start_is_refused_while_decisions_are_pending(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    runner(service, sweep)
    with pytest.raises(ValueError, match=UNFINISHED):
        await service.start_child(tdd_id, operator(), COMPONENT)


async def test_child_ratify_is_refused_while_parent_decisions_are_pending(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    child = await service.start_child(tdd_id, operator(), COMPONENT)  # before the runner wires
    runner(service, sweep)
    gate = await service.gate(child.id)
    assert not gate.can_ratify and gate.reasons[0] == UNFINISHED
    with pytest.raises(RatificationRefused, match=UNFINISHED):
        await service.ratify(child.id, revision_seq=1, actor=operator())


async def test_record_the_decisions_success_clears_it(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert not await service.decisions_pending(tdd_id)
    await service.start_child(tdd_id, operator(), COMPONENT)


async def test_a_second_ratify_with_the_same_content_stays_finished(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    recorded = await sweep.listing(tdd_id)
    await ratify(service, meridian_store, tdd_id)
    assert not await service.decisions_pending(tdd_id)
    assert await sweep.listing(tdd_id) == recorded
    assert UNFINISHED not in (await service.gate(tdd_id)).reasons


async def test_decisions_output_uses_rationale_and_is_stored_as_the_record_reasoning(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, store: Binnacle
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    shown = await sweep.listing(tdd_id)
    got = await store.get_many([d.decision_id for d in shown])
    assert got and all("Because." in repr(d) for d in got)
    # MERIDIAN-86: the output's `alternatives` are stored as the record's options considered.
    assert all(
        [(o.option, o.why_rejected) for o in d.options_considered] == [("Other", "Slower.")]
        for d in got
    )


async def test_a_record_with_no_rationale_gets_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    bad = draft(CHOSEN).replace("RATIONALE:", "REASONING:") + "\n\n" + draft(SETTLED)
    fake, runs = runner(service, sweep, turn({"records": bad}), records(CHOSEN, SETTLED))
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "decisions-format" in repair and f"{CHOSEN} has no RATIONALE" in repair


async def test_a_turn_that_loses_its_session_gets_a_new_session(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    """MERIDIAN-86: after an API refusal the session cannot continue ("Start a new session
    to continue"), so the next attempt opens a new session and sends the full input."""
    tdd_id = await ratified_tdd(service, meridian_store)
    lost = EngineTurn(
        ok=False, structured_output=None, reason="API Error: refused", usage={}, session_lost=True
    )
    fake, runs = runner(service, sweep, lost, records(CHOSEN, SETTLED))
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    assert len(fake.sessions) == 2
    (first_id, system, schema, first), (second_id, system2, schema2, second) = fake.sessions
    assert first_id != second_id and (system2, schema2) == (system, schema)
    assert first.closed  # the lost session is closed, not left open
    assert first.prompts[0] in second.prompts[0]  # the full input again
    log = (done.usage or {})["attempt_log"]
    assert log == [{"attempt": 1, "outcome": "no-output", "reason": "API Error: refused"}]


async def test_an_unregistered_domain_starts_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(
        service, sweep, records(CHOSEN, SETTLED, domain="nope"), records(CHOSEN, SETTLED)
    )
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert "decisions-domain" in repair
    assert f"{CHOSEN}: DOMAIN `nope` is not a registered domain; use one of: architecture" in repair


async def test_the_first_prompt_lists_the_domains(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    tdd_id = await ratified_tdd(service, meridian_store)
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert '"definition": "Design decisions"' in fake.sessions[0][3].prompts[0]


PROPOSE = "\nNEW DOMAIN: {name}\nDEFINITION: Who may do what.\nWHY NEW: Nothing fits."


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("Architecture", "decisions-new-domain"),
        (
            "Security_1",
            "NEW DOMAIN `Security_1` must have lowercase letters, digits and hyphens only",
        ),
    ],
)
async def test_a_bad_proposal_starts_a_repair_turn(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    name: str,
    message: str,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    bad = records(CHOSEN, SETTLED, extra=PROPOSE.format(name=name))
    fake, runs = runner(service, sweep, bad, records(CHOSEN, SETTLED))
    await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    repair = fake.sessions[0][3].prompts[1]
    assert message in repair
    if name == "Architecture":
        assert (
            f"{CHOSEN}: the domain `architecture` exists already; write it in DOMAIN and remove NEW DOMAIN"
            in repair
        )


async def test_two_records_with_one_new_name_make_one_proposal(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    store: Binnacle,
):
    tdd_id = await ratified_tdd(service, meridian_store)
    _, runs = runner(
        service, sweep, records(CHOSEN, SETTLED, extra=PROPOSE.format(name="security"))
    )
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    (view,) = await DomainsService(meridian_store, store).proposals()
    assert view.row.name == "security" and len(view.decisions) == 2


LABELS = "\nAPPLIES TO: {applies}\nRELATION: {relation}"


@pytest.fixture
async def systems(meridian_store: MeridianStore, tmp_path: Path) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    yield made
    await made.aclose()


async def scoped(
    service: AuthoringService, meridian_store: MeridianStore, systems: SystemsService
) -> tuple[UUID, DocumentScopes]:
    """A ratified TDD whose system `Shop` and module `Api` are registered."""
    tdd_id = await ratified_tdd(service, meridian_store)
    await systems.create_system("Shop", None)
    assert (await PlacementStep(service, systems).try_now(tdd_id)).state == "done"
    return tdd_id, DocumentScopes(DocumentReads(meridian_store), systems)


async def test_the_three_labels_store_the_proposal_and_the_prompt_gives_the_scope(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    systems: SystemsService,
):
    tdd_id, scopes = await scoped(service, meridian_store, systems)
    extra = LABELS.format(applies="`system`, Api", relation="New")
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED, extra=extra), scopes=scopes)
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    scope = await scopes.of(tdd_id)
    assert scope is not None and scope.system is not None
    rows = await meridian_store.decision_proposals_of(
        [d.decision_id for d in await sweep.listing(tdd_id)]
    )
    assert len(rows) == 2
    assert {r.proposal for r in rows.values()} == {
        ScopeProposal((scope.system.id,), tuple(m.id for m in scope.modules))
    }
    first = fake.sessions[0][3].prompts[0]
    assert '"system": "Shop"' in first and '"Api"' in first


async def test_an_unoffered_module_starts_a_repair_turn_and_records_nothing(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    systems: SystemsService,
    store: Binnacle,
):
    tdd_id, scopes = await scoped(service, meridian_store, systems)
    scope = await scopes.of(tdd_id)
    assert scope is not None
    bad = LABELS.format(applies="Billing", relation="new")
    good = LABELS.format(applies="Api", relation="new")
    fake, runs = runner(
        service,
        sweep,
        records(CHOSEN, SETTLED, extra=bad),
        records(CHOSEN, SETTLED, extra=good),
        scopes=scopes,
    )
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    repair = fake.sessions[0][3].prompts[1]
    assert "decisions-applies" in repair
    assert (
        f"{CHOSEN}: APPLIES TO `Billing` is not offered; write `system` or one or more of: Api"
        in repair
    )
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ids = [d.decision_id for d in await sweep.listing(tdd_id)]
    assert len(ids) == 2 and len(await store.get_many(ids)) == 2  # exactly the two decisions
    rows = await meridian_store.decision_proposals_of(ids)
    assert {r.proposal for r in rows.values()} == {
        ScopeProposal((), tuple(m.id for m in scope.modules))  # the good turn's, Api only
    }


async def test_a_relation_names_a_promoted_decision_of_the_scope(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    systems: SystemsService,
    store: Binnacle,
):
    tdd_id, scopes = await scoped(service, meridian_store, systems)
    scope = await scopes.of(tdd_id)
    assert scope is not None and scope.modules
    module = scope.modules[0]
    earlier = await store.record_long_term(
        NewDecision(
            domain="architecture",
            scenario="s",
            outcome="Orders go through a queue.",
            reasoning="r",
            source="t",
            refs=[Ref(role="subject", kind="module", identifier=str(module.id))],
        ),
        operator(),
    )
    extra = LABELS.format(applies="Api", relation=f"replaces {earlier.decision_id}")
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED, extra=extra), scopes=scopes)
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    first = fake.sessions[0][3].prompts[0]
    assert str(earlier.decision_id) in first and "Orders go through a queue." in first
    assert f'"applies_to": [\n      "{module.name}"\n    ]' in first
    rows = await meridian_store.decision_proposals_of(
        [d.decision_id for d in await sweep.listing(tdd_id)]
    )
    assert len(rows) == 2
    assert {(r.proposal.relation, r.proposal.target) for r in rows.values()} == {
        ("replaces", earlier.decision_id)
    }


async def test_a_document_with_no_scope_asks_no_label_and_stores_no_proposal(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    systems: SystemsService,
):
    tdd_id = await ratified_tdd(service, meridian_store)  # nothing registered: no scope
    scopes = DocumentScopes(DocumentReads(meridian_store), systems)
    assert await scopes.of(tdd_id) is None
    fake, runs = runner(service, sweep, records(CHOSEN, SETTLED), scopes=scopes)
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    assert (
        await meridian_store.decision_proposals_of(
            [d.decision_id for d in await sweep.listing(tdd_id)]
        )
        == {}
    )
    assert "\nnull\n" in fake.sessions[0][3].prompts[0]  # the scope is `null`
