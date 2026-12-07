"""A bare Git repository with one commit on `main`, for the tests that read a remote."""

import subprocess
from pathlib import Path


def make_bare_repo(tmp_path: Path, files: dict[str, str] | None = None) -> tuple[str, str]:
    """Returns the `file://` URL of the bare repository and the commit on `main`.
    `files` (path → text) are added to that commit beside `a.txt`; one that starts with `#!`
    is executable."""
    bare, work = tmp_path / "remote.git", tmp_path / "work"
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run([*git, "init", "-q", "-b", "main", str(work)], check=True)
    (work / "a.txt").write_text("a")
    for name, text in (files or {}).items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
        if text.startswith("#!"):
            (work / name).chmod(0o755)
    subprocess.run([*git, "-C", str(work), "add", "-A"], check=True)
    subprocess.run([*git, "-C", str(work), "commit", "-qm", "first"], check=True)
    subprocess.run([*git, "-C", str(work), "push", "-q", str(bare), "main"], check=True)
    commit = subprocess.run(
        ["git", "-C", str(work), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    return bare.as_uri(), commit


def denied_ssh(tmp_path: Path) -> str:
    """A `GIT_SSH_COMMAND` that fails as real SSH does for a key the host refuses."""
    script = tmp_path / "ssh-denied"
    script.write_text(
        "#!/bin/sh\n"
        "echo 'git@github.com: Permission denied (publickey).' >&2\n"
        "echo 'fatal: Could not read from remote repository.' >&2\n"
        "exit 255\n"
    )
    script.chmod(0o755)
    return str(script)
