"""The files the check-command proposal reads from a clone (MERIDIAN-151)."""

from pathlib import Path

from meridian.application.systems.check_files import MAX_CHARS, check_files, files_hash


def test_check_files_reads_the_listed_files_only(tmp_path: Path) -> None:
    listed = [
        "AGENTS.md",
        "CLAUDE.md",
        "Makefile",
        "README.md",
        "README.rst",
        ".github/workflows/ci.yml",
        ".github/workflows/deploy.yaml",
        "package.json",
        "pyproject.toml",
    ]
    for name in [*listed, "src/README.md", "setup.cfg", ".github/workflows/notes.txt"]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(f"text of {name}")

    found = check_files(tmp_path)

    assert [path for path, _ in found] == sorted(listed)
    assert dict(found)["Makefile"] == "text of Makefile"


def test_check_files_follows_no_symlink(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (outside / "workflows").mkdir(parents=True)
    (outside / "workflows" / "ci.yml").write_text("secret")
    (outside / "key").write_text("secret")
    root = tmp_path / "clone"
    root.mkdir()
    (root / "README.md").symlink_to(outside / "key")
    (root / ".github").symlink_to(outside)

    assert check_files(root) == ()


def test_check_files_follows_no_symlink_in_the_workflows_folder(tmp_path: Path) -> None:
    (tmp_path / "key").write_text("secret")
    workflows = tmp_path / "clone" / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").symlink_to(tmp_path / "key")
    assert check_files(tmp_path / "clone") == ()


def test_check_files_cuts_a_long_file(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("x" * (MAX_CHARS + 7))
    ((_, text),) = check_files(tmp_path)
    assert text == "x" * MAX_CHARS + "\n[cut: 7 characters more]"


def test_check_files_reads_bad_utf8(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_bytes(b"ok \xff\xfe end")
    assert check_files(tmp_path) == (("Makefile", "ok �� end"),)


def test_files_hash_follows_the_content() -> None:
    a = (("Makefile", "x"),)
    assert files_hash(a) == files_hash((("Makefile", "x"),))
    assert files_hash(a) != files_hash((("Makefile", "y"),))
    assert files_hash(a) != files_hash((("makefile", "x"),))
    assert len(files_hash(a)) == 64


def test_check_files_names_each_lock_file_without_its_text(tmp_path: Path) -> None:
    for name in ("uv.lock", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
        (tmp_path / name).write_text("SECRET")
    (tmp_path / "Cargo.lock").write_text("not listed")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "uv.lock").write_text("not at the root")

    found = check_files(tmp_path)

    note = "[the file exists; its text is not given]"
    assert list(found) == [
        ("package-lock.json", note),
        ("pnpm-lock.yaml", note),
        ("poetry.lock", note),
        ("uv.lock", note),
        ("yarn.lock", note),
    ]
    assert "SECRET" not in str(found)


def test_check_files_names_no_lock_file_that_is_a_symlink(tmp_path: Path) -> None:
    (tmp_path / "key").write_text("x")
    (tmp_path / "uv.lock").symlink_to(tmp_path / "key")
    assert check_files(tmp_path) == ()
