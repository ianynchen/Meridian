"""What the exports of traces and of logs have in common: one address, reached with an exporter of
the OpenTelemetry SDK."""

import logging
import os
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import requests
from opentelemetry.sdk.resources import Resource

from meridian.adapters.cli.telemetry_settings import Address


def service() -> Resource:
    return Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME") or "meridian"})


class _Errors(threading.local, logging.Filter):
    """Lets no line of the OTLP exporter through: they name no address, come also for a retry, and
    can hold a key of the URL. It keeps the type of the last error of the thread, which the
    exporter gives nowhere else. Each address has its own thread."""

    last: str | None = None

    def filter(self, record: logging.LogRecord) -> bool:
        for value in record.args or ():
            if isinstance(value, Exception):
                self.last = type(value).__name__
        return False


_errors = _Errors()


class OtlpSender:
    def __init__(self, address: Address, exporter: Callable[..., Any]) -> None:
        """`exporter`: the class of the SDK, for spans or for logs."""
        filters = logging.getLogger(exporter.__module__).filters
        if _errors not in filters:
            filters.insert(0, _errors)  # before the SDK's own, which drops a repeated error
        self._status: int | None = None
        session = requests.Session()
        session.hooks["response"].append(self._answered)
        with _own_variables(address):
            self._otlp = exporter(endpoint=address.url, headers=address.headers, session=session)

    def _answered(self, response: requests.Response, **_: Any) -> None:
        self._status = response.status_code

    def send(self, batch: Sequence[object]) -> str | None:
        """Why the batch was not sent; None: it was."""
        self._status = None
        _errors.last = None
        self._otlp.export(batch)
        # not the exporter's own result: for it a redirect, which it does not follow, is a success
        if self._status is not None and 200 <= self._status < 300:
            return None
        return f"HTTP {self._status}" if self._status else _errors.last or "no answer"

    def shutdown(self) -> None:
        self._otlp.shutdown()


@contextmanager
def _own_variables(address: Address) -> Iterator[None]:
    """The exporter also reads the `OTEL_EXPORTER_OTLP_*` variables: certificates, time limit,
    headers. They belong to the OTEL address only. Its headers are in the `Address`, and the
    exporter would write a wrong one to the log."""
    hidden = {
        name: os.environ.pop(name)
        for name in list(os.environ)
        if name.startswith("OTEL_EXPORTER_OTLP_")
        and (address.agents_only or name.endswith("HEADERS"))
    }
    try:
        yield
    finally:
        os.environ.update(hidden)
