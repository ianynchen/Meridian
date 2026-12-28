"""A command in the sandbox leaves no temporary file on the computer (MERIDIAN-290)."""

import asyncio
from pathlib import Path

import pytest

from meridian.application.development.sandbox import shell
from meridian.application.development.workspace import RunFolder

#: What `srt` does with the temp folder. Without the setting, all commands get the same one.
_SRT = '#!/bin/sh\nexport TMPDIR="${CLAUDE_CODE_TMPDIR:-$PWD}"\nshift 2\nexec "$@"\n'


async def _run(tmp_path: Path, command: str, seconds: float = 20) -> tuple[int, str]:
    srt, first = tmp_path / "srt", tmp_path / "first.sh"
    srt.write_text(_SRT)
    srt.chmod(0o755)
    first.write_text("")
    folder = RunFolder(
        tmp_path, tmp_path, tmp_path, tmp_path, tmp_path, {"CLAUDE_ENV_FILE": str(first)}
    )
    return await shell(
        command, srt=str(srt), settings=tmp_path, folder=folder, hide=(),
        deadline=asyncio.get_running_loop().time() + seconds, lines=5,
    )  # fmt: skip


#: Writes the name of its temp folder to `where`, and leaves a file that nobody can change.
_LEAVES = 'mkdir "$TMPDIR/a"; echo x > "$TMPDIR/a/b"; chmod 500 "$TMPDIR/a"; echo "$TMPDIR" > where'


async def test_the_temp_folder_of_a_command_goes_with_it(tmp_path: Path) -> None:
    assert await _run(tmp_path, f"{_LEAVES}; exit 3") == (3, "")
    place = Path((tmp_path / "where").read_text().strip())
    assert place.parent == Path("/tmp/claude")  # srt lets a command write there
    assert not place.exists()


async def test_it_goes_also_when_the_command_reaches_the_time_limit(tmp_path: Path) -> None:
    with pytest.raises(TimeoutError):
        await _run(tmp_path, f"{_LEAVES}; sleep 60", seconds=2)
    assert not Path((tmp_path / "where").read_text().strip()).exists()


async def test_two_commands_do_not_share_it(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir(), two.mkdir()
    await asyncio.gather(_run(one, _LEAVES), _run(two, _LEAVES))
    assert (one / "where").read_text() != (two / "where").read_text()
