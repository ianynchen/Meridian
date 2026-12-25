"""Sends the OTLP/JSON batches of the portal to the system address, with the key of `serve`.

The client is its own and is not instrumented: a traced client would make a root span for each
batch. A log line has the host of the address and the error or the status, never a key or a batch.
"""

import logging
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx
from opentelemetry.util.re import parse_env_headers

from meridian.adapters.api.telemetry import Signal

logger = logging.getLogger(__name__)

_TIME_LIMIT_SECONDS = 3.0  # the stop of `serve` waits for a batch in flight


class PortalRelay:
    """Implements `PortalTelemetry`."""

    def __init__(
        self, endpoint: str, headers: Mapping[str, str], client: httpx.AsyncClient
    ) -> None:
        self.endpoint = endpoint
        self.headers = headers
        self._client = client

    async def send(self, signal: Signal, batch: bytes) -> int:
        try:
            answer = await self._client.post(
                # the path as the OTLP HTTP exporter joins it
                f"{self.endpoint.removesuffix('/')}/v1/{signal}",
                content=batch,
                headers={**self.headers, "content-type": "application/json"},
                follow_redirects=False,
            )
        # an address or a header value that httpx cannot use gives the last two
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
            return self._lost(type(error).__name__, 502)
        if answer.is_redirect:
            return self._lost("a redirect", 502)
        if answer.status_code >= 400:
            return self._lost(f"status {answer.status_code}", answer.status_code)
        return answer.status_code

    def _lost(self, why: str, status: int) -> int:
        logger.warning("The system address %s took no batch: %s", _host(self.endpoint), why)
        return status

    async def aclose(self) -> None:
        await self._client.aclose()


def _host(endpoint: str) -> str:
    """The host for a log line, also of an address with a wrong port."""
    try:
        return urlsplit(endpoint).hostname or "(not readable)"
    except ValueError:
        return "(not readable)"


def portal_relay(env: Mapping[str, str]) -> PortalRelay | None:
    """The relay for the system address of `env`, or None without one. The one place that reads
    the address and the headers: Tradewind's setup removes them from the environment."""
    endpoint = env.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return None
    # liberal, as the OTLP HTTP exporter reads them, so the portal's data has the server's headers
    headers = parse_env_headers(env.get("OTEL_EXPORTER_OTLP_HEADERS", ""), liberal=True)
    return PortalRelay(endpoint, headers, httpx.AsyncClient(timeout=_TIME_LIMIT_SECONDS))
