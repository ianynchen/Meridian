"""`GET /health` is the one endpoint the scaffold ships, and the gate's proof
that the FastAPI toolchain is wired end to end.

It is also the endpoint `meridian-web`'s page calls through its generated-client
placeholder, so its presence in the OpenAPI document is part of the contract
(ARCHITECTURE §6: types are generated, never mirrored) rather than incidental.
"""

import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from meridian.adapters.api import make_app


def test_health_reports_the_process_is_serving() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_make_app_is_a_factory_and_not_a_shared_singleton() -> None:
    """The app is built around injected collaborators (the pool of DEC-0004
    rule 4, the actor resolver of §5.7), so two callers must not receive the
    same instance."""
    first, second = make_app(), make_app()
    assert isinstance(first, FastAPI)
    assert first is not second


def test_health_is_described_in_the_openapi_document() -> None:
    schema = make_app().openapi()
    responses = schema["paths"]["/health"]["get"]["responses"]
    assert "200" in responses, schema["paths"]["/health"]


def test_a_foreign_host_header_is_refused() -> None:
    """A page that rebinds its own domain to 127.0.0.1 sends its own name as the Host."""
    app = make_app(allowed_hosts=["127.0.0.1", "localhost"])
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").status_code == 200
    with TestClient(app, base_url="http://evil.example") as client:
        assert client.get("/health").status_code == 400


def test_the_app_loads_no_gepa() -> None:
    """Only an improvement of a prompt needs it."""
    code = (
        "import sys, meridian.adapters.api.app\n"
        "sys.exit(any(name.partition('.')[0] == 'gepa' for name in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
