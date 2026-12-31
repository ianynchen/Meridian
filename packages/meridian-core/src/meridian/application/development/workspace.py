"""The clones of the development runs: one bare clone for each repo, one full clone for each run.

The agent writes in the run's clone and commits there; it never pushes. Git can run a program
for many settings of the clone's own config (hooks, filters, fsmonitor, gpg, uploadpack). So
Meridian runs no git command in a clone until `_check_clone` finds that `.git` is a plain folder
and its config holds only the keys that Meridian and `git clone` write. Meridian's own `-c`
values stay as a second lock."""

import asyncio
import contextlib
import errno
import json
import logging
import os
import re
import shutil
import sys
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError, run_git

logger = logging.getLogger(__name__)
_FETCH_TIMEOUT = 600.0
_TIMEOUT = 60.0
# Git reads these from the clone's own config, which the agent can write. `quotePath`: else a diff has
# codes in the place of each letter that is not ASCII in a path.
_OWN_VALUES = ("core.hooksPath=/dev/null", "core.fsmonitor=false", "core.quotePath=false")


# The keys that `git clone` and `prepare` write; any other key in a clone's config is refused.
_ALLOWED_KEYS = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
    r"|precomposeunicode|symlinks)"
    r"|extensions\.(objectformat|refstorage)"
    r"|remote\.origin\.(url|fetch|pushurl)"
    r"|branch\..+\.(remote|merge|rebase)"
    r"|user\.(name|email)"
    r"|commit\.gpgsign"
)
_CHANGED = "The git settings of the clone changed."
#: The root certificates as a file. In the macOS sandbox Go and uv cannot ask the system to check a
#: certificate (OSStatus -26276, live check); with this file they check it themselves.
_CERTS = Path("/etc/ssl/cert.pem")
#: `_CS_DARWIN_USER_TEMP_DIR` of macOS, which Python has no name for.
_USER_TEMP_DIR = 65537
_COMMAND_ENV = Path(__file__).with_name("command-env.sh")
#: The credential files and folders under the owner's home that a session never reads.
HOME_DENY = (
    ".config", ".ssh", ".claude", ".codex", ".aws", ".docker", ".npmrc", ".pypirc", ".netrc",
    ".git-credentials", ".zsh_history", ".bash_history", ".kube", ".gnupg", ".pgpass",
    ".cargo/credentials.toml", ".cargo/credentials",  # not all of it: rustup has its programs there
    ".m2/settings.xml", ".m2/settings-security.xml", ".gradle/gradle.properties", ".nuget/NuGet",
    ".microsoft/usersecrets",
    "Library/Keychains",  # else `security find-generic-password -w` shows a password (live check)
)  # fmt: skip
#: The empty file in the run folder while the clone is lent to a command (the old code, or new
#: files). The agent can write there: the name is one that nobody picks.
_MARKER = ".meridian-old-code"
_PATHS_AT_ONCE = 200
_GRADLE = {"gradlew", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}


class Clone(Protocol):
    """What the clone of a run or of a start check is made from. `base_sha`: None before the first
    `prepare`, and until a session of the run opened."""

    @property
    def id(self) -> UUID: ...
    @property
    def base_ref(self) -> str: ...
    @property
    def base_sha(self) -> str | None: ...
    @property
    def branch(self) -> str: ...


@dataclass(frozen=True)
class RunFolder:
    root: Path
    repo: Path
    brief: Path
    report: Path
    record: Path  # the full documents, for an id that the brief names and does not show
    #: The caches stay in the run folder, git never asks for a password, and each command reads
    #: `command-env.sh` first.
    env: dict[str, str]


@dataclass(frozen=True)
class Access:
    """What the owner's switch for Docker and local services gives a session or a command now."""

    local_ports: bool = False
    #: The Unix socket of Docker, with no link in its path. It gives a command all rights of Docker.
    docker: Path | None = None
    #: DOCKER_HOST, DOCKER_CONFIG and COMPOSE_PROJECT_NAME; empty without Docker.
    env: Mapping[str, str] = field(default_factory=dict)


NO_ACCESS = Access()


@dataclass(frozen=True)
class Permissions:
    """What the sandbox of a run permits besides its folder and its hosts."""

    #: A command may listen on a local port, and so also reach every local port of the machine.
    local_ports: bool = False
    #: A command may use the certificate service of macOS. A program can send data out through it.
    certificates: bool = False
    #: The glob patterns in the account's temp folder that a command may write (the names Swift
    #: and Xcode save through, macOS). Never the whole folder: `xcrun_db` and the sockets of `srt`
    #: are there. Swift outside the sandbox also starts programs from `TemporaryDirectory.*`
    #: (MERIDIAN-282).
    swift_temp: tuple[str, ...] = ()
    #: The Unix socket of Docker, and the variables that a command needs to use it.
    docker: Path | None = None
    env: Mapping[str, str] = field(default_factory=dict)

    def with_access(self, access: Access) -> "Permissions":
        return replace(
            self,
            local_ports=self.local_ports or access.local_ports,
            docker=access.docker,
            env=access.env,
        )


