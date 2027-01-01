"""The gate (development stage spec, "The gate"), at the head of a run. The repo's check command,
the plan's checks, the red proof and the planted bugs run code that the agent wrote: so they run
inside `srt`, with the agent's sandbox profile. Then Meridian's code runs gitleaks, the dependency audit and semgrep outside the
sandbox, on files only and with no credentials. A failure is an Important finding; an audit or
semgrep result that is also at the base is `pre_existing`."""

import json
import os
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from meridian.application.development.plantedbugs import Adapter, Stats, planted_bugs
from meridian.application.development.ports import (
    PROOF_COMMAND,
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    FindingRow,
    NewFinding,
)
from meridian.application.development.redproof import Call, ProofTest, red_proof
from meridian.application.development.sandbox import (
    GateUnavailable as GateUnavailable,  # noqa: PLC0414 (the callers of the gate import it here)
)
from meridian.application.development.sandbox import call, clean_output, exe, shell
from meridian.application.development.scenariostep import (
    Scenarios,
    check_services,
    scenario_step,
    untried_breaks,
)
from meridian.application.development.services import no_access, nothing
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import (
    Access,
    RunFolder,
    Workspaces,
    hide_of,
)

#: The environment of the tools outside the sandbox: no credential of the owner.
_OUTSIDE_ENV = ("PATH", "HOME", "LANG", "TMPDIR")
_CHECK = "gate:check"
_LOCKS = ("uv.lock", "package-lock.json")
_NO_LOCK = "dependency audit: skipped (no uv.lock or package-lock.json)"

type Keyed = list[tuple[object, NewFinding]]  # a key that is the same at the base, and the finding


@dataclass(frozen=True)
class GateResult:
    """`untried`: the known planted bugs and breaks that this gate did not test, with the reason;
    `planted`: the numbers of the planted bugs step, for each language."""

    findings: list[NewFinding]
    notes: list[str]
    untried: Mapping[UUID, str] = field(default_factory=dict)
    planted: list[Stats] = field(default_factory=list)


