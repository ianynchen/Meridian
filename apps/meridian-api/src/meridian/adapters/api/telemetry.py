"""The portal's telemetry: the page asks whether it is on, and posts its OTLP/JSON batches here.
The API passes them to the system address, so the browser never holds the key.

Transport only: `PortalTelemetry` owns the address, the headers and the call.
"""

import json
from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

type Signal = Literal["traces", "logs"]

#: A batch of the browser SDK is some KB; more is not one.
MAX_BATCH_BYTES = 1024 * 1024
#: The list that an OTLP/JSON batch of each signal must have.
_LIST = {"traces": "resourceSpans", "logs": "resourceLogs"}


class PortalTelemetry(Protocol):
    async def send(self, signal: Signal, batch: bytes) -> int:
        """The status of the collector; 502 when it cannot be reached."""


class TelemetryOut(BaseModel):
    on: bool


async def _read(chunks: AsyncIterator[bytes]) -> bytes:
    """The body, or 413 as soon as it passes the limit (a client may send no content-length)."""
    body = bytearray()
    async for chunk in chunks:
        body += chunk
        if len(body) > MAX_BATCH_BYTES:
            raise HTTPException(413, "The batch is too large")
    return bytes(body)


def _check(signal: Signal, body: bytes) -> None:
    try:
        parsed: Any = json.loads(body)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict) or not isinstance(parsed.get(_LIST[signal]), list):
        raise HTTPException(
            400, f"The batch is not an OTLP/JSON object with a {_LIST[signal]} list"
        )


def telemetry_router(portal: PortalTelemetry | None) -> APIRouter:
    router = APIRouter(prefix="/telemetry", tags=["telemetry"])

    @router.get("", summary="Whether the portal sends its telemetry through this API")
    async def get_telemetry() -> TelemetryOut:
        return TelemetryOut(on=portal is not None)

    async def relay(signal: Signal, request: Request) -> Response:
        if portal is None:
            raise HTTPException(404, "Telemetry is off")
        # application/json forces a preflight, so the CORS rules keep other pages out
        if request.headers.get("content-type", "").partition(";")[0].strip() != "application/json":
            raise HTTPException(415, "The batch must be application/json")
        body = await _read(request.stream())
        _check(signal, body)
        return Response(status_code=await portal.send(signal, body))

    @router.post("/v1/traces", summary="Pass a batch of the portal's spans on")
    async def post_traces(request: Request) -> Response:
        return await relay("traces", request)

    @router.post("/v1/logs", summary="Pass a batch of the portal's log lines on")
    async def post_logs(request: Request) -> Response:
        return await relay("logs", request)

    return router
