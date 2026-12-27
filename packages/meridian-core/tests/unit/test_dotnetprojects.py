"""The C# projects and solutions of a clone (MERIDIAN-275)."""

import asyncio
import os
from pathlib import Path, PurePosixPath

import pytest

from meridian.application.development.dotnetprojects import project_of, projects_of, solution_of

SLNX = (
    '<Solution><Folder Name="/src/"><Project Path="src/Shop/Shop.csproj" /></Folder>'
    '<Project Path="tests/Shop.Tests/Shop.Tests.csproj" /></Solution>\n'
)
SLN = (
    "\ufeff\r\nMicrosoft Visual Studio Solution File, Format Version 12.00\r\n"
    'Project("{FAE04EC0}") = "Shop", "src\\Shop\\Shop.csproj", "{1}"\r\nEndProject\r\n'
    'Project("{FAE04EC0}") = "Shop.Tests", "tests\\Shop.Tests\\Shop.Tests.csproj", "{2}"\r\n'
)
SHOP = PurePosixPath("src/Shop/Shop.csproj")
TESTS = PurePosixPath("tests/Shop.Tests/Shop.Tests.csproj")


def make(root: Path, files: dict[str, str]) -> Path:
    for name, text in ({str(SHOP): "", str(TESTS): ""} | files).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


@pytest.mark.parametrize(
    ("path", "project"),
    [
        ("src/Shop/Price.cs", SHOP),
        ("src/Shop/Orders/Order.cs", SHOP),
        ("shared/Money.cs", None),
        ("Program.cs", None),
    ],
)
def test_the_project_of_a_file(tmp_path: Path, path: str, project: PurePosixPath | None) -> None:
    assert project_of(make(tmp_path, {}), path) == project


@pytest.mark.parametrize(
    ("files", "solution"),
    [
        ({"Shop.slnx": SLNX}, "Shop.slnx"),
        ({"Shop.sln": SLN}, "Shop.sln"),
        # the nearest one; another place of the same solution
        ({"All.slnx": SLNX, "src/Src.slnx": SLNX.replace("src/", "")}, "src/Src.slnx"),
        ({"build/Shop.slnx": SLNX}, None),  # not above it
        ({"Other.slnx": SLNX.replace("Shop/", "Web/")}, None),
        ({"Other.slnx": SLNX.replace("src/Shop/Shop", "src/Shop/EShop"), "Z.sln": SLN}, "Z.sln"),
        ({"Shop.slnf": SLNX}, None),
        ({}, None),
    ],
)
def test_the_solution_of_a_project(
    tmp_path: Path, files: dict[str, str], solution: str | None
) -> None:
    found = solution_of(make(tmp_path, files), SHOP)
    assert found == (PurePosixPath(solution) if solution else None)


def test_the_projects_of_a_solution_or_of_the_clone(tmp_path: Path) -> None:
    above = SLNX.replace("src/", "../src/").replace("tests/", "../tests/")
    repo = make(tmp_path, {"A.sln": SLN, "build/B.slnx": above, "old/Old.csproj": ""})
    assert projects_of(repo, PurePosixPath("A.sln")) == [SHOP, TESTS]
    assert projects_of(repo, PurePosixPath("build/B.slnx")) == [SHOP, TESTS]
    assert projects_of(repo, None) == [PurePosixPath("old/Old.csproj"), SHOP, TESTS]


async def test_a_pipe_in_place_of_a_solution_does_not_block(tmp_path: Path) -> None:
    repo = make(tmp_path, {})
    os.mkfifo(repo / "Shop.slnx")
    assert await asyncio.wait_for(asyncio.to_thread(solution_of, repo, SHOP), 5) is None
