"""The tables `project` and `project_dependency` (migration 0058)."""

from collections.abc import Sequence
from uuid import UUID, uuid4

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from meridian.adapters.store.store import Conn, MeridianStore
from meridian.application.ports import DocumentRow, NameTaken, NewDocument
from meridian.application.projects.ports import Circle, Mark, NewProject, ProjectRow

_ROOT_PRD = "d.doc_type = 'prd' AND d.parent_id IS NULL"


class ProjectTable:
    """Implements `ProjectStore`, on the pool and the schema of `store`."""

    def __init__(self, store: MeridianStore) -> None:
        self._store = store

    async def create_project(self, prd: NewDocument, project: NewProject) -> DocumentRow:
        async def record(conn: Conn) -> None:
            system_id = project.system_id
            if project.new_system is not None:
                system_id = await self._new_system(conn, project.new_system)
            await self._set_system(conn, prd.id, system_id)

        return await self._store.create_document(prd, record)

    async def projects(self) -> list[ProjectRow]:
        async with self._store.reading() as conn:
            cur = await conn.execute(
                self._store.query(
                    "SELECT d.id, p.system_id, p.mark, p.marked_by, p.marked_at"
                    " FROM {s}.document d LEFT JOIN {s}.project p ON p.document_id = d.id"
                    f" WHERE {_ROOT_PRD} ORDER BY d.created_at, d.id"
                )
            )
            return [ProjectRow(**r) for r in await cur.fetchall()]

    async def dependencies(self) -> list[tuple[UUID, UUID]]:
        async with self._store.reading() as conn:
            return await self._pairs(conn)

    async def set_system(self, project_id: UUID, system_id: UUID | None) -> None:
        async with self._store.transaction() as conn:
            await self._set_system(conn, project_id, system_id)

    async def add_dependency(self, project_id: UUID, needs: UUID) -> None:
        async with self._store.transaction() as conn:
            # A circle goes over many rows, which a row lock cannot hold: one lock for all adds.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"project_dependency:{self._store.schema_name}",),
            )
            await self._require(conn, project_id, needs)
            if path := _path(await self._pairs(conn), needs, project_id):
                raise Circle((project_id, *path))
            await conn.execute(
                self._store.query(
                    "INSERT INTO {s}.project_dependency (project_id, needs_id) VALUES (%s, %s)"
                    " ON CONFLICT DO NOTHING"
                ),
                (project_id, needs),
            )

    async def remove_dependency(self, project_id: UUID, needs: UUID) -> None:
        async with self._store.transaction() as conn:
            await conn.execute(
                self._store.query(
                    "DELETE FROM {s}.project_dependency WHERE project_id = %s AND needs_id = %s"
                ),
                (project_id, needs),
            )

    async def set_mark(self, project_id: UUID, mark: Mark | None, by: str) -> None:
        marked_by = None if mark is None else by
        async with self._store.transaction() as conn:
            cur = await conn.execute(
                self._store.query(
                    "INSERT INTO {s}.project (document_id, mark, marked_by, marked_at)"
                    " SELECT d.id, %s, %s, CASE WHEN %s THEN now() END FROM {s}.document d"
                    f" WHERE d.id = %s AND {_ROOT_PRD}"
                    " ON CONFLICT (document_id) DO UPDATE SET mark = excluded.mark,"
                    " marked_by = excluded.marked_by, marked_at = excluded.marked_at"
                ),
                (mark, marked_by, mark is not None, project_id),
            )
            if cur.rowcount == 0:
                raise LookupError(f"no project {project_id}")

    async def _new_system(self, conn: Conn, name: str) -> UUID:
        system_id = uuid4()
        try:
            await conn.execute(
                self._store.query("INSERT INTO {s}.system (id, name) VALUES (%s, %s)"),
                (system_id, name),
            )
        except UniqueViolation as exc:
            raise NameTaken(f"A system named {name} exists") from exc
        return system_id

    async def _set_system(self, conn: Conn, project_id: UUID, system_id: UUID | None) -> None:
        try:
            cur = await conn.execute(
                self._store.query(
                    "INSERT INTO {s}.project (document_id, system_id)"
                    f" SELECT d.id, %s FROM {{s}}.document d WHERE d.id = %s AND {_ROOT_PRD}"
                    " ON CONFLICT (document_id) DO UPDATE SET system_id = excluded.system_id"
                ),
                (system_id, project_id),
            )
        except ForeignKeyViolation as exc:
            raise LookupError(f"no system {system_id}") from exc
        if cur.rowcount == 0:
            raise LookupError(f"no project {project_id}")

    async def _require(self, conn: Conn, *project_ids: UUID) -> None:
        for project_id in project_ids:
            cur = await conn.execute(
                self._store.query(
                    f"SELECT 1 FROM {{s}}.document d WHERE d.id = %s AND {_ROOT_PRD}"
                ),
                (project_id,),
            )
            if await cur.fetchone() is None:
                raise LookupError(f"no project {project_id}")

    async def _pairs(self, conn: Conn) -> list[tuple[UUID, UUID]]:
        cur = await conn.execute(
            self._store.query(
                "SELECT project_id, needs_id FROM {s}.project_dependency"
                " ORDER BY project_id, needs_id"
            )
        )
        return [(r["project_id"], r["needs_id"]) for r in await cur.fetchall()]


def _path(pairs: Sequence[tuple[UUID, UUID]], start: UUID, end: UUID) -> tuple[UUID, ...]:
    """The shortest way from `start` to `end` along the pairs, both included; () when there is
    none."""
    paths: list[tuple[UUID, ...]] = [(start,)]
    seen = {start}
    for path in paths:  # grows while it is read: breadth first
        if path[-1] == end:
            return path
        for project_id, needs in pairs:
            if project_id == path[-1] and needs not in seen:
                seen.add(needs)
                paths.append((*path, needs))
    return ()
