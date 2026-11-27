"""A real first design round asks blocking questions (the agent's calls item has no rating
rule, so the check leaves it out) and writes no Design Summary; a real details run suggests
delta entries with `driven_by` and `review-only` verification, and the advisory finding about
Sextant (high-level TDD §4, TDD slice 3)."""

import asyncio
from uuid import UUID

from test_describe_live import accept_all, ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import CALLS_CLASS, AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

DESIGN_TIME_CAP_SECONDS = 2100  # the run's own cap is 1800 s
REQS = ["REQ-ACME-001", "REQ-ACME-002"]  # the two requirements of `ratified_frd`
OPTION = {"summary": "One small service.", "components": "An API.", "decisions": "None yet.",
          "nfr_fit": "No NFR.", "risks": "None.", "current_cost": "None."}  # fmt: skip


async def add(service: AuthoringService, store: MeridianStore, doc_id: UUID, section: str,
              item: dict[str, object]) -> None:  # fmt: skip
    latest = await store.latest_revision(doc_id)
    await service.add_item(
        doc_id, section, item, base_seq=latest.seq if latest else 0, actor=operator()
    )


async def tdd_with_chosen_option(service: AuthoringService, store: MeridianStore) -> UUID:
    tdd = await service.start_child(await ratified_frd(service, store), operator())
    await add(service, store, tdd.id, "solution-options",
              {"label": "A", "name": "Small service", **OPTION, "state": "chosen"})  # fmt: skip
    return tdd.id


async def test_a_real_first_design_round_asks_blocking_questions_and_writes_no_summary(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(DESIGN_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine)
        tdd_id = await tdd_with_chosen_option(service, live_store)

        run = await runner.start_design(tdd_id)
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        questions = [
            t
            for t in await service.threads(tdd_id)
            if t.kind == "question" and t.class_ != CALLS_CLASS
        ]
        assert questions
        assert all(t.severity == "blocking" for t in questions)
        await accept_all(service, tdd_id)
        latest = await live_store.latest_revision(tdd_id)
        assert latest is not None
        structured = StoredContent.model_validate(latest.content).structured
        assert not structured.get("design-summary")  # the first round only asks
        assert not [d for d in structured.get("design-decisions", []) if d["state"] == "pending"]


async def test_a_real_details_run_suggests_delta_entries_and_the_sextant_finding(
    live_store: MeridianStore, engine: TradewindEngine
) -> None:
    async with asyncio.timeout(DESIGN_TIME_CAP_SECONDS):
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine)
        tdd_id = await tdd_with_chosen_option(service, live_store)
        await add(service, live_store, tdd_id, "design-summary",
                  {"summary": "One small service.", "realizes": REQS})  # fmt: skip
        await add(service, live_store, tdd_id, "components",
                  {"label": "C1", "name": "Api", "op": "add", "responsibility": "Serves orders.",
                   "realizes": REQS})  # fmt: skip
        await add(service, live_store, tdd_id, "design-decisions",
                  {"label": "D1", "question": "Which store?", "state": "decided",
                   "alternatives": "SQLite or Postgres.", "choice": "Postgres",
                   "rationale": "The shop already runs it."})  # fmt: skip

        run = await runner.start_design_details(tdd_id)
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        waiting = [s.row for s in await service.suggestions(tdd_id) if s.row.state == "waiting"]
        entries = [
            c["item"]
            for row in waiting
            for c in row.changes
            if c["section"] == "architecture-delta" and c["action"] == "insert"
        ]
        assert entries
        assert all(e["driven_by"] and e["verification"] == "review-only" for e in entries)
        bodies = [m.body for m in await service.thread_messages(tdd_id)]
        assert any("Sextant is absent" in body for body in bodies)
