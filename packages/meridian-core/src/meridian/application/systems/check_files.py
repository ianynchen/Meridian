"""The files of a clone that the check-command proposal reads (MERIDIAN-151). Only code reads
them: a symlink is never followed (a clone is untrusted), and each text is cut at `MAX_CHARS`."""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

MAX_CHARS = 20_000
_LOCK_FILES = ("uv.lock", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock")
_LOCK_NOTE = "[the file exists; its text is not given]"  # the agent needs only that it exists
_ROOT_FILES = ("CLAUDE.md", "AGENTS.md", "Makefile", "pyproject.toml", "package.json")


def _candidates(root: Path) -> list[Path]:
    found = [p for p in root.iterdir() if p.name.startswith("README") or p.name in _ROOT_FILES]
    github, workflows = root / ".github", root / ".github" / "workflows"
    if not github.is_symlink() and not workflows.is_symlink() and workflows.is_dir():
        found += [p for p in workflows.iterdir() if p.suffix in (".yml", ".yaml")]
    return found


def _text(path: Path) -> str:
    text = path.read_bytes().decode("utf-8", "replace")
    more = len(text) - MAX_CHARS
    return text if more <= 0 else f"{text[:MAX_CHARS]}\n[cut: {more} characters more]"


def check_files(root: Path) -> tuple[tuple[str, str], ...]:
    """`(path relative to root, text)` of each file the proposal reads, sorted by path:
    `README*`, `CLAUDE.md`, `AGENTS.md`, `Makefile`, `pyproject.toml` and `package.json` at
    the root, and `.github/workflows/*.yml` and `*.yaml`. Each lock file at the root that
    exists is listed too, with a note in place of its text. Bad UTF-8 becomes U+FFFD. A text
    over `MAX_CHARS` is cut and ends with the line `[cut: <n> characters more]`."""
    found = [p for p in _candidates(root) if p.is_file() and not p.is_symlink()]
    files = [(p.relative_to(root).as_posix(), _text(p)) for p in found]
    files += [
        (n, _LOCK_NOTE) for n in _LOCK_FILES if (root / n).is_file() and not (root / n).is_symlink()
    ]
    return tuple(sorted(files))


def files_hash(files: Sequence[tuple[str, str]]) -> str:
    """sha256 (hex) of the files: the same files give the same hash."""
    return hashlib.sha256(json.dumps(files, ensure_ascii=False).encode()).hexdigest()
