"""The project routes and the system of a new project (MERIDIAN-277)."""

import asyncio
from dataclasses import replace
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import FakeEngine
from test_component_dependencies_api import a_tdd

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application.ports import NewThread, NewThreadMessage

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


async def test_the_answer_of_all_projects(
    client: httpx.AsyncClient, meridian_store: MeridianStore, deps: AppDeps
) -> None:
    refund = await create(client, new_system="Orders")
    payment = await create(client, title="Payment API")
    await deps.coordinator.wait_idle()
    await client.post(f"/projects/{refund}/needs", json={"project_id": payment})
    await client.post(f"/projects/{payment}/mark", json={"mark": "stopped"})
    body = (await client.get("/projects")).json()
    assert body["counts"].keys() == {
        "done", "in_progress", "not_started", "stopped", "waits", "ready",
    }  # fmt: skip
    assert body["counts"]["stopped"] == 1
    [first, second] = body["projects"]
    assert (first["id"], first["system"]["name"], first["system"]["source"]) == (
        refund, "Orders", "chosen",
    )  # fmt: skip
    assert first["needs"] == [
        {"id": payment, "title": "Payment API", "state": "stopped", "not_complete": "stopped"}
    ]
    assert [s["label"] for s in first["stages"]][:2] == ["Brief", "PRD"]
    assert (first["mark"], first["error"], first["by_component"]) == (None, None, [])
    assert second["mark"]["kind"] == "stopped" and second["mark"]["by"].startswith("human:")
    assert second["needed_by"] == [{"id": refund, "title": "Refund page"}]
    assert (await client.get(f"/projects/{refund}")).json() == first
    assert (await client.get(f"/projects/{uuid4()}")).status_code == 404


async def test_a_child_document_is_no_project(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    tdd = await a_tdd(client, engine, deps)
    assert (await client.get(f"/projects/{tdd}")).status_code == 404


@pytest.mark.parametrize("version", [None, 13])
async def test_the_open_items_are_those_of_the_document_page(
    client: httpx.AsyncClient, engine: FakeEngine, meridian_store: MeridianStore, deps: AppDeps,
    version: int | None,
) -> None:  # fmt: skip
    tdd = UUID(await a_tdd(client, engine, deps))
    if version is not None:
        async with meridian_store.transaction() as conn:
            await conn.execute(
                meridian_store.query(
                    "UPDATE {s}.revision SET declaration_version = %s WHERE document_id = %s"
                ),
                (version, tdd),
            )
    for severity, kind in (
        ("blocking", "recommendation"), ("advisory", "recommendation"), ("advisory", "question"),
    ):  # fmt: skip
        thread = NewThread(
            id=uuid4(), document_id=tdd, block_id="b", kind=kind, severity=severity, class_=None
        )  # fmt: skip
        message = NewThreadMessage(id=uuid4(), thread_id=thread.id, body="?", author="agent:x")
        await meridian_store.insert_threads([thread], [message])
    items = (await client.get(f"/documents/{tdd}")).json()["items"]
    page = [i for i in items if i["state"] == "open" and (i["gates"] or i["kind"] == "question")]
    [project] = (await client.get("/projects")).json()["projects"]
    assert project["waiting"] == len(page) == 2
    assert [w["document_id"] for w in project["waits"]] == [str(tdd)]
