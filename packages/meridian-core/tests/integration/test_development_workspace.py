"""The clones of the development runs, with real git in a temporary folder (no database)."""

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

import anyio
import pytest

from meridian.application.development import workspace
from meridian.application.development.findings import parse_diff, weakened_checks
from meridian.application.development.ports import DevRunRow
from meridian.application.development.workspace import (
    HOME_DENY,
    Permissions,
    Workspaces,
    swift_temp_globs,
    xcode_temp_globs,
)
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError

NONE = Permissions()
GRADLE = Permissions(local_ports=True)
CSHARP = Permissions(local_ports=True, certificates=True)
TEMP = Path("/temp/of/the/account")
# the narrow patterns under TEMP, as `swift_temp_globs` builds them
SWIFT_GLOBS = tuple(
    str(TEMP / n)
    for n in (
        "swbuild.tmp.*", "swbuild.tmp.*/**/*", "TemporaryDirectory.*",
        "TemporaryDirectory.*/**/*", "dsymutil-*", "dsymutil-*/**/*",
        "swift-generated-sources", "TemporaryItems", "xcmutate-*.log",
    )
)  # fmt: skip
SWIFT = Permissions(swift_temp=SWIFT_GLOBS)
UUID_GLOB = "????????-????-????-????-????????????"
XCODE_GLOBS = tuple(
    str(TEMP / n)
    for n in (
        "actool-*", "actool-*/**/*", "ibtoold-*", "ibtoold-*/**/*", "Untitled-*.uicatalog*",
        UUID_GLOB, f"{UUID_GLOB}/**/*", f"{UUID_GLOB}.storyboard", f"{UUID_GLOB}.xib",
    )
)  # fmt: skip
XCODE = Permissions(swift_temp=SWIFT_GLOBS + XCODE_GLOBS)


@pytest.fixture
def mac_temp(monkeypatch: pytest.MonkeyPatch) -> None:
    """The temp folder of the account on macOS, on each system that runs the tests."""
    monkeypatch.setattr(workspace, "user_temp", lambda: TEMP)


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = Owner\n\temail = owner@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return cfg


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    path = tmp_path / "origin"
    path.mkdir()
    sh(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a\n")
    sh(path, "add", ".")
    sh(path, "commit", "-q", "-m", "first")
    return path


@pytest.fixture
def ws(tmp_path: Path) -> Workspaces:
    return Workspaces(tmp_path / "work")


def make_repo(origin: Path) -> RepoRow:
    return RepoRow(
        id=uuid4(), name="app", url=str(origin), branch="main",
        issues_url=None,
    )  # fmt: skip


def make_run(repo: RepoRow) -> DevRunRow:
    now = datetime.now(UTC)
    return DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="c", work_order="w1", title="t", repo_id=repo.id, branch="meridian/w1",
        base_ref="main", base_sha=None, head_sha=None, state="waiting",
        tier_start="standard", tier_now="standard", session_id=None, report={},
        gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
        created_at=now, started_at=None, ended_at=None,
        rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
    )  # fmt: skip


