"""The proxy socket of `srt` is not in a folder that a Swift run can write (MERIDIAN-278, C1).

Real `srt`. A run with the Swift permission can write the account's temp folder. `srt` puts its
proxy socket `srt-mux-<pid>-0.sock` in its own `TMPDIR` (sandbox-runtime `mux-proxy.js`). If that
is the account's temp folder, a command could swap the socket for a link to a Unix socket outside
the sandbox (Docker, ssh-agent) and reach it through `srt`. The fix gives `srt` `TMPDIR=/tmp`, which
no run can write and whose path is short enough for an AF_UNIX socket.

Opt-in with `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
from pathlib import Path

import pytest
from test_languages_live import make_run

from meridian.application.development.sandbox import exe, shell
from meridian.application.development.workspace import Permissions, Workspaces, user_temp

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)

# yes/no only, so `shell`'s path cleaning does not mask the answer. `MUX_DIR` is where srt puts its
# socket (its own TMPDIR); `ACCOUNT_TEMP` is the folder the Swift permission opens.
_PROBE = (
    'can() { t="$1/.m278-probe-$$"; (: > "$t") 2>/dev/null && { rm -f "$t"; echo yes; } || echo no; }\n'
    'echo "account=$(can "$ACCOUNT_TEMP")"\n'
    'echo "muxdir=$(can "$MUX_DIR")"\n'
)


async def test_the_srt_socket_dir_is_not_writable_by_a_swift_run(tmp_path: Path) -> None:
    temp = user_temp()
    if temp is None or not shutil.which("srt"):
        pytest.skip("not macOS, or no srt")
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    assert folder.env["TMPDIR"] == str(temp) or folder.env["TMPDIR"] == "/tmp"
    with workspaces.own() as own:
        settings = workspaces.srt_settings(
            run, Path(own), allowed_domains=("pypi.org",),
            permissions=Permissions(user_temp=temp),
        )  # fmt: skip
        env = f'export ACCOUNT_TEMP="{temp}" MUX_DIR="{folder.env["TMPDIR"]}"\n'
        code, out = await shell(
            env + _PROBE, srt=exe("srt"), settings=settings, folder=folder, hide=(),
            deadline=asyncio.get_running_loop().time() + 60, lines=20,
        )  # fmt: skip
    assert code == 0, out
    answers = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    # the Swift permission does let a command write the account's temp folder
    assert answers["account"] == "yes", out
    # but srt's socket folder (its TMPDIR) a command cannot write, so it cannot swap the socket
    assert answers["muxdir"] == "no", out
