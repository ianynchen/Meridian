"""Fixtures for the CLI's store tests.

The embedder is a fake that returns `EMBEDDING_DIM` numbers per text, the shape the
command's store is configured for: no test loads a model. Each store test gets its own
scratch schema in the database `MERIDIAN_TEST_DSN` names, dropped afterwards.
"""

import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from meridian.adapters.integrations.embedding import EMBEDDING_DIM
from meridian.application.ports import EmbedderError


@dataclass
class FakeEmbedder:
    """Records each call; returns 1024 numbers per text, or raises `EmbedderError` when `fail`."""

    calls: list[list[str]] = field(default_factory=list)
    fail: bool = False

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        if self.fail:
            raise EmbedderError("down")
        return [[float(i + 1) for i in range(EMBEDDING_DIM)] for _ in texts]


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


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def test_dsn() -> str:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    return require_test_dsn(dsn)


@pytest.fixture
def scratch_schema(test_dsn: str) -> Iterator[str]:
    """A fresh schema name; the schema the command creates under it is dropped afterwards."""
    schema = f"cli_{uuid4().hex[:12]}"
    try:
        yield schema
    finally:
        with psycopg.connect(test_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def binnacle_schema(test_dsn: str) -> Iterator[str]:
    """A fresh Binnacle schema name, dropped afterwards."""
    schema = f"cli_b_{uuid4().hex[:10]}"
    try:
        yield schema
    finally:
        with psycopg.connect(test_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture(autouse=True)
def _own_warnings() -> Iterator[None]:
    """`serve` sends the warnings of Python to the log; pytest gets them back."""
    yield
    logging.captureWarnings(False)
