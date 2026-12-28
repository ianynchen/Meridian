"""A real coding session builds and tests a Swift package in the sandbox of Claude Code (MERIDIAN-278)."""

import asyncio
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import TIME_CAP_SECONDS
from test_languages_live import SWIFT, SWIFT_TEST

from meridian.application.assistants.engine import DEFAULT_PROFILE, Workspace
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Workspaces, swift_temp_globs


async def test_a_session_builds_and_tests_a_swift_package(
    tmp_path: Path, engine: TradewindEngine
) -> None:
    globs = swift_temp_globs()
    if not globs or not shutil.which("swift"):
        pytest.skip("no swift, or not macOS")
    folder = Workspaces(tmp_path / "work").folder(uuid4())
    for name, text in SWIFT.items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_text(text)
    workspace = Workspace(
        cwd=folder.repo, profile=DEFAULT_PROFILE,
        writable=(folder.root, *(Path(p) for p in globs)), deny_read=(),
        allowed_domains=DEFAULT_DOMAINS, base_branch="main", env=folder.env,
    )  # fmt: skip
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    async with asyncio.timeout(TIME_CAP_SECONDS):
        session = await engine.open_session(
            session_id=str(uuid4()), system_prompt="You run one command.", output_schema=schema,
            verb="code", workspace=workspace,
        )  # fmt: skip
        try:
            # the files show what the command did: the model's words are no proof
            turn = await session.turn(
                "Run this command once, exactly as it is, with a timeout of 240000 ms, and wait for"
                " its end. Do not repair anything. Then answer.\n"
                f"{SWIFT_TEST} > ../out.txt 2>&1; echo $? > ../exit.txt"
            )
        finally:
            await session.close()

    assert turn.ok, turn.reason
    out = (folder.root / "out.txt").read_text()
    assert (folder.root / "exit.txt").read_text() == "0\n", out[-3000:]
    assert "Executed 1 test, with 0 failures" in out  # XCTest
    assert "Test run with 1 test in 0 suites passed" in out  # Swift Testing
