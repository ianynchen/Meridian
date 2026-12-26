"""Only the learner knows GEPA (MERIDIAN-259): another optimizer changes one file."""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]
LEARNER = "packages/meridian-core/src/meridian/application/improvement/learner.py"


def imports_gepa(source: str) -> bool:
    nodes = list(ast.walk(ast.parse(source)))
    names = [alias.name for n in nodes if isinstance(n, ast.Import) for alias in n.names]
    names += [n.module or "" for n in nodes if isinstance(n, ast.ImportFrom)]
    return any(name.split(".")[0] == "gepa" for name in names)


def test_the_check_finds_each_form_of_the_import() -> None:
    for source in ("import gepa", "import gepa.utils as u", "def f():\n  from gepa.api import x"):
        assert imports_gepa(source), source
    assert not imports_gepa("import gepard\nfrom meridian import gepa_notes")


def test_only_the_learner_imports_gepa() -> None:
    folders = ("packages/*/src", "packages/*/evals", "apps/*/src", "scripts")
    paths = [path for folder in folders for path in REPO_ROOT.glob(f"{folder}/**/*.py")]
    found = [str(p.relative_to(REPO_ROOT)) for p in paths if imports_gepa(p.read_text("utf-8"))]
    assert found == [LEARNER]
