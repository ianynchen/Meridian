"""The FastAPI application factory."""

from importlib.metadata import version
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class Health(BaseModel):
    """Liveness of this process.

    A pydantic model rather than a bare dict so the response appears in the
    OpenAPI document: ARCHITECTURE §6's cross-language rule is that TypeScript
    request and response types are *generated* from that document, never
    mirrored by hand, and a response absent from the schema cannot be generated.
    """

    status: Literal["ok"]


def make_app() -> FastAPI:
    """Build Meridian's HTTP application.

    Returns a fresh `FastAPI` instance on every call; nothing is cached, so
    tests and a future multi-tenant host cannot contaminate one another.

    The scaffold's app serves only `GET /health`. The REST surface, the MCP
    surface and the mounted `binnacle-router` are added as the application
    layer they adapt is written.
    """
    app = FastAPI(title="Meridian", version=version("meridian-router"))

    @app.get("/health", summary="Liveness check")
    async def health() -> Health:
        """Report that the process is up.

        Deliberately shallow: it reaches no database and no embedded module, so
        it answers "is this process serving?" and nothing more. A readiness
        check that speaks for the pool and the modules is a separate endpoint,
        added when there is a pool to speak for.
        """
        return Health(status="ok")

    return app
