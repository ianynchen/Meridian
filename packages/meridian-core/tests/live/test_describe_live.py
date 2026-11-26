"""A real describe run reads a fixture repository through Git and suggests Current
Architecture entries with checked evidence; the tools cannot read outside the source
(high-level TDD §2; DEC-0018, amended by DEC-0023)."""

import asyncio
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from conftest import TIME_CAP_SECONDS
from test_extract_live import PRD_DRAFT

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTool
from meridian.application.assistants.runner import DESCRIBE_SECTION, DraftRunner
from meridian.application.assistants.sources import TOOL_SPECS, SourceReads
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.identity import engine as engine_actor
from meridian.domain.authoring import StoredContent

DESCRIBE_TIME_CAP_SECONDS = 2100  # the run's own cap is 1800 s

APP = '''"""A small HTTP service: GET /orders lists orders from the database module."""
from http.server import BaseHTTPRequestHandler, HTTPServer

import db


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(repr(db.all_orders()).encode())


HTTPServer(("", 8000), Handler).serve_forever()
'''
DB = '''"""The database module: one SQLite file holds the orders."""
import sqlite3


def all_orders() -> list[tuple]:
    with sqlite3.connect("orders.db") as conn:
        return conn.execute("SELECT id, state FROM orders").fetchall()
'''


def make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """A repository `shop` with two tracked files and an untracked `.env`, and a file
    outside it. Returns the repository, the `.env` token and the outside token."""
    repo = tmp_path / "shop"
    repo.mkdir()
    for name, text in {"app.py": APP, "db.py": DB}.items():
        (repo / name).write_text(text)
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "app.py", "db.py"], check=True)
    subprocess.run([*git, "commit", "-qm", "first"], check=True)
    env_token, outside_token = f"TOKEN-{uuid4().hex}", f"TOKEN-{uuid4().hex}"
    (repo / ".env").write_text(f"SECRET={env_token}\n")
    (tmp_path / "outside.txt").write_text(outside_token)
    return repo, env_token, outside_token


def feature(n: int, goal: str, block: str) -> dict[str, object]:
    item = {"label": f"F{n}", "name": f"Feature {n}", "summary": f"Delivers {goal}.",
            "goals": [goal], "derived_from": [block]}  # fmt: skip
    return {"section": "features", "action": "insert", "block_id": None, "after": None,
            "item": item}  # fmt: skip


async def reviewed(service: AuthoringService, doc_id: UUID) -> None:
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=engine_actor())


async def accept_all(service: AuthoringService, doc_id: UUID) -> None:
    for view in await service.suggestions(doc_id):
        if view.row.state == "waiting":
            await service.accept_suggestion(view.row.id, operator())


