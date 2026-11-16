"""Fixtures for tests that run against a real Binnacle store.

Each test gets its own scratch schema in the database `MERIDIAN_TEST_DSN` names, and the
schema is dropped afterwards. The embedder is a fake: no test loads a model.
"""

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from uuid import uuid4

import psycopg
import pytest
from binnacle_core import Actor, Binnacle, BinnacleConfig
from dsn_guard import require_test_dsn
from psycopg import sql

from meridian.adapters.store import MeridianStore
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


@pytest.fixture
async def meridian_store() -> AsyncIterator[MeridianStore]:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    require_test_dsn(dsn)
    schema = f"authoring_{uuid4().hex[:12]}"
    client = MeridianStore(dsn, schema_name=schema)
    try:
        await client.apply_migrations()
        yield client
    finally:
        await client.aclose()
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )
