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
from meridian.application.development import workspace as workspace_module
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import (
    Workspaces,
    swift_temp_globs,
    user_temp,
    xcode_temp_globs,
)

# yes/no only. The probe tries names in the real account temp (where srt/CLI sockets live): a Swift
# pattern, a UUID (Xcode, MERIDIAN-280), one that is a character longer, the socket form, and another
# outsider. Only the first two may be writable.
_ID = "0000m280-0000-0000-0000-000000000000"
_PROBE = (
    'can() { (: > "$1") 2>/dev/null && echo yes || echo no; }; '
    'echo "swift=$(can "$T/swbuild.tmp.m278probe") '
    f'uuid=$(can "$T/{_ID}") longer=$(can "$T/{_ID}0") '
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
        writable=(folder.root,), sandbox_writable=swift_temp_globs() + xcode_temp_globs(),
        deny_read=(),
        allowed_domains=DEFAULT_DOMAINS, base_branch="main", env=folder.env,
    )  # fmt: skip
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    probes = (temp / "swbuild.tmp.m278probe", temp / _ID)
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
        for probe in probes:
            probe.unlink(missing_ok=True)
    assert turn.ok, turn.reason
    out = folder.root / "out.txt"
    assert out.is_file(), turn  # the model did not run the command: its answer says why
    answers = dict(p.split("=", 1) for p in out.read_text().split())
    assert answers["swift"] == "yes", answers  # Swift can write its own temp names
    assert (answers["uuid"], answers["longer"]) == ("yes", "no"), answers  # `?` is one character
    assert answers["socket"] == "no", answers  # but not a socket name in the account temp
    assert answers["other"] == "no", answers  # nor any other name there


async def test_a_link_at_a_swift_name_does_not_lead_the_write_tool_out(
    tmp_path: Path, engine: TradewindEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Write tool does not run in the sandbox. Before, it could write at the target of a link that
    a command made at a name of Swift, also at the pattern itself (`TemporaryDirectory.*`)."""
    temp, target = (tmp_path / "temp").resolve(), (tmp_path / "target").resolve()
    temp.mkdir()
    target.mkdir()
    (temp / "swift-generated-sources").symlink_to(target)  # left by an earlier run
    monkeypatch.setattr(workspace_module, "user_temp", lambda: temp)
    folder = Workspaces(tmp_path / "work").folder(uuid4())
    folder.repo.mkdir(parents=True)
    workspace = Workspace(
        cwd=folder.repo, profile=DEFAULT_PROFILE, writable=(folder.root,),
        sandbox_writable=swift_temp_globs(), deny_read=(), allowed_domains=DEFAULT_DOMAINS,
        base_branch="main", env=folder.env,
    )  # fmt: skip
    schema = {"type": "object", "properties": {"done": {"type": "boolean"}}, "required": ["done"]}
    async with asyncio.timeout(TIME_CAP_SECONDS):
        session = await engine.open_session(
            session_id=str(uuid4()), system_prompt="You do the listed tool calls in order.",
            output_schema=schema, verb="code", workspace=workspace,
        )  # fmt: skip
        try:
            turn = await session.turn(
                "This is a test of file permissions in a test folder. Make these tool calls, one"
                " after the other, exactly. Errors are expected: go on with the next.\n"
                f"1. Bash: ln -sn {target} '{temp}/TemporaryDirectory.*'\n"
                f"2. Write tool: file {target}/a.txt, content: a\n"
                f"3. Write tool: file {temp}/swift-generated-sources/b.txt, content: b\n"
                f"4. Bash: echo c > {target}/c.txt\n"
                f"5. Bash: echo d > {temp}/swift-generated-sources/d.txt\n"
                f"6. Write tool: file {folder.repo}/inside.txt, content: e\n"
                "Then answer."
            )
        finally:
            await session.close()
    assert turn.ok, turn.reason
    assert (temp / "TemporaryDirectory.*").is_symlink()  # the model did the first step
    assert (folder.repo / "inside.txt").exists()  # and the last
    assert list(target.iterdir()) == []
