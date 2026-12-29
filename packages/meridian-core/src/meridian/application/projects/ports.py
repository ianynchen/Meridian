"""The project record and its port."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.ports import DocumentRow, NewDocument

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
