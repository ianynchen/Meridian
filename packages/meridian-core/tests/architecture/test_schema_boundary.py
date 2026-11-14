"""DEC-0004 rule 1: one database, three schemas, and no statement spanning two.

Binnacle owns its schema, Portolan owns its schema, Meridian owns its own and
joins the modules through their clients. A single SQL statement naming two of
the three would be the shared-transaction coupling DEC-0004 forbids, and it
would make a module's schema Meridian's to migrate.

Scope of the scan: `.sql` files whole, plus Python string literals that look
like SQL. The Node tier is excluded by construction, not by omission — DEC-0009
rule 2 forbids it any data access, which the dependency audit in
`test_package_dependencies.py` checks.

Currently vacuous: no schema and no SQL exist yet (`meridian-store` ships its
yoyo set later).
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]

#: This file is excluded from its own scan: the detector self-tests below carry
#: deliberate two-schema statements as fixtures, and a scanner that flagged its
#: own fixtures would force the self-tests out and the audit back to being
#: unverifiable.
SELF = Path(__file__).resolve()

SCHEMAS = ("meridian", "binnacle", "portolan")

#: A schema-qualified reference: the schema name, a dot, then an identifier.
SCHEMA_QUALIFIED = re.compile(
    r"\b(" + "|".join(SCHEMAS) + r")\.(?P<object>[a-z_][a-z0-9_]*)\b",
    re.IGNORECASE,
)

#: Keywords that mark a text unit as SQL rather than prose or a dotted module
#: path. Without this, `meridian.application` in any Python string would read as
#: a table reference.
SQL_MARKER = re.compile(
    r"\b(select|insert\s+into|update|delete\s+from|create\s+table|create\s+schema"
    r"|alter\s+table|drop\s+table|join)\b",
    re.IGNORECASE,
)


def _sql_text_units() -> Iterator[tuple[Path, str]]:
    """Every chunk of text in the repository that could be a SQL statement."""
    for path in sorted(REPO_ROOT.glob("**/*.sql")):
        if ".venv" in path.parts or "node_modules" in path.parts:
            continue
        yield path, path.read_text(encoding="utf-8")
    members = (
        package
        for group in ("packages", "apps")
        for package in sorted((REPO_ROOT / group).iterdir())
    )
    for package in members:
        for path in sorted(package.glob("**/*.py")):
            if "node_modules" in path.parts or path.resolve() == SELF:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    yield path, node.value


def test_no_sql_statement_references_two_schemas() -> None:
    offenders: list[str] = []
    for path, text in _sql_text_units():
        if not SQL_MARKER.search(text):
            continue
        referenced = {match.group(1).lower() for match in SCHEMA_QUALIFIED.finditer(text)}
        if len(referenced) > 1:
            offenders.append(f"{path.relative_to(REPO_ROOT)}: {sorted(referenced)}")
    assert not offenders, (
        f"SQL may reference at most one of the three schemas (DEC-0004 rule 1); found: {offenders}"
    )


def _schemas_referenced(text: str) -> set[str]:
    if not SQL_MARKER.search(text):
        return set()
    return {match.group(1).lower() for match in SCHEMA_QUALIFIED.finditer(text)}


def test_the_detector_catches_a_statement_spanning_two_schemas() -> None:
    """Without this, the audit above could pass because the detector is broken
    rather than because no such statement exists."""
    straddling = "SELECT d.id FROM meridian.document d JOIN binnacle.decision b ON true"
    assert _schemas_referenced(straddling) == {"meridian", "binnacle"}


def test_the_detector_allows_one_schema_and_ignores_module_paths() -> None:
    assert _schemas_referenced("SELECT id FROM meridian.document") == {"meridian"}
    assert _schemas_referenced("from meridian.application import identity") == set()


def test_the_scan_actually_reaches_this_repository_s_sources() -> None:
    """Guards against the audit passing because the glob found nothing."""
    assert any(True for _ in _sql_text_units()), f"no scannable text under {REPO_ROOT}"
