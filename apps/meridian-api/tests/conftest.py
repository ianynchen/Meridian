"""Fixtures for the API tests: a real store on the test database (one migrated schema per
session, emptied before each test), a fake agent engine, and the app built around them. No
test loads a model.

The tests call the app through `httpx.AsyncClient` on an ASGI transport, so the app, the
store's pool and the runner's background tasks share the test's one event loop.
"""

import asyncio
import copy
import os
from collections.abc import AsyncIterator, Hashable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application import request_cache
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import (
    EngineCapabilities,
    EngineTool,
    EngineTurn,
    WebScope,
)
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.projects.service import ProjectsService
from meridian.application.projects.system import ProjectSystems

PORTAL = "http://localhost:3000"


class NoDevelopment:
    """The development of an app that starts no run."""

    async def halt(self, tdd_id: UUID) -> None:
        return None

    async def standing(self, tdd_id: UUID) -> None:
        return None

    def refresh_tickets_soon(self, tdd_ids: Sequence[UUID]) -> None:
        return None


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
    web_calls_result: list[str] = field(default_factory=list)

    async def turn(self, prompt: str) -> EngineTurn:
        if self.gate is not None:
            await self.gate.wait()
        return self.script.pop(0)

    async def web_calls(self) -> list[str]:
        return self.web_calls_result

    async def pages(self) -> dict[str, str]:
        return {}

    async def close(self) -> None:
        pass


@dataclass
class FakeEngine:
    """Plays `script` in order across every session; `gate`, when set, holds each turn
    until the test sets it, which keeps a run `running`."""

    script: list[EngineTurn] = field(default_factory=list)
    gate: asyncio.Event | None = None
    verbs: list[str | None] = field(default_factory=list)
    webs: list[WebScope | None] = field(default_factory=list)
    #: no web by default; a test that needs a web research session sets it
    caps: EngineCapabilities = field(
        default_factory=lambda: EngineCapabilities(web_search=None, fetch_url=None)
    )
    web_calls: list[str] = field(default_factory=list)  # each session's recorded web calls

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
        web: WebScope | None = None,
    ) -> FakeSession:
        self.verbs.append(verb)
        self.webs.append(web)
        return FakeSession(self.script, self.gate, tools=tools, web_calls_result=self.web_calls)

    def capabilities(self, verb: str) -> EngineCapabilities:
        return self.caps


def _test_dsn() -> str:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    return require_test_dsn(dsn)


@pytest.fixture(autouse=True)
def changed_reads(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The store methods whose cached result a page changed; the test fails when there is one.

    The functions of a page share each cached object, so the one that changes it must make its
    own copy first (MERIDIAN-128)."""
    changed: list[str] = []

    class CheckedCache(request_cache.RequestCache):
        def __init__(self) -> None:
            super().__init__()
            self._copies: dict[Hashable, object] = {}

        def put(self, key: Hashable, value: object) -> None:
            super().put(key, value)
            if key in self._found:  # a closed cache keeps nothing
                self._copies[key] = copy.deepcopy(value)

        def clear(self) -> None:  # `close` calls it too
            for key, before in self._copies.items():
                if self._found[key] != before:
                    assert isinstance(key, tuple)  # the key of `cached_read`
                    changed.append(key[1].rpartition(".")[2])
            self._copies.clear()
            super().clear()

    monkeypatch.setattr(request_cache, "RequestCache", CheckedCache)
    yield changed
    if changed:
        pytest.fail(f"a page changed the cached result of {', '.join(sorted(set(changed)))}")


@pytest.fixture(scope="session")
def migrated_schema() -> Iterator[tuple[str, sql.Composed]]:
    """One migrated schema for the session, and the statement that empties its tables
    (the migrations add no rows, so empty is the migrated state)."""
    dsn = _test_dsn()
    schema = f"api_{uuid4().hex[:12]}"
    try:
        asyncio.run(MeridianStore(dsn, schema_name=schema).apply_migrations())
        with psycopg.connect(dsn, autocommit=True) as conn:
            tables = conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = %s"
                " AND table_type = 'BASE TABLE' AND table_name NOT LIKE '%%yoyo%%'",
                (schema,),
            ).fetchall()
        empty = sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
            sql.SQL(", ").join(sql.Identifier(schema, name) for (name,) in tables)
        )
        yield schema, empty
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
async def meridian_store(
    migrated_schema: tuple[str, sql.Composed],
) -> AsyncIterator[MeridianStore]:
    schema, empty = migrated_schema
    dsn = _test_dsn()
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(empty)
    store = MeridianStore(dsn, schema_name=schema)
    try:
        yield store
    finally:
        await store.aclose()


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def deps(meridian_store: MeridianStore, engine: FakeEngine) -> AppDeps:
    declaration = load_declaration()
    service = AuthoringService(meridian_store, declaration)
    table, reads = ProjectTable(meridian_store), DocumentReads(meridian_store)
    systems = ProjectSystems(table, reads, meridian_store)
    return AppDeps(
        service=service,
        # web lookups on, as by default (DEC-0024); the fake engine has no web until a test
        # sets `caps`
        coordinator=RunCoordinator(
            DraftRunner(service, declaration, engine, settings=RunnerSettings(web_lookups=True))
        ),
        declaration=declaration,
        operator=operator(),
        portal_origin=PORTAL,
        queue=WorkQueueService(service, meridian_store, declaration),
        projects=ProjectsService(table, reads, meridian_store, systems, NoDevelopment()),
    )


@pytest.fixture
async def client(deps: AppDeps, engine: FakeEngine) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
        # A failed test must not leave a run held at the gate: the wait would never end.
        if engine.gate is not None:
            engine.gate.set()
        await deps.coordinator.wait_idle()