def user_temp() -> Path | None:
    """The real path of the temp folder that macOS gives the account; None on another system."""
    if sys.platform != "darwin":
        return None
    path = os.confstr(_USER_TEMP_DIR)
    return Path(os.path.realpath(path)) if path else None


#: The names in the account's temp folder that a Swift build and test write (traced with FSEvents
#: and the real sandbox). A folder and its contents are two patterns: `X.*/**` alone does not open
#: the subfolders. `TemporaryItems` is each atomic save of Foundation; `swift-generated-sources`
#: the macros of Swift Testing; `dsymutil-*` a release build. `xcmutate-*.log` is not
#: from Swift: the tool that plants bugs writes the output of its short commands there, whatever
#: TMPDIR says, and stops when it cannot.
_SWIFT_TEMP = (
    "swbuild.tmp.*", "swbuild.tmp.*/**/*",
    "TemporaryDirectory.*", "TemporaryDirectory.*/**/*",
    "dsymutil-*", "dsymutil-*/**/*",
    "swift-generated-sources", "TemporaryItems",
    "xcmutate-*.log",
)  # fmt: skip


#: The names that a build of an Xcode project writes there too: `actool` and `ibtoold` compile the
#: images, `<UUID>.storyboard` and `<UUID>.xib` are copies of the screens. Other programs also use a
#: UUID as a name, so a run can change those files (MERIDIAN-282).
_UUID = "????????-????-????-????-????????????"
_XCODE_TEMP = (
    "actool-*", "actool-*/**/*",
    "ibtoold-*", "ibtoold-*/**/*",
    "Untitled-*.uicatalog*",
    _UUID, f"{_UUID}/**/*", f"{_UUID}.storyboard", f"{_UUID}.xib",
)  # fmt: skip


def _temp_globs(names: Sequence[str]) -> tuple[str, ...]:
    temp = user_temp()
    return tuple(str(temp / name) for name in names) if temp else ()


def swift_temp_globs() -> tuple[str, ...]:
    """The allowWrite patterns Swift needs in the account's temp folder; () on another system."""
    return _temp_globs(_SWIFT_TEMP)


def xcode_temp_globs() -> tuple[str, ...]:
    """The patterns that an Xcode project needs besides those of Swift; () on another system."""
    return _temp_globs(_XCODE_TEMP)


def _has_xcode_project(paths: Sequence[str]) -> bool:
    return any(p.endswith(".xcodeproj/project.pbxproj") for p in paths)  # the project is a folder


def hide_of(folder: RunFolder) -> tuple[str, ...]:
    """The forms of the run folder that a text shows as `.`."""
    return (str(folder.root), os.path.realpath(folder.root))


@dataclass(frozen=True)
class CloneState:
    branch: str
    head: str
    commits: tuple[tuple[str, str], ...]  # (sha, subject) since the base, oldest first
    dirty: tuple[str, ...]


