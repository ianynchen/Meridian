"""The files of a clone that the proposal of its commands reads (MERIDIAN-151). Only code reads
them: a symlink is never followed (a clone is untrusted), and each text is cut at `MAX_CHARS`."""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

MAX_CHARS = 20_000
_LOCK_FILES = ("uv.lock", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock")
_LOCK_NOTE = "[the file exists; its text is not given]"  # the agent needs only that it exists
_COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
_ROOT_FILES = (
    "CLAUDE.md", "AGENTS.md", "Makefile", "pyproject.toml", "package.json", "Dockerfile",
    *_COMPOSE_FILES,
)  # fmt: skip
_PROJECT_NOTE = "[an Xcode project; its text is not given]"
_PROJECT_DEPTH = 3  # folders above the project
_PROJECT_SKIP = {".git", "node_modules", "Pods", "Carthage", ".build"}  # not the repo's own
_MAX_NAMES = 20  # projects, and schemes of one project: the first ones
_MAX_NAME = 200


def _candidates(root: Path) -> list[Path]:
    found = [p for p in root.iterdir() if p.name.startswith("README") or p.name in _ROOT_FILES]
    github, workflows = root / ".github", root / ".github" / "workflows"
    if not github.is_symlink() and not workflows.is_symlink() and workflows.is_dir():
        found += [p for p in workflows.iterdir() if p.suffix in (".yml", ".yaml")]
    return found


def _plain(name: str) -> bool:
    """A name that can go in a prompt and in quotes in a command: short, with no quote and no
    control or other hidden character."""
    return len(name) <= _MAX_NAME and name.isprintable() and not set(name) & {"'", '"'}


def _xcode_projects(root: Path) -> list[Path]:
    """The `.xcodeproj` folders, the ones nearest to the root first."""
    found: list[Path] = []
    level = [root]
    for _ in range(_PROJECT_DEPTH + 1):
        folders = [
            p
            for folder in level
            for p in sorted(folder.iterdir())
            if p.name not in _PROJECT_SKIP and not p.is_symlink() and p.is_dir()
        ]
        found += [p for p in folders if p.suffix == ".xcodeproj"]
        level = [p for p in folders if p.suffix != ".xcodeproj"]
    return [p for p in found if _plain(p.relative_to(root).as_posix())][:_MAX_NAMES]


def _schemes(project: Path) -> str:
    """The note of a project, and one line for each shared scheme: names only, no text of a file."""
    shared = project / "xcshareddata"
    folder = shared / "xcschemes"
    names: list[str] = []
    if not shared.is_symlink() and not folder.is_symlink() and folder.is_dir():
        names = sorted(
            p.stem
            for p in folder.iterdir()
            if p.suffix == ".xcscheme" and _plain(p.stem) and not p.is_symlink() and p.is_file()
        )
    lines = [f"shared scheme: {name}" for name in names[:_MAX_NAMES]]
    return "\n".join([_PROJECT_NOTE, *(lines or ["It has no shared scheme."])])


def _text(path: Path) -> str:
    text = path.read_bytes().decode("utf-8", "replace")
    more = len(text) - MAX_CHARS
    return text if more <= 0 else f"{text[:MAX_CHARS]}\n[cut: {more} characters more]"


def check_files(root: Path) -> tuple[tuple[str, str], ...]:
    """`(path relative to root, text)` of each file the proposal reads, sorted by path:
    `README*` and `_ROOT_FILES` at the root, and `.github/workflows/*.yml` and `*.yaml`.
    Each lock file at the root that exists is listed too, with a note in place of its text, and
    each Xcode project at most `_PROJECT_DEPTH` folders deep, with the names of its shared
    schemes. Bad UTF-8 becomes U+FFFD. A text over `MAX_CHARS` is cut and ends with the line
    `[cut: <n> characters more]`."""
    found = [p for p in _candidates(root) if p.is_file() and not p.is_symlink()]
    files = [(p.relative_to(root).as_posix(), _text(p)) for p in found]
    files += [
        (n, _LOCK_NOTE) for n in _LOCK_FILES if (root / n).is_file() and not (root / n).is_symlink()
    ]
    files += [(p.relative_to(root).as_posix(), _schemes(p)) for p in _xcode_projects(root)]
    return tuple(sorted(files))


def files_hash(files: Sequence[tuple[str, str]]) -> str:
    """sha256 (hex) of the files: the same files give the same hash."""
    return hashlib.sha256(json.dumps(files, ensure_ascii=False).encode()).hexdigest()
