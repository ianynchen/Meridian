"""A real research run on a TDD (docs/components/research.md §4.3 to §4.5): one subject with
web access. Each stored claim has a cite that code checked: a `cited` claim names a page
that the session opened, and the page text that the backend recorded holds the quote."""

import asyncio
import json
from uuid import uuid4

from test_describe_live import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import WebScope
from meridian.application.assistants.research import check_claims
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

RESEARCH_TIME_CAP_SECONDS = 1800  # the shipped time cap of one session


async def test_a_real_research_session_stores_only_claims_with_a_checked_cite(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(RESEARCH_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(
            service, declaration, engine, settings=RunnerSettings(web_lookups=True)
        )
        tdd = await service.start_child(await ratified_frd(service, live_store), operator())

        run = await runner.start_research(tdd.id, [], ["libraries"])
        await runner.wait_idle()

        done = await service.get_run(run.id)
        usage = done.usage or {}
        print(json.dumps({k: usage.get(k) for k in ("result", "research", "web_calls")}, indent=1))
        assert done.state == "succeeded", done.reason
        latest = await live_store.latest_revision(tdd.id)
        assert latest is not None
        claims = StoredContent.model_validate(latest.content).structured["research"]
        print(json.dumps([dict(c) for c in claims], indent=1))
        assert claims and {c["subject"] for c in claims} == {"libraries"}
        calls = usage.get("web_calls") or []
        assert isinstance(calls, list)
        for claim in claims:
            assert claim["status"] in ("cited", "nothing-found"), claim  # no source was given
            if claim["status"] == "cited":
                assert any(str(claim["url"]).rstrip("/") in str(c) for c in calls), claim
        record = usage["research"]["subjects"]["libraries"]  # type: ignore[index]
        assert record["web"] == "search and pages"
        # a session with web access looks before it answers, and it opens a page to cite
        assert record["failed"] is None and calls, record
        cited = [c for c in claims if c["status"] == "cited"]
        assert cited, (record, claims)


async def test_the_real_backend_records_the_text_of_a_page_that_a_session_opened(
    engine: TradewindEngine,
) -> None:
    """The quote check of a `cited` claim reads `AgentSession.pages()`: the real session
    history must hold the text of a page that the fetch tool gave."""
    async with asyncio.timeout(300):
        session = await engine.open_session(
            session_id=str(uuid4()),
            system_prompt="You open the page that the user names and you quote it exactly.",
            output_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["quote"],
                "properties": {"quote": {"type": "string"}},
            },
            verb="research",
            web=WebScope("open", ""),
        )
        try:
            turn = await session.turn(
                "Open the page https://example.com/ with your fetch tool. Give its heading in"
                " `quote`, copied exactly."
            )
            pages = await session.pages()
            calls = await session.web_calls()
        finally:
            await session.close()
        print(turn.structured_output, calls, {u: t[:200] for u, t in pages.items()})
        assert turn.ok and turn.structured_output is not None, turn.reason
        claim = {"subject": "s", "claim": "c", "status": "cited", "url": "https://example.com",
                 "quote": turn.structured_output["quote"]}  # fmt: skip
        assert "Example Domain" in pages["https://example.com/"]
        assert check_claims([claim], ["s"], pages) == []