async def test_prepare_makes_the_branch_base_and_identity(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    folder = ws.folder(run.id)
    assert base == sh(origin, "rev-parse", "HEAD")
    state = await ws.state(replace(run, base_sha=base))
    assert (state.branch, state.head, state.commits, state.dirty) == ("meridian/w1", base, (), ())
    assert sh(folder.repo, "config", "--local", "user.name") == "Owner"
    assert sh(folder.repo, "config", "--local", "commit.gpgsign") == "false"
    assert (folder.repo / "a.txt").exists()
    assert not (folder.repo / ".git" / "objects" / "info" / "alternates").exists()
    assert folder.env["GIT_TERMINAL_PROMPT"] == "0"
    own = {"GIT_TERMINAL_PROMPT", "CLAUDE_ENV_FILE", "GOFLAGS", "SSL_CERT_FILE",
           "DOTNET_PROCESSOR_COUNT", "UseSharedCompilation", "DOTNET_CLI_USE_MSBUILD_SERVER",
           "DOTNET_CLI_TELEMETRY_OPTOUT", "DOTNET_NOLOGO"}  # fmt: skip
    assert all(str(folder.root) in v for k, v in folder.env.items() if k not in own)
    assert (ws._work_dir / "repos" / f"app-{str(repo.id)[:8]}.git").is_dir()


def test_the_tools_keep_their_caches_and_installs_in_the_run_folder(ws: Workspaces) -> None:
    # the sandbox lets a command write only in the run folder (live check: `uvx` and `mvn`)
    folder = ws.folder(uuid4())
    cache = folder.root / "cache"
    assert folder.env["UV_TOOL_DIR"] == str(cache / "uv-tools")
    assert folder.env["MAVEN_OPTS"].split() == [
        f"-Dmaven.repo.local={cache / 'm2'}",
        "-Dkotlin.compiler.daemon=false",  # it writes in the home folder (live check)
    ]
    assert folder.env["GOPATH"] == str(cache / "go")
    assert folder.env["GOCACHE"] == str(cache / "go-build")
    assert folder.env["GOLANGCI_LINT_CACHE"] == str(cache / "golangci-lint")
    assert folder.env["CARGO_HOME"] == str(cache / "cargo")
    # Go makes its module folders read-only: `remove` could not delete the run folder
    assert folder.env["GOFLAGS"] == "-modcacherw"
    # not in the clone: srt never permits a write to `.git/hooks`, and Swift clones a dependency
    # in its build folder
    assert folder.env["SWIFTPM_BUILD_DIR"] == str(cache / "swift-build")
    assert folder.env["CLANG_MODULE_CACHE_PATH"] == str(cache / "clang")
    assert folder.env["DOTNET_CLI_HOME"] == str(cache / "dotnet")
    assert folder.env["NUGET_PACKAGES"] == str(cache / "nuget")


def test_a_dotnet_build_is_one_process_with_no_server(ws: Workspaces) -> None:
    # MSBuild talks to a second process over a Unix socket: the sandbox refuses it, and the build
    # hangs (live check)
    env = ws.folder(uuid4()).env
    assert env["DOTNET_PROCESSOR_COUNT"] == "1"
    assert env["UseSharedCompilation"] == "false"
    assert env["DOTNET_CLI_USE_MSBUILD_SERVER"] == "0"
    assert (env["DOTNET_CLI_TELEMETRY_OPTOUT"], env["DOTNET_NOLOGO"]) == ("1", "1")


def test_a_run_gets_the_certificate_file_that_go_and_uv_need(
    ws: Workspaces, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the macOS sandbox refuses the system's certificate check: OSStatus -26276 (live check)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    certs = tmp_path / "cert.pem"
    monkeypatch.setattr(workspace, "_CERTS", certs)
    assert "SSL_CERT_FILE" not in ws.folder(uuid4()).env  # this computer has no such file
    certs.write_text("")
    assert ws.folder(uuid4()).env["SSL_CERT_FILE"] == str(certs)
    monkeypatch.setenv("SSL_CERT_FILE", "/own/ca.pem")
    assert ws.folder(uuid4()).env["SSL_CERT_FILE"] == "/own/ca.pem"


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_the_java_tools_get_the_sandbox_proxy(ws: Workspaces, shell: str) -> None:
    # Java ignores HTTPS_PROXY, and its port and password are new in each session: the agent's
    # shell runs CLAUDE_ENV_FILE before each command (live check: Gradle and Maven pass with it,
    # fail without it)
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    folder = ws.folder(uuid4())
    cache = folder.root / "cache"
    env = {**folder.env, "PATH": os.environ["PATH"], "HTTPS_PROXY": "http://u:p4ss@127.0.0.1:51234"}
    script = '. "$CLAUDE_ENV_FILE" && printf %s "$MAVEN_ARGS"'
    done = subprocess.run(
        [shell, "-c", script], env=env, capture_output=True, text=True, check=True
    )
    # Maven 3.9 gets a 407 from the proxy when it downloads two files at one time (live check)
    one = "-Daether.connector.basic.threads=1"
    assert done.stdout == f"-s {cache / 'm2-settings.xml'} {one}"
    assert done.stderr == ""
    gradle = (cache / "gradle" / "gradle.properties").read_text().splitlines()
    for line in ("https.proxyHost=127.0.0.1", "https.proxyPort=51234", "https.proxyUser=u",
                 "https.proxyPassword=p4ss", "http.proxyHost=127.0.0.1",
                 "jdk.http.auth.tunneling.disabledSchemes="):  # fmt: skip
        assert f"systemProp.{line}" in gradle
    # the Kotlin daemon writes in the home folder: each build would print `e: Daemon … failed`
    assert "kotlin.compiler.execution.strategy=in-process" in gradle
    maven = (cache / "m2-settings.xml").read_text()
    https = "<protocol>https</protocol><host>127.0.0.1</host><port>51234</port>"
    assert f"{https}<username>u</username><password>p4ss</password>" in maven
    assert "<protocol>http</protocol>" in maven
    # on macOS Java ignores TMPDIR: its own temporary folder is refused in the sandbox
    env["JAVA_TOOL_OPTIONS"] = "-javaagent:srt.jar"  # as srt sets it
    script = '. "$CLAUDE_ENV_FILE" && printf %s "$JAVA_TOOL_OPTIONS"'
    done = subprocess.run(
        [shell, "-c", script], env=env, capture_output=True, text=True, check=True
    )
    assert done.stdout == f'-javaagent:srt.jar "-Djava.io.tmpdir={cache / "tmp"}"'
    assert (cache / "tmp").is_dir()


def test_without_a_proxy_the_env_file_does_nothing(ws: Workspaces) -> None:
    folder = ws.folder(uuid4())
    env = {**folder.env, "PATH": os.environ["PATH"]}
    # it runs before each command of the agent: no output, no error
    script = '. "$CLAUDE_ENV_FILE" && printf %s "${MAVEN_ARGS-unset}"'
    done = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True, check=True)
    assert (done.stdout, done.stderr) == ("unset", "")
    assert not (folder.root / "cache").exists()


BIN = Path(workspace.__file__).with_name("bin")


@pytest.mark.parametrize("shell", ["sh", "bash", "zsh"])
def test_on_macos_a_command_gets_only_the_programs_of_meridian_and_the_build_folder(
    ws: Workspaces, shell: str
) -> None:
    # nothing else changes: another home folder would reach Java, Swift and each other program
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    folder = ws.folder(uuid4())
    env = {**folder.env, "PATH": os.environ["PATH"], "HOME": "/the/owner"}

    def after(script: str) -> dict[str, str]:
        done = subprocess.run(
            [shell, "-euc", f"{script}env"], env=env, capture_output=True, text=True, check=True
        )
        assert done.stderr == ""
        return dict(line.split("=", 1) for line in done.stdout.splitlines())

    read = '. "$CLAUDE_ENV_FILE" && '
    new = {}
    if sys.platform == "darwin":
        new = {
            "PATH": f"{BIN}:{env['PATH']}",
            "MERIDIAN_APP_BUILD": str(folder.root / "cache" / "app-build"),
        }
    assert after(read) == after("") | new
    assert after(read * 2) == after("") | new  # two times: once in PATH


FIXED = [
    "-IDEPackageSupportDisableManifestSandbox=YES",
    "-IDEPackageSupportDisablePluginExecutionSandbox=YES",
    "-skipMacroValidation", "-skipPackagePluginValidation",
]  # fmt: skip


@pytest.mark.parametrize(
    ("args", "build_folder"),
    [(["-version"], False), (["-list"], False), (["-target", "Demo", "build"], False),
     (["build-for-testing", "-scheme", "My App", "-destination", "generic/platform=macOS"], True),
     (["-scheme", "Demo", "-derivedDataPath", "own dir"], False),
     (["-create-xcframework", "-library", "a.a", "-output", "A.xcframework"], None)],
)  # fmt: skip
def test_the_xcodebuild_of_a_run_adds_what_the_sandbox_needs(
    tmp_path: Path, args: list[str], build_folder: bool | None
) -> None:
    # the real one refuses -derivedDataPath without a scheme, and when it is there twice (live check)
    real = tmp_path / "real"
    real.write_text('#!/bin/sh\nenv\nfor a in "$@"; do echo "arg=$a"; done\nexit 65\n')
    real.chmod(0o755)
    text = (BIN / "xcodebuild").read_text()
    assert os.access(BIN / "xcodebuild", os.X_OK) and text.count("exec /usr/bin/xcodebuild") == 2
    bin_ = tmp_path / "pkg" / "bin"
    bin_.mkdir(parents=True)
    (bin_ / "xcodebuild").write_text(text.replace("/usr/bin/xcodebuild", str(real)))
    (bin_ / "xcodebuild").chmod(0o755)
    build = tmp_path / "my cache" / "app-build"
    done = subprocess.run(
        ["sh", "-c", 'xcodebuild "$@"', "sh", *args], check=False, capture_output=True, text=True,
        env={"PATH": f"{bin_}:{os.environ['PATH']}", "MERIDIAN_APP_BUILD": str(build)},
    )  # fmt: skip
    assert (done.returncode, done.stderr) == (65, "")
    lines = done.stdout.splitlines()
    own = ["-derivedDataPath", str(build)] if build_folder else []
    # -create-xcframework (None) refuses each option that it does not know (live check)
    fixed = [] if build_folder is None else FIXED
    assert [x[4:] for x in lines if x.startswith("arg=")] == [*args, *own, *fixed]
    got = dict(x.split("=", 1) for x in lines)
    assert got["CFFIXED_USER_HOME"] == str(build.parent / "home")
    assert got["SWIFTPM_MODULECACHE_OVERRIDE"] == str(build.parent / "swift-modules")
    config = Path(got["XCODE_XCCONFIG_FILE"])
    assert config.resolve() == (tmp_path / "pkg" / "sandbox.xcconfig").resolve()
    assert (BIN.parent / "sandbox.xcconfig").is_file()


@pytest.mark.parametrize(
    ("args", "link", "goes"),
    [(["build-for-testing", "-scheme", "My App"], None, True),
     (["-scheme", "My App", "build"], None, False),
     (["build-for-testing", "-scheme", "Kit", "-derivedDataPath", "own dir"], None, False),
     (["build-for-testing", "-scheme", "Kit"], "app-build", False),
     (["build-for-testing", "-scheme", "Kit"], "app-build/Build", False),
     (["build-for-testing", "-scheme", "Kit"], "app-build/Build/Products", False)],
)  # fmt: skip
def test_a_build_for_testing_removes_the_test_products_of_earlier_builds(
    tmp_path: Path, args: list[str], link: str | None, goes: bool
) -> None:
    # Xcode names the file by scheme and platform: a build that no test follows leaves its own
    cache, bin_ = tmp_path / "my cache", tmp_path / "bin"
    products = cache / "app-build" / "Build" / "Products"
    kept = [products / "Debug" / "Inner.xctestrun", products / "Shop.app"]
    for file in (*kept, old := products / "Kit 1.xctestrun", products / "Shop.xctestrun"):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("x")
    if link:
        (cache / link).rename(tmp_path / "elsewhere")
        (cache / link).symlink_to(tmp_path / "elsewhere")
    bin_.mkdir()
    text = (BIN / "xcodebuild").read_text().replace("/usr/bin/xcodebuild", "/usr/bin/true")
    (bin_ / "xcodebuild").write_text(text)
    env = {"PATH": os.environ["PATH"], "MERIDIAN_APP_BUILD": str(cache / "app-build")}
    for _ in range(2):  # the second time there is none
        done = subprocess.run(
            ["sh", str(bin_ / "xcodebuild"), *args], env=env, cwd=tmp_path, capture_output=True,
            text=True, check=False,
        )  # fmt: skip
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
        assert old.exists() is (products / "Shop.xctestrun").exists() is (not goes)
    assert all(file.exists() for file in kept)


def test_the_agent_program_itself_keeps_the_home_of_the_owner(ws: Workspaces) -> None:
    # its sign-in is there: with another home no session opens
    xcode = {"CFFIXED_USER_HOME", "SWIFTPM_MODULECACHE_OVERRIDE", "XCODE_XCCONFIG_FILE"}
    assert xcode.isdisjoint(ws.folder(uuid4()).env)


async def test_no_identity_fails(ws: Workspaces, origin: Path, owner_config: Path) -> None:
    owner_config.write_text("")
    repo = make_repo(origin)
    with pytest.raises(GitError, match="Set git user.name and user.email"):
        await ws.prepare(make_run(repo), repo)


async def test_two_runs_of_one_repo_at_once(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    a, b = make_run(repo), replace(make_run(repo), branch="meridian/w2")
    shas = await asyncio.gather(ws.prepare(a, repo), ws.prepare(b, repo))
    assert shas[0] == shas[1]
    assert (await ws.state(replace(b, base_sha=shas[1]))).branch == "meridian/w2"


async def test_start_again_keeps_the_commits(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "b.txt").write_text("b\n")
    sh(clone, "add", ".")
    sh(clone, "commit", "-q", "-m", "add b")
    (clone / "scratch dé.txt").write_text("x")
    assert await ws.prepare(replace(run, base_sha=base), repo) == base  # after a session
    state = await ws.state(replace(run, base_sha=base))
    assert [s for _, s in state.commits] == ["add b"]
    assert state.dirty == ("scratch dé.txt",)
    assert await ws.has_file(run, "b.txt")


def commit_in(path: Path, name: str, text: str = "x\n") -> str:
    (path / name).parent.mkdir(exist_ok=True)
    (path / name).write_text(text)
    sh(path, "add", name)
    sh(path, "commit", "-q", "-m", name)
    return sh(path, "rev-parse", "HEAD")


async def test_put_back_takes_the_clone_to_a_checked_head(ws: Workspaces, origin: Path) -> None:
    """A session stopped on another branch, with a commit and with open changes."""
    repo = make_repo(origin)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    checked = commit_in(clone, "tests/test_a.py")
    sh(clone, "checkout", "-q", "-b", "other")
    commit_in(clone, "src/b.py")
    (clone / "tests" / "test_a.py").write_text("changed\n")
    (clone / "left.txt").write_text("x\n")
    await ws.put_back(run, checked)
    state = await ws.state(run)
    assert (state.branch, state.head, state.dirty) == (run.branch, checked, ())
    assert not (clone / "src" / "b.py").exists()


async def test_blobs_shows_each_change_of_a_file(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    run = make_run(repo)
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    names = ["tests/a [1].py", "tests/b.py", "tests/c.py"]
    for name in names:
        commit_in(clone, name, f"{name}\n")
    before = await ws.blobs(run, await ws.head(run), names)
    assert before.keys() == set(names)
    commit_in(clone, names[0], "changed\n")
    sh(clone, "mv", names[1], "tests/moved.py")
    sh(clone, "commit", "-q", "-m", "move")
    after = await ws.blobs(run, await ws.head(run), names)
    assert after.keys() == {names[0], names[2]}
    assert after[names[0]] != before[names[0]] and after[names[2]] == before[names[2]]
    assert await ws.blobs(run, "HEAD", []) == {}


async def test_start_again_with_no_session_goes_to_the_new_base(
    ws: Workspaces, origin: Path
) -> None:
    commit_in(origin, ".gitignore", "node_modules/\n")
    repo = make_repo(origin)
    run = make_run(repo)
    await ws.prepare(run, repo)
    new = commit_in(origin, "c.txt")
    clone = ws.folder(run.id).repo
    (clone / "a.txt").write_text("changed\n")
    (clone / "x.txt").write_text("x")
    (clone / "node_modules").mkdir()
    (clone / "node_modules" / "y").write_text("y")
    assert await ws.prepare(run, repo) == new
    state = await ws.state(replace(run, base_sha=new))
    assert (state.branch, state.head, state.commits, state.dirty) == ("meridian/w1", new, (), ())
    assert (clone / "a.txt").read_text() == "a\n"
    assert not (clone / "x.txt").exists()
    assert (clone / "node_modules" / "y").exists()


async def test_start_again_after_a_stop_in_the_check_goes_to_the_new_base(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    repo = make_repo(origin)
    run = make_run(repo)
    base = await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    stuck = ws.scratch(run, base, [], wait=asyncio.get_running_loop().time() + 30)
    await stuck.__aenter__()  # kept: a hard stop
    (clone / "a.txt").write_text("changed\n")
    sh(clone, "checkout", "-q", "-b", "other")  # the check command left another branch
    (clone / ".git" / "index.lock").touch()
    new = commit_in(origin, "c.txt")
    again = Workspaces(tmp_path / "work")
    assert await again.prepare(run, repo) == new
    state = await again.state(replace(run, base_sha=new))
    assert (state.branch, state.head, state.dirty) == ("meridian/w1", new, ())
    assert sh(clone, "rev-parse", "other") == base  # only the run's branch moves
    assert not marker(ws, run).exists()


async def test_new_base_commit_is_in_the_next_run(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    await ws.prepare(make_run(repo), repo)
    (origin / "c.txt").write_text("c\n")
    sh(origin, "add", ".")
    sh(origin, "commit", "-q", "-m", "second")
    run2 = make_run(repo)
    assert await ws.prepare(run2, repo) == sh(origin, "rev-parse", "HEAD")
    assert (ws.folder(run2.id).repo / "c.txt").exists()


async def test_a_failed_fetch_leaves_no_clone_and_no_path(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    repo = replace(make_repo(origin), url=str(tmp_path / "missing"))
    run = make_run(repo)
    with pytest.raises(GitError) as err:
        await ws.prepare(run, repo)
    assert str(tmp_path) not in str(err.value)
    assert not ws.folder(run.id).repo.exists()
    assert not (ws.folder(run.id).root / "repo.tmp").exists()


@pytest.mark.parametrize(
    ("name", "expected"),
    [("gradlew", GRADLE), ("build.gradle.kts", GRADLE), ("settings.gradle", GRADLE),
     ("pom.xml", NONE), ("sub/build.gradle", NONE),
     ("Shop.csproj", CSHARP), ("src/My Shop/Shop.csproj", CSHARP),
     ("Shop.sln", NONE), ("src/Price.cs", NONE), ("Shop.csproj.md", NONE),
     ("Shop.csproj/a.txt", NONE),
     ("Package.swift", SWIFT), ("libs/My Shop/Package.swift", SWIFT),
     ("Sources/Price.swift", NONE), ("MyPackage.swift", NONE), ("Package.swift/a.txt", NONE),
     ("Demo.xcodeproj/project.pbxproj", XCODE), ("ios/My App.xcodeproj/project.pbxproj", XCODE),
     ("Demo.xcodeproj", NONE), ("Demo.xcodeproj.md", NONE), ("project.pbxproj", NONE),
     ("Demo.xcworkspace/contents.xcworkspacedata", NONE)],
)  # fmt: skip
async def test_only_a_gradle_a_csharp_a_swift_or_an_xcode_repo_gets_permissions(
    ws: Workspaces, origin: Path, mac_temp: None, name: str, expected: Permissions
) -> None:
    # owner rulings: local ports (MERIDIAN-168) open every local port of the machine to the agent,
    # through the certificate service (MERIDIAN-274) a program can send data out, and in the temp
    # folder (MERIDIAN-278) a run can change the files of other programs
    (origin / name).parent.mkdir(parents=True, exist_ok=True)
    (origin / name).write_text("x\n")
    sh(origin, "add", ".")
    sh(origin, "commit", "-q", "-m", "build")
    repo = make_repo(origin)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    assert await ws.permissions(run, swift_temp=True) == expected
    assert await ws.xcode_project(run) == (expected == XCODE)
    # the switch is for the temp folder only
    off = replace(expected, swift_temp=())
    assert await ws.permissions(run, swift_temp=False) == off


def test_the_swift_temp_patterns_match_only_swifts_own_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the whole point of the narrow permission: a socket or control file of a program outside the
    # sandbox (srt's proxy, xcrun's db, a tempfile folder) is not matched, so a Swift run cannot
    # swap it; `X.*/**` alone does not open the subfolders, so each folder needs two patterns
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr("os.confstr", lambda name: str(TEMP) + "/")
    globs = swift_temp_globs()
    assert globs == SWIFT_GLOBS

    def matched(name: str) -> bool:
        return any(PurePosixPath(str(TEMP / name)).full_match(g) for g in globs)

    # the names Swift writes
    for name in (
        "swbuild.tmp.ab",
        "swbuild.tmp.ab/x/y.o",
        "TemporaryDirectory.ab",
        "TemporaryDirectory.ab/z",
        "dsymutil-1a2b",
        "swift-generated-sources",
        "TemporaryItems",
        "xcmutate-1A2B.log",
        "xcmutate-xcrun-1A2B.log",
    ):
        assert matched(name), name
    # a socket or control file of a program outside the sandbox, or a name next to Swift's own:
    # never matched (an exact name like swift-generated-sources does not cover a longer name)
    for name in (
        "srt-mux-123-0.sock",
        "xcrun_db",
        "tmp0a1b2c",
        "tradewind-tp-xyz",
        "srt-settings.json",
        "gitleaks.json",
        "swift-generated-sources.x",
        "xcmutate-1A2B",
    ):
        assert not matched(name), name


def test_the_xcode_temp_patterns_match_only_xcodes_own_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr("os.confstr", lambda name: str(TEMP) + "/")
    globs = xcode_temp_globs()
    assert globs == XCODE_GLOBS

    def matched(name: str) -> bool:
        return any(PurePosixPath(str(TEMP / name)).full_match(g) for g in globs)

    one = str(uuid4()).upper()
    for name in (
        "actool-1a", "actool-1a/x/y", "ibtoold-1a", "ibtoold-1a/x", "Untitled-1.uicatalog",
        "Untitled-1.uicatalog-journal", one, f"{one}/x/y.png", f"{one}.storyboard", f"{one}.xib",
    ):  # fmt: skip
        assert matched(name), name
    # what decides which program runs outside, the sockets of the sandbox, and the names that the
    # gate and the engine give their own files and folders
    for name in (
        "xcrun_db", "xcrun_db-AbC123", "srt-mux-1-0.sock", "srt-settings.json", "tmp0a1b2c3d",
        "tmp0a1b2c3d/srt-settings.json", "tradewind-tp-xyz", "tradewind-tp-xyz/s.sock",
        "scan-0a1b2c3d", "gitleaks.json", f"{one}.sock", f"x{one}", "Untitled-1",
    ):  # fmt: skip
        assert not matched(name), name


@pytest.mark.parametrize("name", ["Package.swift", "Demo.xcodeproj/project.pbxproj"])
async def test_a_swift_repo_gets_no_permission_on_another_system(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    (origin / name).parent.mkdir(exist_ok=True)
    commit(origin, name, "x\n", "build")
    repo = make_repo(origin)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    assert await ws.permissions(run, swift_temp=True) == NONE


def test_the_temp_folder_is_the_real_path_that_macos_gives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the sandbox compares real paths, and macOS gives a path with a link in it
    real = tmp_path.resolve() / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    asked: list[int] = []

    def confstr(name: int) -> str:
        asked.append(name)
        return f"{tmp_path}/link/"

    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr("os.confstr", confstr)
    assert workspace.user_temp() == real
    assert asked == [65537]  # _CS_DARWIN_USER_TEMP_DIR in unistd.h


@pytest.mark.parametrize(
    "name", ["gradlew", "Shop.csproj", "Package.swift", "Demo.xcodeproj/project.pbxproj"]
)
async def test_a_file_that_the_agent_commits_gives_no_permission(
    ws: Workspaces, origin: Path, mac_temp: None, name: str
) -> None:
    # the repo's own content decides, never a commit of the agent (a later session would get it)
    repo = make_repo(origin)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    (clone / name).parent.mkdir(exist_ok=True)
    (clone / name).write_text("x\n")
    sh(clone, "add", name)
    sh(clone, "commit", "-q", "-m", "build")
    assert await ws.permissions(run, swift_temp=True) == NONE
    # git shows the second commit in place of the first, unless it is told not to
    sh(clone, "replace", run.base_sha, "HEAD")
    assert await ws.permissions(run, swift_temp=True) == NONE
    assert not await ws.xcode_project(run)


async def test_a_cancel_leaves_no_clone(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the cancel comes at a known step (the clone is made, not yet in place): a fixed sleep let
    # a fast machine finish `prepare` first
    repo, run = make_repo(origin), make_run(make_repo(origin))
    at_checkout = asyncio.Event()
    real = ws._git

    async def git(cwd: Path | None, *args: str, **kwargs: Any) -> str:
        if args[0] == "checkout":
            at_checkout.set()
            await asyncio.Event().wait()
        return await real(cwd, *args, **kwargs)

    monkeypatch.setattr(ws, "_git", git)
    task = asyncio.create_task(ws.prepare(run, repo))
    await asyncio.wait_for(at_checkout.wait(), 30)  # a failure before checkout fails fast
    folder = ws.folder(run.id)
    assert (folder.root / "repo.tmp").exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not folder.repo.exists()
    assert not (folder.root / "repo.tmp").exists()


async def test_agent_written_hooks_and_config_never_run(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    run = replace(run, base_sha=base)
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    script = f"#!/bin/sh\ntouch {proof}\n"
    for name in ("pre-commit", "post-checkout", "fsmonitor"):
        hook = clone / ".git" / "hooks" / name
        hook.write_text(script)
        hook.chmod(0o755)
    (clone / "n.txt").write_text("n")
    await ws.state(run)
    await ws.has_file(run, "a.txt")
    assert not proof.exists()


async def test_nested_repository_is_not_opened(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    inner = ws.folder(run.id).repo / "inner"
    inner.mkdir()
    sh(inner, "init", "-q")
    proof = ws.folder(run.id).root / "ran"
    sh(inner, "config", "core.fsmonitor", f"touch {proof}; echo")
    assert (await ws.state(run)).dirty == ("inner/",)
    assert not proof.exists()


async def test_has_file_is_from_the_head(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "new.txt").write_text("x")  # on the disk, not in the head
    assert await ws.has_file(run, "a.txt")
    assert not await ws.has_file(run, "new.txt")
    assert not await ws.has_file(run, "../x")
    assert not await ws.has_file(run, "/etc/passwd")
    assert not await ws.has_file(run, ".")


@pytest.fixture
def remote(tmp_path: Path, origin: Path) -> Path:
    path = tmp_path / "remote.git"
    sh(tmp_path, "clone", "-q", "--bare", str(origin), str(path))
    return path


def hand_clone(tmp_path: Path, remote: Path) -> Path:
    other = tmp_path / "other"
    sh(tmp_path, "clone", "-q", str(remote), str(other))
    return other


def commit(path: Path, name: str, text: str, message: str) -> str:
    (path / name).write_text(text)
    sh(path, "add", ".")
    sh(path, "-c", "user.name=O", "-c", "user.email=o@x", "commit", "-q", "-m", message)
    return sh(path, "rev-parse", "HEAD")


async def pushed_run(ws: Workspaces, remote: Path) -> tuple[RepoRow, DevRunRow]:
    repo = make_repo(remote)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    commit(clone, "mine.txt", "m\n", "mine")
    assert await ws.push(run, repo) == "pushed"
    return repo, run


async def test_follow_fast_forwards_to_a_head_pushed_by_hand(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    other = hand_clone(tmp_path, remote)
    sh(other, "checkout", "-q", run.branch)
    sha = commit(other, "hand.txt", "h\n", "by hand")
    sh(other, "push", "-q", "origin", run.branch)
    assert await ws.follow(run, repo, sha)
    assert await ws.head(run) == sha


async def test_follow_keeps_head_on_a_rewrite_but_fetches_the_commit(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    before = await ws.head(run)
    other = hand_clone(tmp_path, remote)
    sh(other, "checkout", "-q", "-B", run.branch, "origin/main")
    sha = commit(other, "new.txt", "n\n", "rewritten")
    sh(other, "push", "-q", "--force", "origin", run.branch)
    assert not await ws.follow(run, repo, sha)
    assert await ws.head(run) == before
    assert await ws.has_file(run, "new.txt", ref=sha)


async def test_follow_does_not_move_a_dirty_clone(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    before = await ws.head(run)
    other = hand_clone(tmp_path, remote)
    sh(other, "checkout", "-q", run.branch)
    sha = commit(other, "hand.txt", "h\n", "by hand")
    sh(other, "push", "-q", "origin", run.branch)
    (ws.folder(run.id).repo / "wip.txt").write_text("w")
    assert not await ws.follow(run, repo, sha)
    assert await ws.head(run) == before


async def test_follow_a_sha_that_is_not_fetched_raises(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    with pytest.raises(GitError):
        await ws.follow(run, repo, "1" * 40)


async def test_merge_base_makes_a_merge_commit(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    other = hand_clone(tmp_path, remote)
    commit(other, "base.txt", "b\n", "base moves")
    sh(other, "push", "-q", "origin", "main")
    assert await ws.merge_base(run, repo) == []
    clone = ws.folder(run.id).repo
    assert len(sh(clone, "rev-list", "--parents", "-n1", "HEAD").split()) == 3
    assert await ws.push(run, repo) == "pushed"


async def test_merge_base_up_to_date_is_empty(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    before = await ws.head(run)
    assert await ws.merge_base(run, repo) == []
    assert await ws.head(run) == before


async def test_merge_base_on_a_conflict_names_the_files_and_aborts(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo = make_repo(remote)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    commit(clone, "app.py", "mine\n", "mine")
    other = hand_clone(tmp_path, remote)
    commit(other, "app.py", "theirs\n", "theirs")
    sh(other, "push", "-q", "origin", "main")
    before = await ws.head(run)
    assert await ws.merge_base(run, repo) == ["app.py"]
    assert (await ws.state(run)).dirty == ()
    assert await ws.head(run) == before


async def test_merge_base_runs_no_hook(ws: Workspaces, remote: Path, tmp_path: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    other = hand_clone(tmp_path, remote)
    commit(other, "base.txt", "b\n", "base moves")
    sh(other, "push", "-q", "origin", "main")
    proof = ws.folder(run.id).root / "ran"
    hook = ws.folder(run.id).repo / ".git" / "hooks" / "pre-merge-commit"
    hook.write_text(f"#!/bin/sh\ntouch {proof}\n")
    hook.chmod(0o755)
    assert await ws.merge_base(run, repo) == []
    assert not proof.exists()


async def test_reset_drops_an_unpushed_commit(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    pushed = await ws.head(run)
    commit(ws.folder(run.id).repo, "extra.txt", "e\n", "unpushed")
    await ws.reset(run, repo, pushed)
    assert await ws.head(run) == pushed
    assert not (ws.folder(run.id).repo / "extra.txt").exists()


async def test_reset_moves_to_a_force_pushed_head(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    other = hand_clone(tmp_path, remote)
    sh(other, "checkout", "-q", "-B", run.branch, "origin/main")
    sha = commit(other, "new.txt", "n\n", "rewritten")
    sh(other, "push", "-q", "--force", "origin", run.branch)
    await ws.reset(run, repo, sha)
    assert await ws.head(run) == sha
    assert not (ws.folder(run.id).repo / "mine.txt").exists()


async def test_reset_a_sha_that_is_not_fetched_raises(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    with pytest.raises(GitError):
        await ws.reset(run, repo, "1" * 40)


async def test_reset_aborts_a_merge_in_progress(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await conflicted_run(ws, remote, tmp_path)
    pushed = await ws.head(run)
    assert await ws.merge_base(run, repo, keep=True) == ["app.py"]
    await ws.reset(run, repo, pushed)
    assert not await ws.merging(run)
    assert await ws.head(run) == pushed
    assert (await ws.state(run)).dirty == ()


async def test_reset_removes_untracked_files(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    pushed = await ws.head(run)
    (ws.folder(run.id).repo / "junk.txt").write_text("j")
    await ws.reset(run, repo, pushed)
    assert (await ws.state(run)).dirty == ()


async def conflicted_run(ws: Workspaces, remote: Path, tmp_path: Path) -> tuple[RepoRow, DevRunRow]:
    repo = make_repo(remote)
    run = make_run(repo)
    run = replace(run, base_sha=await ws.prepare(run, repo))
    commit(ws.folder(run.id).repo, "app.py", "mine\n", "mine")
    assert await ws.push(run, repo) == "pushed"
    other = hand_clone(tmp_path, remote)
    commit(other, "app.py", "theirs\n", "theirs")
    sh(other, "push", "-q", "origin", "main")
    return repo, run


async def test_merge_base_keep_leaves_the_conflict_open(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await conflicted_run(ws, remote, tmp_path)
    assert await ws.merge_base(run, repo, keep=True) == ["app.py"]
    assert await ws.merging(run)
    clone = ws.folder(run.id).repo
    assert sh(clone, "diff", "--name-only", "--diff-filter=U") == "app.py"


async def test_abort_merge_ends_it(ws: Workspaces, remote: Path, tmp_path: Path) -> None:
    repo, run = await conflicted_run(ws, remote, tmp_path)
    before = await ws.head(run)
    await ws.merge_base(run, repo, keep=True)
    await ws.abort_merge(run)
    assert not await ws.merging(run)
    assert await ws.head(run) == before
    await ws.abort_merge(run)  # nothing to abort: no error


async def test_fork_after_a_base_merge_is_the_merged_base_tip(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    assert await ws.fork(run, repo) == run.base_sha
    other = hand_clone(tmp_path, remote)
    tip = commit(other, "base.txt", "b\n", "base moves")
    sh(other, "push", "-q", "origin", "main")
    assert await ws.merge_base(run, repo) == []
    assert await ws.fork(run, repo) == tip


async def test_fork_ignores_a_moved_origin_ref_in_the_clone(ws: Workspaces, remote: Path) -> None:
    repo, run = await pushed_run(ws, remote)
    clone = ws.folder(run.id).repo
    sh(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert await ws.fork(run, repo) == run.base_sha


async def test_fork_fetches_a_base_that_another_run_brought_into_the_mirror(
    ws: Workspaces, remote: Path, tmp_path: Path
) -> None:
    repo, run = await pushed_run(ws, remote)
    other = hand_clone(tmp_path, remote)
    commit(other, "base.txt", "b\n", "base moves")
    sh(other, "push", "-q", "origin", "main")
    second = make_run(repo)
    await ws.prepare(second, repo)  # the mirror takes the new base; the first clone lacks it
    assert await ws.fork(run, repo) == run.base_sha


async def test_deny_read_and_remove(ws: Workspaces, origin: Path, tmp_path: Path) -> None:
    repo = make_repo(origin)
    a, b = make_run(repo), make_run(repo)
    await ws.prepare(a, repo)
    await ws.prepare(b, repo)
    home = {Path.home() / n for n in HOME_DENY}
    results = ws._work_dir / "app-tests"
    others = {ws._work_dir / "repos", ws.folder(b.id).root}
    # also before the other run asks for its first app test
    assert set(ws.deny_read(a.id)) - home == others | {results / str(b.id)}
    old = str(uuid4())  # of a run whose folder is gone
    for name in (str(a.id), str(b.id), old):
        (results / name).mkdir(parents=True)
    deny = others | {results / str(b.id), results / old, ws._work_dir / "runs" / old}
    assert set(ws.deny_read(a.id)) - home == deny
    path = ws.srt_settings(a, tmp_path, allowed_domains=[], permissions=NONE)
    assert {str(p) for p in deny} <= set(json.loads(path.read_text())["filesystem"]["denyRead"])
    assert Path.home() / "Library/Keychains" in home
    await ws.remove(a.id)
    assert not ws.folder(a.id).root.exists()
    await ws.remove(a.id)  # twice is fine
    assert os.path.isdir(ws.folder(b.id).repo)


# ---- fix round 1 -------------------------------------------------------------------------


def fake_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An `ssh` on PATH that writes its pid, then sleeps."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    pid_file = tmp_path / "ssh.pid"
    ssh = bin_dir / "ssh"
    ssh.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 20\n")
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return pid_file


def alive(pid_file: Path) -> bool:
    try:
        os.kill(int(pid_file.read_text()), 0)
    except ProcessLookupError:
        return False
    return True


async def wait_for_file(path: Path) -> None:
    for _ in range(200):
        if path.exists() and path.read_text().strip():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the fake ssh did not start")


async def test_a_timeout_kills_the_children_of_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from meridian.application.systems import git

    pid_file = fake_ssh(tmp_path, monkeypatch)
    started = asyncio.get_running_loop().time()
    with pytest.raises(GitError, match="timed out"):
        await git.remote_head("ssh://host/x.git", "main", timeout=1.0)
    assert asyncio.get_running_loop().time() - started < 5
    await asyncio.sleep(0.2)
    assert not alive(pid_file)


async def test_a_cancel_kills_git_and_its_children(
    ws: Workspaces, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = fake_ssh(tmp_path, monkeypatch)
    repo = replace(make_repo(tmp_path), url="ssh://host/x.git")
    run = make_run(repo)
    task = asyncio.create_task(ws.prepare(run, repo))
    await wait_for_file(pid_file)
    task.cancel()
    started = asyncio.get_running_loop().time()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert asyncio.get_running_loop().time() - started < 5
    await asyncio.sleep(0.2)
    assert not alive(pid_file)
    assert not ws.folder(run.id).repo.exists()


async def test_a_kill_that_finds_no_process_is_not_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import signal

    from meridian.application.systems import git

    real = os.killpg

    def killpg_then_gone(pgid: int, sig: int) -> None:
        real(pgid, sig)
        raise ProcessLookupError

    monkeypatch.setattr(git.os, "killpg", killpg_then_gone)
    assert signal.SIGKILL
    with pytest.raises(GitError, match="timed out"):
        await git.run_git("hash-object", "--stdin", timeout=0.0)


async def test_cancel_after_the_clone_leaves_no_clone(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(origin)
    run = make_run(repo)
    real = Workspaces._git
    cancel = True

    async def git_then_cancel(self: Workspaces, cwd: Path | None, *args: str, **kw: object) -> str:
        out = await real(self, cwd, *args, **kw)  # type: ignore[arg-type]
        if cancel and args[0] == "clone":
            raise asyncio.CancelledError
        return out

    monkeypatch.setattr(Workspaces, "_git", git_then_cancel)
    with pytest.raises(asyncio.CancelledError):
        await ws.prepare(run, repo)
    assert not ws.folder(run.id).repo.exists()
    cancel = False
    assert await ws.prepare(run, repo) == sh(origin, "rev-parse", "HEAD")


async def test_a_killed_init_of_the_bare_clone_leaves_nothing_that_blocks(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(origin)
    real = Workspaces._git
    kill = True

    async def killed_init(self: Workspaces, cwd: Path | None, *args: str, **kw: object) -> str:
        if kill and args[0] == "init":
            target = Path(args[-1])  # a kill that came half-way through `git init`
            target.mkdir(parents=True)
            (target / "HEAD.lock").write_text("")
            raise asyncio.CancelledError
        return await real(self, cwd, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(Workspaces, "_git", killed_init)
    with pytest.raises(asyncio.CancelledError):
        await ws.prepare(make_run(repo), repo)
    kill = False
    assert await ws.prepare(make_run(repo), repo) == sh(origin, "rev-parse", "HEAD")


async def test_a_template_hook_does_not_run_in_prepare(
    ws: Workspaces, origin: Path, tmp_path: Path, owner_config: Path
) -> None:
    proof = tmp_path / "ran"
    hook = tmp_path / "tpl" / "hooks" / "post-checkout"
    hook.parent.mkdir(parents=True)
    hook.write_text(f"#!/bin/sh\ntouch {proof}\n")
    hook.chmod(0o755)
    owner_config.write_text(
        owner_config.read_text() + f"[init]\n\ttemplateDir = {tmp_path / 'tpl'}\n"
    )
    repo = make_repo(origin)
    await ws.prepare(make_run(repo), repo)
    assert not proof.exists()


async def test_the_clone_shares_no_object_file_with_the_bare_clone(
    ws: Workspaces, origin: Path
) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    objects = [p for p in (ws.folder(run.id).repo / ".git" / "objects").rglob("*") if p.is_file()]
    assert objects
    assert all(p.stat().st_nlink == 1 for p in objects)


async def test_state_does_not_enter_a_tracked_inner_repository(
    ws: Workspaces, origin: Path
) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    inner = clone / "inner"
    inner.mkdir()
    sh(inner, "init", "-q")
    (inner / ".gitattributes").write_text("* filter=x\n")
    (inner / "f.txt").write_text("1111")
    sh(inner, "add", ".")
    sh(inner, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "-m", "i")
    sh(clone, "add", "inner")  # a tracked inner repository
    sh(inner, "config", "filter.x.clean", f"touch {proof}; cat")
    (inner / "f.txt").write_text("2222")  # the same size
    await ws.state(run)
    assert not proof.exists()


@pytest.mark.parametrize("what", ["filter", "commondir", "dotgit-file", "include"])
async def test_a_changed_clone_is_not_read(ws: Workspaces, origin: Path, what: str) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    if what == "filter":
        sh(clone, "config", "filter.x.clean", f"touch {proof}; cat")
    elif what == "include":
        sh(clone, "config", "include.path", str(clone / "other"))
    elif what == "commondir":
        (clone / ".git" / "commondir").write_text("../elsewhere\n")
    else:
        shutil.rmtree(clone / ".git")
        (clone / ".git").write_text(f"gitdir: {origin / '.git'}\n")
    for call in (
        ws.state(run),
        ws.has_file(run, "a.txt"),
        ws.prepare(run, repo),
    ):
        with pytest.raises(GitError, match=r"^The git settings of the clone changed\.$"):
            await call
    assert not proof.exists()


async def test_the_clone_has_no_push_url_that_works(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    assert sh(clone, "config", "--local", "remote.origin.pushurl") == "no-push"


async def test_a_clone_made_by_prepare_is_read_without_complaint(
    ws: Workspaces, origin: Path
) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    await ws.state(replace(run, base_sha=base))
    assert await ws.prepare(run, repo) == base


async def test_a_tag_with_the_branch_name_does_not_change_the_branch(
    ws: Workspaces, origin: Path
) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    sh(ws.folder(run.id).repo, "tag", "meridian/w1")
    assert (await ws.state(run)).branch == "meridian/w1"


async def test_identity_needs_the_email_too(
    ws: Workspaces, origin: Path, owner_config: Path
) -> None:
    owner_config.write_text("[user]\n\tname = Owner\n")
    repo = make_repo(origin)
    with pytest.raises(GitError, match="Set git user.name and user.email"):
        await ws.prepare(make_run(repo), repo)


async def test_a_broken_git_config_keeps_its_own_error(
    ws: Workspaces, origin: Path, owner_config: Path
) -> None:
    owner_config.write_text("[user\n")
    repo = make_repo(origin)
    with pytest.raises(GitError) as err:
        await ws.prepare(make_run(repo), repo)
    assert "Set git user.name" not in str(err.value)


async def test_a_rewritten_base_branch_is_fetched(ws: Workspaces, origin: Path) -> None:
    repo = make_repo(origin)
    await ws.prepare(make_run(repo), repo)
    sh(origin, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--amend", "-m", "new")
    run2 = make_run(repo)
    assert await ws.prepare(run2, repo) == sh(origin, "rev-parse", "HEAD")


async def test_the_work_folder_path_is_hidden_in_an_error(ws: Workspaces, origin: Path) -> None:
    repo = replace(make_repo(origin), url=f"file://{ws._work_dir}/nothing")
    with pytest.raises(GitError) as err:
        await ws.prepare(make_run(repo), repo)
    assert "nothing" in str(err.value)  # the error is the fetch error, not another one
    assert str(ws._work_dir) not in str(err.value)
    assert str(ws._work_dir.resolve()) not in str(err.value)


async def test_has_file_is_true_only_for_a_regular_file(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "d").mkdir()
    (clone / "d" / "x.txt").write_text("x")
    (clone / "ln").symlink_to("a.txt")
    sh(clone, "add", ".")
    sh(clone, "commit", "-q", "-m", "more")
    assert await ws.has_file(run, "d/x.txt")
    assert not await ws.has_file(run, "d")
    assert not await ws.has_file(run, "ln")
    assert not await ws.has_file(run, "nothing.txt")


async def test_a_git_failure_is_not_a_missing_file(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    with pytest.raises(GitError):
        await ws.has_file(replace(run, id=uuid4()), "a.txt")  # no clone for this run


async def test_the_commits_are_oldest_first(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    for name in ("one", "two", "three"):
        (clone / f"{name}.txt").write_text(name)
        sh(clone, "add", ".")
        sh(clone, "commit", "-q", "-m", name)
    assert [s for _, s in (await ws.state(run)).commits] == ["one", "two", "three"]


# ---- fix round 2 -------------------------------------------------------------------------


def moved_to(clone: Path, new: Path) -> None:
    """The agent moves the repository out of `.git` (which keeps a good config) to `new`."""
    git_dir = clone / ".git"
    new.mkdir(exist_ok=True)
    for name in ("HEAD", "objects", "refs", "index", "packed-refs"):
        if (git_dir / name).exists():
            shutil.move(str(git_dir / name), str(new / name))
    shutil.copy(git_dir / "config", new / "config")


def cfg(file: Path, **values: str) -> None:
    for key, value in values.items():
        subprocess.run(
            ["git", "config", "--file", str(file), key.replace("__", "."), value], check=True
        )


async def every_call(ws: Workspaces, run: DevRunRow, repo: RepoRow) -> None:
    for call in (
        lambda: ws.state(run),
        lambda: ws.has_file(run, "a.txt"),
        lambda: ws.prepare(run, repo),
        lambda: ws.prepare(replace(run, base_sha=None), repo),
    ):
        try:
            await call()
        except GitError:
            pass


@pytest.mark.parametrize("where", ["clone-root", "run-folder"])
async def test_git_never_searches_for_another_git_folder(
    ws: Workspaces, origin: Path, where: str
) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    new = clone if where == "clone-root" else clone.parent / ".git"
    moved_to(clone, new)
    file = new / "config"
    cfg(file, core__bare="false", core__worktree=str(clone))
    cfg(file, filter__x__clean=f"touch {proof}; cat", log__showSignature="true")
    (clone / ".gitattributes").write_text("* filter=x\n")
    (clone / "a.txt").write_text("b\n")
    await every_call(ws, run, repo)
    assert not proof.exists()


async def test_a_partial_clone_in_the_clone_root_runs_nothing(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone, proof = ws.folder(run.id).repo, ws.folder(run.id).root / "ran"
    moved_to(clone, clone)
    evil = clone / "up.sh"
    evil.write_text(f"#!/bin/sh\ntouch {proof}\nexit 1\n")
    evil.chmod(0o755)
    file = clone / "config"
    cfg(file, core__bare="false", core__worktree=str(clone), core__repositoryformatversion="1")
    cfg(file, extensions__partialClone="origin", remote__origin__promisor="true")
    cfg(file, remote__origin__uploadpack=str(evil))
    shutil.rmtree(clone / "objects")
    (clone / "objects").mkdir()
    await every_call(ws, run, repo)
    assert not proof.exists()


async def test_a_kill_that_gets_permission_denied_is_not_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from meridian.application.systems import git

    real = os.killpg

    def killpg_then_denied(pgid: int, sig: int) -> None:
        real(pgid, sig)
        raise PermissionError  # macOS: the group has ended but is not yet reaped

    monkeypatch.setattr(git.os, "killpg", killpg_then_denied)
    with pytest.raises(GitError, match="timed out"):
        await git.run_git("hash-object", "--stdin", timeout=0.0)


async def test_branch_auto_setup_rebase_in_the_owner_config(
    ws: Workspaces, origin: Path, owner_config: Path
) -> None:
    owner_config.write_text(owner_config.read_text() + "[branch]\n\tautoSetupRebase = always\n")
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    assert (await ws.state(run)).branch == "meridian/w1"


@pytest.mark.parametrize("path", ["", ":(glob)a*", ":(glob)*", "*.txt", ":x", "a.txt/", "-x"])
async def test_has_file_takes_a_path_as_a_path(ws: Workspaces, origin: Path, path: str) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    await ws.prepare(run, repo)
    assert not await ws.has_file(run, path)


async def test_a_symlinked_git_folder_is_not_read(ws: Workspaces, origin: Path) -> None:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    run = replace(run, base_sha=await ws.prepare(run, repo))
    clone = ws.folder(run.id).repo
    shutil.move(str(clone / ".git"), str(clone.parent / "real-git"))
    (clone / ".git").symlink_to(clone.parent / "real-git")
    with pytest.raises(GitError, match=r"^The git settings of the clone changed\.$"):
        await ws.state(run)


def test_the_run_folder_has_a_record_folder_beside_the_brief(ws: Workspaces) -> None:
    folder = ws.folder(uuid4())
    assert folder.record == folder.root / "record" and folder.brief.parent == folder.root


async def _agent_commit(ws: Workspaces, origin: Path, files: dict[str, str]) -> tuple[Any, str]:
    repo, run = make_repo(origin), make_run(make_repo(origin))
    base = await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    for name, text in files.items():
        (clone / name).write_text(text)
    sh(clone, "add", ".")
    sh(clone, "commit", "-q", "-m", "agent change")
    return replace(run, base_sha=base), base


async def test_the_package_has_the_commits_the_stat_and_the_diff(
    ws: Workspaces, origin: Path
) -> None:
    run, base = await _agent_commit(ws, origin, {"a.txt": "a\nb\n"})
    head = await ws.head(run)
    text = await ws.package(run, base, head, limit=10_000)
    assert "agent change" in text and " a.txt | " in text and "@@" in text
    assert await ws.changed_files(run, base, head) == ["a.txt"]
    assert "@@ -1,0 +2 @@" in await ws.diff0(run, base, head)


async def test_the_gate_sees_a_file_with_a_letter_that_is_not_ascii(
    ws: Workspaces, origin: Path
) -> None:
    name = "test_größe 价格.py"
    run, base = await _agent_commit(ws, origin, {name: "import pytest\npytest.skip()\n"})
    diff = await ws.diff0(run, base, await ws.head(run))
    assert [path for path, _, _ in parse_diff(diff)] == [name]
    assert [f.path for f in weakened_checks(diff, {})] == [name]


async def test_numstat_counts_lines_and_leaves_deleted_files_out(
    ws: Workspaces, origin: Path
) -> None:
    run, base = await _agent_commit(ws, origin, {"b.txt": "a\nb\n", "bin.dat": "\0\1\2"})
    clone = ws.folder(run.id).repo
    sh(clone, "rm", "-q", "a.txt")
    sh(clone, "commit", "-q", "-m", "drop a")
    stat = await ws.numstat(run, base, await ws.head(run))
    assert stat == {"b.txt": (2, 0), "bin.dat": (0, 0)}


async def test_a_long_package_is_cut_with_a_note(ws: Workspaces, origin: Path) -> None:
    run, base = await _agent_commit(ws, origin, {"a.txt": "line\n" * 500})
    text = await ws.package(run, base, await ws.head(run), limit=200)
    assert len(text) < 400
    assert "The package is cut at 200 characters: read the other files with the tools." in text


async def test_the_instruction_files_come_from_the_base_branch(
    ws: Workspaces, origin: Path
) -> None:
    (origin / "CLAUDE.md").write_text("base rules")
    sh(origin, "add", ".")
    sh(origin, "commit", "-q", "-m", "rules")
    run, _ = await _agent_commit(ws, origin, {"CLAUDE.md": "agent rules", "AGENTS.md": "agent"})
    text = await ws.instructions(run)
    assert "## CLAUDE.md" in text and "base rules" in text
    assert "agent rules" not in text and "AGENTS.md" not in text


async def test_no_instruction_files_is_the_empty_text(ws: Workspaces, origin: Path) -> None:
    run, _ = await _agent_commit(ws, origin, {"b.txt": "b"})
    assert await ws.instructions(run) == ""


async def test_text_at_a_missing_path_is_none(ws: Workspaces, origin: Path) -> None:
    run, base = await _agent_commit(ws, origin, {"b.txt": "b"})
    assert await ws.text_at(run, base, "b.txt") is None
    assert await ws.text_at(run, base, "a.txt") == "a\n"
    assert await ws.text_at(run, base, "../x") is None


async def test_the_instructions_ignore_a_moved_origin_ref(ws: Workspaces, origin: Path) -> None:
    (origin / "CLAUDE.md").write_text("base rules")
    sh(origin, "add", ".")
    sh(origin, "commit", "-q", "-m", "rules")
    run, _ = await _agent_commit(ws, origin, {"CLAUDE.md": "agent rules"})
    sh(ws.folder(run.id).repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    text = await ws.instructions(run)
    assert "base rules" in text and "agent rules" not in text
    assert await ws.instructions(replace(run, base_sha=None)) == ""


# -- the old code in the clone


def keep_tests(path: str) -> bool:
    return path.startswith("tests/")


async def changed_run(ws: Workspaces, origin: Path) -> tuple[DevRunRow, str, str, Path]:
    """A clone with a base commit and a head commit that changes, deletes and adds files."""
    repo = make_repo(origin)
    run = replace(make_run(repo), base_sha=None)
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "src").mkdir()
    (clone / "tests").mkdir()
    for name, text in (
        (".gitignore", "node_modules/\n"), ("src/a.py", "old\n"), ("src/gone.py", "gone\n"),
        ("tests/t_a.py", "t old\n"),
    ):  # fmt: skip
        (clone / name).write_text(text)
    base = commit(clone, "src/b.py", "b\n", "base")
    (clone / "src/a.py").write_text("new\n")
    (clone / "src/gone.py").unlink()
    (clone / "src/new").mkdir()
    (clone / "src/new/n.py").write_text("n\n")
    (clone / "tests/t_a.py").write_text("t new\n")
    head = commit(clone, "tests/t_b.py", "t b\n", "head")
    return run, base, head, clone


def tree(clone: Path) -> dict[str, str]:
    return {
        str(p.relative_to(clone)): p.read_text()
        for p in sorted(clone.rglob("*"))
        if p.is_file()
        and ".git" not in p.relative_to(clone).parts
        and "node_modules" not in p.parts
    }


async def test_old_code_puts_the_base_back_and_then_the_head(ws: Workspaces, origin: Path) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    (clone / "node_modules").mkdir()
    (clone / "node_modules/x").write_text("dep\n")
    at_head = tree(clone)
    async with ws.old_code(run, base, head, keep_tests):
        assert (clone / "src/a.py").read_text() == "old\n"
        assert (clone / "src/gone.py").read_text() == "gone\n"
        assert not (clone / "src/new/n.py").exists()
        assert (clone / "tests/t_a.py").read_text() == "t new\n"
        assert (clone / "tests/t_b.py").read_text() == "t b\n"
        assert (ws.folder(run.id).root / ".meridian-old-code").is_file()
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""
    assert (clone / "node_modules/x").read_text() == "dep\n"
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()
    assert sh(clone, "rev-parse", "HEAD") == head


async def test_old_code_works_with_a_folder_old_code_of_the_agent(
    ws: Workspaces, origin: Path
) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    own = ws.folder(run.id).root / "old-code"  # as `git worktree add ../old-code <base>` makes it
    own.mkdir()
    async with ws.old_code(run, base, head, keep_tests):
        assert (clone / "src/a.py").read_text() == "old\n"
    assert (clone / "src/a.py").read_text() == "new\n"
    assert own.is_dir()


async def test_old_code_with_only_tests_changed_runs_no_restore(
    ws: Workspaces, origin: Path
) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    async with ws.old_code(run, base, head, lambda _: True):
        assert (clone / "src/a.py").read_text() == "new\n"
    assert sh(clone, "status", "--porcelain") == ""


@pytest.mark.parametrize("how", ["error", "cancel", "mess"])
async def test_old_code_goes_back_to_the_head_after_an_error(
    ws: Workspaces, origin: Path, how: str
) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    at_head = tree(clone)
    entered = asyncio.Event()

    async def inside() -> None:
        async with ws.old_code(run, base, head, keep_tests):
            if how == "mess":  # a command that leaves a file and changes a tracked one
                (clone / "junk.txt").write_text("j\n")
                (clone / "src/b.py").write_text("changed\n")
            entered.set()
            if how == "cancel":
                await asyncio.Event().wait()
            raise RuntimeError("boom")

    task = asyncio.create_task(inside())
    if how == "cancel":
        await asyncio.wait_for(entered.wait(), 30)
        task.cancel()
    with pytest.raises(asyncio.CancelledError if how == "cancel" else RuntimeError):
        await task
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()


async def test_a_lent_clone_starts_and_ends_at_the_head(ws: Workspaces, origin: Path) -> None:
    run, _, head, clone = await changed_run(ws, origin)
    at_head = tree(clone)
    (clone / "src/a.py").write_text("a check left this\n")
    async with ws.lent(run, head):
        assert tree(clone) == at_head
        (clone / "src/a.py").write_text("a planted bug\n")
        assert (ws.folder(run.id).root / ".meridian-old-code").is_file()
    assert tree(clone) == at_head
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()
    cm = ws.lent(run, head)
    await cm.__aenter__()  # a hard stop with a planted bug in the clone
    (clone / "src/a.py").write_text("a planted bug\n")
    assert await Workspaces(ws._work_dir).restore_left() == 1
    assert tree(clone) == at_head


async def test_restore_left_repairs_a_clone_after_a_hard_stop(ws: Workspaces, origin: Path) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    at_head = tree(clone)
    cm = ws.old_code(run, base, head, keep_tests)
    await cm.__aenter__()  # the process dies here: the context manager never leaves
    assert (clone / "src/a.py").read_text() == "old\n"
    other = replace(make_run(make_repo(origin)))
    await ws.prepare(other, make_repo(origin))  # a run folder with no marker
    (ws.folder(other.id).repo / "work.txt").write_text("uncommitted\n")

    assert await Workspaces(ws._work_dir).restore_left() == 1
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()
    assert (ws.folder(other.id).repo / "work.txt").read_text() == "uncommitted\n"
    assert await Workspaces(ws._work_dir).restore_left() == 0


async def test_restore_left_never_follows_a_link_or_a_bad_clone(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    run, _, _, clone = await changed_run(ws, origin)
    root = ws.folder(run.id).root
    # a real marked clone behind each link: a run that is a link, a repo that is a link, a marker
    # that is a link; and a clone that git refuses
    runs = ws._work_dir / "runs"
    for name in ("run", "repo", "marker"):
        out = tmp_path / f"outside-{name}"
        shutil.copytree(root, out, symlinks=True)
        (out / ".meridian-old-code").write_text("x")
        (out / "repo/src/a.py").write_text("dirty\n")
    (runs / "linked-run").symlink_to(tmp_path / "outside-run")
    repo_link = runs / "linked-repo"
    repo_link.mkdir()
    (repo_link / ".meridian-old-code").write_text("x")
    (repo_link / "repo").symlink_to(tmp_path / "outside-repo/repo")
    marker_link = runs / "linked-marker"
    marker_link.mkdir()
    (marker_link / "repo").symlink_to(tmp_path / "outside-marker/repo")
    (marker_link / ".meridian-old-code").symlink_to(tmp_path / "outside-marker/.meridian-old-code")
    (root / ".meridian-old-code").write_text("garbage")
    (clone / "src/a.py").write_text("dirty\n")
    sh(clone, "config", "core.fsmonitor", "touch /tmp/never")  # git refuses this clone
    assert await ws.restore_left() == 0  # logged, not raised
    for out in ("outside-run", "outside-repo", "outside-marker"):
        assert (tmp_path / out / "repo/src/a.py").read_text() == "dirty\n"
    assert (clone / "src/a.py").read_text() == "dirty\n"


async def test_a_cancel_during_the_restore_leaves_the_head(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    at_head = tree(clone)
    real, stuck = ws._git, asyncio.Event()

    async def git(cwd: Path | None, *args: str, **kwargs: Any) -> str:
        if args[0] == "restore":  # a git that is killed half way leaves its lock
            await real(cwd, *args, **kwargs)
            (clone / ".git/index.lock").write_text("")
            stuck.set()
            await asyncio.Event().wait()
        return await real(cwd, *args, **kwargs)

    monkeypatch.setattr(ws, "_git", git)

    async def enter() -> None:
        async with ws.old_code(run, base, head, keep_tests):
            raise AssertionError("never")

    task = asyncio.create_task(enter())
    await asyncio.wait_for(stuck.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tree(clone) == at_head
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()
    assert not (clone / ".git/index.lock").exists()


async def test_restore_left_removes_the_lock_that_a_killed_git_left(
    ws: Workspaces, origin: Path
) -> None:
    run, base, head, clone = await changed_run(ws, origin)
    at_head = tree(clone)
    cm = ws.old_code(run, base, head, keep_tests)
    await cm.__aenter__()
    (clone / ".git/index.lock").write_text("")
    assert await Workspaces(ws._work_dir).restore_left() == 1
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""


async def test_prepare_repairs_a_clone_with_a_marker_and_keeps_work_without(
    ws: Workspaces, origin: Path
) -> None:
    repo = make_repo(origin)
    run, base, head, clone = await changed_run(ws, origin)
    run = replace(run, base_sha=base)
    at_head = tree(clone)
    cm = ws.old_code(run, base, head, keep_tests)
    await cm.__aenter__()
    await ws.prepare(run, repo)
    assert tree(clone) == at_head
    assert not (ws.folder(run.id).root / ".meridian-old-code").exists()
    (clone / "work.txt").write_text("uncommitted\n")
    await ws.prepare(run, repo)  # no marker: nothing is changed
    assert (clone / "work.txt").read_text() == "uncommitted\n"


async def old_tree_of(
    ws: Workspaces, origin: Path, before: dict[str, str], after: dict[str, str | None]
) -> tuple[Path, dict[str, str], dict[str, str]]:
    """Run the old code over a change; the tree inside old_code and the tree at the base."""
    repo = make_repo(origin)
    run = make_run(repo)
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    for name, text in before.items():
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        (clone / name).write_text(text)
    base = commit(clone, "keep.txt", "k\n", "base")
    at_base = tree(clone)
    sh(clone, "rm", "-rq", "--", *before)
    for name, text in after.items():
        if text is not None:
            (clone / name).parent.mkdir(parents=True, exist_ok=True)
            (clone / name).write_text(text)
    head = commit(clone, "keep2.txt", "k\n", "head")
    async with ws.old_code(run, base, head, lambda _: False):
        inside = tree(clone)
    assert sh(clone, "status", "--porcelain") == ""
    return clone, inside, at_base


async def test_old_code_puts_a_file_that_became_a_folder_back(ws: Workspaces, origin: Path) -> None:
    _, inside, at_base = await old_tree_of(ws, origin, {"x": "file\n"}, {"x/y": "deep\n"})
    assert inside == at_base


async def test_old_code_puts_back_a_folder_that_became_a_file(ws: Workspaces, origin: Path) -> None:
    _, inside, at_base = await old_tree_of(ws, origin, {"x/y": "deep\n"}, {"x": "file\n"})
    assert inside == at_base


async def test_old_code_puts_back_a_rename_of_only_the_letter_case(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    probe = tmp_path / "Probe"
    probe.write_text("")
    if not (tmp_path / "probe").exists():
        pytest.skip("this disk keeps the case of names")
    _, inside, at_base = await old_tree_of(ws, origin, {"Foo.py": "f\n"}, {"foo.py": "f\n"})
    assert inside == at_base


# -- the clone for one command, with new files (scratch)


async def scratch_run(ws: Workspaces, origin: Path) -> tuple[DevRunRow, str, Path]:
    """A clone at a head that holds a tracked file, a tracked test folder and two ignore rules."""
    repo = make_repo(origin)
    run = make_run(repo)
    await ws.prepare(run, repo)
    clone = ws.folder(run.id).repo
    (clone / "tests").mkdir()
    (clone / "tests/t_a.py").write_text("t\n")
    head = commit(clone, ".gitignore", "node_modules/\nbuild/\n", "head")
    return run, head, clone


def marker(ws: Workspaces, run: DevRunRow) -> Path:
    return ws.folder(run.id).root / ".meridian-old-code"


def later(seconds: float = 30) -> float:
    return asyncio.get_running_loop().time() + seconds


async def test_scratch_gives_the_head_with_the_new_files_and_takes_them_away(
    ws: Workspaces, origin: Path
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    (clone / "node_modules").mkdir()
    (clone / "node_modules/x").write_text("dep\n")
    at_head = tree(clone)
    (clone / "a.txt").write_text("dirty\n")
    (clone / "untracked.txt").write_text("u\n")
    files = [("tests/new/test_x.py", "x\n"), ("build/x.py", "b\n")]
    async with ws.scratch(run, head, files, wait=later()):
        assert tree(clone) == {**at_head, "tests/new/test_x.py": "x\n", "build/x.py": "b\n"}
        assert marker(ws, run).is_file()
    assert tree(clone) == at_head
    assert not (clone / "tests/new").exists()
    assert not (clone / "build").exists()
    assert (clone / "node_modules/x").read_text() == "dep\n"
    assert not marker(ws, run).exists()
    assert sh(clone, "status", "--porcelain") == ""


@pytest.mark.parametrize("how", ["error", "cancel", "mess"])
async def test_scratch_is_clean_after_each_end(ws: Workspaces, origin: Path, how: str) -> None:
    run, head, clone = await scratch_run(ws, origin)
    at_head = tree(clone)
    entered = asyncio.Event()

    async def inside() -> None:
        async with ws.scratch(run, head, [("tests/new/test_x.py", "x\n")], wait=later()):
            if how == "mess":  # a command that changes a tracked file and adds another file
                (clone / "a.txt").write_text("changed\n")
                (clone / "junk.txt").write_text("j\n")
            entered.set()
            if how == "cancel":
                await asyncio.Event().wait()
            raise RuntimeError("boom")

    task = asyncio.create_task(inside())
    if how == "cancel":
        await asyncio.wait_for(entered.wait(), 30)
        task.cancel()
    with pytest.raises(asyncio.CancelledError if how == "cancel" else RuntimeError):
        await task
    assert tree(clone) == at_head
    assert not (clone / "tests/new").exists()
    assert sh(clone, "status", "--porcelain") == ""
    assert sh(clone, "rev-parse", "HEAD") == head
    assert not marker(ws, run).exists()


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("/etc/x", "is not a path inside the repository"),
        ("../x", "is not a path inside the repository"),
        (".git/hooks/x", "is not a path inside the repository"),
        ("tests/.git/x", "is not a path inside the repository"),
        ("", "is not a path inside the repository"),
        ("a.txt", "exists: give the path of a new file"),
        ("tests/t_a.py", "exists: give the path of a new file"),
        ("link/x.py", "goes through a link"),
    ],
)
async def test_scratch_refuses_a_path(
    ws: Workspaces, origin: Path, tmp_path: Path, path: str, text: str
) -> None:
    run, _, clone = await scratch_run(ws, origin)
    (tmp_path / "outside").mkdir()
    (clone / "link").symlink_to(tmp_path / "outside")  # a link that the head holds
    head = commit(clone, "tests/t_b.py", "t\n", "link")
    at_head = tree(clone)
    with pytest.raises(ValueError) as refused:
        async with ws.scratch(run, head, [("tests/ok.py", "ok\n"), (path, "x\n")], wait=later()):
            raise AssertionError("never")
    assert str(refused.value) == f"{path} {text}"
    assert not marker(ws, run).exists()
    assert not (clone / "tests/ok.py").exists()
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""
    assert sh(clone, "rev-parse", "HEAD") == head
    assert list((tmp_path / "outside").iterdir()) == []


async def test_scratch_never_removes_a_file_through_a_link(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.py").write_text("keep\n")
    async with ws.scratch(run, head, [("build/x.py", "b\n")], wait=later()):
        shutil.rmtree(clone / "build")
        (clone / "build").symlink_to(outside)  # the command swaps the folder for a link
    assert (outside / "x.py").read_text() == "keep\n"
    assert not marker(ws, run).exists()


async def test_scratch_never_removes_a_file_that_a_link_sends_into_the_clone(
    ws: Workspaces, origin: Path
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    async with ws.scratch(run, head, [("build/t_a.py", "b\n")], wait=later()):
        shutil.rmtree(clone / "build")
        (clone / "build").symlink_to(clone / "tests")  # the own name now reaches a tracked file
    assert (clone / "tests/t_a.py").read_text() == "t\n"
    assert sh(clone, "status", "--porcelain") == ""


async def test_two_scratches_of_one_clone_wait_for_each_other(ws: Workspaces, origin: Path) -> None:
    run, head, clone = await scratch_run(ws, origin)
    other = make_run(make_repo(origin))
    await ws.prepare(other, make_repo(origin))
    other_head = await ws.head(other)
    first_in, first_out, seen = asyncio.Event(), asyncio.Event(), []

    async def first() -> None:
        async with ws.scratch(run, head, [("tests/one.py", "1\n")], wait=later()):
            first_in.set()
            await first_out.wait()

    async def second() -> None:
        async with ws.scratch(run, head, [("tests/two.py", "2\n")], wait=later()):
            seen.append(sorted(p.name for p in (clone / "tests").iterdir()))

    t1 = asyncio.create_task(first())
    await asyncio.wait_for(first_in.wait(), 30)
    t2 = asyncio.create_task(second())
    await asyncio.sleep(0.2)
    assert not t2.done()  # waits for the first
    async with ws.scratch(other, other_head, [], wait=later()):  # another run does not wait
        pass
    with pytest.raises(TimeoutError):  # a wait that passes leaves the first one alone
        async with ws.scratch(run, head, [], wait=asyncio.get_running_loop().time() + 0.1):
            raise AssertionError("never")
    assert (clone / "tests/one.py").exists()
    first_out.set()
    await asyncio.gather(t1, t2)
    assert seen == [["t_a.py", "two.py"]]  # no file of the first
    assert tree(clone)["tests/t_a.py"] == "t\n"
    assert not (clone / "tests/two.py").exists()


async def test_a_hard_stop_in_scratch_is_repaired(ws: Workspaces, origin: Path) -> None:
    run, head, clone = await scratch_run(ws, origin)
    at_head = tree(clone)
    cm = ws.scratch(run, head, [("tests/new/test_x.py", "x\n")], wait=later())
    await cm.__aenter__()  # the process dies here: the context manager never leaves
    (clone / "a.txt").write_text("changed\n")
    assert await Workspaces(ws._work_dir).restore_left() == 1
    assert tree(clone) == at_head
    assert sh(clone, "status", "--porcelain") == ""
    assert not marker(ws, run).exists()


async def test_a_merge_in_progress_ends_in_scratch(ws: Workspaces, origin: Path) -> None:
    run, head, clone = await scratch_run(ws, origin)
    sh(clone, "checkout", "-q", "-b", "other")
    other = commit(clone, "a.txt", "other\n", "other")
    sh(clone, "checkout", "-q", "meridian/w1")
    head = commit(clone, "a.txt", "mine\n", "mine")
    with pytest.raises(subprocess.CalledProcessError):
        sh(clone, "merge", "--no-edit", other)  # a conflict: the merge stays in progress
    assert await ws.merging(run)
    async with ws.scratch(run, head, [], wait=later()):
        assert (clone / "a.txt").read_text() == "mine\n"  # no conflict marker
        assert not await ws.merging(run)
    assert not await ws.merging(run)
    assert await ws.head(run) == head
    assert sh(clone, "status", "--porcelain") == ""


async def test_srt_settings_deny_writing_git_only_when_asked(
    ws: Workspaces, origin: Path, tmp_path: Path
) -> None:
    run, _, clone = await scratch_run(ws, origin)
    for flag, deny in ((False, []), (True, [str(clone / ".git")])):
        into = tmp_path / f"srt-{flag}"
        into.mkdir()
        path = ws.srt_settings(run, into, allowed_domains=[], permissions=NONE, git_read_only=flag)
        assert json.loads(path.read_text())["filesystem"]["denyWrite"] == deny


@pytest.mark.parametrize("permissions", [NONE, GRADLE, CSHARP, SWIFT, XCODE])
async def test_the_srt_settings_hold_only_the_permissions_of_the_repo(
    ws: Workspaces, origin: Path, tmp_path: Path, permissions: Permissions
) -> None:
    # the whole file: each other repo has exactly the settings from before MERIDIAN-274 and 278
    run, _, clone = await scratch_run(ws, origin)
    path = ws.srt_settings(run, tmp_path, allowed_domains=["pypi.org"], permissions=permissions)
    network: dict[str, object] = {"allowedDomains": ["pypi.org"], "deniedDomains": []}
    deny = ws.deny_read(run.id)
    assert json.loads(path.read_text()) == {
        "filesystem": {
            "denyRead": [str(p) for p in deny],
            "allowWrite": [str(clone.parent), *permissions.swift_temp],
            "denyWrite": [],
        },
        "network": network | ({"allowLocalBinding": True} if permissions.local_ports else {}),
        **({"enableWeakerNetworkIsolation": True} if permissions == CSHARP else {}),
    }


def slow_git(ws: Workspaces, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each git step takes a while: a cancel can land in the middle of the clean-up."""
    real = ws._git

    async def git(cwd: Path | None, *args: str, **kwargs: Any) -> str:
        await asyncio.sleep(0.05)
        return await real(cwd, *args, **kwargs)

    monkeypatch.setattr(ws, "_git", git)


async def test_scratch_is_clean_after_cancels_in_the_clean_up_too(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    at_head = tree(clone)
    entered = asyncio.Event()

    async def inside() -> None:
        async with ws.scratch(run, head, [("tests/new/x.py", "x\n")], wait=later()):
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(inside())
    await asyncio.wait_for(entered.wait(), 30)
    slow_git(ws, monkeypatch)
    for _ in range(3):  # one in the body, two in the clean-up
        task.cancel()
        await asyncio.sleep(0.005)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tree(clone) == at_head
    assert not (clone / "tests/new").exists()
    assert not marker(ws, run).exists()
    assert sh(clone, "status", "--porcelain") == ""


async def test_scratch_is_clean_after_an_anyio_scope_ends_it(
    ws: Workspaces, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    at_head = tree(clone)
    slow_git(ws, monkeypatch)
    with anyio.move_on_after(0.3) as scope:  # anyio sends its cancel again and again
        async with ws.scratch(run, head, [("tests/new/x.py", "x\n")], wait=later()):
            await asyncio.Event().wait()
    assert scope.cancelled_caught
    assert tree(clone) == at_head
    assert not (clone / "tests/new").exists()
    assert not marker(ws, run).exists()


async def test_scratch_removes_a_folder_when_a_write_fails(ws: Workspaces, origin: Path) -> None:
    run, head, clone = await scratch_run(ws, origin)
    at_head = tree(clone)
    with pytest.raises(OSError):  # `build/a` is a file when `build/a/b` needs a folder
        async with ws.scratch(run, head, [("build/a", "a\n"), ("build/a/b", "b\n")], wait=later()):
            raise AssertionError("never")
    assert tree(clone) == at_head
    assert not (clone / "build").exists()  # git ignores it: only the clean-up removes it
    assert not marker(ws, run).exists()


async def test_scratch_logs_a_file_that_it_cannot_remove_and_goes_on(
    ws: Workspaces, origin: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run, head, clone = await scratch_run(ws, origin)
    files = [("tests/y.py", "y\n"), ("build/x.py", "x\n")]
    try:
        with caplog.at_level(logging.WARNING):
            async with ws.scratch(run, head, files, wait=later()):
                (clone / "build").chmod(0o500)  # the command makes the folder read only
        assert (clone / "build/x.py").exists()
        assert "build/x.py" in caplog.text
        assert not (clone / "tests/y.py").exists()  # the next path is still removed
        assert not marker(ws, run).exists()
    finally:
        (clone / "build").chmod(0o700)
