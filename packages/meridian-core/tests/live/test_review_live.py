"""A real review run completes the open requests and raises findings of a declared class."""

import asyncio

from conftest import TIME_CAP_SECONDS

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


async def test_a_real_review_completes_the_requests_and_raises_valid_findings(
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
        revision = await service.save(
            doc.id, base_seq=None, proposal_id=view.live_proposal.id, actor=operator()
        )
        await service.request_review(doc.id, operator())
        before = {t.id for t in await service.threads(doc.id)}

        run = await service.start_run(doc.id, "review", revision.id)
        done = await runner.run_review(run)

        assert done.state == "succeeded", done.reason
        assert all(r.completed_at is not None for r in await service.review_requests(doc.id))
        new = [t for t in await service.threads(doc.id) if t.id not in before]
        for item in new:
            assert item.kind == declaration.classed_kind == "finding"
            assert item.class_ in declaration.finding_classes
