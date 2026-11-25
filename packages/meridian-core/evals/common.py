"""Shared setup for the prompt evals (evals/README.md).

These scripts call a real model on the owner's Claude subscription. They are not tests:
pytest collects only `tests/`, and the gate and CI never run this folder.
"""

import os
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from dsn_guard import require_test_dsn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import DEFAULT_PROFILE, AgentProfile, EngineSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.render import render_markdown
from meridian.application.docmodel import load_declaration
from meridian.domain.authoring import StoredContent

#: The backend of the one eval profile: `claude` or `codex` (subscription logins only).
BACKEND = os.environ.get("MERIDIAN_EVAL_BACKEND", "claude")
#: The model the product uses for tier "standard" (RUNBOOK); override with the variable.
MODEL = os.environ.get("MERIDIAN_EVAL_MODEL", "claude-sonnet-5-5")
#: One run's cap; a run that passes it is recorded as an error, the others still count.
RUN_CAP_SECONDS = 1800


@asynccontextmanager
async def fresh_store() -> AsyncIterator[MeridianStore]:
    """A store on its own schema in the `_test` database; the schema is dropped after."""
    dsn = require_test_dsn(os.environ["MERIDIAN_TEST_DSN"])
    schema = f"eval_{uuid4().hex[:12]}"
    store = MeridianStore(dsn, schema_name=schema)
    try:
        await store.apply_migrations()
        yield store
    finally:
        await store.aclose()
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


@asynccontextmanager
async def live_engine() -> AsyncIterator[TradewindEngine]:
    scratch = Path(tempfile.mkdtemp(prefix="meridian-eval-"))  # outside any Git repository
    engine = TradewindEngine(
        EngineSettings(
            scratch_dir=scratch,
            profiles={DEFAULT_PROFILE: AgentProfile(BACKEND, MODEL)},
            delete_transcripts=True,
        )
    )
    try:
        yield engine
    finally:
        await engine.aclose()
        shutil.rmtree(scratch, ignore_errors=True)


async def ask(
    engine: TradewindEngine, system: str, prompt: str, schema: Mapping[str, object]
) -> dict[str, Any]:
    """One structured turn outside Meridian's runner: the judge, the simulated owner."""
    session = await engine.open_session(
        session_id=str(uuid4()), system_prompt=system, output_schema=dict(schema)
    )
    try:
        turn = await session.turn(prompt)
    finally:
        await session.close()
    if not turn.ok or turn.structured_output is None:
        raise RuntimeError(f"eval turn failed: {turn.reason}")
    return turn.structured_output


async def items(service: AuthoringService, document_id: UUID) -> list[dict[str, Any]]:
    """Every item on the document, with its first message as `text`."""
    messages: dict[UUID, list[str]] = {}
    for m in await service.thread_messages(document_id):
        messages.setdefault(m.thread_id, []).append(m.body)
    return [
        {
            "id": str(t.id),
            "block": t.block_id,
            "kind": t.kind,
            "class": t.class_,
            "rating": t.severity,
            "state": t.state,
            "text": (messages.get(t.id) or [""])[0],
        }
        for t in await service.threads(document_id)
    ]


async def document_text(service: AuthoringService, document_id: UUID) -> tuple[str, StoredContent]:
    """The latest revision as the markdown the agents read, and its stored content."""
    view = await service.document_view(document_id)
    assert view.latest_revision is not None
    stored = StoredContent.model_validate(view.latest_revision.content)
    return render_markdown(load_declaration(), view.document.title, stored), stored


def item_list(found: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"{n}. [{i['kind']}/{i['class'] or '-'}/{i['rating'] or '-'}] on {i['block']}: {i['text']}"
        for n, i in enumerate(found, 1)
    )
