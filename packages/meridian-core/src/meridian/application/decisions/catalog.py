"""What a decision can apply to: everything, or registered systems and modules, by id
(MERIDIAN-231, MERIDIAN-236)."""

from collections.abc import Iterable
from typing import Final
from uuid import UUID

from meridian.application.decisions.applies import Applies
from meridian.application.decisions.model import BadPromotion, ScopeEntry
from meridian.application.systems.service import SystemsService

EVERYTHING: Final = ScopeEntry(UUID(int=0), "everything", "everything")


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

    async def choices(self) -> list[ScopeEntry]:
        """What a person can select: everything, then `all()`."""
        return [EVERYTHING, *await self.all()]

    async def systems_of(self, module_ids: Iterable[UUID]) -> dict[UUID, tuple[str, ...]]:
        """For each module given: the names of its systems; `()` for none."""
        return await self._systems.system_names_of(list(module_ids))

    async def with_unconfirmed(self) -> list[ScopeEntry]:
        """`all()`, then the modules that a TDD planned and a person has not confirmed."""
        return [
            *await self.all(),
            *(
                ScopeEntry(m.id, "module", m.name, confirmed=False)
                for m in await self._systems.unconfirmed_modules()
            ),
        ]

    async def entries(self, ids: Iterable[UUID]) -> dict[UUID, ScopeEntry]:
        """The entry of each id; an id with no row is absent."""
        wanted = set(ids)
        if not wanted:
            return {}
        return {e.id: e for e in await self.with_unconfirmed() if e.id in wanted}

    async def require(self, applies: Applies) -> None:
        """BadPromotion: nothing selected, everything with a system or a module, no reader, or an id
        that is not a registered system / module."""
        systems, modules = sorted(applies.systems), sorted(applies.modules)
        if not (applies.everything or systems or modules):
            raise BadPromotion("Select Everything, or at least one system or module.")
        if applies.everything and (systems or modules):
            raise BadPromotion("Everything excludes systems and modules.")
        if not applies.readers:
            raise BadPromotion("Select who reads it.")
        known = await self.entries([*systems, *modules])
        if any(i not in known or known[i].kind != "system" for i in systems) or any(
            i not in known or known[i].kind != "module" for i in modules
        ):
            raise BadPromotion("A selected system or module is not registered.")
        if unconfirmed := next(
            (known[i] for i in (*systems, *modules) if not known[i].confirmed), None
        ):
            raise BadPromotion(f"Confirm {unconfirmed.name} in Systems first.")
