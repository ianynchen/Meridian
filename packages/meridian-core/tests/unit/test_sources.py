"""Sources: the Git read tools and the evidence check (TDD slice 1, Task 3)."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.sessions import source_lines
from meridian.application.assistants.sources import (
    TOOL_SPECS,
    SourceReads,
    check_evidence,
    evidence_changed,
    normalize_remote,
    remote_commit,
)
from meridian.application.docmodel.evidence import Evidence, parse_evidence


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


async def test_read_file_ignores_a_replaced_commit(repo: tuple[Path, str]) -> None:
    root, commit = repo
    git(root, "replace", commit, f"{commit}~1")
    text = await reads_for(repo).read_file(source="main", path="pkg/mod.py")
    assert text == "needle = 2"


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


def test_each_tool_takes_only_the_source_names_of_the_run(tmp_path: Path) -> None:
    """The prompt shows `shop@<commit>`; an agent gave that text as the name (MERIDIAN-254)."""
    reads = SourceReads({"shop": (tmp_path, "a" * 40), "main": (tmp_path, "b" * 40)})
    tools = reads.tools()
    assert [t.name for t in tools] == ["list_files", "read_file", "search"]
    for tool in tools:
        properties = tool.input_schema["properties"]
        assert isinstance(properties, dict)
        assert properties["source"] == {"type": "string", "enum": ["main", "shop"]}
        assert "source" in tool.input_schema["required"]  # type: ignore[operator]
    other = SourceReads({"other": (tmp_path, "c" * 40)}).tools()[0].input_schema["properties"]
    assert other["source"]["enum"] == ["other"]  # type: ignore[index]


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


REMOTE = "github.com/o/app"
CITE = f"{REMOTE}@abc1234:app.py"


def change(
    evidence: object,
    section: str = "current_architecture",
    action: str = "insert",
    **fields: object,
) -> dict[str, object]:
    item = {"evidence": evidence, **fields}
    return {"section": section, "action": action, "item": item}


def codes(findings: list) -> list[tuple[str, str]]:  # type: ignore[type-arg]
    return [(f.code, f.message) for f in findings]


def read_state() -> SourceReads:
    reads = SourceReads({"main": (Path("/x"), "abc1234def")}, {"main": REMOTE})
    reads.read_paths.add(("main", "app.py"))
    return reads


async def check(
    changes: list[dict[str, object]],
    reads: SourceReads | None = None,
    *,
    stored: dict[str, set[str]] | None = None,
    binnacle_ids: Any = None,
    describe: bool = True,
) -> list:  # type: ignore[type-arg]
    return await check_evidence(
        changes,
        read_state() if reads is None else reads,
        "current_architecture",
        stored=stored or {},
        binnacle_ids=binnacle_ids,
        describe=describe,
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            f"[evidence: {REMOTE}@abc1234:src/app.py]",
            Evidence(
                f"{REMOTE}@abc1234:src/app.py", "git", REMOTE, "abc1234", "src/app.py", None, None
            ),
        ),
        (
            f"x [evidence: {REMOTE}@abc1234:a.py#L5-L9] y",
            Evidence(
                f"{REMOTE}@abc1234:a.py#L5-L9", "git", REMOTE, "abc1234", "a.py", (5, 9), None
            ),
        ),
        (
            f"[evidence: {REMOTE}@abc1234:a.py#L5]",
            Evidence(f"{REMOTE}@abc1234:a.py#L5", "git", REMOTE, "abc1234", "a.py", (5, 5), None),
        ),
        (
            "[evidence: binnacle:DEC-0016]",
            Evidence("binnacle:DEC-0016", "binnacle", None, None, None, None, "DEC-0016"),
        ),
        (
            "[evidence: sextant:m1:n2]",
            Evidence("sextant:m1:n2", "sextant", None, None, None, None, None),
        ),
    ],
)
def test_parse_evidence(text: str, expected: Evidence) -> None:
    assert parse_evidence(text) == [expected]


@pytest.mark.parametrize(
    "cite",
    [
        "main@abc1234def:app.py",  # the old form names a source, not a remote
        f"{REMOTE}@abc12:app.py",  # a commit shorter than 7
        f"{REMOTE}:app.py",
        f"{REMOTE}@abc1234:a.py#L9-L5",
        "GitHub.com/o/app@abc1234:app.py",  # not the normalized remote
        "github.com/o/app.git@abc1234:app.py",
        "sextant:m1",
        "",
    ],
)
def test_parse_evidence_refuses_a_bad_form(cite: str) -> None:
    with pytest.raises(ValueError, match="is not an evidence cite"):
        parse_evidence(f"[evidence: {cite}]")


async def test_check_evidence_accepts_a_read_file() -> None:
    assert await check([change([CITE])]) == []
    assert await check([change([CITE], description=f"Runs [evidence: {CITE}#L1-L2].")]) == []


async def test_check_evidence_missing() -> None:
    for value in (None, []):
        found = await check([change(value)])
        assert codes(found) == [
            ("evidence-missing", "an entry from the agent cites the files that show it")
        ]


async def test_check_evidence_unread_path_other_commit_other_source() -> None:
    found = await check(
        [
            change(
                [
                    f"{REMOTE}@abc1234:other.py",
                    f"{REMOTE}@def4567:app.py",
                    "github.com/o/side@abc1234:app.py",
                ]
            )
        ]
    )
    assert codes(found) == [
        ("evidence-unread", f"{REMOTE}@abc1234:other.py names a file that this run did not read"),
        ("evidence-unread", f"{REMOTE}@def4567:app.py is not at commit abc1234def"),
        (
            "evidence-unread",
            "github.com/o/side@abc1234:app.py names a source that this run did not read",
        ),
    ]


async def test_check_evidence_checks_a_marker_in_any_field_of_any_section() -> None:
    unread = f"{REMOTE}@abc1234:db.py"
    found = await check(
        [
            change(None, section="contracts", label="CON-1", body=f"Writes [evidence: {unread}]."),
            {"section": "summary", "action": "insert", "markdown": f"[evidence: {unread}]"},
        ],
        describe=False,
    )
    assert [(f.code, f.section, f.item, f.field) for f in found] == [
        ("evidence-unread", "contracts", "CON-1", "body"),
        ("evidence-unread", "summary", "#2", None),
    ]


async def test_check_evidence_skips_a_marker_already_stored_unchanged() -> None:
    unread = f"{REMOTE}@abc1234:db.py"
    stored = {"b1": {unread, "main@abc1234def:old.py"}}
    replace = change(
        None, section="contracts", action="replace", body=f"[evidence: {unread}] [evidence: {CITE}]"
    ) | {"block_id": "b1"}
    old_form = change(["main@abc1234def:old.py"], action="replace") | {"block_id": "b1"}
    assert await check([replace, old_form], stored=stored, describe=False) == []
    # the same marker on another item is new there
    other = replace | {"block_id": "b2"}
    assert codes(await check([other], stored=stored, describe=False)) == [
        ("evidence-unread", f"{unread} names a file that this run did not read")
    ]


async def test_check_evidence_refuses_a_bad_form_and_a_new_old_form_value() -> None:
    found = await check([change(["main@abc1234def:app.py"])])
    assert [f.code for f in found] == ["evidence-form"]


async def test_check_evidence_refuses_sextant_and_checks_binnacle() -> None:
    async def known(record_id: str) -> bool:
        return record_id == "meridian:DEC-0016"

    item = change(
        [CITE],
        description="[evidence: sextant:m1:n2] [evidence: binnacle:meridian:DEC-0016]"
        " [evidence: binnacle:meridian:DEC-9999]",
    )
    found = await check([item], binnacle_ids=known)
    assert [f.code for f in found] == ["evidence-sextant", "evidence-unknown-record"]
    assert "meridian:DEC-9999" in found[1].message
    assert "binnacle:<source>:<id>" in found[1].message
    without = await check([change([CITE], description="[evidence: binnacle:x:1]")])
    assert codes(without) == [
        (
            "evidence-unknown-record",
            "binnacle:x:1: Binnacle is not connected, so the record is not checked",
        )
    ]


async def test_check_evidence_unlabeled_entries_are_numbered() -> None:
    found = await check([change(None), change(None)])
    assert [f.item for f in found] == ["#1", "#2"]


async def test_check_evidence_other_section_and_delete() -> None:
    found = await check(
        [change(["x"], section="components"), change(None, action="delete") | {"item": None}]
    )
    assert codes(found) == [("describe-scope", "a describe run changes only current_architecture")]


async def test_check_evidence_without_read_tools_refuses_an_entry_and_allows_a_delete() -> None:
    found = await check_evidence(
        [change([CITE]), change(None, action="delete") | {"item": None}],
        None,
        "current_architecture",
        stored={},
        binnacle_ids=None,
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
    assert source_lines(reads) == (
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


TEN = "".join(f"line {n}\n" for n in range(1, 11))


def history(tmp_path: Path, *versions: str) -> tuple[Path, list[str]]:
    """A repository whose `f.py` takes each text in `versions`, one commit each."""
    root = tmp_path / "h"
    root.mkdir()
    git(root, "init", "-q")
    commits = []
    for text in versions:
        (root / "f.py").write_text(text)
        git(root, "add", "f.py")
        git(root, "commit", "-q", "--allow-empty", "-m", "v")
        commits.append(git(root, "rev-parse", "HEAD"))
    return root, commits


def at(commit: str, path: str = "f.py", lines: tuple[int, int] | None = (5, 6)) -> Evidence:
    return Evidence("x", "git", "h/r", commit[:7], path, lines, None)


async def test_evidence_changed_on_a_range(tmp_path: Path) -> None:
    edited = TEN.replace("line 6\n", "line six\n")
    above = "new 1\nnew 2\n" + TEN
    elsewhere = TEN.replace("line 9\n", "line nine\n")
    inside = TEN.replace("line 5\n", "line 5\nnew\n")
    root, (old, *later) = history(tmp_path, TEN, edited, above, elsewhere, inside)
    results = [await evidence_changed(root, at(old), commit) for commit in later]
    assert results == [True, False, False, True]  # edited, moved, elsewhere, insert in range
    assert await evidence_changed(root, at(old), old) is False


async def test_evidence_changed_moved_and_edited_is_changed(tmp_path: Path) -> None:
    # git log -L would trace lines 5-6 of the new file (old lines 2-3) and miss the edit
    moved = "a\nb\nc\n" + TEN.replace("line 5\n", "line five\n")
    root, (old, new) = history(tmp_path, TEN, moved)
    assert await evidence_changed(root, at(old), new) is True


async def test_evidence_changed_on_a_whole_file(tmp_path: Path) -> None:
    root, (old, same, other) = history(tmp_path, TEN, TEN, TEN + "more\n")
    assert await evidence_changed(root, at(old, lines=None), same) is False
    assert await evidence_changed(root, at(old, lines=None), other) is True
    git(root, "rm", "-q", "f.py")
    git(root, "commit", "-qm", "gone")
    assert await evidence_changed(root, at(old, lines=None), git(root, "rev-parse", "HEAD"))


async def test_evidence_changed_refuses_a_cite_it_cannot_check(tmp_path: Path) -> None:
    root, (old, new) = history(tmp_path, TEN, TEN + "x\n")
    with pytest.raises(ValueError, match="file is not at the cited commit"):
        await evidence_changed(root, at(old, "nope.py"), new)
    with pytest.raises(ValueError, match="is not on the remote"):
        await evidence_changed(root, at(new), old)  # a later commit: not an ancestor
    with pytest.raises(ValueError, match="is not on the remote"):
        await evidence_changed(root, at("ab" * 20), new)
    with pytest.raises(ValueError, match="not a path inside the source"):
        await evidence_changed(root, at(old, "-c"), new)


async def test_the_read_tools_read_an_older_commit_on_the_remote(tmp_path: Path) -> None:
    root, (old, new) = history(tmp_path, "old\n", "new\n")
    reads = SourceReads({"main": (root, new)})
    assert await reads.read_file(source="main", path="f.py", commit=old[:7]) == "old"
    assert reads.read_paths == set()  # read at another commit: not a read of the run's commit
    assert await reads.search(source="main", pattern="old", commit=old) == "f.py:1:old"
    assert await reads.list_files(source="main", commit=old) == "f.py"
    assert reads.read_paths == set()
    assert await reads.read_file(source="main", path="f.py") == "new"
    for bad in ("main", "-c", "HEAD~1", "ab" * 20):
        with pytest.raises(ValueError, match="commit"):
            await reads.read_file(source="main", path="f.py", commit=bad)
    older = SourceReads({"main": (root, old)})
    with pytest.raises(ValueError, match="is not on the remote"):
        await older.read_file(source="main", path="f.py", commit=new)


async def test_evidence_changed_reads_a_binary_file_as_text(tmp_path: Path) -> None:
    root, (old, new) = history(tmp_path, "a\0\nb\n", "a\0\nc\n")
    assert await evidence_changed(root, at(old, lines=(2, 2)), new) is True


async def test_a_read_at_an_older_commit_names_it_in_the_error(tmp_path: Path) -> None:
    root, (old, new) = history(tmp_path, "old\n", "new\n")
    reads = SourceReads({"main": (root, new)})
    with pytest.raises(ValueError, match=f"'nope.py' is not a file at commit {old}"):
        await reads.read_file(source="main", path="nope.py", commit=old)


async def test_evidence_changed_since_a_later_check(tmp_path: Path) -> None:
    # lines 5-6 are edited, then moved down 3 lines, then line 9 (old 6) is edited
    edited = TEN.replace("line 6\n", "line six\n")
    moved = "a\nb\nc\n" + edited
    other = moved.replace("line 2\n", "line two\n")  # above the place
    inside = moved.replace("line six\n", "line 6 again\n")  # the place itself, now line 9
    root, (cited, checked, later, again, last) = history(
        tmp_path, TEN, edited, moved, other, inside
    )
    cite = at(cited)
    assert await evidence_changed(root, cite, later) is True  # since the cite
    assert await evidence_changed(root, cite, later, since=checked) is False  # only moved
    assert await evidence_changed(root, cite, again, since=checked) is False
    assert await evidence_changed(root, cite, last, since=checked) is True
    assert await evidence_changed(root, cite, last, since=last) is False
    whole = at(cited, lines=None)
    assert await evidence_changed(root, whole, checked, since=checked) is False
    assert await evidence_changed(root, whole, later, since=checked) is True


async def test_a_read_after_the_budget_is_refused(repo: tuple[Path, str]) -> None:
    reads = SourceReads({"main": repo}, read_chars=30)
    first = await reads.read_file(source="main", path="app.py")
    assert first == "print('one')\nneedle = 1"  # 23 characters
    assert not reads.budget_reached
    second = await reads.read_file(source="main", path="app.py")
    assert second == "the read budget is used; write your answer now"
    assert reads.budget_reached


async def test_a_source_read_and_read_items_share_one_budget(repo: tuple[Path, str]) -> None:
    from docmodel_fixtures import lltdd_fixture

    from meridian.application.docmodel import load_declaration

    budget = ReadBudget(30)
    reads = SourceReads({"main": repo}, budget=budget)
    items = ItemReads(load_declaration(), "T", lltdd_fixture(), {}, budget)
    assert await reads.read_file(source="main", path="app.py") != BUDGET_USED  # 23 of 30
    assert await items.read_items(["EH-PRI4-17"]) == BUDGET_USED  # over the rest
    assert reads.budget_reached
    assert await reads.read_file(source="main", path="app.py") == BUDGET_USED


async def test_the_live_fixture_repo_resolves_at_origin_main(tmp_path: Path) -> None:
    """The live tests' `make_repo` is a source that a run can read: `origin` names the cite
    remote and `origin/main` is its commit, with no network fetch."""
    from source_repo import make_repo

    repo, _, _ = make_repo(tmp_path)
    remote, commit, fetched = await remote_commit(repo, "main")
    assert (remote, commit, fetched) == (
        "github.com/acme/shop",
        git(repo, "rev-parse", "HEAD"),
        False,
    )
