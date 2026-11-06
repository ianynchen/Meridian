"""DEC-0004 rule 2: the embedded modules are reached through their client only.

Binnacle and Portolan run inside this process, which makes their internals
importable and therefore tempting. Reaching past the published client surface
would couple Meridian to a module's private shape and let it bypass the
module's own authority checks — the checks §5.7 relies on to make an agent
unable to ratify.

Why this is a test and not an import-linter contract: import-linter rejects a
submodule of an *external* package as a forbidden module, so the rule needs
`binnacle_core` on the graph as a root package, which needs it installed.
Neither module is a declared dependency yet. The contract moves into
`pyproject.toml` the day one becomes one; until then the rule is checked here,
over imports, which is exactly what it is about.

Currently vacuous against the repository (nothing imports either module), but
the detector itself is exercised below against synthetic sources.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]

FORBIDDEN_MODULES = ("binnacle_core.adapters", "portolan_core.adapters")


def _python_sources() -> list[Path]:
    return sorted(
        path
        for package in (REPO_ROOT / "packages").iterdir()
        for subtree in ("src", "tests")
        for path in package.glob(f"{subtree}/**/*.py")
    )


def _forbidden_imports(source: str) -> list[str]:
    """Every forbidden module name `source` imports, directly or as a parent."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        imported: list[str] = []
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported = [node.module]
        for name in imported:
            found.extend(
                forbidden
                for forbidden in FORBIDDEN_MODULES
                if name == forbidden or name.startswith(f"{forbidden}.")
            )
    return found


def test_nothing_imports_an_embedded_module_s_internals() -> None:
    offenders = {
        str(path.relative_to(REPO_ROOT)): found
        for path in _python_sources()
        if (found := _forbidden_imports(path.read_text(encoding="utf-8")))
    }
    assert not offenders, (
        "the embedded modules are reached through their client surface only "
        f"(DEC-0004 rule 2); found: {offenders}"
    )


def test_the_detector_catches_both_import_forms() -> None:
    """Without this, the audit above could pass because the detector is broken
    rather than because the repository is clean."""
    assert _forbidden_imports("import binnacle_core.adapters.postgres_store")
    assert _forbidden_imports("from portolan_core.adapters import something")
    assert _forbidden_imports("from binnacle_core.adapters.postgres_store import Store")


def test_the_detector_leaves_the_published_client_surface_alone() -> None:
    """Importing the module itself is the sanctioned path, not a violation."""
    assert not _forbidden_imports("from binnacle_core import Binnacle")
    assert not _forbidden_imports("import portolan_core")


def test_the_walk_actually_reaches_this_repository_s_sources() -> None:
    assert _python_sources(), f"no Python sources found under {REPO_ROOT / 'packages'}"
