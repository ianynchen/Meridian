"""The C# projects of a clone for the planted bugs (MERIDIAN-275): the project of a file, and the
solution above it."""

import posixpath
import re
from pathlib import Path, PurePosixPath

#: In a `.slnx` and in a `.sln`.
_NAMED = re.compile(r'"([^"]+\.csproj)"')


def project_of(repo: Path, path: str) -> PurePosixPath | None:
    """The project file in the nearest folder above a file."""
    for folder in PurePosixPath(path).parents:
        if found := sorted((repo / folder).glob("*.csproj")):
            return folder / found[0].name
    return None


def solution_of(repo: Path, project: PurePosixPath) -> PurePosixPath | None:
    """The nearest solution above a project that names it."""
    for folder in project.parents:
        for file in sorted((repo / folder).glob("*.sln*")):
            solution = folder / file.name
            if file.suffix in (".sln", ".slnx") and project in projects_of(repo, solution):
                return solution
    return None


def projects_of(repo: Path, solution: PurePosixPath | None) -> list[PurePosixPath]:
    """The projects that a solution names, or all of the clone."""
    if solution is None:
        return sorted(PurePosixPath(p.relative_to(repo)) for p in repo.rglob("*.csproj"))
    file = repo / solution
    # `is_file`: a pipe would block
    text = file.read_text("utf-8", "replace") if file.is_file() else ""
    return [
        PurePosixPath(posixpath.normpath(solution.parent / name.replace("\\", "/")))
        for name in _NAMED.findall(text)
    ]