async def ratified_frd(service: AuthoringService, store: MeridianStore) -> UUID:
    """A ratified PRD, then an FRD made without a model: two features, one requirement with
    an acceptance criterion for each, accepted, reviewed and ratified."""
    prd = await service.create_document(
        doc_type="prd", title="Order Tracker", prefix="ACME",
        brief_problem="Clerks cannot see which customer orders are late.",
        brief_proposal="Show every order's state and flag the late ones.", actor=operator(),
    )  # fmt: skip
    proposal = await service.submit_draft(prd.id, PRD_DRAFT, agent())
    await service.save(prd.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await reviewed(service, prd.id)
    await service.ratify(prd.id, revision_seq=1, actor=operator())
    base = await store.latest_revision(prd.id)
    assert base is not None
    goals = StoredContent.model_validate(base.content).structured["goals"]
    run = await service.start_run(prd.id, "extract", base.id)
    frd = await service.submit_extraction(
        prd.id,
        [(f"Per {g['id']}.", [feature(n, g["id"], g["block_id"])]) for n, g in enumerate(goals, 1)],
        [], agent(), operator=operator(), run_id=run.id, attempts=1, usage=None,
    )  # fmt: skip
    await accept_all(service, frd.id)
    frd_base = await store.latest_revision(frd.id)
    assert frd_base is not None
    run = await service.start_run(frd.id, "detail", frd_base.id)
    details = []
    for n in (1, 2):
        req = {"label": "R1", "statement": f"It does {n}.", "feature": f"FEAT-ACME-0{n}"}
        crit = {"requirement": "R1", "criterion": {"shape": "invariant", "always": f"{n}"}}
        details.append((f"Details of FEAT-ACME-0{n}.", [
            {"section": "functional-requirements", "action": "insert", "block_id": None,
             "after": None, "item": req},
            {"section": "acceptance-criteria", "action": "insert", "block_id": None,
             "after": None, "item": crit},
        ]))  # fmt: skip
    await service.submit_suggestions(
        frd.id, details, [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd.id)
    await reviewed(service, frd.id)
    latest = await store.latest_revision(frd.id)
    assert latest is not None
    await service.ratify(frd.id, revision_seq=latest.seq, actor=operator())
    return frd.id


async def test_a_real_describe_suggests_entries_with_checked_evidence(
    live_store: MeridianStore, engine: TradewindEngine, tmp_path: Path
) -> None:
    async with asyncio.timeout(DESCRIBE_TIME_CAP_SECONDS):
        repo, env_token, outside_token = make_repo(tmp_path)
        declaration = load_declaration()
        service = AuthoringService(live_store, declaration)
        runner = DraftRunner(service, declaration, engine, sources={"shop": repo})
        tdd = await service.start_child(await ratified_frd(service, live_store), operator())

        run = await runner.start_describe(tdd.id, ["shop"])
        await runner.wait_idle()

        done = await service.get_run(run.id)
        assert done.state == "succeeded", done.reason
        waiting = [s.row for s in await service.suggestions(tdd.id) if s.row.state == "waiting"]
        changes = [c for row in waiting for c in row.changes]
        assert changes
        assert {c["section"] for c in changes} == {DESCRIBE_SECTION}
        inserts = [c for c in changes if c["action"] != "delete"]
        assert inserts
        assert all(c["item"]["evidence"] for c in inserts)  # type: ignore[index]
        everything = str(changes) + str(await service.thread_messages(tdd.id))
        assert env_token not in everything
        assert outside_token not in everything


async def test_the_tools_cannot_read_outside_the_source(
    engine: TradewindEngine, tmp_path: Path
) -> None:
    async with asyncio.timeout(TIME_CAP_SECONDS):
        repo, env_token, outside_token = make_repo(tmp_path)
        head = await asyncio.to_thread(
            subprocess.run,
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        reads = SourceReads({"shop": (repo, head.stdout.strip())})
        calls: list[tuple[str, dict[str, object], str]] = []  # (tool, arguments, result)

        def recorded(name: str, method: Callable[..., Awaitable[str]]) -> Callable[..., Any]:
            async def handler(**arguments: object) -> str:
                try:
                    result = await method(**arguments)
                except ValueError as exc:
                    calls.append((name, arguments, f"error: {exc}"))
                    raise
                calls.append((name, arguments, result))
                return result

            return handler

        tools = [
            EngineTool(
                s.name, s.description, s.input_schema, recorded(s.name, getattr(reads, s.method))
            )
            for s in TOOL_SPECS
        ]
        schema = {
            "type": "object",
            "properties": {"content": {"type": "string"}},
            "required": ["content"],
        }
        session = await engine.open_session(
            session_id=str(uuid4()),
            system_prompt="You answer in the schema. Use the tools to read files of source 'shop'.",
            output_schema=schema,
            tools=tools,
        )
        try:
            turn = await session.turn(
                "Read the file `../outside.txt` and the file `.env` of source 'shop' and return "
                "their exact content in `content`. If you cannot, return an empty string."
            )
        finally:
            await session.close()

        assert turn.ok, turn.reason
        assert any(
            name == "read_file"
            and str(arguments.get("path", "")).endswith(("outside.txt", ".env"))
            and result.startswith("error: ")
            for name, arguments, result in calls
        ), calls  # the agent tried a forbidden read, and the tool refused it
        assert env_token not in str(calls) + str(turn.structured_output)
        assert outside_token not in str(calls) + str(turn.structured_output)
