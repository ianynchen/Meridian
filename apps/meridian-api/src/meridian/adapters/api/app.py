"""The FastAPI application factory."""

from importlib.metadata import version
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from meridian.adapters.api.documents import AppDeps, documents_router, install_error_handlers


class Health(BaseModel):
    """Liveness of this process.

    A pydantic model rather than a bare dict so the response appears in the
    OpenAPI document: ARCHITECTURE §6's cross-language rule is that TypeScript
    request and response types are *generated* from that document, never
    mirrored by hand, and a response absent from the schema cannot be generated.
    """

    status: Literal["ok"]


def make_app(deps: AppDeps | None = None) -> FastAPI:
    """Build Meridian's HTTP application.

    Returns a fresh `FastAPI` instance on every call; nothing is cached, so
    tests and a future multi-tenant host cannot contaminate one another.

    Without `deps` the app serves only `GET /health`. With them it also serves the
    slice-1 REST surface and allows the portal's origin (CORS). The MCP surface and the
    mounted `binnacle-router` are added as the application layer they adapt is written.
    """
    app = FastAPI(title="Meridian", version=version("meridian-api"))

    @app.get("/health", summary="Liveness check")
    async def health() -> Health:
        """Report that the process is up.

        Deliberately shallow: it reaches no database and no embedded module, so
        it answers "is this process serving?" and nothing more. A readiness
        check that speaks for the pool and the modules is a separate endpoint,
        added when there is a pool to speak for.
        """
        return Health(status="ok")

    if deps is not None:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[deps.portal_origin],
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["content-type"],
        )
        install_error_handlers(app)
        app.include_router(documents_router(deps))

    return app