def _regular(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _failed(tool: str, code: int, err: str, hide: Sequence[str]) -> RuntimeError:
    lines = [x for x in clean_output(err, hide).splitlines() if x.strip()]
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
        return await call(argv, cwd=cwd, env=self.env, deadline=self.deadline)

    async def check(self, command: str, sandboxed: Call) -> NewFinding | None:
        code, tail = await sandboxed(command, self.deadline)
        if not code:
            return None
        failed = clean_output(f"`{command}` failed (exit {code}):", self.hide)
        return NewFinding(_CHECK, "important", f"{failed}\n{tail}".rstrip("\n"))

    async def gitleaks(self, base: str, head: str) -> list[NewFinding]:
        # gitleaks reads a `.gitleaksignore` in its cwd and in the folder that it scans, even with
        # --config (live check): both are a folder of Meridian's own; GIT_DIR names the history
        with tempfile.TemporaryDirectory() as tmp:
            report, config = Path(tmp) / "gitleaks.json", Path(tmp) / "gitleaks.toml"
            # Meridian's own config: a `.gitleaks.toml` that the agent commits is never read
            config.write_text("[extend]\nuseDefault = true\n")
            code, _, err = await call(
                [self.tools["gitleaks"], "git", "--no-banner", "--redact", "--config", str(config),
                 "--report-format", "json", "--report-path", str(report), "--log-opts",
                 f"{base}..{head}", tmp],
                cwd=Path(tmp),
                env=self.env | {
                    "GIT_DIR": str(self.folder.repo / ".git"), "GIT_NO_REPLACE_OBJECTS": "1",
                },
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
        return clean_output(text, self.hide)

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

    def audit(
        self, package: str, version: str, ident: str, fixed: str
    ) -> tuple[object, NewFinding]:
        """`detail.problem` has no version: a new release of the package is the same problem."""
        scenario = f"{package} {version}: {ident} (fixed in {fixed})"
        problem = clean_output(f"{package} {ident}", self.hide)
        return scenario, NewFinding(
            "gate:audit",
            "important",
            clean_output(scenario, self.hide),
            detail={"problem": problem},
        )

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
                dep["name"],
                dep["version"],
                v["id"],
                ", ".join(v.get("fix_versions") or ["no version yet"]),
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
                    found.append(self.audit(name, version, ident, fixed))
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
                "gate:semgrep", "important", clean_output(f"semgrep {rule}: {message}", self.hide),
                path=path, line=line, quote=quote,
            )  # fmt: skip
            found.append(((rule, path, (quote or "").strip()), finding))
        return found


class Sandboxed(Protocol):
    async def __call__(
        self, command: str, until: float, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]: ...


async def run_sandbox(
    run: DevRunRow, workspaces: Workspaces, settings: DevelopmentSettings, deadline: float,
    *, access: Callable[[], Awaitable[Access]] = no_access,
) -> Sandboxed:  # fmt: skip
    """Runs a command in the clone with the sandbox profile of the agent, none past `deadline`. A
    settings file for each command: only one that asks for ports or sockets gets them, and the
    switch for local services (`access`) acts at once."""
    folder = workspaces.folder(run.id)
    own = await workspaces.permissions(run, swift_temp=settings.swift_temp_folder)

    async def sandboxed(
        command: str, until: float, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        permissions = own.with_access(await access())
        with tempfile.TemporaryDirectory() as tmp:  # outside every folder that a check can write
            path = workspaces.srt_settings(
                run, Path(tmp), allowed_domains=settings.allowed_domains, sockets=sockets,
                permissions=replace(permissions, local_ports=permissions.local_ports or local_ports),
            )  # fmt: skip
            return await shell(
                command, srt=exe("srt"), settings=path, folder=folder, hide=hide_of(folder),
                deadline=min(until, deadline), lines=40, more_env=permissions.env,
            )  # fmt: skip

    return sandboxed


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
    known: Sequence[FindingRow] = (),
    adapters: Sequence[Adapter] = (),
    app_tests: AbstractAsyncContextManager[None] | None = None,
    scenarios: Scenarios | None = None,
    access: Callable[[], Awaitable[Access]] = no_access,
    fresh: Callable[[], Awaitable[None]] = nothing,
) -> GateResult:
    """The gate's findings and notes. `deadline` is a `loop.time()` value: the gate shares the
    time cap of the verb `code`. `base` starts the range of the run's own change (default: the
    run's base commit). `tests`: the tests of the proof scenarios, for the red proof. `known`:
    the run's findings of planted bugs and of breaks; `adapters`: the tools that plant bugs.
    `app_tests`: open for the checks and the red proof, not for the planted bugs. `scenarios`: the
    scenario step runs in place of the red proof, or its last green result stands. `access`: what
    the switch for local services gives, read for each command. `fresh`: removes what the earlier
    commands of the run left running. It is called before the checks and before the planted bugs,
    not between two checks: one can start the services of the next. A missing tool raises
    `GateUnavailable`, and a missing service of a scenario raises `ServicesMissing`, before any
    step runs."""
    base = base or run.base_sha
    if base is None:
        raise RuntimeError("The run has no base commit.")
    commands = [c for c in (check_command, *plan_checks) if c.strip()]
    planting = bool(adapters) and settings.planted_bugs.severity != "off"
    sandbox = bool(commands or tests or scenarios or planting)
    tools = {n: exe(n) for n in (*(["srt"] if sandbox else []), "gitleaks", "semgrep")}
    locks = [n for n in _LOCKS if await workspaces.text_at(run, head, n) is not None]
    if "uv.lock" in locks:
        tools |= {n: exe(n) for n in ("uv", "pip-audit")}
    if "package-lock.json" in locks:
        tools["npm"] = exe("npm")
    if scenarios and not scenarios.last:
        check_services(scenarios.tests, scenarios.missing)
    gate = _Gate(run, folder, workspaces, tools, deadline)
    sandboxed = await run_sandbox(run, workspaces, settings, deadline, access=access)

    findings: list[NewFinding] = []
    note: str | None
    async with app_tests or nullcontext():
        if commands:
            await fresh()
        for command in commands:
            if finding := await gate.check(command, sandboxed):
                findings.append(finding)
        if scenarios:
            result = scenarios.last or await scenario_step(
                run, workspaces, scenarios.tests, scenarios.breaks, head=head,
                missing=lambda _: None, call=sandboxed, deadline=deadline, fresh=fresh,
            )  # fmt: skip
            proof, note = result.findings, result.note
        else:
            proof, note = await red_proof(
                run, workspaces, tests, base=base, head=head, deadline=deadline,
                call=sandboxed, fresh=fresh,
            )  # fmt: skip
    findings += proof
    if planting:  # the last proof left the services of other code
        await fresh()
    planted = await planted_bugs(
        run, workspaces, adapters, settings.planted_bugs, base=base, head=head, tests=tests,
        known=[f for f in known if f.source != SCENARIO_BREAK],
        checks_pass=not any(f.source in (_CHECK, PROOF_COMMAND, SCENARIO_TEST) for f in findings),
        shell=sandboxed, deadline=deadline,
    )  # fmt: skip
    findings += planted.findings

    # after the checks: this checks the clone's git settings again before gitleaks reads it
    changed = await workspaces.changed_files(run, base, head)
    findings += await gate.gitleaks(base, head)
    async with workspaces.checkout(run, head) as tree:
        new = dict(await gate.scans(tree, changed, head))  # one finding for each key
    if new:
        async with workspaces.checkout(run, base) as tree:
            old = {key for key, _ in await gate.scans(tree, changed, base)}
        findings += [replace(f, severity="pre_existing") if k in old else f for k, f in new.items()]
    notes = [x for x in (note, *planted.notes, None if locks else _NO_LOCK) if x]
    untried = {**planted.untried, **untried_breaks(proof, known)}
    return GateResult(findings, notes, untried, planted.stats)
