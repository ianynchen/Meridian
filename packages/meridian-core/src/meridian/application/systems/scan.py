"""The scan of one repository (MERIDIAN-139): clone it into a temporary folder, install its
dependencies, compile a Maven or Gradle repo, run Sextant as a separate command (analyze,
then render and enrich per module) and collect the Markdown documents. The temporary folder is deleted in every case."""

import asyncio
import contextlib
import json
import math
import os
import re
import shutil
import signal
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from meridian.application.ports import ScannedModule
from meridian.application.systems.check_files import check_files
from meridian.application.systems.git import GitError, clone
from meridian.application.systems.model import SextantSettings, one_line

# `sextant module analyze` exits 1 with one of these when the repo holds no module it reads:
# a `NoAdapterError` traceback (no build file it knows) or `Error: no Python module found …`.
_NOTHING_TO_READ = (
    "no detector recognises",
    "no detector found a module",
    "no Python module found in",
)
_PARTIAL = re.compile(r"^partial answer \((.*)\) — overlay reflects what exists$", re.MULTILINE)
_VERSION_TIMEOUT = 60.0
# R19: a compiler error names a file and a place: javac's `<file>:3: error: …`, Maven's
# `[ERROR] <file>:[3,8] …`. Maven's lines that only point elsewhere are never the reason.
_COMPILER_ERROR = re.compile(r": error: |:\[\d+,\d+\] ")
_MAVEN_NOISE = (
    "[Help",
    "-> [Help",
    "Re-run Maven",
    "To see the full stack trace",
    "For more information",
)
_GRADLE_WRONG = "* What went wrong:"


@dataclass(frozen=True)
class ScanOutcome:
    commit: str
    modules: list[ScannedModule]
    enrich: dict[str, object] | None
    install_error: str | None
    check_files: tuple[tuple[str, str], ...] = ()  # (path, text) the check proposal reads


class ScanFailed(Exception):
    """A scan failed; the message is the one line the page shows. `commit` is the cloned
    commit, when the clone worked."""

    def __init__(self, message: str, commit: str | None = None) -> None:
        super().__init__(message)
        self.commit = commit


type Line = Callable[[str], str]  # `one_line` that hides the scan's temporary folder


def _enrich_result(code: int, out: str, err: str, line: Line) -> dict[str, object]:
    """R5: `{}` when clean; `{"error": reason, "refused": n}` for a partial answer (Sextant
    exits 0 and prints `partial answer (<reason>) — …` and a `refused claim i: …` line per
    refused claim; `refused` is left out when 0); `{"error": line}` when enrich failed."""
    if code != 0:
        return {"error": line(err)}
    partial = _PARTIAL.search(out)
    if partial is None:
        return {}
    refused = sum(line.startswith("refused claim ") for line in out.splitlines())
    return {"error": partial.group(1), **({"refused": refused} if refused else {})}


def _child_env() -> dict[str, str]:
    # Meridian's own key reaches no child; `enrich` gets the [sextant] profile's key only.
    return {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}


async def _run(
    args: Sequence[str], cwd: Path | None, deadline: float, env: dict[str, str]
) -> tuple[int, str, str]:
    """One process in its own process group: (exit code, stdout, stderr). At the deadline (or
    on cancel) the whole group is killed and the error goes on (TimeoutError at the deadline)."""
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except FileNotFoundError:
        return 127, "", f"error: {args[0]} not found"
    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
    try:
        out, err = await asyncio.wait_for(process.communicate(), remaining)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
        raise
    assert process.returncode is not None
    return process.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


