"""The gate (development stage spec, "The gate"), at the head of a run. The repo's check command,
the plan's checks and the red proof run code that the agent wrote: so they run inside `srt`, with
the agent's sandbox profile. Then Meridian's code runs gitleaks, the dependency audit and semgrep outside the
sandbox, on files only and with no credentials. A failure is an Important finding; an audit or
semgrep result that is also at the base is `pre_existing`."""

import asyncio
import json
import os
import re
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from meridian.application.assistants.workspace import ENV_ALLOW
from meridian.application.development.coding import hide_of
from meridian.application.development.ports import DevRunRow, NewFinding
from meridian.application.development.redproof import ProofTest, red_proof
from meridian.application.development.report import clean
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import RunFolder, Workspaces
from meridian.application.systems.git import _kill

_TAIL = 40
#: The environment of the tools outside the sandbox: no credential of the owner.
_OUTSIDE_ENV = ("PATH", "HOME", "LANG", "TMPDIR")
_USERINFO = re.compile(r"://[^/@\s]+@")
#: The other forms of the sandbox proxy's password in a command's environment.
_PROXY_SECRET = re.compile(r"(_PROXY_PASSWORD=|Proxy-Authorization: Basic )\S+")
_LOCKS = ("uv.lock", "package-lock.json")
_NO_LOCK = "dependency audit: skipped (no uv.lock or package-lock.json)"
_LATE = "The gate reached the time limit of the run."

type Keyed = list[tuple[object, NewFinding]]  # a key that is the same at the base, and the finding


class GateUnavailable(Exception):
    """A gate tool is not installed. The agent cannot fix that: the run fails."""


@dataclass(frozen=True)
class GateResult:
    findings: list[NewFinding]
    notes: list[str]


def _exe(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise GateUnavailable(f"The gate needs {name}: install it (see the RUNBOOK)")
    return path


def _clean(text: str, hide: Sequence[str]) -> str:
    """Each line cleaned; a `user:password@` (the sandbox proxy's) shows as `<hidden>@`."""
    # clean() removes a whole `user:password@`; an empty one passes it and gets the mark after
    text = _PROXY_SECRET.sub(r"\1<hidden>", text)
    lines = (clean(_USERINFO.sub("://@", x), hide, limit=None) for x in text.splitlines())
    return "\n".join(x.replace("://@", "://<hidden>@") for x in lines)


def _regular(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


async def _call(
    argv: Sequence[str], *, cwd: Path, env: dict[str, str], deadline: float, merge: bool = False
) -> tuple[int, str, str]:
    """The exit code, the output and the errors. The whole process group is killed at the end,
    also after a timeout or a cancel: no sandboxed process stays behind."""
    left = deadline - asyncio.get_running_loop().time()
    if left <= 0:
        raise TimeoutError(_LATE)
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=env,
        start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT if merge else asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), left)
    except TimeoutError:
        raise TimeoutError(_LATE) from None
    finally:
        await _kill(process)  # also after a normal exit: a background child of a check
    text = out.decode("utf-8", "replace")
    return process.returncode or 0, text, (err or b"").decode("utf-8", "replace")


def _failed(tool: str, code: int, err: str, hide: Sequence[str]) -> RuntimeError:
    lines = [x for x in _clean(err, hide).splitlines() if x.strip()]
    return RuntimeError(f"{tool} failed (exit {code}): {lines[-1] if lines else 'no message'}")


def _json(tool: str, code: int, out: str, err: str, hide: Sequence[str]) -> Any:
    try:
        return json.loads(out)
    except ValueError:
        raise _failed(tool, code, err, hide) from None


