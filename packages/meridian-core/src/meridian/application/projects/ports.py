"""The project record and its port."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.ports import DocumentRow, Json, NewDocument

Mark = Literal["done", "stopped"]


@dataclass(frozen=True)
class ProjectRow:
    """A root PRD; `id` is that of the PRD. A project with no record has None in each other field."""

    id: UUID
    system_id: UUID | None
    mark: Mark | None
    marked_by: str | None
    marked_at: datetime | None


@dataclass(frozen=True)
class NewProject:
    """The system of a new project: an existing one, a new one, or none."""

    system_id: UUID | None = None
    new_system: str | None = None

    def __post_init__(self) -> None:
        if self.system_id is not None and self.new_system is not None:
            raise ValueError("A project takes one system")


@dataclass(frozen=True)
class StoredDocument:
    """A document as the progress of its project needs it. `declaration_version`: of its latest
    revision (None: it has none); `filled`: the sections of that revision with content (empty for
    a ratified document, where they are not read); `suggested`: a draft or a suggestion waits for
    the owner; `open_items`: (severity, kind) of each; `queued`: a TDD with a work queue."""

    id: UUID
    doc_type: str
    title: str
    state: str
    component: str | None
    parent_id: UUID | None
    declaration_version: int | None
    filled: frozenset[str]
    suggested: bool
    queued: bool
    open_items: tuple[tuple[str | None, str], ...]


@dataclass(frozen=True)
class TddContent:
    """A revision of a TDD: its latest one, the last ratified one, or both."""

    tdd_id: UUID
    declaration_version: int
    content: Json
    latest: bool
    ratified: bool


@dataclass(frozen=True)
class StoredProjects:
    """`documents`: every document, in the order they were made."""

    documents: tuple[StoredDocument, ...]
    contents: tuple[TddContent, ...]


class Circle(ValueError):
    """A dependency would close a circle. `path`: each project needs the next one; the first and
    the last are the same project."""

    def __init__(self, path: tuple[UUID, ...]) -> None:
        super().__init__(" -> ".join(map(str, path)))
        self.path = path


class ProjectStore(Protocol):
    """A write raises `LookupError` for a document that is no root PRD."""

    async def create_project(self, prd: NewDocument, project: NewProject) -> DocumentRow:
        """One transaction. `NameTaken`: a system has the new name. `LookupError`: no system
        has `system_id`."""
        ...

    async def projects(self) -> list[ProjectRow]: ...

    async def facts(self) -> StoredProjects:
        """All documents, with a fixed number of queries."""
        ...

    async def dependencies(self) -> list[tuple[UUID, UUID]]:
        """The pairs (project, needs)."""
        ...

    async def set_system(self, project_id: UUID, system_id: UUID | None) -> None: ...

    async def add_dependency(self, project_id: UUID, needs: UUID) -> None:
        """`Circle`: `needs` needs `project_id` already, or is it."""
        ...

    async def remove_dependency(self, project_id: UUID, needs: UUID) -> None: ...

    async def set_mark(self, project_id: UUID, mark: Mark | None, by: str) -> None:
        """None takes the mark away."""
        ...
