"""The Claude CLI of a coding session puts its proxy socket in /tmp, not where a Swift run writes
(MERIDIAN-278, C1). Real session on haiku; opt-in with `MERIDIAN_RUN_AGENT_LIVE=1`."""

import asyncio
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import TIME_CAP_SECONDS

from meridian.application.assistants.engine import DEFAULT_PROFILE, Workspace
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Workspaces, user_temp

# the CLI sets the child's TMPDIR to CLAUDE_CODE_TMPDIR||CLAUDE_TMPDIR||its own TMPDIR, so $TMPDIR
# inside the session reflects the CLI process's TMPDIR; the writability of each dir is the escape test
_PROBE = (
    'can() { t="$1/.m278-$$"; (: > "$t") 2>/dev/null && { rm -f "$t"; echo yes; } || echo no; }; '
    'echo "tmpdir=$TMPDIR account=$(can "$ACCOUNT") tmp=$(can /tmp)" > ../out.txt'
)


async def test_the_cli_socket_dir_is_not_writable_in_a_swift_session(
    tmp_path: Path, engine: TradewindEngine
) -> None:
    temp = user_temp()
    if temp is None or not shutil.which("swift"):
        pytest.skip("not macOS, or no swift")
    folder = Workspaces(tmp_path / "work").folder(uuid4())
    folder.repo.mkdir(parents=True)
    (folder.repo / "Package.swift").write_text("// swift-tools-version: 6.0\n")
    workspace = Workspace(
        cwd=folder.repo, profile=DEFAULT_PROFILE, writable=(folder.root, temp), deny_read=(),
        allowed_domains=DEFAULT_DOMAINS, base_branch="main", env=folder.env,
    )  # fmt: skip
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    async with asyncio.timeout(TIME_CAP_SECONDS):
        session = await engine.open_session(
            session_id=str(uuid4()), system_prompt="You run one command.", output_schema=schema,
            verb="code", workspace=workspace,
        )  # fmt: skip
        try:
            turn = await session.turn(
                "Run this command once, exactly as it is, then answer.\n"
                f'export ACCOUNT="{temp}"; {_PROBE}'
            )
        finally:
            await session.close()
    assert turn.ok, turn.reason
    answers = dict(p.split("=", 1) for p in (folder.root / "out.txt").read_text().split())
    # the CLI process TMPDIR is /tmp, so its proxy socket is there, not under the account temp
    assert answers["tmpdir"].startswith("/tmp"), answers
    assert answers["account"] == "yes"  # Swift can write the account temp
    assert answers["tmp"] == "no"  # but not /tmp, where the CLI socket lives
