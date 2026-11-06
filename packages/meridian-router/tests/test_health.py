"""`GET /health` is the one endpoint the scaffold ships, and the gate's proof
that the FastAPI toolchain is wired end to end.

It is also the endpoint `meridian-web`'s page calls through its generated-client
placeholder, so its presence in the OpenAPI document is part of the contract
(ARCHITECTURE §6: types are generated, never mirrored) rather than incidental.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from meridian.adapters.router import make_app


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


def test_the_scaffold_exposes_no_endpoint_beyond_health() -> None:
    """Scaffold boundary, asserted rather than assumed: the REST and MCP
    surfaces arrive with the application layer they adapt."""
    paths = set(make_app().openapi()["paths"])
    assert paths == {"/health"}
