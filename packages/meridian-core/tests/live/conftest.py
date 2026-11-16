"""Live agent tests: they call a real model on the owner's Claude subscription.

They skip unless `MERIDIAN_RUN_AGENT_LIVE=1`; only the owner runs them, with approval
each time (docs/RUNBOOK.md, "Live agent tests"). Every test is capped at 300 seconds.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from dsn_guard import require_test_dsn

from meridian.application.assistants.engine import EngineSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine

#: The cheapest model; `MERIDIAN_LIVE_MODEL` overrides it.
DEFAULT_LIVE_MODEL = "claude-haiku-5-5"
TIME_CAP_SECONDS = 300


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("MERIDIAN_RUN_AGENT_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live agent tests: set MERIDIAN_RUN_AGENT_LIVE=1")
    for item in items:
        if "/tests/live/" in item.path.as_posix():
            item.add_marker(skip)


@pytest.fixture(autouse=True)
async def time_cap() -> AsyncIterator[None]:
    """Cancels a test that runs longer than the cap (an async fixture shares the test's loop
    task only for setup, so the cap is a watchdog on the running task)."""
    task = asyncio.current_task()
    assert task is not None
    loop = asyncio.get_running_loop()
    handle = loop.call_later(TIME_CAP_SECONDS, task.cancel)
    try:
        yield
    finally:
        handle.cancel()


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
        EngineSettings(scratch_dir=scratch_dir, models={"standard": live_model})
    )
    try:
        yield engine
    finally:
        await engine.aclose()


@pytest.fixture
def test_dsn() -> str:
    dsn = os.environ.get("MERIDIAN_TEST_DSN")
    if not dsn:
        pytest.skip("MERIDIAN_TEST_DSN is not set")
    require_test_dsn(dsn)
    return dsn
