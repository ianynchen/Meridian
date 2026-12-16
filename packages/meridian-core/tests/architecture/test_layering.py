"""ARCHITECTURE §3's import-linter contracts, run as a test.

The contracts themselves live in `packages/meridian-core/pyproject.toml`; this
test exists so a contract break fails `pytest` and not only the separate
`lint-imports` step of `scripts/check.sh` (GUIDELINES §10: architecture tests
run in CI alongside unit tests).
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]
CONFIG = "packages/meridian-core/pyproject.toml"


def test_import_linter_contracts_pass() -> None:
    result = subprocess.run(
        ["uv", "run", "lint-imports", "--config", CONFIG],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def no_init(root: Path) -> list[str]:
    """The directories of `root` that hold Python files but no `__init__.py`: import-linter
    does not see such a package, so no contract holds for it."""
    homes = {path.parent for path in root.rglob("*.py")}
    return sorted(str(d.relative_to(root)) for d in homes if not (d / "__init__.py").exists())


def test_import_linter_sees_every_application_package() -> None:
    assert no_init(REPO_ROOT / "packages/meridian-core/src/meridian/application") == []


def test_the_check_reports_a_package_without_init(tmp_path: Path) -> None:
    for name in ("__init__.py", "seen/__init__.py", "seen/a.py", "unseen/a.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    assert no_init(tmp_path) == ["unseen"]
