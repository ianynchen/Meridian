"""A PRD and an FRD record their decisions at ratification (MERIDIAN-233, Task 2)."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID

import pytest
from binnacle_core import Binnacle
from test_decisions_runner import records, runner
from test_frd import G1, extract, reviewed
from test_review_decisions import decisions, review_prompt  # noqa: F401 (fixture)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import DECISIONS_PENDING
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import agent, operator
from meridian.application.sweep import DecisionSweep

ITEM = "PD-ACME-01"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
async def sweep(store: Binnacle, meridian_store: MeridianStore) -> DecisionSweep:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    return DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)


async def ratified_prd(service: AuthoringService, *, decided: bool = True) -> UUID:
    """A saved, reviewed and ratified PRD; with `decided` it holds the decided item PD-ACME-01."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    structured: dict[str, object] = {
        "personas": [{"name": "Clerk", "description": "Packs orders."}],
        "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
    }
    if decided:
        structured["decisions"] = [
            {"label": "PD1", "question": "Refuse an empty order?", "state": "decided",
             "alternatives": "Refuse: clean data. Accept: fewer errors.", "choice": "Refuse.",
             "rationale": "Clean data."}
        ]  # fmt: skip
    payload = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": structured,
        "review_items": [],
    }
    proposal = await service.submit_draft(doc.id, payload, agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await reviewed(service, doc.id)
    await service.ratify(doc.id, revision_seq=1, actor=operator())
    return doc.id


async def test_a_ratified_prd_records_its_decision(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep, store: Binnacle
):
    prd_id = await ratified_prd(service)
    _, runs = runner(service, sweep, records(ITEM))
    assert await runs.can_record_decisions(prd_id)
    run = await runs.start_decisions(prd_id)
    await runs.wait_idle()
    assert run is not None and (await service.get_run(run.id)).state == "succeeded"
    (listed,) = await sweep.listing(prd_id)
    (decision,) = await store.get_many([listed.decision_id])
    assert decision.metadata["item"] == ITEM
    assert await meridian_store.decision_proposals_of([listed.decision_id]) == {}
    assert not await runs.can_record_decisions(prd_id)


async def test_a_prd_record_with_applies_to_is_refused(
    service: AuthoringService, sweep: DecisionSweep
):
    prd_id = await ratified_prd(service)
    bad = records(ITEM, extra="\nAPPLIES TO: `system`")
    fake, runs = runner(service, sweep, bad, records(ITEM))
    run = await runs.start_decisions(prd_id)
    await runs.wait_idle()
    assert run is not None
    assert "decisions-applies" in fake.sessions[0][3].prompts[1]
    assert (await service.get_run(run.id)).attempts == 2


async def test_an_frd_waits_for_the_prd_decisions(
    service: AuthoringService, meridian_store: MeridianStore, sweep: DecisionSweep
):
    prd_id = await ratified_prd(service)
    frd = await extract_frd(service, meridian_store, prd_id)
    _, runs = runner(service, sweep, records(ITEM))  # wires the decisions check
    assert DECISIONS_PENDING in (await service.gate(frd)).reasons
    await runs.start_decisions(prd_id)
    await runs.wait_idle()
    assert DECISIONS_PENDING not in (await service.gate(frd)).reasons


async def extract_frd(service: AuthoringService, store: MeridianStore, prd_id: UUID) -> UUID:
    return (await extract(service, store, prd_id, goals=(G1,))).id


async def test_a_prd_review_gets_the_decisions_part_and_not_the_design_lines(
    service: AuthoringService, sweep: DecisionSweep, decisions: RunDecisions
):
    prd_id = await ratified_prd(service)
    prompt = await review_prompt(service, sweep, prd_id, decisions)
    assert "Promoted decisions" in prompt and "Sextant" not in prompt


async def test_a_prd_with_no_decided_item_starts_no_decisions_run(
    service: AuthoringService, sweep: DecisionSweep
):
    prd_id = await ratified_prd(service, decided=False)
    _, runs = runner(service, sweep)
    assert not await runs.can_record_decisions(prd_id)
    assert await runs.start_decisions(prd_id) is None


async def test_a_v29_prd_starts_no_decisions_run(
    meridian_store: MeridianStore, sweep: DecisionSweep
):
    old = AuthoringService(meridian_store, load_declaration(29))
    prd_id = await ratified_prd(old, decided=False)
    latest = (await old.document_view(prd_id)).latest_revision
    assert latest is not None and latest.declaration_version == 29
    _, runs = runner(AuthoringService(meridian_store, load_declaration()), sweep)
    assert not await runs.can_record_decisions(prd_id)
    assert await runs.start_decisions(prd_id) is None
