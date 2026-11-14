"""The TypeScript dependency audits of DEC-0009 rule 2 and DEC-0006.

Both rules are about what a `package.json` is *allowed to name*, because that
is where they are cheap to check and expensive to violate:

* `meridian-web` renders and routes; it holds no data access and no embedded
  module, so its only backend dependency is the generated OpenAPI client
  (DEC-0009 rule 2). A database driver in its manifest is the second backend
  NFR-1 forbids.
* `meridian-ui` is a component library consumable by a future standalone
  Binnacle or Portolan UI (DEC-0006), so the dependency runs one way only: no
  router, no app shell, and never `meridian-web`.

Currently vacuous in the sense that neither manifest names anything forbidden —
which is the point; the audit is here so the first attempt fails.
"""

import json
from pathlib import Path

REPO_ROOT = Path(__file__).parents[4]

#: Node database drivers and ORMs, by package name or scope.
DATABASE_PACKAGES = (
    "pg",
    "pgvector",
    "postgres",
    "node-postgres",
    "mysql",
    "mysql2",
    "sqlite3",
    "better-sqlite3",
    "mongodb",
    "mongoose",
    "knex",
    "kysely",
    "sequelize",
    "typeorm",
    "drizzle-orm",
    "prisma",
    "@prisma",
    "@drizzle-team",
    "@neondatabase",
    "@libsql",
    "@planetscale",
    "@vercel/postgres",
)

#: The embedded modules (DEC-0004). Neither has a published JS package; naming
#: one from Node would mean reaching a module other than through Python.
EMBEDDED_MODULE_PREFIXES = ("binnacle", "portolan", "@binnacle", "@portolan")

#: Routers and app shells. A component library that names one of these has
#: stopped being consumable by another host (DEC-0006).
ROUTER_PACKAGES = ("react-router", "react-router-dom", "wouter", "@tanstack/react-router", "@reach")
APP_SHELL_PACKAGES = ("next", "@remix-run", "@tanstack/react-start", "gatsby", "nuxt", "astro")


def _matches(name: str, needles: tuple[str, ...]) -> bool:
    """Match a dependency name against a needle exactly, or as its leading
    segment: `pg` matches `pg` and `pg-promise`, `@prisma` matches
    `@prisma/client`, and neither matches an unrelated name that merely
    contains the letters."""
    return any(
        name == needle or name.startswith((f"{needle}/", f"{needle}-")) for needle in needles
    )


def _declared_dependencies(package: str) -> dict[str, str]:
    """Every runtime, dev, peer and optional dependency `package` names.

    Dev dependencies are included deliberately: a driver in `devDependencies`
    is still a driver on the machine, and the rule is about what the tier is
    able to reach.
    """
    manifest_paths = [
        REPO_ROOT / group / package / "package.json" for group in ("packages", "apps")
    ]
    manifest = json.loads(
        next(path for path in manifest_paths if path.exists()).read_text(encoding="utf-8")
    )
    declared: dict[str, str] = {}
    for field in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        declared.update(manifest.get(field, {}))
    return declared


def _matches(name: str, needles: tuple[str, ...]) -> bool:
    bare = name.split("/")[-1] if name.startswith("@") else name
    return any(needle in name or bare == needle for needle in needles)


def test_meridian_web_declares_no_database_driver() -> None:
    offenders = [
        name for name in _declared_dependencies("meridian-web") if _matches(name, DATABASE_PACKAGES)
    ]
    assert not offenders, (
        "meridian-web performs no data access (DEC-0009 rule 2); "
        f"database packages declared: {offenders}"
    )


def test_meridian_web_declares_no_embedded_module() -> None:
    offenders = [
        name
        for name in _declared_dependencies("meridian-web")
        if _matches(name, EMBEDDED_MODULE_PREFIXES)
    ]
    assert not offenders, (
        "the embedded modules are reached through Python only (DEC-0004, "
        f"DEC-0009 rule 2); declared: {offenders}"
    )


def test_meridian_ui_declares_no_router_or_app_shell() -> None:
    declared = _declared_dependencies("meridian-ui")
    offenders = [
        name
        for name in declared
        if _matches(name, ROUTER_PACKAGES) or _matches(name, APP_SHELL_PACKAGES)
    ]
    assert not offenders, (
        f"meridian-ui is a component library, not an application (DEC-0006); declared: {offenders}"
    )


def test_meridian_ui_does_not_depend_on_meridian_web() -> None:
    assert "meridian-web" not in _declared_dependencies("meridian-ui"), (
        "the dependency between the UI library and the app shell runs one way only (DEC-0006)"
    )


def test_the_matcher_catches_the_forms_a_manifest_actually_uses() -> None:
    """Without this, every audit above could pass because the matcher is broken
    rather than because the manifests are clean."""
    assert _matches("pg", DATABASE_PACKAGES)
    assert _matches("pg-promise", DATABASE_PACKAGES)
    assert _matches("@prisma/client", DATABASE_PACKAGES)
    assert _matches("next", APP_SHELL_PACKAGES)
    assert _matches("react-router-dom", ROUTER_PACKAGES)
    assert _matches("binnacle-core", EMBEDDED_MODULE_PREFIXES)


def test_the_matcher_leaves_unrelated_names_alone() -> None:
    assert not _matches("@vitejs/plugin-react", ROUTER_PACKAGES)
    assert not _matches("react", APP_SHELL_PACKAGES)
    assert not _matches("@types/node", DATABASE_PACKAGES)


def test_both_manifests_were_actually_read() -> None:
    """Guards the audits above against passing because a manifest moved."""
    assert _declared_dependencies("meridian-web")
    assert _declared_dependencies("meridian-ui")
