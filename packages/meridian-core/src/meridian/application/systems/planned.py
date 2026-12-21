"""The names that a design can refer to (MERIDIAN-229): the Ratify gate checks a TDD against
them."""

from meridian.application.ports import Registered, SystemStore

_NAMED = ("confirmed", "planned", "not_found")  # the states of a module that holds its name


class PlannedMixin:
    _store: SystemStore

    async def registered(self) -> Registered:
        """All system names (planned ones too), the names of the confirmed, planned and not
        found modules (with or without a repo), and all repo names."""
        repos = await self._store.repos()
        modules = [
            *await self._store.modules([r.id for r in repos]),
            *await self._store.plan_rows(),
        ]
        return Registered(
            systems=frozenset(s.name for s in await self._store.systems()),
            modules=frozenset(m.name for m in modules if m.state in _NAMED),
            repos=frozenset(r.name for r in repos),
        )
