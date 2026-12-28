"""A real coding session builds a Swift package (MERIDIAN-278) and an app (MERIDIAN-280) in the
sandbox of Claude Code."""

import asyncio
import shutil
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import TIME_CAP_SECONDS
from test_languages_live import PERMISSIONS, SWIFT, SWIFT_TEST, xcode
from xcode_app import APP, IOS

from meridian.application.assistants.engine import DEFAULT_PROFILE, Workspace
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import RunFolder, Workspaces, swift_temp_globs


async def run_in_a_session(
    tmp_path: Path,
    engine: TradewindEngine,
    files: Mapping[str, str | bytes],
    tool: str,
    command: str,
) -> tuple[RunFolder, str]:
    """`command` in a coding session with the permissions of `tool`: the folder and the output."""
    folder = Workspaces(tmp_path / "work").folder(uuid4())
    for name, text in files.items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())
    workspace = Workspace(
        cwd=folder.repo, profile=DEFAULT_PROFILE,
        writable=(folder.root,), sandbox_writable=PERMISSIONS[tool].swift_temp, deny_read=(),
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
                f"{command} > ../out.txt 2>&1; echo $? > ../exit.txt"
            )
        finally:
            await session.close()

    assert turn.ok, turn.reason
    out = (folder.root / "out.txt").read_text()
    assert (folder.root / "exit.txt").read_text() == "0\n", out[-3000:]
    return folder, out


async def test_a_session_builds_and_tests_a_swift_package(
    tmp_path: Path, engine: TradewindEngine
) -> None:
    if not swift_temp_globs() or not shutil.which("swift"):
        pytest.skip("no swift, or not macOS")
    _, out = await run_in_a_session(tmp_path, engine, SWIFT, "swift", SWIFT_TEST)
    assert "Executed 1 test, with 0 failures" in out  # XCTest
    assert "Test run with 1 test in 0 suites passed" in out  # Swift Testing


@xcode
async def test_a_session_builds_an_app_for_its_tests(
    tmp_path: Path, engine: TradewindEngine
) -> None:
    # also the proof that the sandbox of Claude Code reads the `?` in the names of Xcode
    folder, out = await run_in_a_session(tmp_path, engine, APP, "xcode", IOS)
    assert "** TEST BUILD SUCCEEDED **" in out
    products = folder.root / "cache" / "app-build" / "Build" / "Products"
    assert len(list(products.glob("*.xctestrun"))) == 1
