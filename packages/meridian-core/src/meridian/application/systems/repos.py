"""The repos of the Systems service (MERIDIAN-139, MERIDIAN-219): a repo belongs to no system. Its
checks, its state, the Scan button and the scan queue (one scan at a time in Meridian, as a
background task). `SystemsService` sets the state this mixin reads in its `__init__`."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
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
)
from meridian.application.systems.scan import ScanFailed, scan_repo
from meridian.application.trackers import TrackerSettings, parse_issues_link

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
"""The agent turn that proposes a repo's commands from its check files: `{command, start_command,
has_ci, why, unsure}`, or an exception (stored as a one-line error)."""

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
    state and tag, and any other repo takes the state `proposing`. `start_other`: the last scan
    proposes a start command, and it differs from the present one, also when there is none."""

    state: CheckState
    tag: Tag
    other: bool
    proposing: bool = False
    start_other: bool = False


@dataclass(frozen=True)
class ScanButton:
    on: bool
    why: str | None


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
class ReposView:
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


def error_line(error: BaseException) -> str:
    """R4 for an error that is not a `ScanFailed`: `type: message`, one line, no userinfo."""
    text = f"{type(error).__name__}: {error}".splitlines()[0]
    return strip_userinfo(text)[:200]


def _check_view(repo: RepoRow, proposing: bool) -> CheckView:
    start = (repo.check_proposed or {}).get("start_command")
    start_other = isinstance(start, str) and start not in ("", repo.start_command)
    return replace(_command_view(repo, proposing), start_other=start_other)


def _command_view(repo: RepoRow, proposing: bool) -> CheckView:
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


def plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


class ReposMixin:
    _store: SystemStore
    _sextant: SextantSettings | None
    _scratch_dir: Path
    _time_cap: float
    _trackers: Mapping[str, TrackerSettings]
    _version: str | None
    _version_error: str
    _tasks: set[asyncio.Task[None]]
    _proposer: Proposer | None
    _proposing: set[UUID]  # repos whose agent turn is due or running

    def _issues(self, url: str | None) -> str | None:
        url = check_issues_url(url or None)
        if url is not None:
            parse_issues_link(url, self._trackers)  # a known host with a bad link raises
        return url

    def _check_repo(
        self, url: str, branch: str, issues_url: str | None
    ) -> tuple[str, str, str | None]:
        return check_repo_url(url), check_branch(branch), self._issues(issues_url)

    async def add_repo(
        self, url: str, branch: str, issues_url: str | None, name: str | None = None
    ) -> RepoRow:
        url, branch, issues_url = self._check_repo(url, branch, issues_url)
        name = check_repo_name(name or name_from_url(url))
        try:
            return await self._store.add_repo(url, branch, issues_url, name)
        except NameTaken:
            raise await self._taken(url, name) from None

    async def update_repo(
        self,
        repo_id: UUID,
        url: str,
        branch: str,
        issues_url: str | None,
        name: str | None = None,
    ) -> RepoRow:
        """`name` None keeps the repo's name."""
        current = await self._repo(repo_id)
        url, branch, issues_url = self._check_repo(url, branch, issues_url)
        name = check_repo_name(name or current.name)
        if any(scan.repo_id == repo_id for scan in await self._store.active_scans()):
            raise ScanActive("Wait for the scan of this repo to end")
        try:
            return await self._store.update_repo(repo_id, url, branch, issues_url, name)
        except NameTaken:
            raise await self._taken(url, name, current) from None

    async def remove_repo(self, repo_id: UUID) -> None:
        """Refused while a module of the repo is in a system: the person removes it first."""
        await self._repo(repo_id)
        try:
            names = await self._store.remove_repo(repo_id)
        except ScanActive:
            raise ScanActive("Wait for the scan of this repo to end") from None
        if names:
            raise ValueError(f"Remove its modules from {', '.join(names)} first")

    async def confirm_check(
        self, repo_id: UUID, command: str, has_ci: bool, start_command: str | None = None
    ) -> RepoRow:
        """The owner confirms the check command (one line) and the start command (one line, or
        none). They stay until the owner changes them or the repo's URL changes."""
        await self._repo(repo_id)
        command = command.strip()
        if len(command.splitlines()) != 1:
            raise ValueError("Give the check command in one line")
        start_command = (start_command or "").strip() or None
        if start_command and len(start_command.splitlines()) != 1:
            raise ValueError("Give the start command in one line")
        return await self._store.confirm_check(repo_id, command, has_ci, start_command)

    async def document(self, repo_id: UUID, doc_id: UUID) -> tuple[RepoRow, DocumentText]:
        """The document with its repo (the page's crumb and scan line)."""
        repo = await self._repo(repo_id)
        found = await self._store.document(doc_id)
        if found is None or found.info.repo_id != repo_id:
            raise LookupError(f"No document {doc_id}")
        return repo, found

    async def repos_view(self) -> ReposView:
        views = await self._views()
        return ReposView(views, self._version, await self._button(views))

    async def start_scan(self) -> list[RepoRow]:
        """Queue each repo that needs a scan and scan them one after the other in the
        background. `ScanRefused` with the button's text when it is off."""
        views = await self._views()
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

    async def fail_left(self, reason: str) -> int:
        """Fail the scans that the last process left. For the start of Meridian only."""
        return await self._store.fail_active_scans(reason)

    async def aclose(self) -> None:
        """Stop the running queue; `meridian serve` fails its rows at the next start."""
        for task in self._tasks:
            task.cancel()
        await self.wait_idle()

    # -- inside

    async def _taken(self, url: str, name: str, own: RepoRow | None = None) -> NameTaken:
        """Which of the two (URL, name) the store refused; the URL is told first. A repo that
        keeps its URL is not refused for it."""
        others = [r for r in await self._store.repos() if own is None or r.id != own.id]
        if (own is None or own.url != url) and any(repo.url == url for repo in others):
            return NameTaken(f"The repo {url} is already in Systems")
        return NameTaken(f"A repo named {name} exists")

    async def _repo(self, repo_id: UUID) -> RepoRow:
        found = await self._store.repo(repo_id)
        if found is None:
            raise LookupError(f"No repo {repo_id}")
        return found

    async def _views(self) -> tuple[RepoView, ...]:
        # the marks on both sides of the rows: a turn that ends or starts during this read (Git
        # can take seconds) still counts, so the page reads once more and does not stop too early
        proposing = set(self._proposing)
        repos = await self._store.repos()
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
            return ScanButton(False, f"Main cannot be read for {plural(unread, 'repo', 'repos')}")
        return ScanButton(False, _CURRENT)

    async def _running_text(self, scans: Sequence[ScanRow]) -> str:
        active = {scan.repo_id for scan in scans}
        for repo in await self._store.repos():
            if repo.id in active:
                return f"A scan of {repo.name} is running"
        return "A scan is running"  # it ended between the two reads

    def _due(self, repo: RepoRow, files: Sequence[tuple[str, str]]) -> bool:
        """A turn is due: a proposer, files, and files that changed, an error last time or a
        proposal from before the start command."""
        old = repo.check_proposed or {}
        # an error has no start command
        same = old.get("files_hash") == files_hash(files) and "start_command" in old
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
                    repo.url,
                    repo.branch,
                    sextant,
                    self._scratch_dir,
                    self._time_cap,
                    repo_name=repo.name,
                )
                if self._due(repo, outcome.check_files):
                    self._proposing.add(repo.id)  # before the save: no read sees neither state
                await self._store.finish_scan(
                    scan.id,
                    outcome.commit,
                    version,
                    outcome.enrich,
                    outcome.install_error,
                    outcome.modules,
                )
                await self._propose_check(repo, outcome.check_files)
            except Exception as error:  # noqa: BLE001 - any error fails this scan only
                text, commit = (
                    (str(error), error.commit)
                    if isinstance(error, ScanFailed)
                    else (error_line(error), None)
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
        return None, error_line(error)
