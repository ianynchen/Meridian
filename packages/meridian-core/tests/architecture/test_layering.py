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
