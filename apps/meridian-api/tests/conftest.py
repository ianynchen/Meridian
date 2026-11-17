"""Fixtures for the API tests: a real store on the test database (a fresh schema per
test), a fake agent engine, and the app built around them. No test loads a model.

The tests call the app through `httpx.AsyncClient` on an ASGI transport, so the app, the
store's pool and the runner's background tasks share the test's one event loop.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTool, EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

PORTAL = "http://localhost:3000"


def require_test_dsn(dsn: str) -> str:
    """Return `dsn`, or raise `RuntimeError` when its database name does not end in `_test`.

    A copy of `packages/meridian-core/tests/dsn_guard.py` (DEC-0015): this package's tests
    do not import from another package's tests.
    """
    name = conninfo_to_dict(dsn).get("dbname") or ""
    if not name.endswith("_test"):
        raise RuntimeError(
            f"refusing to run tests on database {name!r}: its name must end in _test"
        )
    return dsn


def payload() -> dict[str, Any]:
    """A valid label-based PRD payload (a copy of the core draft-runner test's helper)."""
    return {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"}],
        },
        "review_items": [],
    }


def good() -> EngineTurn:
    return EngineTurn(ok=True, structured_output=payload(), reason=None, usage={})


def nothing(reason: str = "no structured output") -> EngineTurn:
    return EngineTurn(ok=False, structured_output=None, reason=reason, usage={})


@dataclass
class FakeSession:
    script: list[EngineTurn]
    gate: asyncio.Event | None
    tools: Sequence[EngineTool] = ()
    tool_limit_reached: bool = False

    async def turn(self, prompt: str) -> EngineTurn:
        if self.gate is not None:
            await self.gate.wait()
        return self.script.pop(0)

    async def close(self) -> None:
        pass


@dataclass
class FakeEngine:
    """Plays `script` in order across every session; `gate`, when set, holds each turn
    until the test sets it, which keeps a run `running`."""

    script: list[EngineTurn] = field(default_factory=list)
    gate: asyncio.Event | None = None

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
    ) -> FakeSession:
        return FakeSession(self.script, self.gate, tools=tools)


@pytest.fixture
async def meridian_store() -> AsyncIterator[MeridianStore]:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    require_test_dsn(dsn)
    schema = f"api_{uuid4().hex[:12]}"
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


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def deps(meridian_store: MeridianStore, engine: FakeEngine) -> AppDeps:
    declaration = load_declaration()
    service = AuthoringService(meridian_store, declaration)
    return AppDeps(
        service=service,
        runner=DraftRunner(service, declaration, engine),
        declaration=declaration,
        operator=operator(),
        portal_origin=PORTAL,
    )


@pytest.fixture
async def client(deps: AppDeps, engine: FakeEngine) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
        # A failed test must not leave a run held at the gate: the wait would never end.
        if engine.gate is not None:
            engine.gate.set()
        await deps.runner.wait_idle()
