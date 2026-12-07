import asyncio
from pathlib import Path

import pytest
from systems_repos import denied_ssh, make_bare_repo

from meridian.application.systems import git
from meridian.application.systems.git import GitError, clone, remote_head


async def test_remote_head_reads_the_branch_commit(tmp_path: Path) -> None:
    url, commit = make_bare_repo(tmp_path)
    assert await remote_head(url, "main") == commit


async def test_remote_head_unknown_branch(tmp_path: Path) -> None:
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(GitError, match="No branch nope in"):
        await remote_head(url, "nope")


async def test_clone_returns_the_commit(tmp_path: Path) -> None:
    url, commit = make_bare_repo(tmp_path)
    into = tmp_path / "clone"
    assert await clone(url, "main", into, timeout=30) == commit
    assert (into / "a.txt").read_text() == "a"


async def test_git_never_waits_for_a_person(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, _ = make_bare_repo(tmp_path)
    envs: list[dict[str, str]] = []
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):  # type: ignore[no-untyped-def]
        envs.append(kwargs["env"])
        return await real(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    await remote_head(url, "main")
    await clone(url, "main", tmp_path / "clone", timeout=30)
    assert len(envs) == 3  # ls-remote, clone, rev-parse
    for env in envs:
        assert env["GIT_TERMINAL_PROMPT"] == "0"
        assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]
    assert git.GIT_ENV["GIT_TERMINAL_PROMPT"] == "0"


async def test_ssh_url_without_access_fails_fast() -> None:
    with pytest.raises(GitError):
        await remote_head("ssh://git@127.0.0.1:1/none.git", "main", timeout=10)


async def test_error_line_hides_userinfo() -> None:
    with pytest.raises(GitError) as caught:
        await remote_head("http://user:secret@127.0.0.1:1/x.git", "main", timeout=10)
    assert "secret" not in str(caught.value)


async def test_clone_error_is_gits_fatal_line_without_its_prefix(tmp_path: Path) -> None:
    # `git clone` first writes "Cloning into '<local path>'...": that line is never the error
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(GitError) as caught:
        await clone(url, "nope", tmp_path / "clone", timeout=30)
    assert str(caught.value) == "Remote branch nope not found in upstream origin"


async def test_ssh_error_is_its_first_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # SSH's own line comes before Git's generic "fatal: Could not read from remote repository."
    monkeypatch.setitem(git.GIT_ENV, "GIT_SSH_COMMAND", denied_ssh(tmp_path))
    with pytest.raises(GitError) as caught:
        await remote_head("git@github.com:o/r.git", "main", timeout=10)
    assert str(caught.value) == "git@github.com: Permission denied (publickey)."


async def test_clone_error_hides_the_given_paths(tmp_path: Path) -> None:
    url, _ = make_bare_repo(tmp_path)
    into = tmp_path / "clone"
    into.mkdir()
    (into / "x").write_text("x")  # Git names the folder: "destination path '<into>' already …"
    with pytest.raises(GitError) as caught:
        await clone(url, "main", into, timeout=30, hide=(str(into),))
    assert str(tmp_path) not in str(caught.value)
    assert str(caught.value).startswith("destination path '.' already exists")
