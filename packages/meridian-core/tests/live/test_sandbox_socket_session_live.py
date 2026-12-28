"""In a real coding session, the Swift permission opens only Swift's own names in the account temp
(MERIDIAN-278, C1). Real session on haiku; opt-in with `MERIDIAN_RUN_AGENT_LIVE=1`.

A socket of `srt` or the Claude CLI that sits in the account's temp folder could be swapped for a
link to a socket outside the sandbox, to reach it. The Swift permission opens that folder only
through Swift's own names (`swbuild.tmp.*`, `TemporaryDirectory.*`, ...), so a socket's name
(`srt-mux-*.sock`, `tradewind-tp-*`) is not writable: a command in the session cannot swap it. The
session runs its own temp elsewhere, so this is the whole exposure the permission adds to the temp
folder."""

import asyncio
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import TIME_CAP_SECONDS

from meridian.application.assistants.engine import DEFAULT_PROFILE, Workspace
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Workspaces, swift_temp_globs, user_temp

# yes/no only. The probe tries three names in the real account temp (where srt/CLI sockets live): a
# Swift pattern, the socket form, and another outsider. Only the Swift one may be writable.
_PROBE = (
    'can() { (: > "$1") 2>/dev/null && echo yes || echo no; }; '
    'echo "swift=$(can "$T/swbuild.tmp.m278probe") '
    'socket=$(can "$T/srt-mux-0-0.sock") other=$(can "$T/m278-outsider")" > ../out.txt'
)


async def test_the_socket_name_is_not_writable_in_a_swift_session(
    tmp_path: Path, engine: TradewindEngine
) -> None:
    temp = user_temp()
    if temp is None or not shutil.which("swift"):
        pytest.skip("not macOS, or no swift")
    folder = Workspaces(tmp_path / "work").folder(uuid4())
    folder.repo.mkdir(parents=True)
    (folder.repo / "Package.swift").write_text("// swift-tools-version: 6.0\n")
    workspace = Workspace(
        cwd=folder.repo, profile=DEFAULT_PROFILE,
        writable=(folder.root, *(Path(p) for p in swift_temp_globs())), deny_read=(),
        allowed_domains=DEFAULT_DOMAINS, base_branch="main", env=folder.env,
    )  # fmt: skip
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    probe = temp / "swbuild.tmp.m278probe"
    try:
        async with asyncio.timeout(TIME_CAP_SECONDS):
            session = await engine.open_session(
                session_id=str(uuid4()), system_prompt="You run one command.", output_schema=schema,
                verb="code", workspace=workspace,
            )  # fmt: skip
            try:
                turn = await session.turn(
                    "Run this command once, exactly as it is, then answer.\n"
                    f'export T="{temp}"; {_PROBE}'
                )
            finally:
                await session.close()
    finally:
        probe.unlink(missing_ok=True)
    assert turn.ok, turn.reason
    answers = dict(p.split("=", 1) for p in (folder.root / "out.txt").read_text().split())
    assert answers["swift"] == "yes", answers  # Swift can write its own temp names
    assert answers["socket"] == "no", answers  # but not a socket name in the account temp
    assert answers["other"] == "no", answers  # nor any other name there
