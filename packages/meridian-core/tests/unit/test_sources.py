"""Sources: the Git read tools and the evidence check (TDD slice 1, Task 3)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from meridian.application.assistants.runner import _source_lines
from meridian.application.assistants.sources import (
    TOOL_SPECS,
    SourceReads,
    check_evidence,
    normalize_remote,
    remote_commit,
)


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


@pytest.fixture
async def repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "app.py").write_text("print('one')\nneedle = 1\n")
    git(root, "add", "app.py")
    git(root, "commit", "-qm", "first")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("needle = 2\n")
    (tmp_path / "outside.txt").write_text("OUTSIDE-SECRET\n")
    (root / "link").symlink_to(tmp_path / "outside.txt")
    git(root, "add", "pkg", "link")
    git(root, "commit", "-qm", "second")
    (root / ".env").write_text("SECRET=needle-in-env\n")  # untracked
    (root / "app.py").write_text("changed on disk\n")  # uncommitted edit
    return root, git(root, "rev-parse", "HEAD")


def reads_for(repo: tuple[Path, str]) -> SourceReads:
    return SourceReads({"main": repo})


async def test_read_file_reads_a_tracked_file_at_the_commit(repo: tuple[Path, str]) -> None:
    reads = reads_for(repo)
    text = await reads.read_file(source="main", path="app.py")
    assert text == "print('one')\nneedle = 1"
    assert ("main", "app.py") in reads.read_paths
    assert (
        await reads.read_file(source="main", path="app.py", first_line=2, line_count=1)
        == "needle = 1"
    )


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "../outside.txt",
        "pkg/../app.py",
        "/etc/hosts",
        "-c",
        "HEAD:app.py",
        "pkg",
        "link",
        "nope",
    ],
)
async def test_read_file_refuses(repo: tuple[Path, str], path: str) -> None:
    reads = reads_for(repo)
    with pytest.raises(ValueError) as error:
        await reads.read_file(source="main", path=path)
    assert "OUTSIDE-SECRET" not in str(error.value)
    assert not reads.read_paths


async def test_unknown_source_is_refused(repo: tuple[Path, str]) -> None:
    with pytest.raises(ValueError, match="unknown source"):
        await reads_for(repo).list_files(source="other")


async def test_search_returns_path_and_line_and_records_the_file(repo: tuple[Path, str]) -> None:
    reads = reads_for(repo)
    text = await reads.search(source="main", pattern="needle")
    assert sorted(text.splitlines()) == ["app.py:2:needle = 1", "pkg/mod.py:1:needle = 2"]
    assert reads.read_paths == {("main", "app.py"), ("main", "pkg/mod.py")}
    assert (
        await reads.search(source="main", pattern="needle", paths="pkg")
        == "pkg/mod.py:1:needle = 2"
    )


async def test_search_never_returns_untracked_content(repo: tuple[Path, str]) -> None:
    reads = reads_for(repo)
    assert "env" not in await reads.search(source="main", pattern="SECRET")
    assert "OUTSIDE-SECRET" not in await reads.search(source="main", pattern="SECRET")
    assert not reads.read_paths
    with pytest.raises(ValueError):
        await reads.search(source="main", pattern="x", paths="../x")


async def test_list_files_does_not_count_as_read(repo: tuple[Path, str]) -> None:
    reads = reads_for(repo)
    assert sorted((await reads.list_files(source="main")).splitlines()) == [
        "app.py",
        "link",
        "pkg/",
    ]
    assert await reads.list_files(source="main", folder="pkg") == "pkg/mod.py"
    assert not reads.read_paths


async def test_results_are_cut_at_20000_characters(repo: tuple[Path, str]) -> None:
    root, _ = repo
    (root / "big.txt").write_text("x" * 30000 + "\n")
    git(root, "add", "big.txt")
    git(root, "commit", "-qm", "big")
    reads = SourceReads({"main": (root, git(root, "rev-parse", "HEAD"))})
    text = await reads.read_file(source="main", path="big.txt")
    assert text == "x" * 20000 + "\n[cut at 20000 characters]"


def test_tool_specs_name_the_three_tools() -> None:
    assert [t.name for t in TOOL_SPECS] == ["list_files", "read_file", "search"]
    assert all("at the recorded commit" in t.description for t in TOOL_SPECS)
    assert all(hasattr(SourceReads, t.method) for t in TOOL_SPECS)


async def test_read_file_by_oid_and_line_numbers_match_grep(repo: tuple[Path, str]) -> None:
    root, _ = repo
    (root / "a^{}").write_text("one\n")
    (root / "ff.txt").write_text("a\x0cb\nneedle\n")
    (root / "short.txt").write_text("x\n")
    git(root, "add", "a^{}", "ff.txt", "short.txt")
    git(root, "commit", "-qm", "odd")
    reads = SourceReads({"main": (root, git(root, "rev-parse", "HEAD"))})
    assert await reads.read_file(source="main", path="a^{}") == "one"
    assert (
        await reads.read_file(source="main", path="ff.txt", first_line=2, line_count=1) == "needle"
    )
    assert "ff.txt:2:needle" in await reads.search(source="main", pattern="needle")
    assert await reads.read_file(source="main", path="short.txt", first_line=9) == ""
    assert ("main", "short.txt") not in reads.read_paths


async def test_search_cut_hit_is_not_read_and_odd_inputs_are_safe(repo: tuple[Path, str]) -> None:
    root, _ = repo
    (root / "a.txt").write_text("hit " + "x" * 30000 + "\n")
    (root / "z.txt").write_text("hit\n")
    (root / "-dash.txt").write_text("-v here\n")
    git(root, "add", "--", "a.txt", "z.txt", "-dash.txt")
    git(root, "commit", "-qm", "big")
    reads = SourceReads({"main": (root, git(root, "rev-parse", "HEAD"))})
    text = await reads.search(source="main", pattern="hit")
    assert text.endswith("[cut at 20000 characters]")
    assert ("main", "a.txt") in reads.read_paths
    assert ("main", "z.txt") not in reads.read_paths
    assert "-v here" in await reads.search(source="main", pattern="-v")
    for bad in (":(top)", "/etc"):
        with pytest.raises(ValueError):
            await reads.search(source="main", pattern="x", paths=bad)


async def test_a_form_feed_in_a_line_cannot_forge_a_search_hit(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("needle\fsecret.py:1:forged\n")
    git(root, "add", "a.py")
    git(root, "commit", "-qm", "first")
    reads = SourceReads({"main": (root, git(root, "rev-parse", "HEAD"))})
    await reads.search(source="main", pattern="needle")
    assert reads.read_paths == {("main", "a.py")}


def change(
    evidence: object, section: str = "current_architecture", action: str = "insert"
) -> dict[str, object]:
    item = {"evidence": evidence}
    return {"section": section, "action": action, "item": item}


def codes(findings: list) -> list[tuple[str, str]]:  # type: ignore[type-arg]
    return [(f.code, f.message) for f in findings]


def read_state() -> SourceReads:
    reads = SourceReads({"main": (Path("/x"), "abc123")})
    reads.read_paths.add(("main", "app.py"))
    return reads


def test_check_evidence_accepts_a_read_file() -> None:
    assert (
        check_evidence([change(["main@abc123:app.py"])], read_state(), "current_architecture") == []
    )


def test_check_evidence_missing() -> None:
    for value in (None, []):
        found = check_evidence([change(value)], read_state(), "current_architecture")
        assert codes(found) == [
            ("evidence-missing", "an entry from the agent cites the files that show it")
        ]


def test_check_evidence_unread_path_other_commit_other_source() -> None:
    found = check_evidence(
        [change(["main@abc123:other.py", "main@def456:app.py", "side@abc123:app.py"])],
        read_state(),
        "current_architecture",
    )
    assert codes(found) == [
        ("evidence-unread", "main@abc123:other.py names a file that this run did not read"),
        ("evidence-unread", "main@def456:app.py is not at commit abc123"),
        ("evidence-unread", "side@abc123:app.py names a source that this run did not read"),
    ]


def test_check_evidence_unlabeled_entries_are_numbered() -> None:
    found = check_evidence([change(None), change(None)], read_state(), "current_architecture")
    assert [f.item for f in found] == ["#1", "#2"]


def test_check_evidence_other_section_and_delete() -> None:
    found = check_evidence(
        [change(["x"], section="components"), change(None, action="delete") | {"item": None}],
        read_state(),
        "current_architecture",
    )
    assert codes(found) == [("describe-scope", "a describe run changes only current_architecture")]


def test_check_evidence_without_read_tools_refuses_an_entry_and_allows_a_delete() -> None:
    found = check_evidence(
        [change(["main@abc123:app.py"]), change(None, action="delete") | {"item": None}],
        None,
        "current_architecture",
    )
    assert codes(found) == [
        (
            "no-sources",
            "Current Architecture changes only through a run that reads the sources, or by hand",
        )
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/IanYnChen/Meridian.git",
        "git@github.com:ianynchen/meridian.git",
        "ssh://git@github.com/ianynchen/meridian",
        "https://x-access-token:secret@github.com/ianynchen/meridian.git/",
    ],
)
def test_normalize_remote(url: str) -> None:
    assert normalize_remote(url) == "github.com/ianynchen/meridian"


def clone_pair(tmp_path: Path) -> tuple[Path, Path]:
    """A working repository with one pushed commit, and its bare origin."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "a.py").write_text("x = 1\n")
    git(work, "add", "a.py")
    git(work, "commit", "-qm", "first")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "origin", "main")
    return work, origin