class Workspaces:
    def __init__(self, work_dir: Path, secret_files: Sequence[Path] = ()) -> None:
        """`secret_files`: Meridian's own configuration, token and key files. No run reads them."""
        self._work_dir = work_dir
        self.secret_files = tuple(secret_files)  # a settings save adds to them
        self._locks: dict[UUID, asyncio.Lock] = {}
        self._clone_locks: dict[UUID, asyncio.Lock] = {}  # one for each run's clone

    def folder(self, run_id: UUID) -> RunFolder:
        root = self._work_dir / "runs" / str(run_id)
        cache = root / "cache"
        certs = os.environ.get("SSL_CERT_FILE") or (str(_CERTS) if _CERTS.is_file() else None)
        return RunFolder(
            root=root,
            repo=root / "repo",
            brief=root / "brief.md",
            report=root / "report.md",
            record=root / "record",
            env={
                "UV_CACHE_DIR": str(cache / "uv"),
                "UV_TOOL_DIR": str(cache / "uv-tools"),  # `uvx` installs its tools here
                # the Kotlin daemon of Maven writes in the home folder and needs a local port
                "MAVEN_OPTS": f"-Dmaven.repo.local={cache / 'm2'} -Dkotlin.compiler.daemon=false",
                "npm_config_cache": str(cache / "npm"),
                "GRADLE_USER_HOME": str(cache / "gradle"),
                "GOPATH": str(cache / "go"),
                "GOCACHE": str(cache / "go-build"),
                "GOFLAGS": "-modcacherw",  # else its module folders are read-only for `remove`
                "GOLANGCI_LINT_CACHE": str(cache / "golangci-lint"),  # not XDG on macOS
                "CARGO_HOME": str(cache / "cargo"),
                "DOTNET_CLI_HOME": str(cache / "dotnet"),
                "NUGET_PACKAGES": str(cache / "nuget"),
                # MSBuild talks to a second process over a Unix socket: refused, and the build hangs
                "DOTNET_PROCESSOR_COUNT": "1",
                "UseSharedCompilation": "false",  # no compiler server: the build waits for it
                "DOTNET_CLI_USE_MSBUILD_SERVER": "0",  # the same for the server of MSBuild
                "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
                "DOTNET_NOLOGO": "1",
                # not in the clone: Swift clones the dependencies in it, and srt refuses each
                # write to a `.git/hooks` there
                "SWIFTPM_BUILD_DIR": str(cache / "swift-build"),
                "CLANG_MODULE_CACHE_PATH": str(cache / "clang"),
                "XDG_CACHE_HOME": str(cache / "xdg-cache"),
                "XDG_CONFIG_HOME": str(cache / "xdg-config"),
                "GIT_TERMINAL_PROMPT": "0",
                # each command reads it first, the agent program itself does not
                "CLAUDE_ENV_FILE": str(_COMMAND_ENV),
                **({"SSL_CERT_FILE": certs} if certs else {}),
            },
        )

    async def _git(
        self,
        cwd: Path | None,
        *args: str,
        timeout: float = _TIMEOUT,
        hide: Sequence[str] = (),
        bare: bool = False,
    ) -> str:
        """`cwd` is a clone of a run (or a bare clone with `bare`), or None for work_dir. A
        clone is named to git, which never searches for a git folder: the agent can write a
        `.git` or a config higher in the tree or at the clone's root."""
        pre = ["--no-optional-locks", "--literal-pathspecs", "-C", str(cwd or self._work_dir)]
        if cwd and not bare:
            pre += [f"--git-dir={cwd / '.git'}", f"--work-tree={cwd}"]
        for value in _OWN_VALUES:
            pre += ["-c", value]
        paths = {str(self._work_dir), str(self._work_dir.resolve()), *hide}
        # the longer path first: /private/tmp/x holds /tmp/x's text as a part
        return await run_git(
            *args,
            timeout=timeout,
            hide=sorted(paths, key=len, reverse=True),
            pre=pre,
        )

    def _mirror(self, repo: RepoRow) -> Path:
        return self._work_dir / "repos" / f"{repo.name}-{str(repo.id)[:8]}.git"

    async def _identity(self) -> tuple[str, str]:
        # work_dir is in no repository, so this reads the owner's global config
        self._work_dir.mkdir(parents=True, exist_ok=True)
        name = (await self._git(None, "config", "--default", "", "--get", "user.name")).strip()
        email = (await self._git(None, "config", "--default", "", "--get", "user.email")).strip()
        if not name or not email:
            raise GitError("Set git user.name and user.email")
        return name, email

    async def _check_clone(self, repo: Path) -> None:
        git_dir = repo / ".git"
        if not repo.is_dir():
            raise GitError("The clone of the run is missing.")
        config = git_dir / "config"
        if (
            git_dir.is_symlink()
            or not git_dir.is_dir()
            or (git_dir / "commondir").exists()
            or config.is_symlink()
            or not config.is_file()
        ):
            raise GitError(_CHANGED)
        keys = await self._git(
            None, "config", "--file", str(config), "--no-includes", "--name-only", "--list"
        )
        if not all(_ALLOWED_KEYS.fullmatch(k) for k in keys.splitlines()):
            raise GitError(_CHANGED)

    async def prepare(self, run: Clone, repo: RepoRow) -> str:
        folder = self.folder(run.id)
        if folder.repo.exists():  # Start again
            await self._check_clone(folder.repo)
            await self._repair(folder.root)  # a stop that the serve start could not repair
            if run.base_sha is not None:  # a session worked here: its commits stay
                return run.base_sha
            # no session opened, so no agent's work is here: take the new head of the base
            async with self._locks.setdefault(repo.id, asyncio.Lock()):
                await self._bring(run, repo, run.base_ref)
                ref = f"refs/heads/{run.base_ref}^{{commit}}"
                sha = (await self._git(self._mirror(repo), "rev-parse", ref, bare=True)).strip()
            await self.put_back(run, sha)
            return sha
        hide = [repo.url] if repo.url.startswith("/") else []
        name, email = await self._identity()
        bare = self._mirror(repo)
        tmp = folder.root / "repo.tmp"
        bare_tmp = bare.with_name(bare.name + ".tmp")
        try:
            async with self._locks.setdefault(repo.id, asyncio.Lock()):
                await asyncio.to_thread(shutil.rmtree, tmp, True)
                folder.root.mkdir(parents=True, exist_ok=True)
                bare.parent.mkdir(parents=True, exist_ok=True)
                # made under a temporary name: a bare folder that is there is complete
                await asyncio.to_thread(shutil.rmtree, bare_tmp, True)
                if not bare.exists():
                    await self._git(None, "init", "--bare", "--quiet", str(bare_tmp))
                    bare_tmp.rename(bare)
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
                    bare=True,
                )
                sha = (await self._git(bare, "rev-parse", f"{ref}^{{commit}}", bare=True)).strip()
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
            await self._git(tmp, "remote", "set-url", "--push", "origin", "no-push")
            tmp.rename(folder.repo)  # the last step: a half-made clone never has this name
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, tmp, True)
            raise
        return sha

    async def put_back(self, run: Clone, sha: str) -> None:
        """The clone of a run with no session on the run's branch at `sha`, without what came after
        it. A command can leave another branch checked out, and the reset moves only ours."""
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        await self._git(repo, "symbolic-ref", "HEAD", f"refs/heads/{run.branch}")
        await self._to_head(repo, sha)

    async def push(self, run: Clone, repo: RepoRow) -> Literal["pushed", "rejected"]:
        """Push the run's branch to the repo's URL, from the bare clone, never forced. The clone
        is checked first: `git fetch <clone>` runs the upload-pack of the clone's config.
        "rejected": the remote branch holds a commit that this branch does not (a rewrite)."""
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        hide = [repo.url] if repo.url.startswith("/") else []
        bare = self._mirror(repo)
        ref = f"refs/heads/{run.branch}"
        async with self._locks.setdefault(repo.id, asyncio.Lock()):
            await self._git(
                bare, "fetch", "--quiet", "--no-tags", "--", str(clone), f"+{ref}:{ref}",
                timeout=_FETCH_TIMEOUT, bare=True,
            )  # fmt: skip
            # `git push` names a refusal on its second line, and a GitError keeps one line: ask
            # for the remote tip first and refuse a non-fast-forward here.
            ls = await self._git(
                bare, "ls-remote", "--", repo.url, ref,
                timeout=_FETCH_TIMEOUT, hide=hide, bare=True,
            )  # fmt: skip
            remote = ls.split()[0] if ls.strip() else None
            if remote is not None and not await self._is_ancestor(bare, remote, ref):
                return "rejected"
            # a push that loses a race raises GitError: nothing is forced, so it is safe
            await self._git(
                bare, "push", "--quiet", "--", repo.url, f"{ref}:{ref}",
                timeout=_FETCH_TIMEOUT, hide=hide, bare=True,
            )  # fmt: skip
        return "pushed"

    async def _is_ancestor(self, bare: Path, commit: str, ref: str) -> bool:
        try:  # a commit that the bare clone lacks is not an ancestor
            await self._git(bare, "merge-base", "--is-ancestor", commit, ref, bare=True)
        except GitError:
            return False
        return True

    async def state(self, run: Clone) -> CloneState:
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        branch = (await self._git(repo, "branch", "--show-current")).strip()
        head = (await self._git(repo, "rev-parse", "HEAD")).strip()
        base = (
            run.base_sha
            or (await self._git(repo, "merge-base", "HEAD", f"origin/{run.base_ref}")).strip()
        )
        # the first parents: a base merge after the PR brings the base's commits, not the run's
        log = await self._git(
            repo, "log", "--first-parent", "--reverse", "-z", "--format=%H%x1f%s", f"{base}..HEAD"
        )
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

    async def has_file(self, run: Clone, path: str, ref: str = "HEAD") -> bool:
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        # the path comes from the agent's report: outside the tree, or empty, is not a file
        if not path or path.startswith("/") or ".." in path.split("/"):
            return False
        out = await self._git(repo, "ls-tree", "-z", ref, "--", path)
        for entry in out.split("\0"):
            meta, _, name = entry.partition("\t")
            if name == path and meta.split()[:2] in (["100644", "blob"], ["100755", "blob"]):
                return True
        return False

    async def blobs(self, run: Clone, ref: str | None, paths: Sequence[str]) -> dict[str, str]:
        """The id of the content of each of `paths` at a commit, or in the index with None; one that
        is not there is left out."""
        if not paths:
            return {}
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        if ref is None:
            out, at = await self._git(repo, "ls-files", "--stage", "-z", "--", *paths), 1
        else:
            out, at = await self._git(repo, "ls-tree", "-z", ref, "--", *paths), 2
        entries = (entry.partition("\t") for entry in out.split("\0") if entry)
        return {path: meta.split()[at] for meta, _, path in entries}

    async def _bring(self, run: Clone, repo: RepoRow, branch: str) -> None:
        """Fetch `branch` of the repo's URL into the mirror, then into the clone's
        `origin/<branch>`. The caller holds the repo's lock and has checked the clone."""
        clone = self.folder(run.id).repo
        hide = [repo.url] if repo.url.startswith("/") else []
        bare = self._mirror(repo)
        ref = f"refs/heads/{branch}"
        await self._git(
            bare, "fetch", "--quiet", "--no-tags", "--", repo.url, f"+{ref}:{ref}",
            timeout=_FETCH_TIMEOUT, hide=hide, bare=True,
        )  # fmt: skip
        await self._git(
            clone, "fetch", "--quiet", "--no-tags", "--", str(bare),
            f"+{ref}:refs/remotes/origin/{branch}", timeout=_FETCH_TIMEOUT,
        )  # fmt: skip

    async def follow(self, run: Clone, repo: RepoRow, sha: str) -> bool:
        """Bring a head that was pushed from outside into the clone, and fast-forward the clone to
        it when HEAD is its ancestor and nothing is uncommitted. True when HEAD is `sha` at the
        end. A `sha` that the fetch does not bring raises GitError."""
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        async with self._locks.setdefault(repo.id, asyncio.Lock()):
            await self._bring(run, repo, run.branch)
        await self._git(clone, "cat-file", "-e", f"{sha}^{{commit}}")
        head = await self.head(run)
        if head != sha and not (await self.state(run)).dirty:
            try:
                await self._git(clone, "merge-base", "--is-ancestor", head, sha)
            except GitError:  # a rewrite: the clone keeps its commits
                return False
            await self._git(clone, "merge", "--quiet", "--ff-only", sha)
            head = await self.head(run)
        return head == sha

    async def merge_base(self, run: Clone, repo: RepoRow, *, keep: bool = False) -> list[str]:
        """Merge `origin/<base>` into the branch. `[]` when the merge is made or not needed; on a
        conflict, the sorted conflicted paths, after `git merge --abort` (with `keep`, the merge
        stays in progress)."""
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        async with self._locks.setdefault(repo.id, asyncio.Lock()):
            await self._bring(run, repo, run.base_ref)
            try:
                await self._git(
                    clone, "merge", "--quiet", "--no-edit", "-m",
                    f"Merge origin/{run.base_ref} into {run.branch}", f"origin/{run.base_ref}",
                )  # fmt: skip
            except GitError:
                out = await self._git(clone, "diff", "--name-only", "-z", "--diff-filter=U")
                files = sorted(x for x in out.split("\0") if x)
                if not files:  # a failure that is no conflict
                    raise
                if not keep:
                    await self._git(clone, "merge", "--abort")
                return files
        return []

    async def reset(self, run: Clone, repo: RepoRow, sha: str) -> str:
        """Put the clone on the PR head `sha`: end a merge in progress, then, when HEAD is not
        `sha` or the tree has changes, `reset --hard` and remove the untracked files. Returns the
        tip of the branch that the fetch brought. A `sha` that the fetch does not bring raises
        GitError."""
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        async with self._locks.setdefault(repo.id, asyncio.Lock()):
            await self._bring(run, repo, run.branch)
            ref = f"refs/heads/{run.branch}"
            tip = (await self._git(self._mirror(repo), "rev-parse", ref, bare=True)).strip()
        await self._git(clone, "cat-file", "-e", f"{sha}^{{commit}}")
        await self.abort_merge(run)
        status = await self._git(clone, "status", "--porcelain", "--ignore-submodules=all")
        if await self.head(run) != sha or status.strip():
            await self._git(clone, "reset", "--quiet", "--hard", sha)
            await self._git(clone, "clean", "--quiet", "-fd")
        return tip

    async def merging(self, run: Clone) -> bool:
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        return (clone / ".git" / "MERGE_HEAD").exists()

    async def brought(self, run: Clone) -> list[str]:
        """The files that the merge in progress brings from the base branch, also the deleted ones;
        none when there is no merge."""
        if not await self.merging(run):
            return []
        repo = self.folder(run.id).repo
        since = (await self._git(repo, "merge-base", "HEAD", "MERGE_HEAD")).strip()
        return await self.changed_files(run, since, "MERGE_HEAD", deleted=True)

    async def abort_merge(self, run: Clone) -> None:
        if await self.merging(run):
            await self._git(self.folder(run.id).repo, "merge", "--abort")

    async def fork(self, run: Clone, repo: RepoRow) -> str:
        """The start of the run's own change: the merge base of HEAD and the base branch, read
        from the mirror (the clone's `origin/` refs are the agent's to write)."""
        clone = self.folder(run.id).repo
        await self._check_clone(clone)
        bare = self._mirror(repo)
        async with self._locks.setdefault(repo.id, asyncio.Lock()):
            ref = f"refs/heads/{run.base_ref}"
            base = (await self._git(bare, "rev-parse", ref, bare=True)).strip()
            # another run of the repo can have moved the mirror's base past what this clone holds
            await self._git(clone, "fetch", "--quiet", "--no-tags", "--", str(bare), base)
        return (await self._git(clone, "merge-base", base, "HEAD")).strip()

    async def permissions(
        self, run: Clone, *, swift_temp: bool, access: Access = NO_ACCESS
    ) -> Permissions:
        """Gradle needs local ports for its file locks, `dotnet test` for its test process, and
        .NET needs the certificate service for NuGet. On macOS Swift saves each file through a few
        names of the account's temp folder, whatever TMPDIR says; `swift_temp` is the owner's switch
        for it, and an Xcode project also gets the names of Xcode. Only a repo with Gradle at the
        root, or a C# project, a Swift package or an Xcode project in any folder, of its base commit
        gets them (owner rulings, MERIDIAN-168, MERIDIAN-274, MERIDIAN-278 and MERIDIAN-280): they
        also open the machine to the agent, so a file the agent commits never counts. `access`: what
        the switch for Docker and local services adds for each repo."""
        paths = await self._base_paths(run)
        csharp = any(p.endswith(".csproj") for p in paths)
        temp: tuple[str, ...] = ()
        if swift_temp and _has_xcode_project(paths):
            temp = swift_temp_globs() + xcode_temp_globs()
        elif swift_temp and any(PurePosixPath(p).name == "Package.swift" for p in paths):
            temp = swift_temp_globs()
        return Permissions(
            local_ports=csharp or not _GRADLE.isdisjoint(paths),
            certificates=csharp,
            swift_temp=temp,
        ).with_access(access)

    async def xcode_project(self, run: Clone) -> bool:
        """True when the base commit has an Xcode project in any folder; one that the agent commits
        never counts."""
        return _has_xcode_project(await self._base_paths(run))

    async def _base_paths(self, run: Clone) -> list[str]:
        if run.base_sha is None:
            return []
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        out = await self._git(repo, "ls-tree", "-r", "-z", "--name-only", run.base_sha)
        return out.split("\0")

    async def head(self, run: Clone) -> str:
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        return (await self._git(repo, "rev-parse", "HEAD")).strip()

    async def _diff(self, run: Clone, since: str, head: str, *opts: str) -> str:
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        # no config may run a program: --no-ext-diff and --no-textconv. The text is the agent's
        # own: the caller cleans it.
        return await self._git(
            repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", *opts, since, head, "--"
        )

    async def package(self, run: Clone, since: str, head: str, *, limit: int) -> str:
        """What the reviewer reads: the commits, the stat and the diff with 10 lines of context."""
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        log = await self._git(repo, "log", "--oneline", "--no-color", f"{since}..{head}", "--")
        stat = await self._diff(run, since, head, "--stat=200")
        diff = await self._diff(run, since, head, "-U10")
        text = f"{log}\n{stat}\n{diff}"
        if len(text) <= limit:
            return text
        return f"{text[:limit]}\nThe package is cut at {limit} characters: read the other files with the tools."

    async def diff0(self, run: Clone, since: str, head: str) -> str:
        return await self._diff(run, since, head, "-U0")

    async def changed_files(
        self, run: Clone, since: str, head: str, *, deleted: bool = False
    ) -> list[str]:
        """The files added or changed (a rename counts as its new name). With `deleted` also the
        deleted ones, so a rename gives both names."""
        only = () if deleted else ("--diff-filter=d",)
        out = await self._diff(run, since, head, "--name-only", "-z", "--no-renames", *only)
        return [x for x in out.split("\0") if x]

    async def numstat(self, run: Clone, since: str, head: str) -> dict[str, tuple[int, int]]:
        """(added, removed) lines of each file added or changed, in diff order; a binary file
        counts (0, 0) and a deleted file is left out."""
        out = await self._diff(
            run, since, head, "--numstat", "-z", "--no-renames", "--diff-filter=d"
        )
        stat: dict[str, tuple[int, int]] = {}
        for entry in out.split("\0"):
            if entry:
                added, removed, path = entry.split("\t", 2)
                stat[path] = (0, 0) if added == "-" else (int(added), int(removed))
        return stat

    async def text_at(self, run: Clone, ref: str, path: str) -> str | None:
        """The text of a file at a commit, or None when the path is no file there."""
        repo = self.folder(run.id).repo
        await self._check_clone(repo)
        if not path or path.startswith("/") or ".." in path.split("/"):
            return None
        out = await self._git(repo, "ls-tree", "-z", ref, "--", path)
        for entry in out.split("\0"):
            meta, _, name = entry.partition("\t")
            if name == path and meta.split()[:2] in (["100644", "blob"], ["100755", "blob"]):
                return await self._git(repo, "show", "--no-textconv", f"{ref}:{path}")
        return None

    async def instructions(self, run: Clone) -> str:
        """CLAUDE.md and AGENTS.md at the base commit. Not `origin/<base>`: the agent can move that
        ref in its clone, but not the hash that Meridian fetched."""
        if run.base_sha is None:
            return ""
        parts = []
        for name in ("CLAUDE.md", "AGENTS.md"):
            text = await self.text_at(run, run.base_sha, name)
            if text is not None:
                parts.append(f"## {name}\n{text}")
        return "\n\n".join(parts)

    @property
    def app_results(self) -> Path:
        """The answers of `AppTests`, one folder for each run."""
        return self._work_dir / "app-tests"

    def deny_read(self, run_id: UUID) -> tuple[Path, ...]:
        runs, results = self._work_dir / "runs", self.app_results
        names = {p.name for f in (runs, results) if f.is_dir() for p in f.iterdir()} - {str(run_id)}
        # the results of a run come later than its folder, so they need not exist now
        others = [f / name for f in (runs, results) for name in sorted(names)]
        home = [Path.home() / n for n in HOME_DENY]
        # Tradewind and `srt` also refuse the file that a link leads to
        return tuple(dict.fromkeys([self._work_dir / "repos", *others, *home, *self.secret_files]))

    def srt_settings(
        self,
        run: Clone,
        into: Path,
        *,
        allowed_domains: Sequence[str],
        permissions: Permissions,
        git_read_only: bool = False,
        sockets: Path | None = None,
    ) -> Path:
        """The agent's sandbox profile as `srt` settings in `into`: the same write folder, read
        deny list and network list. `into` is a new folder of Meridian's own outside the run
        folder: a check can write the run folder, so it could replace a profile there. With
        `git_read_only` the clone's `.git` is not writable: no commit, no moved head. `sockets`: a
        new folder of Meridian's own, with no link in its path, that the command can also write and
        where it can use Unix sockets."""
        folder = self.folder(run.id)
        network: dict[str, object] = {"allowedDomains": list(allowed_domains), "deniedDomains": []}
        if permissions.local_ports:
            network["allowLocalBinding"] = True
        if unix := [str(p) for p in (sockets, permissions.docker) if p]:
            network["allowUnixSockets"] = unix
        settings: dict[str, object] = {
            "filesystem": {
                "denyRead": [str(p) for p in self.deny_read(run.id)],
                "allowWrite": [
                    str(folder.root),
                    *permissions.swift_temp,
                    *([str(sockets)] if sockets else []),
                ],
                "denyWrite": [str(folder.repo / ".git")] if git_read_only else [],
            },
            "network": network,
        }
        if permissions.certificates:
            settings["enableWeakerNetworkIsolation"] = True
        path = into / "srt-settings.json"
        with path.open("x") as file:
            json.dump(settings, file)
        return path

    @contextlib.asynccontextmanager
    async def checkout(self, run: Clone, ref: str) -> AsyncIterator[Path]:
        """A detached checkout of `ref` in the run folder, for the scans that read files only: never
        the clone's working tree, which the checks can change. Removed after."""
        repo = self.folder(run.id).repo
        path = self.folder(run.id).root / "checkout"
        await self._check_clone(repo)
        await asyncio.to_thread(shutil.rmtree, path, True)  # a gate that was stopped
        await self._git(repo, "worktree", "prune")
        await self._git(repo, "worktree", "add", "--quiet", "--detach", str(path), ref)
        try:
            yield path
        finally:
            await asyncio.to_thread(shutil.rmtree, path, True)
            await self._git(repo, "worktree", "prune")

    @contextlib.asynccontextmanager
    async def old_code(
        self, run: Clone, base: str, head: str, keep: Callable[[str], bool]
    ) -> AsyncIterator[None]:
        """Each file that `base..head` adds, changes or deletes is as at `base`, except the paths
        that `keep` takes. After it, also after an error or a cancel, the clone is at `head`.
        A marker file lets `restore_left` repair a clone that a hard stop left on the old code."""
        folder = self.folder(run.id)
        # the added paths first: a file that became a folder, or a rename of the letter case on a
        # disk that ignores case, needs the new path gone before the old one comes back
        steps = []
        for only in ("A", "a"):
            out = await self._diff(
                run, base, head, "--name-only", "-z", "--no-renames", f"--diff-filter={only}"
            )
            steps.append([x for x in out.split("\0") if x and not keep(x)])
        async with self._lent(folder, head, []):
            for paths in steps:
                for i in range(0, len(paths), _PATHS_AT_ONCE):
                    await self._git(
                        folder.repo, "restore", f"--source={base}", "--staged", "--worktree", "--",
                        *paths[i : i + _PATHS_AT_ONCE],
                    )  # fmt: skip
            yield

    @contextlib.asynccontextmanager
    async def lent(self, run: Clone, head: str) -> AsyncIterator[None]:
        """The clone at `head`, for a tool that changes its files. After it, also after an error
        or a cancel, the clone is at `head` again."""
        folder = self.folder(run.id)
        async with self._lent(folder, head, []):
            await self._to_head(folder.repo, head)  # a check can leave changes
            yield

    @contextlib.asynccontextmanager
    async def scratch(
        self, run: Clone, head: str, files: Sequence[tuple[str, str]], *, wait: float
    ) -> AsyncIterator[None]:
        """The clone at `head` plus the new `files` (path, text), for one command. Each path is
        a new file inside the clone: a refusal is a ValueError and no file is written. After it,
        also after an error or a cancel, the clone is at `head` again and the files and the
        folders that were made for them are gone. Callers of one clone take turns; `wait` is the
        `loop.time()` after which a caller that has no turn gets a TimeoutError."""
        folder = self.folder(run.id)
        lock = self._clone_locks.setdefault(run.id, asyncio.Lock())
        async with asyncio.timeout_at(wait):
            await lock.acquire()
        try:
            own: list[Path] = []
            async with self._lent(folder, head, own):
                await self._to_head(folder.repo, head)
                targets = []
                for path, _ in files:
                    target = self._new_path(folder.repo, path)
                    if target in targets:
                        raise ValueError(f"{path} exists: give the path of a new file")
                    targets.append(target)
                for target, (_, text) in zip(targets, files, strict=True):
                    for parent in reversed(target.relative_to(folder.repo).parents[:-1]):
                        if not (folder.repo / parent).exists():
                            (folder.repo / parent).mkdir()
                            own.append(folder.repo / parent)
                    fd = os.open(
                        target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
                    )
                    own.append(target)
                    with os.fdopen(fd, "w") as file:
                        file.write(text)
                yield
        finally:
            lock.release()

    def change(self, run: Clone, path: str, old: str, new: str) -> None:
        """In a lent clone: `old`, which is in the file `path` one time, becomes `new`. A ValueError
        says why not, and then nothing changes."""
        target = self._inside(self.folder(run.id).repo, path)
        if target.is_symlink() or not target.is_file():
            raise ValueError(f"{path} is not a file")
        data, mode = target.read_bytes(), target.stat().st_mode & 0o777
        if (times := data.count(old.encode())) != 1:
            raise ValueError(f"`old` is {times} times in {path}")
        data = data.replace(old.encode(), new.encode())
        target.unlink()  # a new file: the old one can have a second name outside the clone
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "wb") as file:
            file.write(data)

    @staticmethod
    def _inside(repo: Path, path: str) -> Path:
        """The place of `path` in the clone, or a ValueError that says why not. `.git` at any
        level is outside: a file there is a hook or a setting, never code or a test."""
        parts = PurePosixPath(path).parts
        if (
            not parts
            or path.startswith("/")
            or "\0" in path
            or any(p == ".." or p.lower() == ".git" for p in parts)
        ):
            raise ValueError(f"{path} is not a path inside the repository")
        here = repo
        for part in parts[:-1]:
            here /= part
            if here.is_symlink():
                raise ValueError(f"{path} goes through a link")
        return here / parts[-1]

    @classmethod
    def _new_path(cls, repo: Path, path: str) -> Path:
        """The place of a new file in the clone, or a ValueError that says why not."""
        target = cls._inside(repo, path)
        folders = [repo / p for p in target.relative_to(repo).parents]
        if os.path.lexists(target) or any(p.exists() and not p.is_dir() for p in folders):
            raise ValueError(f"{path} exists: give the path of a new file")
        return target

    @contextlib.asynccontextmanager
    async def _lent(self, folder: RunFolder, head: str, own: list[Path]) -> AsyncIterator[None]:
        """The marker, then the body, then `_back` that no cancel stops: the clone is lent to a
        command and always put back. `own` is read at the end: the files and folders that the body
        made, in the order of their making."""
        marker = folder.root / _MARKER
        # the agent can write the folder: a link there is removed, never followed
        marker.unlink(missing_ok=True)
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
        try:
            yield
        finally:
            # the clean-up goes to its end also when this task is cancelled
            step = asyncio.ensure_future(self._back(folder.repo, marker, head, own))
            cancelled = None
            while not step.done():  # a cancel of `wait` does not cancel the step; one that
                try:  # comes again (an anyio scope sends it again and again) is kept for the end
                    await asyncio.wait([step])
                except asyncio.CancelledError as e:
                    cancelled = e
            if cancelled:
                if not step.cancelled() and (error := step.exception()):
                    # the cancel goes up; the marker stays for `restore_left`
                    logger.error("the clone was not put back", exc_info=error)
                raise cancelled
            step.result()

    async def _to_head(self, repo: Path, head: str) -> None:
        await self._check_clone(repo)
        # a git that was killed half way leaves its lock; Meridian's own git has ended
        (repo / ".git" / "index.lock").unlink(missing_ok=True)
        await self._git(repo, "reset", "--quiet", "--hard", head)
        await self._git(repo, "clean", "--quiet", "-fd")  # ignored files (node_modules) stay

    async def _back(self, repo: Path, marker: Path, head: str, own: Sequence[Path] = ()) -> None:
        """The clone at `head`, then the `own` files and folders gone (git ignores some of them),
        the last made first, and last the marker: until then a hard stop can still be repaired."""
        await self._to_head(repo, head)
        real = repo.resolve()
        for path in reversed(own):
            try:
                # the command can swap a folder for a link: remove only where the path is as it was
                if path.parent.resolve() == real / path.parent.relative_to(repo):
                    if path.is_dir() and not path.is_symlink():
                        path.rmdir()
                    else:
                        path.unlink()
            except FileNotFoundError:
                pass
            except OSError as e:
                if e.errno not in (errno.ENOTEMPTY, errno.EEXIST):  # a folder that holds more
                    logger.warning("%s was not removed: %s", path, e)
        marker.unlink(missing_ok=True)

    async def _repair(self, root: Path) -> bool:
        """Put the clone of a run folder back to its HEAD when the marker is there (a regular
        file: a link is never followed). The HEAD of the clone is the head to go back to."""
        marker, repo = root / _MARKER, root / "repo"
        if root.is_symlink() or repo.is_symlink() or marker.is_symlink() or not marker.is_file():
            return False
        await self._check_clone(repo)
        head = (await self._git(repo, "rev-parse", "HEAD")).strip()
        await self._back(repo, marker, head)
        return True

    async def restore_left(self) -> int:
        """At serve: each clone that a hard stop left lent to a command goes back to its HEAD (the
        restore does not move it). Returns how many. A run folder with no marker, or with a link,
        is never changed; a clone that git refuses is logged and left."""
        runs = self._work_dir / "runs"
        count = 0
        for root in sorted(runs.iterdir()) if runs.is_dir() else []:
            try:
                count += await self._repair(root)
            except (GitError, OSError) as e:
                logger.warning("the clone %s was not put back: %s", root.name, e)
        return count

    async def remove(self, run_id: UUID) -> None:
        await asyncio.to_thread(shutil.rmtree, self.folder(run_id).root, True)
