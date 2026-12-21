"""The modules of the Systems service (MERIDIAN-219): the Modules view and the acts of a person
on a module. The store runs each act that checks a state in one transaction, so two acts on one
module at the same moment cannot both pass. `SystemsService` sets the state this mixin reads."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.ports import (
    ModuleKind,
    ModuleRow,
    NameTaken,
    RepoRow,
    ScanRow,
    SystemRow,
    SystemStore,
)
from meridian.application.systems.model import (
    check_module_kind,
    check_module_name,
    check_module_path,
    is_plan,
)
from meridian.application.systems.repos import Tag, plural

Act = Literal["give_repo", "edit", "confirm", "ignore", "link", "retire"]

_ACTS: dict[str, tuple[Act, ...]] = {
    "proposed": ("edit", "confirm", "ignore"),
    "confirmed": ("edit", "retire"),
    "not_found": ("link", "retire"),
    "planned": ("edit", "link", "retire"),
}


@dataclass(frozen=True)
class ModuleView:
    module: ModuleRow
    kind_why: str  # the muted line under the kind
    tag: Tag
    systems: tuple[SystemRow, ...]
    acts: tuple[Act, ...]
    proposed_system: SystemRow | None = None  # the system a confirm puts it into


@dataclass(frozen=True)
class RepoModules:
    repo: RepoRow | None  # None: the group of the plan rows that have no repo
    last_ok: ScanRow | None
    modules: tuple[ModuleView, ...]  # no "ignored" and no "retired" module


def kind_why(module: ModuleRow) -> str:
    if module.kind is None:
        return "not known: scan the repo, or set it"
    if module.kind_source == "scan":
        inbound = {name: n for name, n in (module.inbound or {}).items() if n > 0}
        if not inbound:
            return "from the scan: no inbound endpoint"
        count = plural(sum(inbound.values()), "inbound endpoint", "inbound endpoints")
        return f"from the scan: {count} ({', '.join(sorted(n.upper() for n in inbound))})"
    # the page's `set by you` tag says who set it: the line says only what the scan says
    if module.scan_kind is not None and module.scan_kind != module.kind:
        return f"the scan says {module.scan_kind}"
    return ""


def module_tag(module: ModuleRow) -> Tag:
    if module.state == "planned":
        return Tag("none", "planned", "No code yet. After a scan finds its code, link the two.")
    if module.state == "proposed":
        if is_plan(module):
            return Tag("you", "confirm the planned module", "A ratified TDD designs it.")
        if module.key is None:  # 0048's module of a repo with no scan
            return Tag("you", "confirm the module", "Its repo was never scanned.")
        if module.seen_at is None:  # a row of 0048
            return Tag("you", "confirm the module", "From the documents of an earlier scan.")
        seen = module.seen_at.astimezone()
        return Tag("you", "confirm the module", f"The scan found it on {seen.day} {seen:%b}.")
    if module.state == "not_found":
        return Tag("you", "not found in the last scan", "Link it to a module, or retire it.")
    if module.key is None:
        return Tag("none", "not scanned")
    return Tag("ok", "found in the last scan")


def module_acts(module: ModuleRow) -> tuple[Act, ...]:
    acts = _ACTS.get(module.state, ())
    if module.repo_id is None and is_plan(module):  # a person gives it a repo; no scan to link
        return ("give_repo", *(a for a in acts if a != "link"))
    return acts


def _taken(name: object) -> NameTaken:
    return NameTaken(f"A module named {name} exists: give this one another name")


class ModulesMixin:
    _store: SystemStore

    async def modules_view(self) -> tuple[RepoModules, ...]:
        repos = await self._store.repos()
        ids = [repo.id for repo in repos]
        last = await self._store.last_scans(ids)
        shown = [m for m in await self._store.modules(ids) if m.state in _ACTS]
        systems = await self._store.systems_of_modules([m.id for m in shown])
        noted = {s.id: s for s in await self._store.systems()}
        by_repo: list[tuple[RepoRow | None, ScanRow | None, list[ModuleRow]]] = [
            (repo, last[repo.id][0], [m for m in shown if m.repo_id == repo.id]) for repo in repos
        ]
        plans = [m for m in await self._store.plan_rows() if m.state in _ACTS]
        if plans:
            by_repo.append((None, None, plans))
            systems |= await self._store.systems_of_modules([m.id for m in plans])
        return tuple(
            RepoModules(
                repo,
                last_ok,
                tuple(
                    ModuleView(
                        m,
                        kind_why(m),
                        module_tag(m),
                        tuple(systems[m.id]),
                        module_acts(m),
                        noted.get(m.proposed_system_id) if m.proposed_system_id else None,
                    )
                    for m in rows
                ),
            )
            for repo, last_ok, rows in by_repo
        )

    async def confirm_module(self, module_id: UUID, name: str | None = None) -> ModuleRow:
        """A proposed module becomes confirmed, renamed when `name` is given."""
        try:
            return await self._store.confirm_module(
                module_id, None if name is None else check_module_name(name)
            )
        except NameTaken as error:
            raise _taken(error) from None

    async def ignore_module(self, module_id: UUID) -> None:
        module = await self._module(module_id)
        if module.state != "proposed":
            raise ValueError("Only a proposed module can be ignored")
        await self._store.update_module(
            module_id,
            name=module.name,
            kind=module.kind,
            kind_source=module.kind_source,
            state="ignored",
            was="proposed",
        )

    async def add_module(self, repo_id: UUID, name: str, path: str, kind: ModuleKind) -> ModuleRow:
        repo = await self._store.repo(repo_id)
        if repo is None:
            raise LookupError(f"No repo {repo_id}")
        name, path = check_module_name(name), check_module_path(path)
        check_module_kind(kind)
        # an ignored or retired module is not on the page, so it does not hold its path
        if any(m.path == path and m.state in _ACTS for m in await self._store.modules([repo_id])):
            raise ValueError(f"A module at {path or 'the repo root'} exists in {repo.name}")
        try:
            return await self._store.insert_module(repo_id, name, path, kind)
        except NameTaken:
            raise _taken(name) from None

    async def update_module(self, module_id: UUID, name: str, kind: ModuleKind | None) -> ModuleRow:
        """`kind` None takes the kind of the scan again; with no scan kind it keeps a kind that
        is not known yet (a rename does not guess one)."""
        module = await self._module(module_id)
        if "edit" not in module_acts(module):
            raise ValueError("Only a proposed or confirmed module can be edited")
        name = check_module_name(name)
        if kind is not None:
            check_module_kind(kind)
        if kind is None and module.scan_kind is None and module.kind is not None:
            raise ValueError("The scan gave no kind for this module: choose one")
        try:
            return await self._store.update_module(
                module_id,
                name=name,
                kind=kind or module.scan_kind,
                kind_source="person" if kind else "scan" if module.scan_kind else None,
                state=module.state,
                was=module.state,
            )
        except NameTaken:
            raise _taken(name) from None

    async def link_module(self, module_id: UUID, to_module_id: UUID) -> ModuleRow:
        """A module not found in the last scan takes the place of a proposed one (it moved or
        was renamed): it keeps its name and systems and gets the scan's facts."""
        return await self._store.link_module(module_id, to_module_id)

    async def retire_module(self, module_id: UUID) -> None:
        await self._store.retire_module(module_id)

    async def _module(self, module_id: UUID) -> ModuleRow:
        found = await self._store.module(module_id)
        if found is None:
            raise LookupError(f"No module {module_id}")
        return found
