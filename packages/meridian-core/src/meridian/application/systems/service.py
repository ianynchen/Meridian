"""The Systems service (MERIDIAN-139): systems and repos with their checks, the state of each
repo, the Scan button, and the scan queue (one scan at a time in Meridian, as a background
task). The views carry the page texts, so the API and the web only map them."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from meridian.application.ports import (
    DocumentInfo,
    DocumentText,
    NameTaken,
    RepoRow,
    ScanActive,
    ScanRow,
    SystemRow,
    SystemStore,
)
from meridian.application.systems.check_files import files_hash
from meridian.application.systems.git import GitError, remote_head
from meridian.application.systems.model import (
    Need,
    SextantSettings,
    check_branch,
    check_issues_url,
    check_repo_name,
    check_repo_url,
    name_from_url,
    need_scan,
    one_line,
    short,
    strip_userinfo,
    systems_text,
)
from meridian.application.systems.scan import ScanFailed, scan_repo, sextant_version
from meridian.application.tickets.model import TrackerSettings, parse_issues_link

logger = logging.getLogger(__name__)

_NOT_SET_UP = "Sextant is not set up in meridian.toml"
_CURRENT = "Every repo is current"
_SSH_DENIED = "Permission denied (publickey)"
_NOTHING_READ = "Sextant found nothing it reads here (it reads Java, Kotlin and Python)"
_ENRICH_OFF = "AI descriptions: off (no [sextant] profile)"

RepoState = Literal[
    "current", "needs a scan", "never scanned", "queued", "scanning", "failed", "cannot read main"
]


type Proposer = Callable[[RepoRow, Sequence[tuple[str, str]]], Awaitable[dict[str, object]]]
"""The agent turn that proposes a repo's check command from its check files: `{command, has_ci,
why, unsure}`, or an exception (stored as a one-line error)."""

CheckState = Literal["confirmed", "to confirm", "not set", "proposing"]


class ScanRefused(Exception):
    """The Scan button is off; the message is its text."""


@dataclass(frozen=True)
class Tag:
    """A state tag: `kind` is its colour meaning, `why` the muted line under it."""

    kind: Literal["ok", "work", "you", "none"]
    text: str
    why: str | None = None


@dataclass(frozen=True)
class CheckView:
    """The state of a repo's check command. `other`: the last scan proposes a command, and it
    differs from the confirmed one (the proposal never replaces it). `proposing`: the agent
    turn of the last scan is running, so the page reads on; a confirmed command keeps its
    state and tag, and any other repo takes the state `proposing`."""

    state: CheckState
    tag: Tag
    other: bool
    proposing: bool = False


@dataclass(frozen=True)
class ScanButton:
    on: bool
    why: str | None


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
class RepoView:
    repo: RepoRow
    last_ok: ScanRow | None
    last: ScanRow | None
    main_now: str | None
    read_error: str | None
    need: Need | None
    state: RepoState
    tag: Tag
    documents: tuple[DocumentInfo, ...]
    install_error: str | None  # "Dependencies not installed: <line>"
    enrich: str | None  # "AI descriptions: <reason>"
    nothing_read: str | None
    documents_from: str | None  # the short commit, when it is not main now
    check: CheckView


@dataclass(frozen=True)
class SystemDetail:
    system: SystemRow
    repos: tuple[RepoView, ...]
    sextant_version: str | None
    scan_button: ScanButton


def _scrubbed(proposed: dict[str, object], hide: Sequence[str]) -> dict[str, object]:
    """The proposal with no `user:password@` in a URL and no local path in any text: the
    agent may quote a DSN of a CI file, and the page and the store keep what it says."""

    def clean(value: object) -> object:
        if isinstance(value, str):
            for path in hide:
                value = value.replace(path, ".")
            return strip_userinfo(value)
        return [clean(v) for v in value] if isinstance(value, list) else value

    return {key: clean(value) for key, value in proposed.items()}


def _one_line(error: BaseException) -> str:
    """R4 for an error that is not a `ScanFailed`: `type: message`, one line, no userinfo."""
    text = f"{type(error).__name__}: {error}".splitlines()[0]
    return strip_userinfo(text)[:200]


def _check_view(repo: RepoRow, proposing: bool) -> CheckView:
    proposed = repo.check_proposed or {}
    command = proposed.get("command")
    if repo.check_confirmed_at is not None:
        other = isinstance(command, str) and command not in ("", repo.check_command)
        return CheckView("confirmed", Tag("ok", "check command confirmed"), other, proposing)
    if proposing:
        return CheckView("proposing", Tag("work", "proposing the check command"), False, True)
    if isinstance(command, str) and command:
        return CheckView("to confirm", Tag("you", "confirm the check command"), False)
    unsure = proposed.get("unsure")
    first = unsure[0] if isinstance(unsure, list) and unsure else None
    why = str(proposed.get("error") or first or "") or None
    return CheckView("not set", Tag("you", "set the check command", why), False)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


class SystemsService:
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
        self._version: str | None = None
        self._version_error = "not read yet"
        self._tasks: set[asyncio.Task[None]] = set()
        self._proposer: Proposer | None = None
        self._proposing: set[UUID] = set()  # repos whose agent turn is due or running

    def _issues(self, url: str | None) -> str | None:
        url = check_issues_url(url or None)
        if url is not None:
            parse_issues_link(url, self._trackers)  # a known host with a bad link raises
        return url

    def _check_system(self, name: str, issues_url: str | None) -> tuple[str, str | None]:
        if not name.strip():
            raise ValueError("A system needs a name")
        return name.strip(), self._issues(issues_url)

    def _check_repo(
        self, url: str, branch: str, issues_url: str | None
    ) -> tuple[str, str, str | None]:
        return check_repo_url(url), check_branch(branch), self._issues(issues_url)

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
            self._version, self._version_error = None, _one_line(error)

    # -- systems and repos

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
        await self._system(system_id)
        try:
            await self._store.delete_system(system_id)
        except ScanActive:
            raise ScanActive("Wait for the scan of this system to end") from None

    async def add_repo(
        self,
        system_id: UUID,
        url: str,
        branch: str,
        issues_url: str | None,
        name: str | None = None,
    ) -> RepoRow:
        system = await self._system(system_id)
        url, branch, issues_url = self._check_repo(url, branch, issues_url)
        name = check_repo_name(name or name_from_url(url))
        try:
            return await self._store.add_repo(system_id, url, branch, issues_url, name)
        except NameTaken:
            raise await self._taken(system, url, name) from None

    async def update_repo(
        self,
        system_id: UUID,
        repo_id: UUID,
        url: str,
        branch: str,
        issues_url: str | None,
        name: str | None = None,
    ) -> RepoRow:
        """`name` None keeps the repo's name."""
        system = await self._system(system_id)
        current = await self._repo(system_id, repo_id)
        url, branch, issues_url = self._check_repo(url, branch, issues_url)
        name = check_repo_name(name or current.name)
        if any(scan.repo_id == repo_id for scan in await self._store.active_scans()):
            raise ScanActive("Wait for the scan of this repo to end")
        try:
            return await self._store.update_repo(repo_id, url, branch, issues_url, name)
        except NameTaken:
            raise await self._taken(system, url, name, repo_id) from None

    async def confirm_check(
        self, system_id: UUID, repo_id: UUID, command: str, has_ci: bool
    ) -> RepoRow:
        """The owner confirms the check command (one line). It stays until the owner changes
        it or the repo's URL changes."""
        await self._repo(system_id, repo_id)
        command = command.strip()
        if len(command.splitlines()) != 1:
            raise ValueError("Give the check command in one line")
        return await self._store.confirm_check(repo_id, command, has_ci)

    async def system_named(self, name: str) -> tuple[SystemRow, list[RepoRow]] | None:
        """The system with that name and its repos, or None when there is none."""
        for system in await self._store.systems():
            if system.name == name:
                return system, await self._store.repos(system.id)
        return None

    async def repo_names(self, system_name: str) -> list[str] | None:
        """The repo names of the system with that name, or None when there is none."""
        found = await self.system_named(system_name)
        return None if found is None else [repo.name for repo in found[1]]

    async def systems_text(self) -> str:
        """Each system with its repos, as the runs on a TDD get it (`model.systems_text`)."""
        return systems_text(
            [
                (system.name, await self._store.repos(system.id))
                for system in await self._store.systems()
            ]
        )

    async def remove_repo(self, system_id: UUID, repo_id: UUID) -> None:
        await self._repo(system_id, repo_id)
        try:
            await self._store.remove_repo(repo_id)
        except ScanActive:
            raise ScanActive("Wait for the scan of this repo to end") from None

    async def document(
        self, system_id: UUID, repo_id: UUID, doc_id: UUID
    ) -> tuple[SystemRow, RepoRow, DocumentText]:
        """The document with its system and repo (the page's crumb and scan line)."""
        system = await self._system(system_id)
        repo = await self._repo(system_id, repo_id)
        found = await self._store.document(doc_id)
        if found is None or found.info.repo_id != repo_id:
            raise LookupError(f"No document {doc_id}")
        return system, repo, found

    # -- the pages

    async def systems_overview(self) -> list[SystemOverview]:
        """Each system with its repos and their last scans. No Git call: a moved main is not
        known here, so the tags come from the last scans and the Sextant version only."""
        overviews = []
        for system in await self._store.systems():
            repos = await self._store.repos(system.id)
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
                    text = _plural(needs, "repo needs a scan", "repos need a scan")
                    tags.append(Tag("you", text))
                if never:
                    tags.append(Tag("none", f"{never} never scanned"))
            ends = [row.last.finished_at for row in rows if row.last and row.last.finished_at]
            overviews.append(
                SystemOverview(
                    system, rows, tuple(tags or [Tag("ok", "current")]), max(ends, default=None)
                )
            )
        return overviews

    async def system_detail(self, system_id: UUID) -> SystemDetail:
        system = await self._system(system_id)
        views = await self._views(system_id)
        return SystemDetail(system, views, self._version, await self._button(views))

    async def start_scan(self, system_id: UUID) -> list[RepoRow]:
        """Queue each repo that needs a scan and scan them one after the other in the
        background. `ScanRefused` with the button's text when it is off."""
        await self._system(system_id)
        views = await self._views(system_id)
        button = await self._button(views)
        if not button.on:
            raise ScanRefused(button.why)
        assert self._sextant is not None and self._version is not None  # the button is on
        repos = [view.repo for view in views if view.need is not None]
        try:
            scans = await self._store.queue_scans([repo.id for repo in repos], self._version)
        except ScanActive:
            raise ScanRefused(await self._running_text(await self._store.active_scans())) from None
        task = asyncio.create_task(
            self._run_queue(list(zip(scans, repos, strict=True)), self._sextant, self._version)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return repos

    async def wait_idle(self) -> None:
        """Wait until every queue this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await asyncio.sleep(0)  # let the discard callbacks run

    async def aclose(self) -> None:
        """Stop the running queue; `meridian serve` fails its rows at the next start."""
        for task in self._tasks:
            task.cancel()
        await self.wait_idle()

    # -- inside

    async def _system(self, system_id: UUID) -> SystemRow:
        found = await self._store.system(system_id)
        if found is None:
            raise LookupError(f"No system {system_id}")
        return found

    async def _taken(
        self, system: SystemRow, url: str, name: str, own: UUID | None = None
    ) -> NameTaken:
        """Which of the two (URL, name) the store refused; the URL is told first."""
        repos = [r for r in await self._store.repos(system.id) if r.id != own]
        if any(repo.url == url for repo in repos):
            return NameTaken(f"The repo {url} is already in this system")
        return NameTaken(f"A repo named {name} is already in {system.name}")

    async def _repo(self, system_id: UUID, repo_id: UUID) -> RepoRow:
        for repo in await self._store.repos(system_id):
            if repo.id == repo_id:
                return repo
        raise LookupError(f"No repo {repo_id}")

    async def _views(self, system_id: UUID) -> tuple[RepoView, ...]:
        # the marks on both sides of the rows: a turn that ends or starts during this read (Git
        # can take seconds) still counts, so the page reads once more and does not stop too early
        proposing = set(self._proposing)
        repos = await self._store.repos(system_id)
        ids = [repo.id for repo in repos]
        last = await self._store.last_scans(ids)
        proposing |= self._proposing
        heads = await asyncio.gather(*(_head(repo) for repo in repos))
        documents: dict[UUID, list[DocumentInfo]] = {repo_id: [] for repo_id in ids}
        for doc in await self._store.documents(ids):
            documents[doc.repo_id].append(doc)
        return tuple(
            self._view(repo, *last[repo.id], *head, tuple(documents[repo.id]), repo.id in proposing)
            for repo, head in zip(repos, heads, strict=True)
        )

    def _view(
        self,
        repo: RepoRow,
        last_ok: ScanRow | None,
        last: ScanRow | None,
        main_now: str | None,
        read_error: str | None,
        documents: tuple[DocumentInfo, ...],
        proposing: bool,
    ) -> RepoView:
        # a repo whose main cannot be read does not count as needing a scan
        need = None if read_error else need_scan(last_ok, last, main_now, self._version)
        state: RepoState
        if last is not None and last.state == "running":
            state = "scanning"
            started = last.started_at.astimezone().strftime("%H:%M") if last.started_at else ""
            tag = Tag("work", "scanning", f"started {started}")
        elif last is not None and last.state == "queued":
            state, tag = "queued", Tag("work", "queued")
        elif read_error is not None:
            why = read_error
            if _SSH_DENIED in read_error:
                why += " Add the key to the SSH agent."
            state, tag = "cannot read main", Tag("you", "cannot read main", why)
        elif last is None:
            state, tag = "never scanned", Tag("none", "never scanned")
        elif need is not None:
            state = "failed" if last.state == "failed" else "needs a scan"
            tag = Tag("you", "needs a scan", need.reason)
        else:
            state, tag = "current", Tag("ok", "current")
        enrich_text = None
        documents_from = None  # the documents are from an older commit than main now
        if last_ok is not None:
            if last_ok.enrich and "error" in last_ok.enrich:
                enrich_text = f"AI descriptions: {last_ok.enrich['error']}"
            elif self._sextant is not None and self._sextant.auth is None and last_ok.modules:
                enrich_text = _ENRICH_OFF
            moved = main_now is not None and main_now != last_ok.commit
            failed = last is not None and last.state == "failed"
            if last_ok.commit and documents and (moved or failed):
                documents_from = short(last_ok.commit)
        return RepoView(
            repo=repo,
            last_ok=last_ok,
            last=last,
            main_now=main_now,
            read_error=read_error,
            need=need,
            state=state,
            tag=tag,
            documents=documents,
            install_error=(
                f"Dependencies not installed: {last_ok.install_error}"
                if last_ok and last_ok.install_error
                else None
            ),
            enrich=enrich_text,
            nothing_read=_NOTHING_READ if last_ok and last_ok.modules == 0 else None,
            documents_from=documents_from,
            check=_check_view(repo, proposing),
        )

    async def _button(self, views: Sequence[RepoView]) -> ScanButton:
        if self._sextant is None:
            return ScanButton(False, _NOT_SET_UP)
        if self._version is None:
            return ScanButton(False, f"Cannot read the Sextant version: {self._version_error}")
        if active := await self._store.active_scans():
            return ScanButton(False, await self._running_text(active))
        if any(view.need is not None for view in views):
            return ScanButton(True, None)
        unread = sum(view.state == "cannot read main" for view in views)
        if unread:
            return ScanButton(False, f"Main cannot be read for {_plural(unread, 'repo', 'repos')}")
        return ScanButton(False, _CURRENT)

    async def _running_text(self, scans: Sequence[ScanRow]) -> str:
        active = {scan.repo_id for scan in scans}
        for system in await self._store.systems():
            if any(repo.id in active for repo in await self._store.repos(system.id)):
                return f"A scan of {system.name} is running"
        return "A scan is running"  # it ended between the two reads

    def _due(self, repo: RepoRow, files: Sequence[tuple[str, str]]) -> bool:
        """A turn is due: a proposer, files, and files that changed or an error last time."""
        old = repo.check_proposed or {}
        same = old.get("files_hash") == files_hash(files) and "error" not in old
        return self._proposer is not None and bool(files) and not same  # same: nothing to redo

    async def _propose_check(self, repo: RepoRow, files: Sequence[tuple[str, str]]) -> None:
        """Store the proposer's answer, or its error as one line. It never fails the scan."""
        if self._proposer is None or not self._due(repo, files):
            return
        hide = (str(self._scratch_dir.resolve()), str(self._scratch_dir))
        try:
            try:
                proposed = _scrubbed(await self._proposer(repo, files), hide)
            except Exception as error:  # noqa: BLE001 - a failed proposal is data, not a failed scan
                # the owner reads it: the message only, no class name
                text = str(error).strip()
                if not text and isinstance(error, TimeoutError):  # asyncio gives no message
                    text = "the agent gave no answer in time"
                proposed = {"error": one_line(text.partition("\n")[0], hide)}
            await self._store.propose_check(
                repo.id, repo.url, {**proposed, "files_hash": files_hash(files)}
            )
        except Exception:  # the store is down: log it, go on
            logger.exception("could not store the check proposal of %s", repo.id)

    async def _run_queue(
        self, queued: list[tuple[ScanRow, RepoRow]], sextant: SextantSettings, version: str
    ) -> None:
        """Scan the repos one after the other. Any error fails that scan only: a scan row
        never stays `running` while Meridian runs."""
        for scan, repo in queued:
            try:
                await self._store.start_scan(scan.id)
                outcome = await scan_repo(
                    repo.url, repo.branch, sextant, self._scratch_dir, self._time_cap
                )
                if self._due(repo, outcome.check_files):
                    self._proposing.add(repo.id)  # before the save: no read sees neither state
                await self._store.finish_scan(
                    scan.id,
                    outcome.commit,
                    version,
                    outcome.modules,
                    outcome.enrich,
                    outcome.install_error,
                    outcome.documents,
                )
                await self._propose_check(repo, outcome.check_files)
            except Exception as error:  # noqa: BLE001 - any error fails this scan only
                text, commit = (
                    (str(error), error.commit)
                    if isinstance(error, ScanFailed)
                    else (_one_line(error), None)
                )
                try:
                    await self._store.fail_scan(scan.id, text, commit)
                except Exception:  # the store is down: log it, go on
                    logger.exception("could not record the failed scan %s", scan.id)
            finally:
                self._proposing.discard(repo.id)


async def _head(repo: RepoRow) -> tuple[str | None, str | None]:
    """(main now, None) or (None, Git's line)."""
    try:
        return await remote_head(repo.url, repo.branch, timeout=10), None
    except GitError as error:
        return None, str(error)
    except OSError as error:  # Git itself cannot run
        return None, _one_line(error)
