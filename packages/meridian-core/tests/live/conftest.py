"""Live agent tests: they call a real model on the owner's Claude subscription.

They skip unless `MERIDIAN_RUN_AGENT_LIVE=1`; only the owner runs them, with approval
each time (docs/RUNBOOK.md, "Live agent tests"). Every test body runs inside
`asyncio.timeout(TIME_CAP_SECONDS)`. A module with `OWN_GATE = True` calls no model and skips
on its own environment instead (`test_pr_verdict_live.py`).
"""

import importlib.util
import os
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from dsn_guard import require_test_dsn
from psycopg import sql

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import DEFAULT_PROFILE, AgentProfile, EngineSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine

#: The cheapest model; `MERIDIAN_LIVE_MODEL` overrides it.
DEFAULT_LIVE_MODEL = "claude-haiku-5-5"
TIME_CAP_SECONDS = 300

_spec = importlib.util.spec_from_file_location(
    "integration_conftest", Path(__file__).resolve().parents[1] / "integration/conftest.py"
)
assert _spec is not None and _spec.loader is not None
_integration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_integration)
#: The work queue, on the `meridian_store` of the module that asks for it.
queue = _integration.queue


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("MERIDIAN_RUN_AGENT_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live agent tests: set MERIDIAN_RUN_AGENT_LIVE=1")
    for item in items:
        own = getattr(getattr(item, "module", None), "OWN_GATE", False)
        if "/tests/live/" in item.path.as_posix() and not own:
            item.add_marker(skip)


def inside_git_repo(path: Path) -> bool:
    return any((p / ".git").exists() for p in [path.resolve(), *path.resolve().parents])


@pytest.fixture
def scratch_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "scratch"
    folder.mkdir()
    assert not inside_git_repo(folder), f"scratch folder {folder} is inside a Git repository"
    return folder


@pytest.fixture
def live_model() -> str:
    return os.environ.get("MERIDIAN_LIVE_MODEL", DEFAULT_LIVE_MODEL)


@pytest.fixture
async def engine(scratch_dir: Path, live_model: str) -> AsyncIterator[TradewindEngine]:
    engine = TradewindEngine(
        EngineSettings(
            scratch_dir=scratch_dir,
            profiles={DEFAULT_PROFILE: AgentProfile("claude", live_model)},
            delete_transcripts=True,
        )
    )
    try:
        yield engine
    finally:
        await engine.aclose()


@pytest.fixture
def test_dsn() -> str:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        # The flag is set, so a skip would look like a pass: fail loudly instead.
        pytest.fail(
            "MERIDIAN_RUN_AGENT_LIVE=1 needs MERIDIAN_TEST_DSN (the throwaway test database)"
        )
    require_test_dsn(dsn)
    return dsn


@pytest.fixture
async def live_store(test_dsn: str) -> AsyncIterator[MeridianStore]:
    schema = f"authoring_{uuid4().hex[:12]}"
    store = MeridianStore(test_dsn, schema_name=schema)
    try:
        await store.apply_migrations()
        yield store
    finally:
        await store.aclose()
        async with await psycopg.AsyncConnection.connect(test_dsn, autocommit=True) as conn:
            await conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )
