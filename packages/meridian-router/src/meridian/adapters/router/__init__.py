"""Meridian's HTTP adapter: the FastAPI app (ARCHITECTURE §6).

Exposes `make_app`, the application factory. A factory rather than a module
level `app` because the app is built around injected collaborators — the
psycopg pool Meridian owns (DEC-0004 rule 4), the embedded modules, and the
`get_actor` resolver handed to `binnacle-router` (§5.7) — none of which a
module-level singleton can receive.
"""

from importlib.metadata import version

from meridian.adapters.router.app import make_app

__all__ = ["make_app"]

# Read from the installed distribution rather than restated here, so
# pyproject.toml stays the single place a version is declared.
__version__ = version("meridian-router")
