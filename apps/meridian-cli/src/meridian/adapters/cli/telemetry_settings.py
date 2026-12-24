"""Where the traces and the logs go, from the environment (MERIDIAN-247). The names of the variables
are the standard ones of OpenTelemetry and LangFuse. An error names the variable, never its value."""

import base64
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import SplitResult, unquote, urlsplit

_HEADER_NAME = re.compile(r"[\w.-]+", re.ASCII)


@dataclass(frozen=True)
class Address:
    name: Literal["system traces", "agent traces", "logs"]
    #: Can hold a password or a key; `place` is the form for a person.
    url: str = field(repr=False)
    headers: Mapping[str, str] = field(repr=False)
    text: bool
    agents_only: bool

    @property
    def place(self) -> str:
        """The address with no user name, password or query."""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


@dataclass(frozen=True)
class TelemetrySettings:
    #: Of the traces.
    addresses: tuple[Address, ...]
    logs: Address | None

    @property
    def text(self) -> bool:
        """Some address gets text, so Tradewind must put it on its spans."""
        return any(address.text for address in self.addresses)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TelemetrySettings":
        """`ValueError`: a wrong setting."""
        values = {name: value.strip() for name, value in env.items()}
        system, agents = _otel(values, "system traces", "/v1/traces"), _agents(values)
        logs = None
        if values.get("OTEL_LOGS_EXPORTER") == "otlp":
            logs = _otel(values, "logs", "/v1/logs")
            if logs is None:
                raise ValueError("OTEL_LOGS_EXPORTER=otlp needs OTEL_EXPORTER_OTLP_ENDPOINT")
        return cls(tuple(a for a in (system, agents) if a is not None), logs)


def _otel(
    env: Mapping[str, str], name: Literal["system traces", "logs"], path: str
) -> Address | None:
    if not env.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    return Address(
        name=name,
        url=_url(env, "OTEL_EXPORTER_OTLP_ENDPOINT", path).geturl(),
        headers=_headers(env, "OTEL_EXPORTER_OTLP_HEADERS"),
        text=env.get("MERIDIAN_OTEL_TEXT") == "1",
        agents_only=False,
    )


def _agents(env: Mapping[str, str]) -> Address | None:
    if not env.get("LANGFUSE_BASE_URL"):
        return None
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        if not env.get(name):
            raise ValueError(f"LANGFUSE_BASE_URL needs {name}")
    url = _url(env, "LANGFUSE_BASE_URL", "/api/public/otel/v1/traces")
    if "@" in url.netloc:  # it would replace the authorization by the two keys
        raise ValueError("LANGFUSE_BASE_URL must have no user name and no password")
    keys = f"{env['LANGFUSE_PUBLIC_KEY']}:{env['LANGFUSE_SECRET_KEY']}"
    return Address(
        name="agent traces",
        url=url.geturl(),
        headers={
            "Authorization": "Basic " + base64.b64encode(keys.encode()).decode(),
            # without it LangFuse shows the data up to 10 minutes late
            "x-langfuse-ingestion-version": "4",
        },
        text=env.get("MERIDIAN_LANGFUSE_TEXT") == "1",
        agents_only=True,
    )


def _url(env: Mapping[str, str], name: str, path: str) -> SplitResult:
    """The address in the variable `name`, with `path` after its own path."""
    try:
        parts = urlsplit(env[name])
        valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
    except ValueError:  # its message can quote the address
        valid = False
    if not valid:
        raise ValueError(f"{name} is not an http or https address")
    return parts._replace(path=parts.path.rstrip("/") + path)


def _headers(env: Mapping[str, str], name: str) -> dict[str, str]:
    """`name=value,name=value`, each part URL-encoded or not. The parser of OpenTelemetry writes
    a wrong header, so perhaps a key, to the log."""
    headers: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in env.get(name, "").split(","))):
        key, equals, value = item.partition("=")
        if not equals or not _HEADER_NAME.fullmatch(key.strip()):
            raise ValueError(f"{name} is not a list of name=value")
        headers[key.strip()] = unquote(value.strip())
    return headers
