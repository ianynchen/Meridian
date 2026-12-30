"""A command in the sandbox leaves no temporary file on the computer (MERIDIAN-290)."""

import asyncio
import shutil
from pathlib import Path

import pytest

from meridian.application.development.sandbox import Late, own_folder, shell
from meridian.application.development.workspace import RunFolder

#: What `srt` does with the temp folder. Without the setting, all commands get the same one.
_SRT = '#!/bin/sh\necho "$TMPDIR" > srt-temp\nexport TMPDIR="${CLAUDE_CODE_TMPDIR:-../shared}"\nshift 2\nexec "$@"\n'


@pytest.fixture(autouse=True)
def temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """In place of /tmp/claude, and not made yet, as on a new computer."""
    path = tmp_path / "claude"
    monkeypatch.setattr("meridian.application.development.sandbox._TEMP", path)
    (tmp_path / "shared").mkdir()
    return path


async def _shell(
    tmp_path: Path, command: str, name: str = "run", seconds: float = 20
) -> tuple[int, str]:
    """Runs the command in a repo of its own."""
    srt, repo = tmp_path / f"srt-{name}", tmp_path / name
    srt.write_text(_SRT)
    srt.chmod(0o755)
    repo.mkdir()
    (tmp_path / "first.sh").write_text("")
    folder = RunFolder(
        repo, repo, repo, repo, repo, {"CLAUDE_ENV_FILE": str(tmp_path / "first.sh")}
    )
    return await shell(
        command, srt=str(srt), settings=tmp_path / "own" / "s.json", folder=folder, hide=(),
        deadline=asyncio.get_running_loop().time() + seconds, lines=5,
    )  # fmt: skip


async def _run(tmp_path: Path, command: str, name: str = "run", seconds: float = 20) -> Path:
    """Runs the command, and gives the temp folder that it had."""
    command = f'echo "$TMPDIR" > where; mkdir "$TMPDIR/a"; echo x > "$TMPDIR/a/b"; {command}'
    try:
        code, _ = await _shell(tmp_path, command, name, seconds)
        assert code == 3
    except TimeoutError:
        assert "sleep" in command
    repo = tmp_path / name
    return repo / (repo / "where").read_text().strip()


@pytest.mark.parametrize("ends", [True, False])
async def test_only_the_end_of_a_very_large_output_is_read(tmp_path: Path, ends: bool) -> None:
    """The limit falls in the middle of a letter of two bytes."""
    (tmp_path / "large").write_text("é " * 1_000_000 + "\nend\n")
    command = "cat ../large; " + ("exit 3" if ends else "sleep 60")
    if ends:
        code, out = await _shell(tmp_path, command)
        assert code == 3
    else:
        with pytest.raises(Late) as late:
            await _shell(tmp_path, command, seconds=3)
        out = late.value.output
    first, last = out.splitlines()
    assert first.startswith("\N{REPLACEMENT CHARACTER} é é ")
    assert len(first) == 2 * ((2**20 - 5) // 3) + 1
    assert last == "end"


async def test_the_temp_folder_of_a_command_goes_with_it(tmp_path: Path, temp: Path) -> None:
    place = await _run(tmp_path, "exit 3")
    assert place.parent == temp
    assert list(temp.iterdir()) == []


async def test_it_goes_also_when_the_command_reaches_the_time_limit(
    tmp_path: Path, temp: Path
) -> None:
    await _run(tmp_path, "sleep 60", seconds=2)
    assert list(temp.iterdir()) == []


async def test_two_commands_do_not_share_it(tmp_path: Path) -> None:
    one, two = await asyncio.gather(
        _run(tmp_path, "exit 3", "one"), _run(tmp_path, "exit 3", "two")
    )
    assert one.resolve() != two.resolve()


async def test_srt_puts_its_socket_beside_its_settings(tmp_path: Path) -> None:
    """No command can write that folder, and the caller deletes it. When Meridian stops `srt`, its
    socket stays."""
    await _run(tmp_path, "exit 3")
    assert (tmp_path / "run" / "srt-temp").read_text().strip() == str(tmp_path / "own")


async def test_the_delete_follows_no_link_and_repairs_no_mode(tmp_path: Path) -> None:
    """A command writes the folder. A repair of the mode goes by path, so a command that lives on
    could put a link there and lead the delete, which runs outside the sandbox, to another folder."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "keep").write_text("x")
    async with own_folder(tmp_path, "mrd-") as place:
        (place / "link").symlink_to(other)
        closed = place / "closed"
        closed.mkdir()
        (closed / "file").write_text("x")
        closed.chmod(0o500)
    try:
        assert (other / "keep").exists()
        assert not (place / "link").is_symlink()
        assert closed.stat().st_mode & 0o777 == 0o500
    finally:
        closed.chmod(0o700)
        shutil.rmtree(place)