async def test_remote_commit_is_the_origin_commit_not_the_local_head(tmp_path: Path) -> None:
    work, _ = clone_pair(tmp_path)
    pushed = git(work, "rev-parse", "HEAD")
    (work / "a.py").write_text("x = 2\n")
    git(work, "commit", "-qam", "local only")
    remote, commit, fetched = await remote_commit(work, "main")
    assert (commit, fetched) == (pushed, True)
    assert remote.endswith("/origin") and "://" not in remote  # a local path, no .git


async def test_remote_commit_fetches_a_newer_origin_commit(tmp_path: Path) -> None:
    work, origin = clone_pair(tmp_path)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin), str(other))
    (other / "a.py").write_text("x = 3\n")
    git(other, "commit", "-qam", "newer")
    git(other, "push", "-q", "origin", "main")
    _, commit, fetched = await remote_commit(work, "main")
    assert (commit, fetched) == (git(other, "rev-parse", "HEAD"), True)


async def test_remote_commit_offline_uses_the_last_fetch(tmp_path: Path) -> None:
    work, origin = clone_pair(tmp_path)
    first = (await remote_commit(work, "main"))[1]
    origin.rename(tmp_path / "gone.git")
    _, commit, fetched = await remote_commit(work, "main")
    assert (commit, fetched) == (first, False)


