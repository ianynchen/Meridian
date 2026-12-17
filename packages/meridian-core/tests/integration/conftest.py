"""Fixtures for tests that run against a real Binnacle store.

Each test session (each xdist worker) migrates one scratch schema in the database
`MERIDIAN_TEST_DSN` names; `meridian_store` empties its tables before each test. A test
marked `fresh_schema` (one that changes the schema) gets its own schema instead. Every
schema is dropped afterwards. The embedder is a fake: no test loads a model.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from uuid import uuid4

import psycopg
import pytest
from binnacle_core import Actor, Binnacle, BinnacleConfig
from dsn_guard import require_test_dsn
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import DocumentReads, WorkQueueService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.ports import EmbedderError


@dataclass
class FakeEmbedder:
    """Records each call; returns `width` numbers per text (8, the scratch schema's width),
    or raises `EmbedderError` when `fail`."""

    calls: list[list[str]] = field(default_factory=list)
    fail: bool = False
    width: int = 8

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        if self.fail:
            raise EmbedderError("down")
        return [[float(i + 1) for i in range(self.width)] for _ in texts]


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
async def store(embedder: FakeEmbedder) -> AsyncIterator[Binnacle]:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    require_test_dsn(dsn)
    schema = f"ingest_{uuid4().hex[:12]}"
    client = Binnacle(
        BinnacleConfig(dsn=dsn, schema_name=schema, embedder=embedder, embedding_dim=8)
    )
    try:
        yield client
    finally:
        await client.aclose()
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


@pytest.fixture
def actor() -> Actor:
    return operator()


def _test_dsn() -> str:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    return require_test_dsn(dsn)


def _drop_schema(schema: str) -> sql.Composed:
    return sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))


@pytest.fixture(scope="session")
def migrated_schema() -> Iterator[tuple[str, sql.Composed]]:
    """One migrated schema for the session, and the statement that empties its tables
    (the migrations add no rows, so empty is the migrated state)."""
    dsn = _test_dsn()
    schema = f"authoring_{uuid4().hex[:12]}"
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
            conn.execute(_drop_schema(schema))


@pytest.fixture
async def meridian_store(
    request: pytest.FixtureRequest, migrated_schema: tuple[str, sql.Composed]
) -> AsyncIterator[MeridianStore]:
    dsn = _test_dsn()
    if request.node.get_closest_marker("fresh_schema") is not None:
        fresh = f"authoring_{uuid4().hex[:12]}"
        client = MeridianStore(dsn, schema_name=fresh)
        try:
            await client.apply_migrations()
            yield client
        finally:
            await client.aclose()
            async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
                await conn.execute(_drop_schema(fresh))
    else:
        schema, empty = migrated_schema
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            await conn.execute(empty)
        client = MeridianStore(dsn, schema_name=schema)
        try:
            yield client
        finally:
            await client.aclose()


@pytest.fixture
def queue(meridian_store: MeridianStore) -> WorkQueueService:
    """The work queue with no `AuthoringService`."""
    reads = DocumentReads(meridian_store)
    return WorkQueueService(reads, meridian_store, load_declaration())
