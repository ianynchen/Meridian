"""The project routes and the system of a new project (MERIDIAN-277)."""

import asyncio
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from conftest import FakeEngine
from test_component_dependencies_api import a_tdd

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable

NEW = {"title": "Refund page", "prefix": "ACME", "brief_problem": "p", "brief_proposal": "q"}
SKIP = {"skip_research": "Not what this test checks."}


async def create(client: httpx.AsyncClient, **over: object) -> str:
    response = await client.post("/documents", json={**NEW, **SKIP, **over})
    assert response.status_code == 201, response.text
    return response.json()["document_id"]


async def test_a_new_project_takes_its_system(
    client: httpx.AsyncClient, meridian_store: MeridianStore, deps: AppDeps
) -> None:
    await create(client, new_system=" Orders ")
    [system] = await meridian_store.systems()
    assert system.name == "Orders"
    await create(client, system_id=str(system.id))
    await create(client)  # an old client sends neither
    await deps.coordinator.wait_idle()
    rows = await ProjectTable(meridian_store).projects()
    assert [r.system_id for r in rows] == [system.id, system.id, None]


@pytest.mark.parametrize(
    "system, status",
    [
        ({"system_id": str(uuid4()), "new_system": "Pay"}, 400),
        ({"new_system": "   "}, 400),
        ({"new_system": "Orders"}, 400),  # taken
        ({"system_id": str(uuid4())}, 404),
    ],
)
async def test_a_refused_system_leaves_no_prd(
    client: httpx.AsyncClient,
    meridian_store: MeridianStore,
    system: dict[str, str],
    status: int,
) -> None:
    await meridian_store.create_system("Orders", None)
    response = await client.post("/documents", json={**NEW, **SKIP, **system})
    assert response.status_code == status, response.text
    assert await meridian_store.list_documents() == []


async def test_the_acts(
    client: httpx.AsyncClient, meridian_store: MeridianStore, deps: AppDeps
) -> None:
    refund = await create(client)
    payment = await create(client, title="Payment API")
    await deps.coordinator.wait_idle()
    system = await meridian_store.create_system("Orders", None)
    for response in (
        await client.put(f"/projects/{refund}/system", json={"system_id": str(system.id)}),
        await client.put(f"/projects/{refund}/system", json={"system_id": None}),
        await client.post(f"/projects/{refund}/needs", json={"project_id": payment}),
        await client.post(f"/projects/{refund}/mark", json={"mark": "stopped"}),
        await client.post(f"/projects/{refund}/reopen"),
    ):
        assert response.status_code == 204, response.text
    circle = await client.post(f"/projects/{payment}/needs", json={"project_id": refund})
    assert (circle.status_code, circle.json()["detail"]) == (
        409,
        "Payment API → Refund page → Payment API",
    )
    assert (await client.delete(f"/projects/{refund}/needs/{payment}")).status_code == 204
    missing = await client.post(f"/projects/{uuid4()}/mark", json={"mark": "done"})
    assert missing.status_code == 404
    unknown = await client.delete(f"/projects/{uuid4()}/needs/{payment}")
    assert unknown.status_code == 404


async def test_with_no_projects_service_a_system_is_refused(
    meridian_store: MeridianStore, deps: AppDeps
) -> None:
    transport = httpx.ASGITransport(app=make_app(replace(deps, projects=None)))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for system in ({"new_system": "Pay"}, {"system_id": str(uuid4())}):
            response = await client.post("/documents", json={**NEW, **SKIP, **system})
            assert response.status_code == 503, response.text
        assert await meridian_store.list_documents() == []
        assert (await client.post(f"/projects/{uuid4()}/reopen")).status_code == 503
        await create(client)  # a PRD with no system needs no projects
        await deps.coordinator.wait_idle()


async def test_the_system_that_the_tdd_names_is_a_409(
    client: httpx.AsyncClient, engine: FakeEngine, meridian_store: MeridianStore, deps: AppDeps
) -> None:
    await a_tdd(client, engine, deps)  # ratified, it names "Shop"
    await meridian_store.create_system("Shop", None)
    [row] = await ProjectTable(meridian_store).projects()
    refused = await client.put(f"/projects/{row.id}/system", json={"system_id": None})
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "The TDD names the system. Change it there.",
    )


async def test_a_mark_while_an_agent_works_is_a_409(
    client: httpx.AsyncClient, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.gate = asyncio.Event()  # the draft does not end
    project = await create(client)
    refused = await client.post(f"/projects/{project}/mark", json={"mark": "done"})
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "An agent works on this project",
    )
    [row] = await ProjectTable(meridian_store).projects()
    assert row.mark is None
