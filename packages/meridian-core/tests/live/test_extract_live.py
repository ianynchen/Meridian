"""A real extract run on a ratified PRD creates the FRD and suggests features that claim
every PRD goal (journey §6; DEC-0021)."""

import asyncio

from conftest import TIME_CAP_SECONDS

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.identity import engine as engine_actor
from meridian.domain.authoring import StoredContent

PRD_DRAFT = {
    "narrative": {
        "business-problem": ["Clerks cannot see which customer orders are late."],
        "product-description": ["A tracker that shows every order's state."],
    },
    "structured": {
        "personas": [{"name": "Clerk", "description": "Packs and ships orders."}],
        "goals": [
            {"label": "G1", "outcome": "No order is lost", "success_metric": "0 per week"},
            {"label": "G2", "outcome": "Late orders are flagged", "success_metric": "100%"},
        ],
    },
    "review_items": [],
}


async def test_a_real_extract_creates_the_frd_and_claims_every_goal(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine)
        doc = await service.create_document(
            doc_type="prd",
            title="Order Tracker",
            prefix="ACME",
            brief_problem="Clerks cannot see which customer orders are late.",
            brief_proposal="Show every order's state and flag the late ones.",
            actor=operator(),
        )
        proposal = await service.submit_draft(doc.id, PRD_DRAFT, agent())
        await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
        for request in await service.review_requests(doc.id):
            if request.completed_at is None:
                await service.complete_review(doc.id, request.id, actor=engine_actor())
        await service.ratify(doc.id, revision_seq=1, actor=operator())

        run = await runner.start_extract(doc.id, operator())
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        [frd] = await live_store.children_of(doc.id)
        assert frd is not None
        waiting = [s.row for s in await service.suggestions(frd.id) if s.row.state == "waiting"]
        inserts = [
            c for s in waiting for c in s.changes
            if c["section"] == "features" and c["action"] == "insert"
        ]  # fmt: skip
        assert inserts
        revision = await live_store.latest_revision(doc.id)
        assert revision is not None
        goal_ids = {
            g["id"] for g in StoredContent.model_validate(revision.content).structured["goals"]
        }
        claimed = {g for c in inserts for g in c["item"]["goals"]}  # type: ignore[index]
        assert goal_ids <= claimed