class _Gate:
    def __init__(
        self,
        run: DevRunRow,
        folder: RunFolder,
        workspaces: Workspaces,
        tools: dict[str, str],
        deadline: float,
    ) -> None:
        self.run, self.folder, self.ws, self.tools = run, folder, workspaces, tools
        self.deadline = deadline
        self.hide = hide_of(folder)
        self.env = {k: os.environ[k] for k in _OUTSIDE_ENV if k in os.environ}

    async def call(self, argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        return await _call(argv, cwd=cwd, env=self.env, deadline=self.deadline)

    async def shell(self, command: str, settings: Path, deadline: float) -> tuple[int, str]:
        """The exit code of a command in the sandbox, and the cleaned last lines of its output."""
        env = {k: v for k, v in os.environ.items() if any(fnmatchcase(k, p) for p in ENV_ALLOW)}
        java = self.folder.env["CLAUDE_ENV_FILE"]  # Gradle and Maven get the sandbox's proxy
        argv = [
            self.tools["srt"],
            "--settings",
            str(settings),
            "sh",
            "-c",
            f'. "{java}"; {command}',
        ]
        code, out, _ = await _call(
            argv,
            cwd=self.folder.repo,
            env=env | self.folder.env,
            deadline=deadline,
            merge=True,
        )
        return code, _clean("\n".join(out.splitlines()[-_TAIL:]), self.hide)

    async def check(self, command: str, settings: Path) -> NewFinding | None:
        code, tail = await self.shell(command, settings, self.deadline)
        if not code:
            return None
        failed = _clean(f"`{command}` failed (exit {code}):", self.hide)
        return NewFinding("gate:check", "important", f"{failed}\n{tail}".rstrip("\n"))

    async def gitleaks(self, base: str, head: str) -> list[NewFinding]:
        # gitleaks reads a `.gitleaksignore` in its cwd and in the folder that it scans, even with
        # --config (live check): both are a folder of Meridian's own; GIT_DIR names the history
        with tempfile.TemporaryDirectory() as tmp:
            report, config = Path(tmp) / "gitleaks.json", Path(tmp) / "gitleaks.toml"
            # Meridian's own config: a `.gitleaks.toml` that the agent commits is never read
            config.write_text("[extend]\nuseDefault = true\n")
            code, _, err = await _call(
                [self.tools["gitleaks"], "git", "--no-banner", "--redact", "--config", str(config),
                 "--report-format", "json", "--report-path", str(report), "--log-opts",
                 f"{base}..{head}", tmp],
                cwd=Path(tmp),
                env=self.env | {"GIT_DIR": str(self.folder.repo / ".git")},
                deadline=self.deadline,
            )  # fmt: skip
            try:
                leaks = json.loads(report.read_text())
            except (OSError, ValueError):
                leaks = []
        if code and not leaks:
            raise _failed("gitleaks", code, err, self.hide)
        return [NewFinding("gate:gitleaks", "important", self.leak(x)) for x in leaks]

    def leak(self, x: dict[str, Any]) -> str:
        """Never the secret (planning ruling): the rule, the place and the commit."""
        text = f"gitleaks {x['RuleID']} in {x['File']}:{x['StartLine']} (commit {x['Commit'][:7]})"
        return _clean(text, self.hide)

    async def scans(self, tree: Path, paths: Sequence[str], ref: str) -> Keyed:
        """The audit of each lock file and semgrep on `paths`, in `tree` (a checkout of `ref`)."""
        found: Keyed = []
        if _regular(tree / "uv.lock"):
            found += await self.pip_audit(tree)
        if _regular(tree / "package-lock.json"):
            found += await self.npm_audit(tree)
        paths = [p for p in paths if _regular(tree / p)]
        if paths:
            found += await self.semgrep(tree, paths, ref)
        return found

    def audit(self, scenario: str) -> tuple[object, NewFinding]:
        return scenario, NewFinding("gate:audit", "important", _clean(scenario, self.hide))

    async def pip_audit(self, tree: Path) -> Keyed:
        code, out, err = await self.call(
            [self.tools["uv"], "export", "--frozen", "--no-hashes", "--no-emit-project",
             "--format", "requirements-txt"],
            tree,
        )  # fmt: skip
        if code:
            raise _failed("uv export", code, err, self.hide)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "requirements.txt").write_text(out)
            code, out, err = await self.call(
                [self.tools["pip-audit"], "--no-deps", "--disable-pip", "--format", "json",
                 "-r", "requirements.txt"],
                Path(tmp),
            )  # fmt: skip
        data = _json("pip-audit", code, out, err, self.hide)
        return [
            self.audit(
                f"{dep['name']} {dep['version']}: {v['id']}"
                f" (fixed in {', '.join(v.get('fix_versions') or ['no version yet'])})"
            )
            for dep in data.get("dependencies", [])
            for v in dep.get("vulns", [])
        ]

    async def npm_audit(self, tree: Path) -> Keyed:
        code, out, err = await self.call([self.tools["npm"], "audit", "--omit=dev", "--json"], tree)
        data = _json("npm audit", code, out, err, self.hide)
        if "error" in data:
            raise _failed("npm audit", code, json.dumps(data["error"]), self.hide)
        lock = json.loads((tree / "package-lock.json").read_text()).get("packages", {})
        found: Keyed = []
        for name, vuln in data.get("vulnerabilities", {}).items():
            versions = {lock.get(n, {}).get("version") for n in vuln.get("nodes", [])} - {None}
            version = ", ".join(sorted(versions)) or vuln.get("range", "")
            fix = vuln.get("fixAvailable")
            fixed = "a newer version" if fix else "no version yet"
            if isinstance(fix, dict):  # the fix can be a new version of a parent package
                fixed = (
                    fix["version"] if fix.get("name") == name else f"{fix['name']} {fix['version']}"
                )
            for via in vuln.get("via", []):
                if isinstance(via, dict):  # a text names another package, with its own entry
                    ident = str(via.get("url", "")).rsplit("/", 1)[-1] or str(via.get("source"))
                    found.append(self.audit(f"{name} {version}: {ident} (fixed in {fixed})"))
        return found

    async def semgrep(self, tree: Path, paths: Sequence[str], ref: str) -> Keyed:
        code, out, err = await self.call(
            [self.tools["semgrep"], "scan", "--config", "p/default", "--metrics", "off", "--json",
             "--quiet", "--disable-nosem", *paths],
            tree,
        )  # fmt: skip
        found: Keyed = []
        texts: dict[str, list[str]] = {}
        for result in _json("semgrep", code, out, err, self.hide).get("results", []):
            path, line, rule = result["path"], result["start"]["line"], result["check_id"]
            if path not in texts:  # semgrep's own `lines` needs a login
                text = await self.ws.text_at(self.run, ref, path)
                lines = (text or "").split("\n")  # as git numbers lines: not splitlines()
                texts[path] = lines[:-1] if lines[-1] == "" else lines
            quote = texts[path][line - 1] if 0 < line <= len(texts[path]) else None
            message = result.get("extra", {}).get("message", "")
            finding = NewFinding(
                "gate:semgrep", "important", _clean(f"semgrep {rule}: {message}", self.hide),
                path=path, line=line, quote=quote,
            )  # fmt: skip
            found.append(((rule, path, (quote or "").strip()), finding))
        return found


