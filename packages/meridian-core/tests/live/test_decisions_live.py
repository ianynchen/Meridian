"""A real decisions run on a ratified TDD records one waiting decision for the chosen option and
one for each decided design decision in Binnacle, with the three evidence refs (TDD slice 4).

It needs a Binnacle scratch schema on `MERIDIAN_TEST_DSN` (dropped at the end)."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import psycopg
import pytest
from binnacle_core import Binnacle, BinnacleConfig
from psycopg import sql
from test_describe_live import ratified_frd, reviewed
from test_design_live import OPTION, REQS, add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.sweep import BLOCK_KIND, DOCUMENT_KIND, RUN_KIND, DecisionSweep

#: The one operation of CON-ACME-01 (design-review-loop §2a); no key flow uses it.
READ_ORDERS = {"name": "read_orders", "input": "A customer id.", "output": "The orders.",
               "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip

DECISIONS_TIME_CAP_SECONDS = 2100  # the run cap is 1800 s


class FakeEmbedder:
    """The sweep never embeds; 8 numbers per text is the scratch schema's width."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] * 8 for _ in texts]


@pytest.fixture
async def binnacle(test_dsn: str) -> AsyncIterator[Binnacle]:
    schema = f"decisions_{uuid4().hex[:12]}"
    client = Binnacle(
        BinnacleConfig(dsn=test_dsn, schema_name=schema, embedder=FakeEmbedder(), embedding_dim=8)
    )
    try:
        await client.migrate()
        await client.add_domain("architecture", "Design decisions", operator())
        yield client
    finally:
        await client.aclose()
        async with await psycopg.AsyncConnection.connect(test_dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


async def test_a_real_decisions_run_records_a_waiting_decision_for_each_item(
    live_store: MeridianStore, engine: TradewindEngine, binnacle: Binnacle
) -> None:
    async with asyncio.timeout(DECISIONS_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        sweep = DecisionSweep(binnacle, DomainsService(live_store, binnacle), live_store)
        runner = DraftRunner(service, declaration, engine, sweep=sweep)
        tdd = await service.start_child(await ratified_frd(service, live_store), operator())
        await add(service, live_store, tdd.id, "solution-options",
                  {"label": "A", "name": "Small service", **OPTION, "state": "chosen"})  # fmt: skip
        await add(service, live_store, tdd.id, "solution-options",
                  {"label": "B", "name": "Big service", **OPTION, "state": "rejected",
                   "why_rejected": "Slower."})  # fmt: skip
        await add(service, live_store, tdd.id, "design-summary",
                  {"summary": "One small service.", "realizes": REQS, "system": "Shop"})  # fmt: skip
        await add(service, live_store, tdd.id, "components",
                  {"label": "C1", "name": "Api", "op": "add", "responsibility": "Serves orders.",
                   "module": "Api", "module_op": "new", "repo": "api"})  # fmt: skip
        await add(service, live_store, tdd.id, "contracts",
                  {"label": "K1", "name": "Orders API", "kind": "api", "op": "add",
                   "parties": ["COMP-ACME-01"],
                   "description": "Reads orders.", "operations": [READ_ORDERS]})  # fmt: skip
        await add(service, live_store, tdd.id, "design-decisions",
                  {"label": "D1", "question": "Which store?", "state": "decided",
                   "alternatives": "SQLite or Postgres.", "choice": "Postgres",
                   "rationale": "The shop already runs it."})  # fmt: skip
        await add(service, live_store, tdd.id, "architecture-delta",
                  {"label": "X1", "op": "add", "kind": "component", "subject": "Api",
                   "driven_by": REQS[:1], "verification": "review-only",
                   "contract": "CON-ACME-01"})  # fmt: skip
        await reviewed(service, tdd.id)
        latest = await live_store.latest_revision(tdd.id)
        assert latest is not None
        await service.ratify(tdd.id, revision_seq=latest.seq, actor=operator())

        run = await runner.start_decisions(tdd.id)
        assert run is not None
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        listed = await sweep.listing(tdd.id)
        assert len(listed) == 2  # the chosen option and the decided design decision
        assert {d.status for d in listed} == {"waiting"}
        for d in await binnacle.get_many([d.decision_id for d in listed]):
            assert d.outcome and d.consequences
            assert {r.kind for r in d.refs} == {RUN_KIND, DOCUMENT_KIND, BLOCK_KIND}
        assert not await runner.can_record_decisions(tdd.id)
