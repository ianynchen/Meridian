"""The FastAPI application factory."""

import logging
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from importlib.metadata import version
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from meridian.adapters.api.decisions import decisions_router
from meridian.adapters.api.development import development_router
from meridian.adapters.api.documents import AppDeps, documents_router, install_error_handlers
from meridian.adapters.api.domains import domains_router
from meridian.adapters.api.projects import projects_router
from meridian.adapters.api.prompts import prompts_router
from meridian.adapters.api.review_quality import review_quality_router
from meridian.adapters.api.settings import (
    SettingsConflict,
    SettingsRefused,
    settings_router,
)
from meridian.adapters.api.systems import systems_router
from meridian.adapters.api.telemetry import telemetry_router
from meridian.adapters.api.tickets import tickets_router
from meridian.application.development.service import DevelopmentRefused
from meridian.application.ports import ScanActive
from meridian.application.projects.service import ProjectRefused
from meridian.application.request_cache import request_cache
from meridian.application.systems.service import ScanRefused
from meridian.application.tickets.service import TicketsRefused


class Health(BaseModel):
    """Liveness of this process.

    A pydantic model rather than a bare dict so the response appears in the
    OpenAPI document: ARCHITECTURE §6's cross-language rule is that TypeScript
    request and response types are *generated* from that document, never
    mirrored by hand, and a response absent from the schema cannot be generated.
    """

    status: Literal["ok"]


_log = logging.getLogger(__name__)


def _no_span(scope: MutableMapping[str, Any]) -> bool:
    """A preflight, and the portal's own telemetry relay, are not work of the system."""
    path = scope.get("path", "")
    return (
        scope.get("method") == "OPTIONS" or path == "/telemetry" or path.startswith("/telemetry/")
    )


def make_app(deps: AppDeps | None = None, allowed_hosts: Sequence[str] = ("*",)) -> FastAPI:
    """Build Meridian's HTTP application.

    Returns a fresh `FastAPI` instance on every call; nothing is cached, so
    tests and a future multi-tenant host cannot contaminate one another.

    Without `deps` the app serves only `GET /health`. With them it also serves the
    slice-1 REST surface and allows the portal's origin (CORS). The MCP surface and the
    mounted `binnacle-router` are added as the application layer they adapt is written.
    `allowed_hosts` are the Host headers the app answers; `serve` gives the loopback names
    when it binds to 127.0.0.1, so a page that rebinds its domain to it gets a 400.
    """
    app = FastAPI(
        title="Meridian",
        version=version("meridian-api"),
        # one span for each request, from FastAPI itself; the operations below it are not wanted
        telemetry={"operation_spans": False, "exclude": _no_span},
    )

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
        # Inside the CORS middleware, so the browser can read a 500; Starlette's own 500
        # is made outside it and reaches the page as "Failed to fetch".
        @app.middleware("http")
        async def _unexpected(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            try:
                return await call_next(request)
            except Exception:  # noqa: BLE001 -- every unexpected error, logged here
                _log.exception("%s %s failed", request.method, request.url.path)
                return JSONResponse(
                    {"detail": "The API failed; see its log (scripts/service.sh logs api)."},
                    status_code=500,
                )

        app.add_middleware(
            CORSMiddleware,
            allow_origins=[deps.portal_origin],
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["content-type", "traceparent"],
        )
        install_error_handlers(app)

        @app.exception_handler(SettingsConflict)
        async def _settings_conflict(_: Request, exc: SettingsConflict) -> Response:
            return JSONResponse(
                {"detail": "meridian.toml changed since you opened the page"}, status_code=409
            )

        @app.exception_handler(SettingsRefused)
        async def _settings_refused(_: Request, exc: SettingsRefused) -> Response:
            return JSONResponse({"detail": str(exc)}, status_code=400)

        # Before the documents router: its `/decisions/{decision_id}/...` must not take these
        app.include_router(
            decisions_router(
                deps.waiting,
                deps.promoter,
                deps.catalog,
                deps.operator,
                deps.promoted,
                deps.pages,
                deps.rescope,
                deps.reviser,
                deps.recorder,
                deps.discarder,
                deps.pin_pass,
                deps.deferrals,
                deps.development,
            )
        )
        app.include_router(documents_router(deps))

        # ScanActive is a ValueError: the handler of the nearest class wins, so it is a 409
        @app.exception_handler(ScanActive)
        @app.exception_handler(ScanRefused)
        @app.exception_handler(DevelopmentRefused)
        @app.exception_handler(TicketsRefused)
        @app.exception_handler(ProjectRefused)
        async def _conflict(_: Request, exc: Exception) -> Response:
            return JSONResponse({"detail": str(exc)}, status_code=409)

        app.include_router(settings_router(deps.settings))
        app.include_router(domains_router(deps.domains, deps.operator))
        app.include_router(systems_router(deps.systems, deps.service, deps.projects))
        app.include_router(tickets_router(deps.tickets))
        app.include_router(development_router(deps.development, deps.operator, deps.projects))
        app.include_router(review_quality_router(deps.review_quality, deps.operator))
        app.include_router(prompts_router(deps.improvements, deps.prompt_versions, deps.operator))
        app.include_router(telemetry_router(deps.portal_telemetry))
        app.include_router(projects_router(deps.projects, deps.operator))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    # Added last, so it is the outermost: an error closes the cache too.
    @app.middleware("http")
    async def _cache_reads(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """A `GET` reads the same thing once; any other request has no cache (MERIDIAN-128)."""
        if request.method != "GET":
            return await call_next(request)
        with request_cache():
            return await call_next(request)

    return app
