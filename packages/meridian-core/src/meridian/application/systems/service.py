"""The Systems service (MERIDIAN-139, MERIDIAN-219): systems, the repos of `ReposMixin` with
their checks, states, the Scan button and the scan queue, and the modules of `ModulesMixin`. The
views carry the page texts, so the API and the web only map them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from meridian.application.ports import ModuleRow, NameTaken, RepoRow, SystemRow, SystemStore
from meridian.application.systems.model import SextantSettings, is_plan, systems_text
from meridian.application.systems.modules import ModulesMixin, ModuleView, RepoModules
from meridian.application.systems.planned import PlannedMixin
from meridian.application.systems.repos import (
    CheckState,
    CheckView,
    Proposer,
    ReposMixin,
    RepoState,
    ReposView,
    RepoView,
    ScanButton,
    ScanRefused,
    Tag,
    error_line,
    plural,
)
from meridian.application.systems.scan import ScanFailed, sextant_version
from meridian.application.trackers import TrackerSettings

__all__ = [
    "CheckState",
    "CheckView",
    "MemberView",
    "ModuleView",
    "Proposer",
    "RepoModules",
    "RepoState",
    "RepoView",
    "ReposView",
    "ScanButton",
    "ScanRefused",
    "SystemDetail",
    "SystemOverview",
    "SystemsService",
    "Tag",
]


@dataclass(frozen=True)
class MemberView:
    module: ModuleRow
    repo: RepoRow | None  # None: a planned module with no repo yet
    also_in: tuple[SystemRow, ...]  # the other systems that hold the module


@dataclass(frozen=True)
class SystemOverview:
    system: SystemRow
    members: tuple[MemberView, ...]
    tags: tuple[Tag, ...]
    planned_modules: tuple[str, ...] = ()  # plan rows noted for the system, planned members


@dataclass(frozen=True)
class SystemDetail:
    system: SystemRow
    members: tuple[MemberView, ...]
    addable: tuple[tuple[ModuleRow, RepoRow], ...]  # confirmed or not_found, not in this system
    add_why: str | None  # why `addable` is empty


def system_name(name: str) -> str:
    """The name as it is stored. Raises `ValueError` for a blank one."""
    if not name.strip():
        raise ValueError("A system needs a name")
    return name.strip()


class SystemsService(ReposMixin, ModulesMixin, PlannedMixin):
    def __init__(
        self,
        store: SystemStore,
        sextant: SextantSettings | None,
        scratch_dir: Path,
        time_cap_seconds: float,
        trackers: Mapping[str, TrackerSettings] | None = None,
    ) -> None:
        self._trackers = trackers or {}
        self._store = store
        self._sextant = sextant
        self._scratch_dir = scratch_dir
        self._time_cap = time_cap_seconds
        self._version = None
        self._version_error = "not read yet"
        self._tasks = set()
        self._proposer = None
        self._proposing = set()

    def _check_system(self, name: str, issues_url: str | None) -> tuple[str, str | None]:
        return system_name(name), self._issues(issues_url)

    def set_time_cap(self, seconds: float) -> None:
        """A settings save changed the default time cap; the next scan takes it."""
        self._time_cap = seconds

    def set_sextant(self, settings: SextantSettings | None) -> None:
        """A settings save changed `[sextant]`; the caller then calls `refresh_version()`."""
        self._sextant = settings

    def set_proposer(self, proposer: Proposer | None) -> None:
        """The agent turn that proposes a check command after each scan; None: no proposal."""
        self._proposer = proposer

    async def refresh_version(self) -> None:
        """Read `<command> --version` again (at start and after a settings change). The old
        version and reason stay until the new read ends."""
        if self._sextant is None:
            self._version = None
            return
        try:
            self._version = await sextant_version(self._sextant)
        except ScanFailed as error:
            self._version, self._version_error = None, str(error)
        except OSError as error:  # a command that cannot run, as a PermissionError
            self._version, self._version_error = None, error_line(error)

    # -- systems

    async def create_system(self, name: str, issues_url: str | None) -> SystemRow:
        name, issues_url = self._check_system(name, issues_url)
        try:
            return await self._store.create_system(name, issues_url)
        except NameTaken:
            raise NameTaken(f"A system named {name} exists") from None

    async def update_system(self, system_id: UUID, name: str, issues_url: str | None) -> SystemRow:
        await self._system(system_id)
        name, issues_url = self._check_system(name, issues_url)
        try:
            return await self._store.update_system(system_id, name, issues_url)
        except NameTaken:
            raise NameTaken(f"A system named {name} exists") from None

    async def delete_system(self, system_id: UUID) -> None:
        """A scan belongs to a repo, not to a system: a running scan does not stop it."""
        await self._system(system_id)
        await self._store.delete_system(system_id)

    # -- the modules of a system

    async def add_modules(self, system_id: UUID, module_ids: Sequence[UUID]) -> None:
        """The store checks each module's state and inserts, in one transaction."""
        await self._store.add_members(system_id, list(module_ids))

    async def remove_module(self, system_id: UUID, module_id: UUID) -> None:
        await self._system(system_id)
        await self._store.remove_member(system_id, module_id)

    # A repo name is unique among all repos, so the lookups below ignore membership.

    async def system_named(self, name: str) -> tuple[SystemRow, list[RepoRow]] | None:
        """The system with that name and all repos, or None when there is none."""
        for system in await self._store.systems():
            if system.name == name:
                return system, await self._store.repos()
        return None

    async def repos_of(self, system_id: UUID) -> list[RepoRow]:
        """The repos of the system's modules."""
        repos = {r.id: r for r in await self._store.repos()}
        members = set(await self._store.members(system_id))
        held = {m.repo_id for m in await self._all_modules(repos) if m.id in members}
        return [r for i, r in repos.items() if i in held]

    async def systems_text(self) -> str:
        """The systems with their members, and all repos, as the runs on a TDD get them
        (`model.systems_text`)."""
        systems = await self._store.systems()
        repos = {r.id: r for r in await self._store.repos()}
        everything = await self._all_modules(repos)
        views = await self._member_views(systems, repos, everything)
        held = {m.module.id for ms in views.values() for m in ms}
        loose = [
            _member_text(MemberView(m, _repo_of(m, repos), ()))
            for m in everything
            if m.state in ("confirmed", "planned", "not_found") and m.id not in held
        ]
        return systems_text(
            [
                (
                    f"{s.name} (planned)" if s.state == "planned" else s.name,
                    [_member_text(m) for m in views[s.id]],
                )
                for s in systems
            ],
            [(r.name, r.url) for r in repos.values()],
            loose,
        )

    # -- the pages

    async def systems_overview(self) -> list[SystemOverview]:
        """Each system with its members. No Git call: the tags come from the last scans."""
        systems = await self._store.systems()
        repos = {r.id: r for r in await self._store.repos()}
        everything = await self._all_modules(repos)
        views = await self._member_views(systems, repos, everything)
        plans = [m for m in everything if is_plan(m) and m.state == "proposed"]
        return [
            SystemOverview(
                s,
                views[s.id],
                _overview_tags(views[s.id], s),
                tuple(
                    sorted(
                        {m.name for m in plans if m.proposed_system_id == s.id}
                        | {m.module.name for m in views[s.id] if m.module.state == "planned"}
                    )
                ),
            )
            for s in systems
        ]

    async def system_detail(self, system_id: UUID) -> SystemDetail:
        system = await self._system(system_id)
        repos = {r.id: r for r in await self._store.repos()}
        members = (await self._member_views([system], repos, await self._all_modules(repos)))[
            system.id
        ]
        held = {m.module.id for m in members}
        usable = [
            m
            for m in await self._store.modules(list(repos))
            if m.state in ("confirmed", "not_found")
        ]
        addable = tuple(
            (m, repos[m.repo_id]) for m in usable if m.id not in held and m.repo_id is not None
        )
        why = (
            None
            if addable
            else f"Every confirmed module is in {system.name}."
            if usable
            else "Confirm modules in the Modules view first."
        )
        return SystemDetail(system, members, addable, why)

    # -- inside

    async def _system(self, system_id: UUID) -> SystemRow:
        found = await self._store.system(system_id)
        if found is None:
            raise LookupError(f"No system {system_id}")
        return found

    async def _all_modules(self, repos: Mapping[UUID, RepoRow]) -> list[ModuleRow]:
        """The modules of the repos, then the plan rows that have no repo."""
        return [*await self._store.modules(list(repos)), *await self._store.plan_rows()]

    async def _member_views(
        self, systems: Sequence[SystemRow], repos: Mapping[UUID, RepoRow], modules: list[ModuleRow]
    ) -> dict[UUID, tuple[MemberView, ...]]:
        placed = {m.id: m for m in modules}
        held = {s.id: await self._store.members(s.id) for s in systems}
        also = await self._store.systems_of_modules(
            sorted({i for ids in held.values() for i in ids})
        )
        return {
            sid: tuple(
                MemberView(
                    placed[i],
                    _repo_of(placed[i], repos),
                    tuple(s for s in also[i] if s.id != sid),
                )
                for i in ids
                if i in placed
            )
            for sid, ids in held.items()
        }


def _repo_of(module: ModuleRow, repos: Mapping[UUID, RepoRow]) -> RepoRow | None:
    return repos.get(module.repo_id) if module.repo_id else None


def _member_text(member: MemberView) -> str:
    module = member.module
    if module.state == "planned" or member.repo is None:  # only a plan row has no repo
        repo = f"repo {member.repo.name}" if member.repo else f"new repo {module.planned_repo}"
        return f"{module.name} (planned, {repo})"
    return f"{module.name} ({module.kind or 'kind not known'}, repo {member.repo.name})"


def _overview_tags(members: Sequence[MemberView], system: SystemRow) -> tuple[Tag, ...]:
    first = (Tag("you", "confirm the planned system"),) if system.state == "planned" else ()
    if not members:
        return (*first, Tag("none", "no modules"))
    lost = sum(m.module.state == "not_found" for m in members)
    if lost:
        return (
            *first,
            Tag("you", plural(lost, "module", "modules") + " not found in the last scan"),
        )
    if all(m.module.state == "planned" for m in members):  # no code yet: nothing to be current
        return first
    return (*first, Tag("ok", "current"))
