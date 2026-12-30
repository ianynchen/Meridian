"""The names that a design can refer to (MERIDIAN-229): the Ratify gate checks a TDD against
them."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from meridian.application.docmodel.placement import Placement, Ratified, Step
from meridian.application.ports import (
    ModuleRow,
    PlannedModule,
    Registered,
    RepoRow,
    SystemRow,
    SystemStore,
)
from meridian.application.systems.model import is_plan

_NAMED = ("confirmed", "planned", "not_found")  # the states of a module that holds its name


@dataclass(frozen=True)
class PlanChanges:
    new_system: str | None  # a system to make, state planned
    modules: tuple[PlannedModule, ...]


def plan_changes(place: Placement, repos: Sequence[RepoRow]) -> PlanChanges:
    """The system and the modules that a placement plans. The repo of a module is a stored repo
    only when the TDD names it as existing; a new repo name is never matched."""
    if not place.modules_form:
        return PlanChanges(None, ())
    by_name = {r.name: r.id for r in repos}
    planned: dict[str, PlannedModule] = {}
    for c in place.components:
        if c.module is None or c.module_op != "new" or c.repo is None or c.module in planned:
            continue
        repo_id = None if c.repo_op == "new" else by_name.get(c.repo)
        planned[c.module] = PlannedModule(c.module, repo_id, c.repo)
    new = place.system if place.system_op == "new" else None
    return PlanChanges(new, tuple(planned.values()))


class PlannedMixin:
    _store: SystemStore

    async def plan(self, ratification_id: UUID, document_id: UUID, place: Placement) -> int:
        """Make the planned system and modules of a ratified TDD; the entries made."""
        changes = plan_changes(place, await self._store.repos())
        return await self._store.record_plan(
            ratification_id, document_id, changes.new_system, place.system, changes.modules
        )

    async def planned(self, ratification_id: UUID) -> int | None:
        """The entries made for the ratification; None: not planned yet."""
        return await self._store.plan_record(ratification_id)

    async def confirm_system(self, system_id: UUID) -> SystemRow:
        system = await self._store.system(system_id)
        if system is None:
            raise LookupError(f"No system {system_id}")
        if system.state != "planned":
            raise ValueError("Only a planned system can be confirmed")
        return await self._store.confirm_system(system_id)

    async def give_repo(self, module_id: UUID, repo_id: UUID) -> ModuleRow:
        return await self._store.set_module_repo(module_id, repo_id)

    async def with_repos(self, place: Placement, ratification_id: UUID | None) -> Placement:
        """`place` with the repo of each component whose module is in Systems, or why it has
        none. The old form is returned as it is."""
        if not place.modules_form:
            return place
        if ratification_id is None or await self._store.plan_record(ratification_id) is None:
            why = "Systems entries are not made yet"
            return replace(place, components=[replace(c, why=why) for c in place.components])
        repos = await self._store.repos()
        names = {r.id: r.name for r in repos}
        found = await self._resolved(place, repos)
        components = []
        for c in place.components:
            if c.module is None:
                components.append(c)
                continue
            m = found.get(c.id)
            if m is None:  # the repo of the TDD is not enough: a repo is never matched by name
                components.append(replace(c, why=f"No module named {c.module} in Systems"))
            elif m.repo_id is None:
                why = Step(f"Give the repo of the module {m.name} in Systems")
                components.append(replace(c, why=why))
            else:
                components.append(replace(c, repo=names[m.repo_id], repo_op="existing", why=None))
        return replace(place, components=components)

    async def component_repos(self, design: Ratified | None) -> dict[str, str]:
        """Component id -> its repo (`with_repos`); a component with no repo now is left out."""
        if design is None:
            return {}
        place = await self.with_repos(design.place, design.ratification_id)
        return {c.id: c.repo for c in place.components if c.repo is not None and c.why is None}

    async def modules_of(self, place: Placement) -> dict[str, ModuleRow]:
        """Component id -> its module row, for each component whose module name resolves: the
        registered rows by name, and the proposed plan rows. It does not need the Systems entries
        to be made; `with_repos` checks that."""
        return await self._resolved(place, await self._store.repos())

    async def _resolved(self, place: Placement, repos: Sequence[RepoRow]) -> dict[str, ModuleRow]:
        modules: dict[str, ModuleRow] = {}
        found = [*await self._store.modules([r.id for r in repos]), *await self._store.plan_rows()]
        # a registered row wins over a proposed plan row of the same name (sorted: False first)
        for row in sorted(
            (r for r in found if r.state in _NAMED or (is_plan(r) and r.state == "proposed")),
            key=lambda r: r.state not in _NAMED,
        ):
            modules.setdefault(row.name, row)
        return {
            c.id: modules[c.module]
            for c in place.components
            if c.module is not None and c.module in modules
        }

    async def registered_rows(self) -> tuple[list[SystemRow], list[ModuleRow]]:
        """All systems, planned ones too, by name; the confirmed, planned and not found modules
        (with or without a repo), by name."""
        repos = await self._store.repos()
        found = [*await self._store.modules([r.id for r in repos]), *await self._store.plan_rows()]
        return await self._store.systems(), sorted(
            (m for m in found if m.state in _NAMED), key=lambda m: m.name
        )

    async def system_names_of(self, module_ids: Sequence[UUID]) -> dict[UUID, tuple[str, ...]]:
        """For each module given: the names of its systems, by name; `()` for none."""
        found = await self._store.systems_of_modules(list(module_ids))
        return {m: tuple(s.name for s in systems) for m, systems in found.items()}

    async def system_ids_of(self, module_ids: Sequence[UUID]) -> frozenset[UUID]:
        """The ids of the systems that list one of the modules."""
        found = await self._store.systems_of_modules(list(module_ids))
        return frozenset(s.id for systems in found.values() for s in systems)

    async def unconfirmed_modules(self) -> list[ModuleRow]:
        """The plan modules in state `proposed`, by name: the rows that `_resolved` accepts
        beside the registered ones. As there, a registered module of the same name wins, so such
        a row is not returned."""
        repos = await self._store.repos()
        found = [*await self._store.modules([r.id for r in repos]), *await self._store.plan_rows()]
        held = {m.name for m in found if m.state in _NAMED}
        return sorted(
            (m for m in found if is_plan(m) and m.state == "proposed" and m.name not in held),
            key=lambda m: m.name,
        )

    async def registered(self) -> Registered:
        """All system names (planned ones too), the names of the confirmed, planned and not
        found modules (with or without a repo), and all repo names."""
        systems, modules = await self.registered_rows()
        return Registered(
            systems=frozenset(s.name for s in systems),
            modules=frozenset(m.name for m in modules),
            repos=frozenset(r.name for r in await self._store.repos()),
        )
