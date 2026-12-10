"""The clones of the development runs: one bare clone for each repo, one full clone for each run.

The agent writes in the run's clone and commits there; it never pushes. Every git command here
carries Meridian's own values for the settings that can run a program, so a hook or a
`core.fsmonitor` that the agent wrote in the clone never runs."""

import asyncio
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from meridian.application.development.ports import DevRunRow
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError, _git

_FETCH_TIMEOUT = 600.0
_TIMEOUT = 60.0
# Git reads these from the clone's own config, which the agent can write.
_OWN_VALUES = ("core.hooksPath=/dev/null", "core.fsmonitor=false")


@dataclass(frozen=True)
class RunFolder:
    root: Path
    repo: Path
    brief: Path
    report: Path
    #: The caches stay in the run folder, and git never asks for a password.
    env: dict[str, str]


@dataclass(frozen=True)
class CloneState:
    branch: str
    head: str
    commits: tuple[tuple[str, str], ...]  # (sha, subject) since the base, oldest first
    dirty: tuple[str, ...]


class Workspaces:
    def __init__(self, work_dir: Path) -> None:
        self._work_dir = work_dir
        self._locks: dict[UUID, asyncio.Lock] = {}

    def folder(self, run_id: UUID) -> RunFolder:
        root = self._work_dir / "runs" / str(run_id)
        cache = root / "cache"
        return RunFolder(
            root=root,
            repo=root / "repo",
            brief=root / "brief.md",
            report=root / "report.md",
            env={
                "UV_CACHE_DIR": str(cache / "uv"),
                "npm_config_cache": str(cache / "npm"),
                "GRADLE_USER_HOME": str(cache / "gradle"),
                "XDG_CACHE_HOME": str(cache / "xdg-cache"),
                "XDG_CONFIG_HOME": str(cache / "xdg-config"),
                "GIT_TERMINAL_PROMPT": "0",
            },
        )

    async def _git(
        self, cwd: Path | None, *args: str, timeout: float = _TIMEOUT, hide: Sequence[str] = ()
    ) -> str:
        pre = ["--no-optional-locks", "-C", str(cwd or self._work_dir)]
        for value in _OWN_VALUES:
            pre += ["-c", value]
        paths = {str(self._work_dir), str(self._work_dir.resolve()), *hide}
        # the longer path first: /private/tmp/x holds /tmp/x's text as a part
        return await _git(
            *args,
            timeout=timeout,
            hide=sorted(paths, key=len, reverse=True),
            pre=pre,
        )

    async def _identity(self) -> tuple[str, str]:
        # work_dir is in no repository, so this reads the owner's global config
        self._work_dir.mkdir(parents=True, exist_ok=True)
        try:
            name = (await self._git(None, "config", "--get", "user.name")).strip()
            email = (await self._git(None, "config", "--get", "user.email")).strip()
        except GitError:
            name = email = ""
        if not name or not email:
            raise GitError("Set git user.name and user.email")
        return name, email

    async def prepare(self, run: DevRunRow, repo: RepoRow) -> str:
        folder = self.folder(run.id)
        if folder.repo.exists():  # Start again: the commits stay
            return (
                run.base_sha
                or (
                    await self._git(folder.repo, "merge-base", run.branch, f"origin/{run.base_ref}")
                ).strip()
            )
        hide = [repo.url] if repo.url.startswith("/") else []
        name, email = await self._identity()
        bare = self._work_dir / "repos" / f"{repo.name}-{str(repo.id)[:8]}.git"
        tmp = folder.root / "repo.tmp"
        try:
            async with self._locks.setdefault(repo.id, asyncio.Lock()):
                await asyncio.to_thread(shutil.rmtree, tmp, True)
                folder.root.mkdir(parents=True, exist_ok=True)
                bare.parent.mkdir(parents=True, exist_ok=True)
                if not bare.exists():
                    await self._git(None, "init", "--bare", "--quiet", str(bare))
                ref = f"refs/heads/{run.base_ref}"
                await self._git(
                    bare,
                    "fetch",
                    "--quiet",
                    "--no-tags",
                    "--",
                    repo.url,
                    f"+{ref}:{ref}",
                    timeout=_FETCH_TIMEOUT,
                    hide=hide,
                )
                sha = (await self._git(bare, "rev-parse", f"{ref}^{{commit}}")).strip()
                await self._git(
                    None,
                    "clone",
                    "--quiet",
                    "--no-hardlinks",
                    "--no-checkout",
                    "--branch",
                    run.base_ref,
                    "--",
                    str(bare),
                    str(tmp),
                    timeout=_FETCH_TIMEOUT,
                    hide=hide,
                )
            await self._git(tmp, "checkout", "--quiet", "-b", run.branch, sha)
            await self._git(tmp, "config", "--local", "user.name", name)
            await self._git(tmp, "config", "--local", "user.email", email)
            await self._git(tmp, "config", "--local", "commit.gpgsign", "false")
            tmp.rename(folder.repo)  # the last step: a half-made clone never has this name
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, tmp, True)
            raise
        return sha

    async def state(self, run: DevRunRow) -> CloneState:
        repo = self.folder(run.id).repo
        branch = (await self._git(repo, "rev-parse", "--abbrev-ref", "HEAD")).strip()
        head = (await self._git(repo, "rev-parse", "HEAD")).strip()
        base = (
            run.base_sha
            or (await self._git(repo, "merge-base", "HEAD", f"origin/{run.base_ref}")).strip()
        )
        log = await self._git(repo, "log", "--reverse", "-z", "--format=%H%x1f%s", f"{base}..HEAD")
        commits = tuple(
            (sha, subject)
            for sha, _, subject in (x.partition("\x1f") for x in log.split("\0") if x)
        )
        # `all` never opens a nested repository or a submodule: their .git/config is the agent's
        status = await self._git(
            repo,
            "status",
            "--porcelain=v1",
            "-z",
            "--no-renames",
            "--untracked-files=all",
            "--ignore-submodules=all",
        )
        dirty = tuple(x[3:] for x in status.split("\0") if x)
        return CloneState(branch, head, commits, dirty)

    async def has_file(self, run: DevRunRow, path: str) -> bool:
        try:
            out = await self._git(self.folder(run.id).repo, "ls-tree", "-z", "HEAD", "--", path)
        except GitError:  # `../x` and a path outside the repository
            return False
        for entry in out.split("\0"):
            meta, _, name = entry.partition("\t")
            if name == path and meta.split()[:2] in (["100644", "blob"], ["100755", "blob"]):
                return True
        return False

    def deny_read(self, run_id: UUID) -> tuple[Path, ...]:
        runs = self._work_dir / "runs"
        others = sorted(p for p in runs.iterdir() if p.name != str(run_id)) if runs.is_dir() else []
        return (self._work_dir / "repos", *others)

    async def remove(self, run_id: UUID) -> None:
        await asyncio.to_thread(shutil.rmtree, self.folder(run_id).root, True)