async def run_gate(
    *,
    run: DevRunRow,
    folder: RunFolder,
    workspaces: Workspaces,
    settings: DevelopmentSettings,
    check_command: str,
    plan_checks: Sequence[str],
    head: str,
    deadline: float,
    base: str | None = None,
    tests: Sequence[ProofTest] = (),
) -> GateResult:
    """The gate's findings and notes. `deadline` is a `loop.time()` value: the gate shares the
    time cap of the verb `code`. `base` starts the range of the run's own change (default: the
    run's base commit). `tests`: the tests of the proof scenarios, for the red proof. A missing
    tool raises `GateUnavailable` before any step runs."""
    base = base or run.base_sha
    if base is None:
        raise RuntimeError("The run has no base commit.")
    commands = [c for c in (check_command, *plan_checks) if c.strip()]
    sandbox = bool(commands or tests)
    tools = {n: _exe(n) for n in (*(["srt"] if sandbox else []), "gitleaks", "semgrep")}
    locks = [n for n in _LOCKS if await workspaces.text_at(run, head, n) is not None]
    if "uv.lock" in locks:
        tools |= {n: _exe(n) for n in ("uv", "pip-audit")}
    if "package-lock.json" in locks:
        tools["npm"] = _exe("npm")
    gate = _Gate(run, folder, workspaces, tools, deadline)

    findings: list[NewFinding] = []
    local_binding = sandbox and await workspaces.uses_gradle(run)
    with tempfile.TemporaryDirectory() as tmp:  # outside every folder that srt lets a check write
        path = workspaces.srt_settings(
            run, Path(tmp), allowed_domains=settings.allowed_domains, local_binding=local_binding
        )
        for command in commands:
            if finding := await gate.check(command, path):
                findings.append(finding)
        proof, note = await red_proof(
            run, workspaces, tests, base=base, head=head, deadline=deadline,
            call=lambda command, until: gate.shell(command, path, until),
        )  # fmt: skip
        findings += proof

    # after the checks: this checks the clone's git settings again before gitleaks reads it
    changed = await workspaces.changed_files(run, base, head)
    findings += await gate.gitleaks(base, head)
    async with workspaces.checkout(run, head) as tree:
        new = dict(await gate.scans(tree, changed, head))  # one finding for each key
    if new:
        async with workspaces.checkout(run, base) as tree:
            old = {key for key, _ in await gate.scans(tree, changed, base)}
        findings += [replace(f, severity="pre_existing") if k in old else f for k, f in new.items()]
    return GateResult(findings, [x for x in (note, None if locks else _NO_LOCK) if x])
