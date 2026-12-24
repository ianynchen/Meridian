"""Meridian uses the OpenTelemetry API only; Tradewind sets up the SDK, the exporters and LangFuse."""

import ast
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[4]
_SOURCES = ("packages/meridian-core/src", "apps/meridian-api/src", "apps/meridian-cli/src")
_FORBIDDEN = ("opentelemetry.sdk", "opentelemetry.exporter", "langfuse")


def forbidden_imports(source: str) -> list[str]:
    """The imported names of `source` that reach the SDK, an exporter or LangFuse."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # `from opentelemetry import sdk` imports the module `opentelemetry.sdk`
            names += [f"{node.module}.{alias.name}" for alias in node.names]
    return [name for name in names if name.startswith(_FORBIDDEN)]


@pytest.mark.parametrize(
    "source",
    [
        "import opentelemetry.sdk.trace",
        "from opentelemetry.sdk import trace",
        "from opentelemetry import sdk",
        "from opentelemetry import exporter",
        "from opentelemetry.exporter.otlp.proto.http import trace_exporter",
        "from langfuse import Langfuse",
    ],
)
def test_the_check_finds_every_form_of_an_sdk_import(source: str) -> None:
    assert forbidden_imports(source) != []


def test_the_check_lets_the_api_through() -> None:
    assert (
        forbidden_imports("from opentelemetry import trace\nfrom opentelemetry.trace import Span")
        == []
    )


def test_no_module_imports_the_opentelemetry_sdk_or_an_exporter() -> None:
    # import-linter sees an external package by its root only, so it cannot state this.
    for folder in _SOURCES:
        paths = list((_ROOT / folder).rglob("*.py"))
        assert paths, folder
        found = {
            path.name: names for path in paths if (names := forbidden_imports(path.read_text()))
        }
        assert found == {}
