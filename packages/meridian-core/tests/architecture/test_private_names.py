"""No private name crosses a package (MERIDIAN-195).

A leading underscore says that only the package of the name uses it. The unit is
`meridian.application.<package>`, `meridian.adapters.<package>`, or else the layer.
Modules of one unit may share private names.

The check is an AST walk, so an import in a function body or under `TYPE_CHECKING` counts.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]


def _unit(module: str) -> str:
    parts = module.split(".")
    return ".".join(parts[: 3 if parts[1:2] in (["application"], ["adapters"]) else 2])


def private_reports(module: str, source: str) -> list[str]:
    """One report for each private name that `module` imports from another unit, and for each
    relative import: it hides the unit, and the code has none."""
    nodes = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom)]
    return [f"{module}: relative import at line {n.lineno}" for n in nodes if n.level] + [
        f"{module}: {alias.name} from {node.module}"
        for node in nodes
        if node.module
        and not node.level
        and node.module.split(".")[0] == "meridian"
        and _unit(node.module) != _unit(module)
        for alias in node.names
        if alias.name.startswith("_") and not alias.name.endswith("__")
    ]


def test_no_private_name_crosses_a_package() -> None:
    found: list[str] = []
    for src in sorted([*REPO_ROOT.glob("packages/*/src"), *REPO_ROOT.glob("apps/*/src")]):
        for path in sorted(src.rglob("*.py")):
            module = ".".join(path.relative_to(src).with_suffix("").parts)
            found += private_reports(module.removesuffix(".__init__"), path.read_text())
    assert not found, "private names across packages:\n" + "\n".join(found)


def test_the_check_reports_a_private_import() -> None:
    module = "meridian.application.development.sandbox"
    line = "from meridian.application.systems.git import _kill\n"
    in_function = f"def f():\n    {line}"
    type_only = f"from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    {line}"
    for source in (line, in_function, type_only):
        assert private_reports(module, source) == [
            f"{module}: _kill from meridian.application.systems.git"
        ]


def test_the_check_reports_a_relative_import() -> None:
    module = "meridian.application.development.sandbox"
    assert private_reports(module, "from ..systems.git import GitError\n") == [
        f"{module}: relative import at line 1"
    ]


def test_the_check_leaves_a_package_alone() -> None:
    module = "meridian.application.assistants.runner"
    same = "from meridian.application.assistants.sessions import _Sessions\n"
    public = "from meridian.application.systems.git import GitError\n"
    assert private_reports(module, same) == []
    assert private_reports(module, public) == []
