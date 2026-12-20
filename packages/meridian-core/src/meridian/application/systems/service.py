"""The Systems service (MERIDIAN-139, MERIDIAN-219): systems, the repos of `ReposMixin` with
their checks, states, the Scan button and the scan queue, and the modules of `ModulesMixin`. The
views carry the page texts, so the API and the web only map them."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from meridian.application.ports import NameTaken, RepoRow, ScanRow, SystemRow, SystemStore
from meridian.application.systems.model import SextantSettings, need_scan, systems_text
from meridian.application.systems.modules import ModulesMixin, ModuleView, RepoModules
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
    "ModuleView",
    "Proposer",
    "RepoModules",
    "RepoScans",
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
class RepoScans:
    repo: RepoRow
    last_ok: ScanRow | None
    last: ScanRow | None


@dataclass(frozen=True)
class SystemOverview:
    system: SystemRow
    repos: tuple[RepoScans, ...]
    tags: tuple[Tag, ...]
    last_scan_at: datetime | None


@dataclass(frozen=True)
class SystemDetail:
    system: SystemRow
    repos: tuple[RepoView, ...]
    sextant_version: str | None
    scan_button: ScanButton


class SystemsService(ReposMixin, ModulesMixin):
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
        if not name.strip():
            raise ValueError("A system needs a name")
        return name.strip(), self._issues(issues_url)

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

    # shortcut: until the system's modules decide its repos (Task 5 of MERIDIAN-219), each
    # lookup and page below gives a system every repo

    async def system_named(self, name: str) -> tuple[SystemRow, list[RepoRow]] | None:
        """The system with that name and its repos, or None when there is none."""
        for system in await self._store.systems():
            if system.name == name:
                return system, await self._store.repos()
        return None

    async def repo_names(self, system_name: str) -> list[str] | None:
        """The repo names of the system with that name, or None when there is none."""
        found = await self.system_named(system_name)
        return None if found is None else [repo.name for repo in found[1]]

    async def systems_text(self) -> str:
        """Each system with its repos, as the runs on a TDD get it (`model.systems_text`)."""
        repos = await self._store.repos()
        return systems_text([(system.name, repos) for system in await self._store.systems()])

    # -- the pages

    async def systems_overview(self) -> list[SystemOverview]:
        """Each system with its repos and their last scans. No Git call: a moved main is not
        known here, so the tags come from the last scans and the Sextant version only."""
        repos = await self._store.repos()
        last = await self._store.last_scans([r.id for r in repos])
        rows = tuple(RepoScans(r, *last[r.id]) for r in repos)
        never = sum(row.last is None for row in rows)
        needs = sum(
            row.last is not None
            and need_scan(row.last_ok, row.last, None, self._version) is not None
            for row in rows
        )
        tags = []
        if not rows:
            tags.append(Tag("none", "no repos"))
        elif any(row.last and row.last.state in ("queued", "running") for row in rows):
            tags.append(Tag("work", "scanning"))  # a queued first scan is not "current"
        else:
            if needs:
                tags.append(Tag("you", plural(needs, "repo needs a scan", "repos need a scan")))
            if never:
                tags.append(Tag("none", f"{never} never scanned"))
        ends = [row.last.finished_at for row in rows if row.last and row.last.finished_at]
        return [
            SystemOverview(
                system, rows, tuple(tags or [Tag("ok", "current")]), max(ends, default=None)
            )
            for system in await self._store.systems()
        ]

    async def system_detail(self, system_id: UUID) -> SystemDetail:
        system = await self._system(system_id)
        view = await self.repos_view()
        return SystemDetail(system, view.repos, view.sextant_version, view.scan_button)

    # -- inside

    async def _system(self, system_id: UUID) -> SystemRow:
        found = await self._store.system(system_id)
        if found is None:
            raise LookupError(f"No system {system_id}")
        return found
