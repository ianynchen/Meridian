"""The JavaScript packages of a clone for the planted bugs (MERIDIAN-240): the package of a file,
and the test runner that is installed for it."""

import json
import re
from pathlib import Path, PurePosixPath

from meridian.application.development.plantedbugs import NotDone

_RUNNERS = ("vitest", "jest")
_VERSION = re.compile(r"\d+\.\d+\.\d+[\w.+-]*")
_ROOT = PurePosixPath(".")


def package_of(repo: Path, path: str) -> PurePosixPath:
    """The nearest folder upward with a `package.json`, from the root of the clone."""
    above = PurePosixPath(path).parents
    return next((f for f in above if (repo / f / "package.json").is_file()), _ROOT)


def runner_of(repo: Path, package: PurePosixPath) -> tuple[str, str]:
    """The name and the installed version of the test runner that the package, or the nearest one
    above it, depends on."""
    above = (package, *package.parents)
    for folder in above:
        about = _read(repo / folder / "package.json")
        for name in _RUNNERS:
            if any(name in _dict(about.get(k)) for k in ("dependencies", "devDependencies")):
                for place in above:
                    found = _read(repo / place / "node_modules" / name / "package.json")
                    version = found.get("version")
                    if isinstance(version, str) and _VERSION.fullmatch(version):
                        return name, version
    raise NotDone("runner", "no vitest or jest")


def _read(path: Path) -> dict[str, object]:
    """The JSON object of a file that the agent could change, or {}."""
    try:
        # `is_file`: a pipe would block
        return _dict(json.loads(path.read_text("utf-8")) if path.is_file() else None)
    except (OSError, ValueError, RecursionError):
        return {}


def _dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}
