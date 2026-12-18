"""A real options run suggests 2 or 3 candidate options for Solution Options, each with
every required field filled; it may also add Open Questions entries, and nothing else
changes (high-level TDD §3; owner ruling 2026-11-17)."""

import asyncio
import re

from test_describe_live import accept_all, ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

OPTIONS_TIME_CAP_SECONDS = 900  # no sources, so no tools and no cap


async def test_a_real_options_run_suggests_candidate_options(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(OPTIONS_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine)  # no sources: no current architecture
        tdd = await service.start_child(await ratified_frd(service, live_store), operator())
        section = next(s for s in declaration.document_type("tdd").sections if s.choice is not None)
        assert section.item is not None
        required = [f.name for f in section.item.fields if f.required]
        gate = {s.id for s in declaration.document_type("tdd").sections if s.role == "gate"}

        assert required
        await service.research.skip_research(tdd.id, "Not what this test checks.", operator())
        run = await runner.start_options(tdd.id)
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        waiting = [s.row for s in await service.suggestions(tdd.id) if s.row.state == "waiting"]
        changes = [c for row in waiting for c in row.changes]
        assert {c["section"] for c in changes} <= {section.id, *gate}
        inserts = [c for c in changes if c["section"] == section.id]
        assert all(c["action"] == "insert" for c in inserts)
        assert 2 <= len(inserts) <= 3
        await accept_all(service, tdd.id)  # Meridian mints the item ids on save
        latest = await live_store.latest_revision(tdd.id)
        assert latest is not None
        options = StoredContent.model_validate(latest.content).structured[section.id]
        assert len(options) == len(inserts)
        for option in options:
            assert re.fullmatch(r"OPT-ACME-\d\d", option["id"]), option
            assert all(str(option.get(name, "")).strip() for name in required), option
            assert option["state"] == "candidate"
