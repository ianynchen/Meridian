"""Sends the OTLP/JSON batches of the portal to the system address, with the key of `serve`.

The client is its own and is not instrumented: a traced client would make a root span for each
batch. A log line has the host of the address and the kind of the error, never a key or a batch.
"""

import logging
from collections.abc import Mapping

import httpx
from opentelemetry.util.re import parse_env_headers

from meridian.adapters.api.telemetry import Signal

logger = logging.getLogger(__name__)

_TIME_LIMIT_SECONDS = 10.0


class PortalRelay:
    """Implements `PortalTelemetry`."""

    def __init__(
        self, endpoint: str, headers: Mapping[str, str], client: httpx.AsyncClient
    ) -> None:
        self.endpoint = endpoint
        self.headers = headers
        self._client = client

    async def send(self, signal: Signal, batch: bytes) -> int:
        # the path as the OTLP HTTP exporter joins it
        url = httpx.URL(f"{self.endpoint.removesuffix('/')}/v1/{signal}")
        try:
            answer = await self._client.post(
                url,
                content=batch,
                headers={**self.headers, "content-type": "application/json"},
                follow_redirects=False,
            )
        except httpx.HTTPError as error:
            logger.warning(
                "The system address %s took no batch: %s", url.host, type(error).__name__
            )
            return 502
        if answer.is_redirect:
            logger.warning("The system address %s answered a batch with a redirect", url.host)
            return 502
        return answer.status_code

    async def aclose(self) -> None:
        await self._client.aclose()


def portal_relay(env: Mapping[str, str]) -> PortalRelay | None:
    """The relay for the system address of `env`, or None without one. The one place that reads
    the address and the headers: Tradewind's setup removes them from the environment."""
    endpoint = env.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return None
    # liberal, as the OTLP HTTP exporter reads them, so the portal's data has the server's headers
    headers = parse_env_headers(env.get("OTEL_EXPORTER_OTLP_HEADERS", ""), liberal=True)
    return PortalRelay(endpoint, headers, httpx.AsyncClient(timeout=_TIME_LIMIT_SECONDS))
