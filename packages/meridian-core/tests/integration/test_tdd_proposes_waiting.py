"""The decisions run of a ratified TDD proposes the scope of the decisions that wait for its
design (MERIDIAN-233, Task 4)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID

import pytest
from test_awaiting_design import awaiting, record  # noqa: F401 (fixtures)
from test_decisions_runner import (  # noqa: F401
    CHOSEN,
    SETTLED,
    DocumentReads,
    DocumentScopes,
    DraftRunner,
    FakeEngine,
    RunCoordinator,
    draft,
    systems,
)
from test_draft_runner import FakeEngine
from test_prd_frd_decisions import sweep  # noqa: F401 (fixture)
from test_revise_runner import turn
from test_tdd_ratify import chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import ScopeProposal
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def waiting_text(*ids: UUID, applies: str = "Api", relation: str = "new") -> str:
    return "".join(f"\n\nWAITING: {i}\nAPPLIES TO: {applies}\nRELATION: {relation}" for i in ids)


def output(*items: str, tail: str = "", scoped: bool = True) -> EngineTurn:
    extra = "\nAPPLIES TO: Api\nRELATION: new" if scoped else ""
    return turn({"records": "\n\n".join(draft(i, extra=extra) for i in items) + tail})


async def run_for(runs: DraftRunner, tdd_id: UUID, service: AuthoringService) -> str:
    run = await runs.start_decisions(tdd_id)
    await runs.wait_idle()
    assert run is not None
    return (await service.get_run(run.id)).state


async def waiting_design(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sweep: DecisionSweep,
    systems: SystemsService,
    *,
    place: bool = True,
) -> tuple[UUID, UUID, UUID, DocumentScopes]:
    """A PRD decision that waits, and a ratified TDD (whose module `Api` is registered when
    `place`). Returns (the TDD, the PRD decision, the PRD, the scopes)."""
    prd, _frd, tdd = await chain(service, meridian_store)
    did = await record(sweep, prd, 1)
    await complete_tdd(service, meridian_store, tdd)
    await ratify(service, meridian_store, tdd)
    if place:
        await systems.create_system("Shop", None)
        assert (await PlacementStep(service, systems).try_now(tdd)).state == "done"
    return tdd, did, prd, DocumentScopes(DocumentReads(meridian_store), systems)


def build(service, sweep, aw, scopes, *script):
    fake = FakeEngine(list(script))
    runs = DraftRunner(
        service, load_declaration(), fake, None, sweep=sweep, scopes=scopes, awaiting=aw
    )
    RunCoordinator(runs)
    return fake, runs


async def test_the_tdd_run_proposes_scope_for_a_prd_decision(
    service, meridian_store, sweep, store, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    module = (await scopes.of(tdd)).modules[0]  # type: ignore[union-attr]
    fake, runs = build(
        service, sweep, awaiting, scopes, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await runs.can_record_decisions(tdd)
    assert await run_for(runs, tdd, service) == "succeeded"
    rows = await meridian_store.decision_proposals_of([did])
    assert rows[did].proposal == ScopeProposal((), (module.id,))
    assert await awaiting.waiting_for(tdd) == []
    (found,) = await store.get_many([did])
    assert not await awaiting.waits(found)
    first = fake.sessions[0][3].prompts[0]
    assert str(did) in first and "out 1" in first
    # A second run has nothing left: the proposal and the item are there.
    assert not await runs.can_record_decisions(tdd)


@pytest.mark.parametrize(
    ("tail", "code"),
    [
        ("", "decisions-waiting-missing"),
        (waiting_text(UUID(int=7)), "decisions-waiting-unknown"),
    ],
)
async def test_a_wrong_waiting_answer_starts_a_repair_turn(
    service, meridian_store, sweep, awaiting, systems, tail, code
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    good = output(CHOSEN, SETTLED, tail=waiting_text(did))
    first = output(
        CHOSEN, SETTLED, tail=tail + (waiting_text(did) if code.endswith("unknown") else "")
    )
    fake, runs = build(service, sweep, awaiting, scopes, first, good)
    assert await run_for(runs, tdd, service) == "succeeded"
    assert code in fake.sessions[0][3].prompts[1]
    assert (await meridian_store.decision_proposals_of([did]))[did].proposal.modules


async def test_two_waiting_records_for_one_decision_are_refused(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    twice = output(CHOSEN, SETTLED, tail=waiting_text(did, did))
    fake, runs = build(
        service, sweep, awaiting, scopes, twice, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    assert "decisions-waiting-twice" in fake.sessions[0][3].prompts[1]


async def test_an_unoffered_module_in_a_waiting_record_is_refused(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    bad = output(CHOSEN, SETTLED, tail=waiting_text(did, applies="Billing"))
    fake, runs = build(
        service, sweep, awaiting, scopes, bad, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    assert "decisions-applies" in fake.sessions[0][3].prompts[1]
    assert await meridian_store.decision_proposals_of([did]) != {}


async def test_no_scope_offers_no_waiting_and_ends(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems, place=False)
    assert await scopes.of(tdd) is None
    fake, runs = build(service, sweep, awaiting, scopes, output(CHOSEN, SETTLED, scoped=False))
    assert await run_for(runs, tdd, service) == "succeeded"
    first = fake.sessions[0][3].prompts[0]
    waiting = first.split("# The decisions that wait for this design")[1].split("# What to do")[0]
    assert "\n[]\n" in waiting and "write no WAITING\nrecord" in waiting
    assert str(did) not in first
    assert await meridian_store.decision_proposals_of([did]) == {}
    assert not await runs.can_record_decisions(tdd)  # the waiting decision does not count


async def test_a_waiting_line_with_no_waiting_decision_offered_is_refused(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems, place=False)
    fake, runs = build(
        service,
        sweep,
        awaiting,
        scopes,
        output(CHOSEN, SETTLED, tail=waiting_text(did), scoped=False),
        output(CHOSEN, SETTLED, scoped=False),
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    assert "decisions-waiting-unknown" in fake.sessions[0][3].prompts[1]


async def test_a_new_prd_decision_starts_a_run_with_no_item(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, prd, scopes = await waiting_design(service, meridian_store, sweep, systems)
    _, runs = build(
        service, sweep, awaiting, scopes, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    assert not await runs.can_record_decisions(tdd)
    later = await record(sweep, prd, 2)  # a decision of the PRD that came after
    assert await runs.can_record_decisions(tdd)
    fake, runs = build(
        service, sweep, awaiting, scopes, turn({"records": waiting_text(later).strip()})
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    prompt = fake.sessions[0][3].prompts[0]
    items = prompt.split("# The items to record")[1].split("# The domains")[0]
    assert items.strip().endswith("[]") and "OPT-ACME" not in items
    assert str(later) in prompt
    assert (await meridian_store.decision_proposals_of([later]))[later].proposal.modules


async def test_a_waiting_decision_does_not_block_the_children_of_the_tdd(
    service, meridian_store, sweep, awaiting, systems
):
    tdd, did, prd, scopes = await waiting_design(service, meridian_store, sweep, systems)
    _, runs = build(
        service, sweep, awaiting, scopes, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    await record(sweep, prd, 2)  # a PRD decision with no scope proposal
    assert await runs.can_record_decisions(tdd)  # a run may still start
    assert not await runs.decisions_left(tdd)  # the own items are recorded: no gate
    assert await service.decisions_notice(tdd) is None


async def test_the_listing_shows_the_proposal_after_the_tdd_run(
    service, meridian_store, sweep, store, awaiting, systems
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    waiting = WaitingDecisions(
        store,
        sweep,
        meridian_store,
        DomainsService(meridian_store, store),
        scopes,
        ScopeCatalog(systems),
        awaiting,
    )
    before = {r.decision_id: r for r in await waiting.listing()}
    assert before[did].proposal is None  # the TDD is ratified, so it no longer waits
    _, runs = build(
        service, sweep, awaiting, scopes, output(CHOSEN, SETTLED, tail=waiting_text(did))
    )
    assert await run_for(runs, tdd, service) == "succeeded"
    after = {r.decision_id: r for r in await waiting.listing()}
    assert not after[did].waits_for_design
    assert after[did].proposal is not None and after[did].proposal.relation == "new"
    assert [e.name for e in after[did].proposal.applies] == ["Api"]


@pytest.mark.parametrize(
    "tail", ["", waiting_text(UUID(int=7)), "TWICE"], ids=["missing", "unknown", "twice"]
)
async def test_a_refused_waiting_output_stores_no_proposal(
    service, meridian_store, sweep, awaiting, systems, tail
):
    tdd, did, _, scopes = await waiting_design(service, meridian_store, sweep, systems)
    bad = output(CHOSEN, SETTLED, tail=waiting_text(did, did) if tail == "TWICE" else tail)
    _, runs = build(service, sweep, awaiting, scopes, bad, bad, bad)
    assert await run_for(runs, tdd, service) == "failed"
    assert await meridian_store.decision_proposals_of([did]) == {}