async def test_remote_commit_without_origin_or_ref_raises(tmp_path: Path) -> None:
    work, _ = clone_pair(tmp_path)
    with pytest.raises(ValueError, match="no origin/dev"):
        await remote_commit(work, "dev")
    for bad in ("--upload-pack=x", "a:b"):
        with pytest.raises(ValueError, match="not a branch name"):
            await remote_commit(work, bad)
    git(work, "remote", "remove", "origin")
    with pytest.raises(ValueError, match="no origin remote"):
        await remote_commit(work, "main")


def test_source_lines_name_the_remote_and_the_stale_fetch() -> None:
    reads = SourceReads(
        {"a": (Path("/a"), "c1"), "b": (Path("/b"), "c2")},
        {"a": "github.com/o/a", "b": "github.com/o/b"},
        ["b"],
    )
    assert _source_lines(reads) == (
        "- a@c1 (github.com/o/a)\n- b@c2 (github.com/o/b, as of the last fetch)"
    )


async def test_a_local_branch_named_origin_main_does_not_win(tmp_path: Path) -> None:
    work, _ = clone_pair(tmp_path)
    pushed = git(work, "rev-parse", "HEAD")
    (work / "a.py").write_text("x = 9\n")
    git(work, "commit", "-qam", "local only")
    git(work, "branch", "origin/main")  # refs/heads/origin/main, the local tip
    git(work, "tag", "origin/main")
    assert (await remote_commit(work, "main"))[1] == pushed


async def test_a_narrow_clone_still_updates_another_branch(tmp_path: Path) -> None:
    _, origin = clone_pair(tmp_path)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin), str(other))
    git(other, "checkout", "-qb", "dev")
    git(other, "commit", "-q", "--allow-empty", "-m", "dev")
    git(other, "push", "-q", "origin", "dev")
    narrow = tmp_path / "narrow"
    git(tmp_path, "clone", "-q", "--single-branch", "-b", "main", str(origin), str(narrow))
    _, commit, fetched = await remote_commit(narrow, "dev")
    assert (commit, fetched) == (git(other, "rev-parse", "HEAD"), True)


async def test_a_slow_fetch_is_killed_and_reads_the_last_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work, _ = clone_pair(tmp_path)
    first = (await remote_commit(work, "main"))[1]
    real = shutil.which("git")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text(
        f'#!/bin/sh\ncase " $* " in *" fetch "*) sleep 30;; esac\nexec {real} "$@"\n'
    )
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    monkeypatch.setattr("meridian.application.assistants.sources.FETCH_SECONDS", 0.3)
    _, commit, fetched = await remote_commit(work, "main")
    assert (commit, fetched) == (first, False)
