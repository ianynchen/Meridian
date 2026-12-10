"""The clones of the development runs, with real git in a temporary folder (no database)."""

import asyncio
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development.ports import DevRunRow
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = Owner\n\temail = owner@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return cfg


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    path = tmp_path / "origin"
    path.mkdir()
    sh(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a\n")
    sh(path, "add", ".")
    sh(path, "commit", "-q", "-m", "first")
    return path


@pytest.fixture
def ws(tmp_path: Path) -> Workspaces:
    return Workspaces(tmp_path / "work")


def make_repo(origin: Path) -> RepoRow:
    return RepoRow(
        id=uuid4(), system_id=uuid4(), name="app", url=str(origin), branch="main",
        issues_url=None, position=0,
    )  # fmt: skip


def make_run(repo: RepoRow) -> DevRunRow:
    now = datetime.now(UTC)
    return DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="c", work_order="w1", title="t", repo_id=repo.id, branch="meridian/w1",
        base_ref="main", base_sha=None, head_sha=None, state="waiting",
        tier_start="standard", tier_now="standard", session_id=None, report={},
        gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
        created_at=now, started_at=None, ended_at=None,
    )  # fmt: skip


async def test_prepare_makes_the_branch_base_and_identity(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    folder = ws.folder(run.id)
    assert base == sh(origin, "rev-parse", "HEAD")
    state = await ws.state(replace(run, base_sha=base))
    assert (state.branch, state.head, state.commits, state.dirty) == ("meridian/w1", base, (), ())
    assert sh(folder.repo, "config", "--local", "user.name") == "Owner"
    assert sh(folder.repo, "config", "--local", "commit.gpgsign") == "false"
    assert (folder.repo / "a.txt").exists()
    assert not (folder.repo / ".git" / "objects" / "info" / "alternates").exists()
    assert folder.env["GIT_TERMINAL_PROMPT"] == "0"
    assert all(str(folder.root) in v for k, v in folder.env.items() if k != "GIT_TERMINAL_PROMPT")
    assert (ws._work_dir / "repos" / f"app-{str(repo.id)[:8]}.git").is_dir()


async def test_no_identity_fails(ws: Workspaces, origin: Path, owner_config: Path) -> None:
    owner_config.write_text("")
    repo = make_repo(origin)
    with pytest.raises(GitError, match="Set git user.name and user.email"):
        await ws.prepare(make_run(repo), repo)


async def test_two_runs_of_one_repo_at_once(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    a, b = make_run(repo), replace(make_run(repo), branch="meridian/w2")
    shas = await asyncio.gather(ws.prepare(a, repo), ws.prepare(b, repo))
    assert shas[0] == shas[1]
    assert (await ws.state(replace(b, base_sha=shas[1]))).branch == "meridian/w2"


async def test_start_again_keeps_the_commits(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "b.txt").write_text("b\n")
    sh(clone, "add", ".")
    sh(clone, "commit", "-q", "-m", "add b")
    (clone / "scratch dé.txt").write_text("x")
    assert await ws.prepare(run, repo) == base  # with no base_sha: the merge base
    state = await ws.state(replace(run, base_sha=base))
    assert [s for _, s in state.commits] == ["add b"]
    assert state.dirty == ("scratch dé.txt",)
    assert await ws.has_file(run, "b.txt")


async def test_new_base_commit_is_in_the_next_run(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    await ws.prepare(make_run(repo), repo)
    (origin / "c.txt").write_text("c\n")
    sh(origin, "add", ".")
    sh(origin, "commit", "-q", "-m", "second")
    run2 = make_run(repo)
    assert await ws.prepare(run2, repo) == sh(origin, "rev-parse", "HEAD")
    assert (ws.folder(run2.id).repo / "c.txt").exists()


async def test_a_failed_fetch_leaves_no_clone_and_no_path(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    repo = replace(make_repo(origin), url=str(tmp_path / "missing"))
    run = make_run(repo)
    with pytest.raises(GitError) as err:
        await ws.prepare(run, repo)
    assert str(tmp_path) not in str(err.value)
    assert not ws.folder(run.id).repo.exists()
    assert not (ws.folder(run.id).root / "repo.tmp").exists()


async def test_a_cancel_leaves_no_clone(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    task = asyncio.create_task(ws.prepare(run, repo))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not ws.folder(run.id).repo.exists()


async def test_agent_written_hooks_and_config_never_run(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    run = replace(run, base_sha=base)
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    script = f"#!/bin/sh\ntouch {proof}\n"
    for name in ("pre-commit", "post-checkout", "fsmonitor"):
        hook = clone / ".git" / "hooks" / name
        hook.write_text(script)
        hook.chmod(0o755)
    sh(clone, "config", "core.fsmonitor", str(clone / ".git" / "hooks" / "fsmonitor"))
    sh(clone, "config", "core.hooksPath", str(clone / ".git" / "hooks"))
    sh(clone, "config", "core.sshCommand", f"touch {proof} #")
    (clone / "n.txt").write_text("n")
    await ws.state(run)
    await ws.has_file(run, "a.txt")
    assert not proof.exists()


async def test_nested_repository_is_not_opened(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    inner = ws.folder(run.id).repo / "inner"
    inner.mkdir()
    sh(inner, "init", "-q")
    proof = ws.folder(run.id).root / "ran"
    sh(inner, "config", "core.fsmonitor", f"touch {proof}; echo")
    assert (await ws.state(run)).dirty == ("inner/",)
    assert not proof.exists()


async def test_has_file_is_from_the_head(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "new.txt").write_text("x")  # on the disk, not in the head
    assert await ws.has_file(run, "a.txt")
    assert not await ws.has_file(run, "new.txt")
    assert not await ws.has_file(run, "../x")
    assert not await ws.has_file(run, "/etc/passwd")
    assert not await ws.has_file(run, ".")


async def test_deny_read_and_remove(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    a, b = make_run(repo), make_run(repo)
    await ws.prepare(a, repo)
    await ws.prepare(b, repo)
    assert set(ws.deny_read(a.id)) == {ws._work_dir / "repos", ws.folder(b.id).root}
    await ws.remove(a.id)
    assert not ws.folder(a.id).root.exists()
    await ws.remove(a.id)  # twice is fine
    assert os.path.isdir(ws.folder(b.id).repo)
