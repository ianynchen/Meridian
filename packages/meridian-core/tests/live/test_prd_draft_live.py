"""A real PRD draft arrives as one suggestion that the operator can save."""

import asyncio

from conftest import TIME_CAP_SECONDS

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


async def test_a_real_prd_draft_arrives_as_one_suggestion(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        doc = await service.create_document(
            doc_type="prd",
            title="Order Tracker",
            prefix="ACME",
            brief_problem="Clerks cannot see which customer orders are late.",
            brief_proposal="Show every order's state and flag the late ones before they are due.",
            actor=operator(),
        )
        runner = DraftRunner(service, declaration, engine)
        run = await service.start_run(doc.id, "draft", None)

        done = await runner.run_prd_draft(run)

        assert done.state == "succeeded", done.reason
        view = await service.document_view(doc.id)
        assert view.live_proposal is not None
        revision = await service.save(
            doc.id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
        )
        assert revision.seq == 1
