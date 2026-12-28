"""A Swift run cannot swap `srt`'s proxy socket or any other name in the account temp (MERIDIAN-278, C1).

Real `srt`. `srt` puts its proxy socket `srt-mux-<pid>-0.sock` in its own TMPDIR, the account's
temp folder. A run with the Swift permission can write that folder only through Swift's own names
(`swbuild.tmp.*`, `TemporaryDirectory.*`, ...). The socket's name is not one of them, so a command
cannot swap the socket for a link to a Unix socket outside the sandbox (Docker, ssh-agent) and reach
it through `srt`. This is why the permission is these patterns, not the whole temp folder.

Opt-in with `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from test_languages_live import make_run

from meridian.application.development.sandbox import exe, shell
from meridian.application.development.workspace import Permissions, Workspaces, swift_temp_globs

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)

# yes/no only, so `shell`'s path cleaning does not mask the answer. The probe tries to create three
# names directly in the account temp: one Swift pattern (a build needs it), the exact form of srt's
# socket, and another outsider name. Only the Swift one may be writable.
_PROBE = (
    'can() { (: > "$1") 2>/dev/null && echo yes || echo no; }\n'
    'echo "swift=$(can "$TEMP/swbuild.tmp.m278probe")"\n'
    'echo "socket=$(can "$TEMP/srt-mux-0-0.sock")"\n'
    'echo "other=$(can "$TEMP/m278-outsider")"\n'
)


async def test_a_swift_run_cannot_write_the_srt_socket_or_other_names_in_the_temp(
    tmp_path: Path,
) -> None:
    temp = swift_temp_globs()
    if not temp or not shutil.which("srt"):
        pytest.skip("not macOS, or no srt")
    account = Path(temp[0]).parent  # the account temp folder the patterns sit under
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    probe = account / "swbuild.tmp.m278probe"
    try:
        with tempfile.TemporaryDirectory() as own:
            settings = workspaces.srt_settings(
                run, Path(own), allowed_domains=("pypi.org",),
                permissions=Permissions(swift_temp=temp),
            )  # fmt: skip
            code, out = await shell(
                f'export TEMP="{account}"\n' + _PROBE, srt=exe("srt"), settings=settings,
                folder=folder, hide=(), deadline=asyncio.get_running_loop().time() + 60, lines=20,
            )  # fmt: skip
    finally:
        probe.unlink(missing_ok=True)
    assert code == 0, out
    answers = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    assert answers["swift"] == "yes", out  # a build writes its own temp names
    assert answers["socket"] == "no", out  # but not srt's socket: it cannot be swapped
    assert answers["other"] == "no", out  # nor any other name in the account temp