async def _install(root: Path, deadline: float, env: dict[str, str], line: Line) -> str | None:
    """Fills `<root>/.venv`, where Sextant's Python detector looks: beside the build file, and
    at the root for every member of a uv workspace. Returns the first error line, or None."""
    venv: list[tuple[str, ...]] = [("uv", "venv", ".venv")]
    if (root / "uv.lock").is_file():
        commands: list[tuple[str, ...]] = [("uv", "sync", "--frozen")]
    elif (root / "pyproject.toml").is_file() or (root / "setup.py").is_file():
        commands = [*venv, ("uv", "pip", "install", "--python", ".venv", "-e", ".")]
    elif (root / "requirements.txt").is_file():
        commands = [*venv, ("uv", "pip", "install", "--python", ".venv", "-r", "requirements.txt")]
    else:
        return None
    for command in commands:
        code, _, err = await _run(command, root, deadline, env)
        if code != 0:
            return line(err)
    return None


def _wrapper_or(root: Path, wrapper: str, tool: str) -> str:
    path = root / wrapper
    return f"./{wrapper}" if path.is_file() and os.access(path, os.X_OK) else tool


async def _build(root: Path, deadline: float, env: dict[str, str], line: Line) -> None:
    """R17: compile a Maven or Gradle repo (its tests skipped), so `analyze` reads its classes.
    A failed build fails the scan."""
    gradle = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
    if (root / "pom.xml").is_file():
        command = (_wrapper_or(root, "mvnw", "mvn"), "-B", "-q", "-DskipTests", "compile")
    elif any((root / name).is_file() for name in gradle):
        command = (_wrapper_or(root, "gradlew", "gradle"), "classes", "-q", "-x", "test")
    else:
        return
    code, out, err = await _run(command, root, deadline, env)
    if code != 0:
        output = out + "\n" + err  # Maven writes its errors on stdout
        raise ScanFailed(f"Build failed: {line(_build_error(err, out) or output)}")


def _build_error(err: str, out: str) -> str | None:
    """R19: the line that says why a build failed (stderr first, then stdout), or None: a
    compiler error, else Maven's first `[ERROR]` line that is not boilerplate (without
    `[ERROR] `), else Gradle's first line after `* What went wrong:`."""
    lines = [x.strip() for x in f"{err}\n{out}".splitlines() if x.strip()]
    errors = [
        x.removeprefix("[ERROR]").strip()
        for x in lines
        if x.startswith("[ERROR]") or _COMPILER_ERROR.search(x)
    ]
    errors = [x for x in errors if x and not x.startswith(_MAVEN_NOISE)]
    if errors:
        return next((x for x in errors if _COMPILER_ERROR.search(x)), errors[0])
    if _GRADLE_WRONG in lines and lines[-1] != _GRADLE_WRONG:
        return lines[lines.index(_GRADLE_WRONG) + 1]
    return None


def _modules(root: Path) -> list[tuple[str, Path, Path]]:
    """(key, module folder, results folder) of each module `analyze` analysed: the rows of
    `<root>/.sextant/modules.json` (the key is the row's `dir`), or the root alone (key `.`)
    when only `<root>/.sextant` is."""
    listing = root / ".sextant" / "modules.json"
    if not listing.is_file():
        return [(".", root, root / ".sextant")] if (root / ".sextant").is_dir() else []
    rows = json.loads(listing.read_text(encoding="utf-8"))["modules"]
    return [
        (row["dir"], root / row["dir"], root / row["results"]) for row in rows if row["analyzed"]
    ]


def _inbound(results: Path) -> dict[str, int]:
    """`endpoints.inbound` of `<results>/metadata.json` (protocol → count); `{}` when the file
    is missing or unreadable. A value that is not a whole count of 0 or more is dropped."""
    try:
        metadata = json.loads((results / "metadata.json").read_text(encoding="utf-8"))
        inbound = metadata["endpoints"]["inbound"].items()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    return {k: v for k, v in inbound if isinstance(k, str) and type(v) is int and v >= 0}


async def _clone(url: str, branch: str, root: Path, deadline: float, hide: Sequence[str]) -> str:
    loop = asyncio.get_running_loop()
    try:
        return await clone(url, branch, root, timeout=max(0.0, deadline - loop.time()), hide=hide)
    except GitError as error:
        if loop.time() >= deadline:
            raise TimeoutError from None
        raise ScanFailed(str(error)) from None


