"""A real PRD draft arrives as one suggestion that the operator can save."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import psycopg
import pytest
from conftest import TIME_CAP_SECONDS
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator


@pytest.fixture
async def live_store(test_dsn: str) -> AsyncIterator[MeridianStore]:
    schema = f"authoring_{uuid4().hex[:12]}"
    store = MeridianStore(test_dsn, schema_name=schema)
    try:
        await store.apply_migrations()
        yield store
    finally:
        await store.aclose()
        async with await psycopg.AsyncConnection.connect(test_dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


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
