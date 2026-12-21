"""Real low-level design rounds design one component of a ratified TDD: the rounds ask, the
test answers as the owner, and the last round writes a Design Summary, the internal
structure, Integration Scenarios, and the cites of the contract and the delta entry of the
TDD (low-level TDD slices 2 and 3). It reads a fixture repository through Git."""

import asyncio
import subprocess
from pathlib import Path
from uuid import UUID

from source_repo import make_repo
from test_describe_live import accept_all, ratified_frd, reviewed
from test_design_live import OPTION, REQS, add

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import CALLS_CLASS, AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import StoredContent

#: The one operation of CON-ACME-01 (design-review-loop §2a); no key flow uses it.
READ_ORDERS = {"name": "read_orders", "input": "A customer id.", "output": "The orders.",
               "errors": "none", "outside_flows": "A test fixture: no key flow."}  # fmt: skip


async def db_cite(repo: Path) -> str:
    """The cite of `all_orders` in the fixture's db.py at its commit: the contract has a
    Current Architecture party (`others`), so it needs one (design-review-loop §6, R4). The
    fixture has no origin; the remote is the form a cite takes."""
    head = await asyncio.to_thread(
        subprocess.run, ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    )  # fmt: skip
    return f"[evidence: github.com/acme/shop@{head.stdout.strip()}:db.py#L5-L7]"


ROUNDS = 4  # the most rounds the test runs before it stops
LOW_LEVEL_DESIGN_TIME_CAP_SECONDS = 2100 * ROUNDS  # each run's own cap is 1800 s


async def answer_as_the_owner(service: AuthoringService, doc_id: UUID) -> None:
    """Act on each open question whose last message is the agent's: accept the list of the
    agent's calls (the item marked `CALLS_CLASS`), else take the recommended option."""
    me = operator().as_str()
    messages = await service.thread_messages(doc_id)
    for thread in await service.threads(doc_id):
        own = [m for m in messages if m.thread_id == thread.id]
        if thread.kind != "question" or thread.state != "open" or not own:
            continue
        if thread.class_ == CALLS_CLASS:
            await service.accept_item(thread.id, operator())
        elif own[-1].author != me:
            await service.reply(thread.id, "I pick your recommended option.", operator())


async def test_low_level_design_rounds_design_their_component(
    live_store: MeridianStore, engine: TradewindEngine, tmp_path: Path
) -> None:
    async with asyncio.timeout(LOW_LEVEL_DESIGN_TIME_CAP_SECONDS):
        repo, _, _ = make_repo(tmp_path)
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine, sources={"shop": repo})
        tdd = await service.start_child(await ratified_frd(service, live_store), operator())
        await add(service, live_store, tdd.id, "solution-options",
                  {"label": "A", "name": "Small service", **OPTION, "state": "chosen"})  # fmt: skip
        await add(service, live_store, tdd.id, "solution-options",
                  {"label": "B", "name": "Big service", **OPTION, "state": "rejected",
                   "why_rejected": "Slower."})  # fmt: skip
        await add(service, live_store, tdd.id, "design-summary",
                  {"summary": "One small service.", "realizes": REQS, "system": "Shop"})  # fmt: skip
        await add(service, live_store, tdd.id, "components",
                  {"label": "C1", "name": "Api", "op": "change", "existing": "#db-py",
                   "responsibility": "Serves orders from the database module.",
                   "module": "Api", "module_op": "new", "repo": "orders"})  # fmt: skip
        await add(service, live_store, tdd.id, "contracts",
                  {"label": "K1", "name": "Orders API", "kind": "api", "op": "add",
                   "parties": ["COMP-ACME-01"], "others": ["#db-py"],
                   "description": f"Reads orders from the orders table {await db_cite(repo)}.",
                   "operations": [READ_ORDERS]})  # fmt: skip
        await add(service, live_store, tdd.id, "design-decisions",
                  {"label": "D1", "question": "Which store?", "state": "decided",
                   "alternatives": "SQLite or Postgres.", "choice": "Postgres",
                   "rationale": "The shop already runs it."})  # fmt: skip
        await add(service, live_store, tdd.id, "architecture-delta",
                  {"label": "X1", "op": "change", "kind": "component", "subject": "Api",
                   "driven_by": REQS[:1], "verification": "review-only",
                   "contract": "CON-ACME-01"})  # fmt: skip
        await reviewed(service, tdd.id)
        latest = await live_store.latest_revision(tdd.id)
        assert latest is not None
        await service.ratify(tdd.id, revision_seq=latest.seq, actor=operator())
        low = await service.start_child(tdd.id, operator(), "COMP-ACME-01")

        for _ in range(ROUNDS):
            run = await runner.start_low_level_design(low.id)
            await runner.wait_idle()
            done = await service.get_run(run.id)
            assert done.state == "succeeded", done.reason
            await accept_all(service, low.id)
            final = await live_store.latest_revision(low.id)
            assert final is not None
            structured = StoredContent.model_validate(final.content).structured
            if structured.get("design-summary"):
                break
            await answer_as_the_owner(service, low.id)

        assert structured["design-summary"]
        assert structured["internal-structure"]
        assert structured["integration-scenarios"]
        assert not [d for d in structured.get("design-decisions", []) if d["state"] == "pending"]
        assert any(c["contract"] == "CON-ACME-01" for c in structured["contract-details"])
        assert any(
            e.get("parent_entry") == "DELTA-ACME-001" for e in structured["architecture-delta"]
        )
        [link] = structured["parent-tdd-link"]
        assert link["component"] == "COMP-ACME-01"
