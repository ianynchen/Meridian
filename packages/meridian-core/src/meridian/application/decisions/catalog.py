"""The registered systems and modules, by id (MERIDIAN-231)."""

from collections.abc import Iterable
from uuid import UUID

from meridian.application.decisions.model import ScopeEntry
from meridian.application.systems.service import SystemsService


class ScopeCatalog:
    def __init__(self, systems: SystemsService) -> None:
        self._systems = systems

    async def all(self) -> list[ScopeEntry]:
        """The systems by name, then the modules by name."""
        systems, modules = await self._systems.registered_rows()
        return [
            *(ScopeEntry(s.id, "system", s.name) for s in systems),
            *(ScopeEntry(m.id, "module", m.name) for m in modules),
        ]

    async def entries(self, ids: Iterable[UUID]) -> dict[UUID, ScopeEntry]:
        """The entry of each id; an id with no row is absent."""
        wanted = set(ids)
        if not wanted:
            return {}
        return {e.id: e for e in await self.all() if e.id in wanted}