async def _scan(
    commit: str, sextant: SextantSettings, root: Path, deadline: float, line: Line, name: str
) -> ScanOutcome:
    env = _child_env()
    files = await asyncio.to_thread(check_files, root)  # before the install writes files
    install_error = await _install(root, deadline, env, line)
    await _build(root, deadline, env, line)
    module = (*sextant.command, "module")
    code, _, err = await _run(
        (*module, "analyze", "--allow-resolve", str(root)), root, deadline, env
    )
    if code != 0:
        if any(text in err for text in _NOTHING_TO_READ):
            return ScanOutcome(commit, [], None, install_error, files)
        raise ScanFailed(line(err))
    enrich: dict[str, object] | None = None if sextant.auth is None else {}
    enrich_env = env
    if sextant.auth == "api-key" and sextant.api_key:
        enrich_env = {**env, "ANTHROPIC_API_KEY": sextant.api_key}
    modules = []
    for key, folder, results in _modules(root):
        place = (str(folder), "--workspace", str(results))
        code, _, err = await _run((*module, "render", *place), root, deadline, env)
        if code != 0:
            raise ScanFailed(line(err))
        if sextant.auth is not None:
            model = ("--model", sextant.model) if sextant.model else ()
            code, out, err = await _run(
                (*module, "enrich", *place, "--auth", sextant.auth, *model),
                root,
                deadline,
                enrich_env,
            )
            if enrich == {}:  # the first module that is not clean gives the reason
                enrich = _enrich_result(code, out, err, line)
        markdown = (results / "render" / "architecture.md").read_text(encoding="utf-8")
        module_name, path = (name, "") if key == "." else (key, key)
        modules.append(ScannedModule(key, module_name, path, _inbound(results), markdown))
    return ScanOutcome(commit, modules, enrich, install_error, files)


async def scan_repo(
    url: str,
    branch: str,
    sextant: SextantSettings,
    scratch_dir: Path,
    time_cap_seconds: float,
    repo_name: str | None = None,
) -> ScanOutcome:
    """Scan one repository; raises `ScanFailed` with the line the page shows (no local path in
    it, nor in the outcome's texts) and the cloned commit. The root module takes `repo_name`
    (default: the URL's last part)."""
    deadline = asyncio.get_running_loop().time() + time_cap_seconds
    scratch_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="scan-", dir=scratch_dir))
    folder_name = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git") or "repo"
    # the resolved path first: on macOS /tmp/x resolves to /private/tmp/x
    hide = (str(folder.resolve()), str(folder))
    line = partial(one_line, hide=hide)
    commit = None
    try:
        commit = await _clone(url, branch, folder / folder_name, deadline, hide)
        return await _scan(
            commit, sextant, folder / folder_name, deadline, line, repo_name or folder_name
        )
    except TimeoutError:
        minutes = max(1, math.ceil(time_cap_seconds / 60))
        raise ScanFailed(f"The scan took longer than {minutes} min", commit) from None
    except ScanFailed as error:
        error.commit = commit
        raise
    except Exception as error:  # noqa: BLE001 - e.g. an OSError that names a file in the folder
        raise ScanFailed(line(f"{type(error).__name__}: {error}".splitlines()[0]), commit) from None
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)


async def sextant_version(sextant: SextantSettings) -> str:
    """`<command> --version`: the text after `sextant `."""
    deadline = asyncio.get_running_loop().time() + _VERSION_TIMEOUT
    try:
        code, out, err = await _run((*sextant.command, "--version"), None, deadline, _child_env())
    except TimeoutError:
        raise ScanFailed(f"sextant --version took longer than {_VERSION_TIMEOUT:.0f} s") from None
    if code != 0:
        raise ScanFailed(one_line(err))
    return out.strip().removeprefix("sextant ")
