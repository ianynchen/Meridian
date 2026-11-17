"""A real revise run stores suggestions; accepting one makes a new revision."""

import asyncio

from conftest import TIME_CAP_SECONDS

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


async def test_a_real_revise_stores_suggestions_and_accept_makes_a_revision(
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
            brief_proposal="Show every order's state and flag the late ones before they are due.",
            actor=operator(),
        )
        draft = await runner.run_prd_draft(await service.start_run(doc.id, "draft", None))
        assert draft.state == "succeeded", draft.reason
        view = await service.document_view(doc.id)
        assert view.live_proposal is not None
        first = await service.save(
            doc.id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
        )

        run = await service.start_run(doc.id, "revise", first.id)
        done = await runner.run_revise(run, "Make every goal's success metric a number.")

        assert done.state == "succeeded", done.reason
        waiting = [s for s in await service.suggestions(doc.id) if s.row.state == "waiting"]
        assert waiting
        revision = await service.accept_suggestion(waiting[0].row.id, operator())
        assert revision.seq == first.seq + 1
