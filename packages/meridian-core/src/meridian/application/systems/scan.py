"""The scan of one repository (MERIDIAN-139): clone it into a temporary folder, install its
dependencies, run Sextant as a separate command (analyze, then render and enrich per module)
and collect the Markdown documents. The temporary folder is deleted in every case."""

import asyncio
import contextlib
import json
import math
import os
import re
import shutil
import signal
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from meridian.application.systems.git import GitError, clone
from meridian.application.systems.model import SextantSettings, strip_userinfo

# `sextant module analyze` exits 1 with one of these when the repo holds no module it reads:
# a `NoAdapterError` traceback (no build file it knows) or `Error: no Python module found …`.
_NOTHING_TO_READ = (
    "no detector recognises",
    "no detector found a module",
    "no Python module found in",
)
_PARTIAL = re.compile(r"^partial answer \((.*)\) — overlay reflects what exists$", re.MULTILINE)
_VERSION_TIMEOUT = 60.0


@dataclass(frozen=True)
class ScanOutcome:
    commit: str
    modules: int
    documents: list[tuple[str, str]]
    enrich: dict[str, object] | None
    install_error: str | None


class ScanFailed(Exception):
    """A scan failed; the message is the one line the page shows."""


def _error_line(stderr: str) -> str:
    """The first `fatal:`/`error:` line, else the last line (a traceback ends with its cause)."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    marked = (line for line in lines if line.lower().startswith(("fatal:", "error:")))
    return strip_userinfo(next(marked, lines[-1] if lines else "failed with no message"))[:200]


def _enrich_result(code: int, out: str, err: str) -> dict[str, object]:
    """R5: `{}` when clean; `{"error": reason, "refused": n}` for a partial answer (Sextant
    exits 0 and prints `partial answer (<reason>) — …` and a `refused claim i: …` line per
    refused claim; `refused` is left out when 0); `{"error": line}` when enrich failed."""
    if code != 0:
        return {"error": _error_line(err)}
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


async def _install(root: Path, deadline: float, env: dict[str, str]) -> str | None:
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
            return _error_line(err)
    return None


def _modules(root: Path, repo_name: str) -> list[tuple[str, Path, Path]]:
    """(document name, module folder, results folder) of each module `analyze` analysed: the
    rows of `<root>/.sextant/modules.json`, or the root alone when only `<root>/.sextant` is."""
    listing = root / ".sextant" / "modules.json"
    if not listing.is_file():
        return [(repo_name, root, root / ".sextant")] if (root / ".sextant").is_dir() else []
    rows = json.loads(listing.read_text(encoding="utf-8"))["modules"]
    return [
        (repo_name if row["dir"] == "." else row["dir"], root / row["dir"], root / row["results"])
        for row in rows
        if row["analyzed"]
    ]


async def _scan(
    url: str, branch: str, sextant: SextantSettings, root: Path, deadline: float
) -> ScanOutcome:
    loop = asyncio.get_running_loop()
    try:
        commit = await clone(url, branch, root, timeout=max(0.0, deadline - loop.time()))
    except GitError as error:
        if loop.time() >= deadline:
            raise TimeoutError from None
        raise ScanFailed(str(error)) from None
    env = _child_env()
    install_error = await _install(root, deadline, env)
    module = (*sextant.command, "module")
    code, _, err = await _run(
        (*module, "analyze", "--allow-resolve", str(root)), root, deadline, env
    )
    if code != 0:
        if any(text in err for text in _NOTHING_TO_READ):
            return ScanOutcome(commit, 0, [], None, install_error)
        raise ScanFailed(_error_line(err))
    enrich: dict[str, object] | None = None if sextant.auth is None else {}
    enrich_env = env
    if sextant.auth == "api-key" and sextant.api_key:
        enrich_env = {**env, "ANTHROPIC_API_KEY": sextant.api_key}
    documents = []
    for name, folder, results in _modules(root, root.name):
        place = (str(folder), "--workspace", str(results))
        code, _, err = await _run((*module, "render", *place), root, deadline, env)
        if code != 0:
            raise ScanFailed(_error_line(err))
        if sextant.auth is not None:
            model = ("--model", sextant.model) if sextant.model else ()
            code, out, err = await _run(
                (*module, "enrich", *place, "--auth", sextant.auth, *model),
                root,
                deadline,
                enrich_env,
            )
            if enrich == {}:  # the first module that is not clean gives the reason
                enrich = _enrich_result(code, out, err)
        markdown = results / "render" / "architecture.md"
        documents.append((name, markdown.read_text(encoding="utf-8")))
    return ScanOutcome(commit, len(documents), documents, enrich, install_error)


async def scan_repo(
    url: str, branch: str, sextant: SextantSettings, scratch_dir: Path, time_cap_seconds: float
) -> ScanOutcome:
    """Scan one repository; raises `ScanFailed` with the line the page shows."""
    deadline = asyncio.get_running_loop().time() + time_cap_seconds
    scratch_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="scan-", dir=scratch_dir))
    repo_name = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git") or "repo"
    try:
        return await _scan(url, branch, sextant, folder / repo_name, deadline)
    except TimeoutError:
        minutes = max(1, math.ceil(time_cap_seconds / 60))
        raise ScanFailed(f"The scan took longer than {minutes} min") from None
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
        raise ScanFailed(_error_line(err))
    return out.strip().removeprefix("sextant ")
