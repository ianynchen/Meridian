"""The project record and its dependencies (migration 0058, MERIDIAN-277)."""

import asyncio
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.ports import NameTaken, NewDocument
from meridian.application.projects.ports import Circle, NewProject, ProjectRow

BY = "human:tester"


@pytest.fixture
def table(meridian_store: MeridianStore) -> ProjectTable:
    return ProjectTable(meridian_store)


def prd(**over: object) -> NewDocument:
    base = NewDocument(
        uuid4(), "prd", "requirements", "ACME", "t", BY, brief_problem="p", brief_proposal="q"
    )
    return replace(base, **over)  # type: ignore[arg-type]


async def project(table: ProjectTable, new: NewProject | None = None) -> UUID:
    return (await table.create_project(prd(), new or NewProject())).id


async def without_row(store: MeridianStore) -> UUID:
    return (await store.create_document(prd())).id


async def row_of(table: ProjectTable, project_id: UUID) -> ProjectRow:
    [found] = [r for r in await table.projects() if r.id == project_id]
    return found


async def test_create_project_writes_the_prd_the_row_and_the_new_system(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    doc = prd()
    created = await table.create_project(doc, NewProject(new_system="Orders"))
    [system] = await meridian_store.systems()
    assert (created.id, system.name, system.state) == (doc.id, "Orders", "confirmed")
    assert await table.projects() == [ProjectRow(doc.id, system.id, None, None, None)]
    other = await project(table, NewProject(system_id=system.id))
    assert (await row_of(table, other)).system_id == system.id


async def test_a_name_that_exists_leaves_no_prd(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    await meridian_store.create_system("Orders", None)
    with pytest.raises(NameTaken):
        await table.create_project(prd(), NewProject(new_system="Orders"))
    assert await meridian_store.list_documents() == []


async def test_a_system_that_is_not_there_leaves_no_prd(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    with pytest.raises(LookupError):
        await table.create_project(prd(), NewProject(system_id=uuid4()))
    assert await meridian_store.list_documents() == []


def test_a_new_project_has_at_most_one_system() -> None:
    with pytest.raises(ValueError):
        NewProject(system_id=uuid4(), new_system="Orders")


async def test_a_prd_with_no_row_reads_and_takes_each_write(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    a, b, c = [await without_row(meridian_store) for _ in range(3)]
    assert await table.projects() == [ProjectRow(i, None, None, None, None) for i in (a, b, c)]
    system = await meridian_store.create_system("Orders", None)
    await table.set_system(a, system.id)
    await table.set_mark(b, "stopped", BY)
    await table.add_dependency(c, a)
    assert (await row_of(table, a)).system_id == system.id
    marked = await row_of(table, b)
    assert (marked.mark, marked.marked_by) == ("stopped", BY)
    assert marked.marked_at is not None
    assert await table.dependencies() == [(c, a)]


async def test_a_mark_and_a_system_do_not_change_each_other(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    system = await meridian_store.create_system("Orders", None)
    a = await project(table, NewProject(system_id=system.id))
    await table.set_mark(a, "done", BY)
    await table.set_system(a, None)
    assert ((found := await row_of(table, a)).mark, found.system_id) == ("done", None)
    await table.set_system(a, system.id)
    await table.set_mark(a, None, BY)
    assert await row_of(table, a) == ProjectRow(a, system.id, None, None, None)


async def test_a_deleted_system_leaves_no_system(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    a = await project(table, NewProject(new_system="Orders"))
    [system] = await meridian_store.systems()
    await meridian_store.delete_system(system.id)
    assert (await row_of(table, a)).system_id is None


async def test_set_system_refuses_a_system_that_is_not_there(table: ProjectTable) -> None:
    a = await project(table)
    with pytest.raises(LookupError):
        await table.set_system(a, uuid4())


async def test_a_circle_is_refused_with_its_path(table: ProjectTable) -> None:
    a, b, c = [await project(table) for _ in range(3)]
    await table.add_dependency(a, b)
    await table.add_dependency(b, c)
    with pytest.raises(Circle) as refused:
        await table.add_dependency(c, a)
    assert refused.value.path == (c, a, b, c)
    with pytest.raises(Circle) as own:
        await table.add_dependency(a, a)
    assert own.value.path == (a, a)
    assert sorted(await table.dependencies()) == sorted([(a, b), (b, c)])


async def test_two_presses_at_the_same_time_make_no_circle(table: ProjectTable) -> None:
    for _ in range(5):
        a, b = await project(table), await project(table)
        results = await asyncio.gather(
            table.add_dependency(a, b), table.add_dependency(b, a), return_exceptions=True
        )
        assert sorted(type(r).__name__ for r in results) == ["Circle", "NoneType"]
        assert len([p for p in await table.dependencies() if set(p) == {a, b}]) == 1


async def test_add_again_and_remove(table: ProjectTable) -> None:
    a, b = await project(table), await project(table)
    await table.add_dependency(a, b)
    await table.add_dependency(a, b)
    assert await table.dependencies() == [(a, b)]
    await table.remove_dependency(a, b)
    await table.remove_dependency(a, b)
    with pytest.raises(LookupError):
        await table.remove_dependency(uuid4(), b)
    assert await table.dependencies() == []


async def test_a_document_that_is_no_root_prd_is_refused(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    a = await project(table)
    frd = await meridian_store.create_document(prd(doc_type="frd", parent_id=a))
    for other in (frd.id, uuid4()):
        with pytest.raises(LookupError):
            await table.set_system(other, None)
        with pytest.raises(LookupError):
            await table.set_mark(other, "done", BY)
        with pytest.raises(LookupError):
            await table.add_dependency(other, a)
        with pytest.raises(LookupError):
            await table.add_dependency(a, other)
    with pytest.raises(LookupError):
        await table.create_project(prd(doc_type="frd", parent_id=frd.id), NewProject())
    assert [r.id for r in await table.projects()] == [a]
    assert len(await meridian_store.list_documents()) == 2


async def test_the_schema_holds_its_rules(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    a = await project(table)
    for statement, values in (
        ("UPDATE {s}.project SET mark = 'done' WHERE document_id = %s", (a,)),
        ("INSERT INTO {s}.project_dependency VALUES (%s, %s)", (a, a)),
    ):
        with pytest.raises(CheckViolation):
            async with meridian_store.transaction() as conn:
                await conn.execute(meridian_store.query(statement), values)


@pytest.mark.fresh_schema
async def test_the_migration_goes_up_down_and_up_with_documents(
    table: ProjectTable, meridian_store: MeridianStore
) -> None:
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0058-projects")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    a, b = await project(table), await project(table)
    await table.add_dependency(a, b)
    await asyncio.to_thread(run, "rollback")
    await asyncio.to_thread(run, "apply")
    assert await table.projects() == [ProjectRow(i, None, None, None, None) for i in (a, b)]
    assert await table.dependencies() == []
