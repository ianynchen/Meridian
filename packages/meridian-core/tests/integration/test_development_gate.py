"""The gate, with real git and a real `sh`. A fake `srt` on `PATH` records its argv and runs the
rest, so the profile test always runs; the real tools run when they are installed."""

import asyncio
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from uuid import uuid4

import pytest

from meridian.application.assistants.workspace import ENV_ALLOW
from meridian.application.development import redproof, workspace
from meridian.application.development.gate import GateResult, GateUnavailable, run_gate
from meridian.application.development.plantedbugs import (
    Adapter,
    Bench,
    NotDone,
    Target,
    Tried,
)
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.ports import DevRunRow, FindingRow
from meridian.application.development.redproof import ProofTest, proof_tests, red_proof
from meridian.application.development.services import no_access, nothing
from meridian.application.development.settings import DevelopmentSettings, PlantedBugsSettings
from meridian.application.development.workspace import Access, Workspaces
from meridian.application.ports import RepoRow


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(cwd: Path, files: dict[str, str], message: str = "change") -> None:
    for name, text in files.items():
        (cwd / name).parent.mkdir(parents=True, exist_ok=True)
        (cwd / name).write_text(text)
    sh(cwd, "add", ".")
    sh(cwd, "commit", "-q", "-m", message)


def tool(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}")
    path.chmod(0o755)


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = Owner\n\temail = owner@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fake `srt`, `gitleaks` and `semgrep` before the real `PATH`; a test removes a fake to
    use the real tool."""
    path = tmp_path / "bin"
    path.mkdir()
    log = tmp_path / "srt.log"
    tool(
        path,
        "srt",
        f'printf "%s\\n" "$0" "$@" > "{log}"\nenv > "{log}.env"\ncp "$2" "{log}.settings"\n'
        'shift 2\nexec "$@"\n',
    )
    tool(
        path,
        "gitleaks",
        'while [ $# -gt 0 ]; do [ "$1" = --report-path ] && printf "[]" > "$2"; shift; done\n',
    )
    tool(path, "semgrep", 'printf \'{"results": [], "errors": []}\'\n')
    monkeypatch.setenv("PATH", f"{path}{os.pathsep}{os.environ['PATH']}")
    return path


def real(bin_dir: Path, name: str) -> None:
    (bin_dir / name).unlink()
    if not shutil.which(name):
        pytest.skip(f"{name} is not installed")


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    path = tmp_path / "origin"
    path.mkdir()
    sh(path, "init", "-q", "-b", "main")
    commit(path, {"a.txt": "a\n"}, "first")
    return path


@pytest.fixture
def ws(tmp_path: Path) -> Workspaces:
    return Workspaces(tmp_path / "work")


async def start(ws: Workspaces, origin: Path) -> DevRunRow:
    now = datetime.now(UTC)
    repo = RepoRow(
        id=uuid4(), name="app", url=str(origin), branch="main",
        issues_url=None,
    )  # fmt: skip
    run = DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="c", work_order="w1", title="t", repo_id=repo.id, branch="meridian/w1",
        base_ref="main", base_sha=None, head_sha=None, state="gate",
        tier_start="standard", tier_now="standard", session_id=None, report={},
        gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
        created_at=now, started_at=None, ended_at=None,
        rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
    )  # fmt: skip
    return replace(run, base_sha=await ws.prepare(run, repo))


async def gate(
    ws: Workspaces, run: DevRunRow, check: str = "", plan_checks: tuple[str, ...] = (),
    head: str | None = None, seconds: float = 300, base: str | None = None,
    tests: tuple[ProofTest, ...] = (), adapters: tuple[Adapter, ...] = (),
    known: tuple[FindingRow, ...] = (), planted: PlantedBugsSettings | None = None,
    swift_temp: bool = True, access: Callable[[], Awaitable[Access]] = no_access,
    fresh: Callable[[], Awaitable[None]] = nothing,
) -> GateResult:  # fmt: skip
    settings = DevelopmentSettings(
        work_dir=ws._work_dir, coder={}, allowed_domains=("pypi.org", "github.com"),
        planted_bugs=planted or PlantedBugsSettings(), swift_temp_folder=swift_temp,
    )  # fmt: skip
    return await run_gate(
        run=run, folder=ws.folder(run.id), workspaces=ws, settings=settings,
        check_command=check, plan_checks=plan_checks, head=head or await ws.head(run),
        deadline=asyncio.get_running_loop().time() + seconds, base=base,
        tests=tests, adapters=adapters, known=known, access=access, fresh=fresh,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("build", "ports", "certificates"),
    [(None, False, False), ("gradlew", True, False), ("src/Shop.csproj", True, True)],
)
async def test_the_check_runs_under_srt_with_the_agents_profile(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, build: str | None, ports: bool, certificates: bool,
) -> None:  # fmt: skip
    if build:
        commit(origin, {build: "x\n"})
    monkeypatch.setenv("TW_SECRET", "x")
    telemetry = (
        "OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_HEADERS", "MERIDIAN_OTEL_TEXT",
        "OTEL_LOGS_EXPORTER", "LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
        "MERIDIAN_LANGFUSE_TEXT",
    )  # fmt: skip
    for name in telemetry:
        monkeypatch.setenv(name, "k3y")
    run = await start(ws, origin)
    folder = ws.folder(run.id)
    result = await gate(ws, run, "true")
    assert result.findings == []
    argv = (tmp_path / "srt.log").read_text().splitlines()
    assert [Path(argv[0]).name, argv[1]] == ["srt", "--settings"]
    assert argv[3:] == ["sh", "-c", f'. "{folder.env["CLAUDE_ENV_FILE"]}"; true']
    settings = json.loads((tmp_path / "srt.log.settings").read_text())
    # outside every allowWrite folder, so no check can replace it; removed after the gate
    assert not Path(argv[2]).is_relative_to(folder.root) and not Path(argv[2]).exists()
    assert settings["filesystem"]["allowWrite"] == [str(folder.root)]
    assert str(Path.home() / ".ssh") in settings["filesystem"]["denyRead"]
    assert str(ws._work_dir / "repos") in settings["filesystem"]["denyRead"]
    assert settings["network"]["allowedDomains"] == ["pypi.org", "github.com"]
    assert settings["network"].get("allowLocalBinding", False) is ports
    assert settings.get("enableWeakerNetworkIsolation", False) is certificates
    env = dict(
        x.split("=", 1) for x in (tmp_path / "srt.log.env").read_text().splitlines() if "=" in x
    )
    shell = {"PWD", "SHLVL", "_", "OLDPWD", "__CF_USER_TEXT_ENCODING"}  # the fake's own sh
    assert "TW_SECRET" not in env
    assert not env.keys() & set(telemetry)
    assert all(
        k in folder.env or any(fnmatchcase(k, p) for p in ENV_ALLOW)
        for k in env.keys() - shell - {"CLAUDE_CODE_TMPDIR"}
    )
    assert {k: env[k] for k in folder.env} == folder.env
    # a temp folder for the command, and one for `srt` itself, where no command can write
    assert Path(env["CLAUDE_CODE_TMPDIR"]).parent == Path("/tmp/claude")
    assert env["TMPDIR"] == str(Path(argv[2]).parent)


async def test_the_swift_permission_does_not_name_a_gate_file_or_a_socket(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the gate keeps its sandbox settings, gitleaks report and audit list in the account temp (a
    # `tmp*` folder); srt keeps its proxy socket there too. None of those names is a Swift pattern,
    # so a Swift run cannot change them to leave the sandbox or hide a secret.
    temp = tmp_path.resolve() / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    monkeypatch.setattr(workspace, "user_temp", lambda: temp)
    commit(origin, {"Package.swift": "x\n", "src/a.txt": "old\n"})
    run = await start(ws, origin)
    commit(ws.folder(run.id).repo, {"src/a.txt": "new\n", "uv.lock": "x\n"})
    seen = tmp_path / "seen"
    seen.mkdir()
    tool(bin_dir, "srt", f'cp "$2" "{seen}/$$.json"\nshift 2\nexec "$@"\n')
    tool(bin_dir, "uv", "echo a==1\n")
    tool(bin_dir, "pip-audit", "printf '{\"dependencies\": []}'\n")

    async def plants(bench: Bench) -> Tried:
        await bench.shell("true", bench.deadline)
        return Tried(())

    await gate(ws, run, "true", adapters=(FakeTool(plants),))
    settings = [json.loads(p.read_text()) for p in seen.iterdir()]
    assert settings and all(
        s["filesystem"]["allowWrite"][0] == str(ws.folder(run.id).root) for s in settings
    )
    globs = [g for s in settings for g in s["filesystem"]["allowWrite"][1:]]
    assert globs and all(
        Path(g).is_relative_to(temp) for g in globs
    )  # the Swift patterns, under temp
    # the gate's own files (a tempfile folder under temp) and a srt socket are not matched
    for name in ("tmp0a1b2c/srt-settings.json", "srt-mux-123-0.sock", "xcrun_db", "gitleaks.json"):
        assert not any(PurePosixPath(str(temp / name)).full_match(g) for g in globs), name


async def test_the_switch_takes_the_temp_folder_from_the_gate(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, "user_temp", lambda: Path("/temp"))
    commit(origin, {"Package.swift": "x\n"})
    run = await start(ws, origin)
    globs = [g for g in workspace.swift_temp_globs()]
    for on, extra in ((True, globs), (False, [])):
        await gate(ws, run, "true", swift_temp=on)
        settings = json.loads((tmp_path / "srt.log.settings").read_text())
        assert settings["filesystem"]["allowWrite"] == [str(ws.folder(run.id).root), *extra]


async def test_a_failing_check_is_an_important_finding_with_a_clean_tail(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    folder = ws.folder(run.id)
    lines = "; ".join(f"echo line{i}" for i in range(50))
    proxy = "echo CLOUDSDK_PROXY_PASSWORD=s3cr3t; echo 'Proxy-Authorization: Basic YWJjZA=='"
    check = f'{lines}; pwd; echo "http://u:p4ss@127.0.0.1:1/" >&2; {proxy}; exit 3'
    [finding] = (await gate(ws, run, check)).findings
    assert (finding.source, finding.severity) == ("gate:check", "important")
    assert (finding.path, finding.line, finding.quote) == (None, None, None)
    head, _, tail = finding.scenario.partition("\n")
    assert head.startswith("`echo line0;") and head.endswith("failed (exit 3):")
    assert tail.splitlines() == [
        *(f"line{i}" for i in range(14, 50)), "./repo", "http://<hidden>@127.0.0.1:1/",
        "CLOUDSDK_PROXY_PASSWORD=<hidden>", "Proxy-Authorization: Basic <hidden>",
    ]  # fmt: skip
    for text in (str(folder.root), os.path.realpath(folder.root), "p4ss", "s3cr3t", "YWJjZA"):
        assert text not in finding.scenario


async def test_a_plan_check_runs_after_the_check_command(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    result = await gate(ws, run, "echo one >> order.txt", ("echo two >> order.txt; exit 1", " "))
    assert (ws.folder(run.id).repo / "order.txt").read_text() == "one\ntwo\n"
    [finding] = result.findings
    assert finding.scenario.startswith("`echo two >> order.txt; exit 1` failed (exit 1):")


async def test_a_check_past_the_deadline_is_killed_with_its_children(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    pid = ws.folder(run.id).repo / "pid"
    with pytest.raises(TimeoutError, match="time limit"):
        await gate(ws, run, f"sleep 30 & echo $! > {pid}; wait", seconds=2)
    assert gone(int(pid.read_text()))


def gone(pid: int) -> bool:
    """The process ended. A killed grandchild is a zombie until launchd reaps it, which is late
    under load: state `Z` counts as gone."""
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        ps = ["ps", "-o", "stat=", "-p", str(pid)]
        if subprocess.run(ps, check=False, capture_output=True, text=True).stdout.startswith("Z"):
            return True
        time.sleep(0.1)
    return False


async def test_a_check_that_leaves_a_background_child_has_it_killed(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    pid = ws.folder(run.id).repo / "pid"
    # the child closes its output, so the check's own exit ends the call
    result = await gate(ws, run, f"sleep 30 > /dev/null 2>&1 & echo $! > {pid}")
    assert result.findings == []
    assert gone(int(pid.read_text()))


async def test_a_background_child_that_holds_the_output_does_not_hold_the_check(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    pid = ws.folder(run.id).repo / "pid"
    began = time.monotonic()
    check = f"sleep 30 & echo $! > {pid}; echo out; echo err >&2; exit 1"
    [finding] = (await gate(ws, run, check)).findings
    assert time.monotonic() - began < 15
    assert finding.scenario.endswith("failed (exit 1):\nout\nerr")
    assert gone(int(pid.read_text()))


async def test_a_secret_in_a_branch_commit_is_a_finding_without_the_secret(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    real(bin_dir, "gitleaks")
    run = await start(ws, origin)
    token = "ghp_" + "".join(
        secrets.choice(string.ascii_letters + string.digits) for _ in range(36)
    )
    commit(ws.folder(run.id).repo, {"conf/token.txt": f"token = {token}\n"})
    result = await gate(ws, run)
    [finding] = result.findings
    sha = sh(ws.folder(run.id).repo, "rev-parse", "HEAD")
    assert (finding.source, finding.severity, finding.quote) == ("gate:gitleaks", "important", None)
    assert finding.scenario == f"gitleaks github-pat in conf/token.txt:1 (commit {sha[:7]})"
    assert token not in repr(result) and token[4:] not in repr(result)


async def test_a_replaced_commit_in_the_clone_hides_no_secret(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    real(bin_dir, "gitleaks")
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    token = "ghp_" + "".join(
        secrets.choice(string.ascii_letters + string.digits) for _ in range(36)
    )
    commit(clone, {"t.txt": f"token = {token}\n"})
    sha = sh(clone, "rev-parse", "HEAD")
    empty = sh(clone, "commit-tree", f"{run.base_sha}^{{tree}}", "-p", str(run.base_sha), "-m", "x")
    sh(clone, "replace", sha, empty)
    [finding] = (await gate(ws, run)).findings
    assert finding.scenario == f"gitleaks github-pat in t.txt:1 (commit {sha[:7]})"


async def test_a_gitleaks_config_or_ignore_file_in_the_clone_hides_no_secret(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    real(bin_dir, "gitleaks")
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    token = "ghp_" + "".join(
        secrets.choice(string.ascii_letters + string.digits) for _ in range(36)
    )
    commit(clone, {"t.txt": f"token = {token}\n"})
    sha = sh(clone, "rev-parse", "HEAD")
    commit(clone, {
        ".gitleaks.toml": '[allowlist]\npaths = ["t.txt"]\n',
        ".gitleaksignore": f"{sha}:t.txt:github-pat:1\n",
    })  # fmt: skip
    # gitleaks reads a `.gitleaksignore` in the folder that it scans (live check): a check can
    # also write one in `.git`
    (clone / ".git" / ".gitleaksignore").write_text(f"{sha}:t.txt:github-pat:1\n")
    [finding] = (await gate(ws, run)).findings
    assert finding.scenario == f"gitleaks github-pat in t.txt:1 (commit {sha[:7]})"


async def test_gate_uses_the_given_base(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path
) -> None:
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    commit(clone, {"mine.py": "x = 1\n"})
    commit(origin, {"theirs.py": "y = 2\n"})  # the base moves on and the branch merges it in
    base = sh(origin, "rev-parse", "HEAD")
    sh(clone, "fetch", "-q", str(origin), "main")
    sh(clone, "merge", "-q", "--no-edit", "FETCH_HEAD")
    log = tmp_path / "scans.log"
    tool(
        bin_dir,
        "semgrep",
        f'echo "semgrep $*" >> "{log}"\nprintf \'{{"results": [], "errors": []}}\'\n',
    )
    tool(
        bin_dir,
        "gitleaks",
        f'echo "gitleaks $*" >> "{log}"\n'
        'while [ $# -gt 0 ]; do [ "$1" = --report-path ] && printf "[]" > "$2"; shift; done\n',
    )
    head = await ws.head(run)
    assert (await gate(ws, run, head=head, base=base)).findings == []
    gitleaks, semgrep = log.read_text().splitlines()
    assert f" {base}..{head} " in gitleaks
    assert semgrep.endswith(" mine.py")  # the scans see only the run's own files


async def test_a_missing_tool_raises_gate_unavailable(
    ws: Workspaces, origin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = await start(ws, origin)
    head = await ws.head(run)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(
        GateUnavailable, match=r"^The gate needs srt: install it \(see the RUNBOOK\)$"
    ):
        await gate(ws, run, "true", head=head)


async def test_a_repo_without_a_lock_file_notes_the_skipped_audit(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    run = await start(ws, origin)
    result = await gate(ws, run)
    assert result == GateResult([], ["dependency audit: skipped (no uv.lock or package-lock.json)"])


def _npm_lock(packages: dict[str, str]) -> str:
    """A package-lock.json that the fake `npm audit` prints: each package has one advisory."""
    vulns = {
        name: {
            "name": name, "range": "<9", "nodes": [f"node_modules/{name}"],
            "via": [{"source": 1, "name": name, "url": f"https://github.com/advisories/GHSA-{name}"}],
            "fixAvailable": {"name": name, "version": "9.0.0"},
        }
        for name in packages
    }  # fmt: skip
    lock = {f"node_modules/{n}": {"version": v} for n, v in packages.items()}
    return json.dumps({"packages": lock, "vulnerabilities": vulns})


async def test_an_audit_result_also_at_the_base_is_pre_existing(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    # fakes: `uv export` prints uv.lock, `pip-audit` gives one advisory for each line, and
    # `npm audit` prints package-lock.json
    tool(bin_dir, "uv", "cat uv.lock\n")
    tool(bin_dir, "npm", "cat package-lock.json\n")
    tool(bin_dir, "pip-audit", """\
while [ $# -gt 0 ]; do [ "$1" = -r ] && f=$2; shift; done
printf '{"dependencies": ['; sep=
while IFS='=' read -r name _ version; do
  v='{"id": "PYSEC-'$name'", "fix_versions": ["9.0"]}'  # pip-audit can give one advisory twice
  printf '%s{"name": "%s", "version": "%s", "vulns": [%s, %s]}' "$sep" "$name" "$version" "$v" "$v"
  sep=,
done < "$f"
printf '], "fixes": []}'
""")  # fmt: skip
    commit(origin, {"uv.lock": "a==1.0\n", "package-lock.json": _npm_lock({"x": "1.0.0"})})
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    commit(
        clone,
        {
            "uv.lock": "a==1.0\nb==2.0\n",
            "package-lock.json": _npm_lock({"x": "1.0.0", "y": "2.0.0"}),
        },
    )
    # a check rewrites the lock in the clone: the scans read the commit at the head
    result = await gate(ws, run, "printf 'c==3.0\\n' >> uv.lock")
    assert (clone / "uv.lock").read_text().endswith("c==3.0\n")
    assert result.notes == []
    assert sorted((f.source, f.severity, f.scenario) for f in result.findings) == [
        ("gate:audit", "important", "b 2.0: PYSEC-b (fixed in 9.0)"),
        ("gate:audit", "important", "y 2.0.0: GHSA-y (fixed in 9.0.0)"),
        ("gate:audit", "pre_existing", "a 1.0: PYSEC-a (fixed in 9.0)"),
        ("gate:audit", "pre_existing", "x 1.0.0: GHSA-x (fixed in 9.0.0)"),
    ]
    # the problem has no version: a new release of the package does not change it
    assert sorted(str(f.detail["problem"]) for f in result.findings) == [
        "a PYSEC-a", "b PYSEC-b", "x GHSA-x", "y GHSA-y",
    ]  # fmt: skip
    assert not (ws.folder(run.id).root / "checkout").exists()
    assert len(sh(clone, "worktree", "list").splitlines()) == 1


async def test_a_semgrep_result_has_its_place_and_quote_from_the_head(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    real(bin_dir, "semgrep")
    commit(origin, {"old.py": "def ev(x):\n    return eval(x)\n"})
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    # `# nosemgrep` is the agent's own text: it hides nothing
    shell = (
        "import subprocess\n\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)  # nosemgrep\n"
    )
    commit(clone, {"old.py": "# moved down\ndef ev(x):\n    return eval(x)\n", "new.py": shell})
    result = await gate(ws, run)
    found = {(f.source, f.severity, f.path, f.line, f.quote) for f in result.findings}
    quote = "    subprocess.call(cmd, shell=True)  # nosemgrep"
    assert ("gate:semgrep", "important", "new.py", 5, quote) in found
    assert ("gate:semgrep", "pre_existing", "old.py", 3, "    return eval(x)") in found
    assert not any(f.severity == "important" and f.path == "old.py" for f in result.findings)


async def test_a_semgrep_quote_is_the_line_that_git_numbers(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    result = {"check_id": "r", "path": "new.py", "start": {"line": 2}, "extra": {"message": "m"}}
    tool(bin_dir, "semgrep", f"printf '%s' '{json.dumps({'results': [result], 'errors': []})}'\n")
    run = await start(ws, origin)
    commit(ws.folder(run.id).repo, {"new.py": "page = 1\x0c two\nz = eval(x)\n"})
    [f] = (await gate(ws, run)).findings
    assert (f.path, f.line, f.quote) == ("new.py", 2, "z = eval(x)")


async def test_under_the_real_srt_a_check_writes_the_clone_and_never_reads_home_secrets(
    ws: Workspaces, origin: Path, bin_dir: Path
) -> None:
    real(bin_dir, "srt")
    if not (Path.home() / ".ssh").is_dir():
        pytest.skip("no ~/.ssh to deny")
    run = await start(ws, origin)
    [finding] = (await gate(ws, run, "touch written && ls ~/.ssh > /dev/null")).findings
    assert (ws.folder(run.id).repo / "written").exists()
    assert finding.source == "gate:check"
    assert "\nls: " in finding.scenario  # `ls` was refused, not `touch`


# -- the red proof step

NO_LOCK = "dependency audit: skipped (no uv.lock or package-lock.json)"
PROOF = "tests/test_a.sh"


def proof_of(
    command: str, scenario: str = "SC-1", name: str = "test_a", path: str = PROOF
) -> ProofTest:
    return ProofTest(scenario, name, path, command)


def red(n: int, of: int) -> str:
    return f"Red proof: {n} of {of} tests failed on the code before the change."


@pytest.fixture
async def changed(ws: Workspaces, origin: Path, bin_dir: Path) -> DevRunRow:
    """A run whose one commit changes `src/a.txt`, adds `src/new.txt` and the test, and deletes
    `src/gone.txt`."""
    commit(origin, {"src/a.txt": "old\n", "src/gone.txt": "x\n"})
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    (clone / "src/gone.txt").unlink()
    commit(clone, {"src/a.txt": "new\n", "src/new.txt": "x\n", PROOF: "x\n"})
    return run


def at_head(ws: Workspaces, run: DevRunRow) -> bool:
    folder = ws.folder(run.id)
    texts = (folder.repo / "src/a.txt").read_text(), (folder.repo / "src/new.txt").exists()
    return (
        texts == ("new\n", True)
        and not (folder.repo / "src/gone.txt").exists()
        and not sh(folder.repo, "status", "--porcelain")
        and not (folder.root / ".meridian-old-code").exists()
    )


async def test_a_test_that_fails_on_the_old_code_is_the_proof(
    ws: Workspaces, changed: DevRunRow
) -> None:
    result = await gate(ws, changed, tests=(proof_of("grep -q new src/a.txt"),))
    assert result == GateResult([], [red(1, 1), NO_LOCK])
    assert at_head(ws, changed)


async def test_a_test_that_passes_on_the_old_code_is_a_finding(
    ws: Workspaces, changed: DevRunRow
) -> None:
    result = await gate(ws, changed, tests=(proof_of("grep -q . src/a.txt"),))
    [f] = result.findings
    assert (f.source, f.severity, f.path, f.line) == ("gate:red-proof", "important", PROOF, None)
    assert f.detail == {"scenario": "SC-1", "name": "test_a", "command": "grep -q . src/a.txt"}
    assert f.scenario == (
        "The command of the test test_a exits 0 on the code before the change, so it does not prove"
        " the scenario SC-1. Command: `grep -q . src/a.txt`. Change the test or the command so that"
        " it fails without the change. If the work order adds no new behaviour (a refactor), dispute"
        " this and say so. The output of that run:\n(no output)"
    )
    assert result.notes == [red(0, 1), NO_LOCK]
    assert at_head(ws, changed)


async def test_a_command_that_runs_no_test_on_the_old_code_shows_its_output(
    ws: Workspaces, changed: DevRunRow
) -> None:
    # as `cargo test`, when the module of the test is not in the old code
    command = "n=0; [ -f src/new.txt ] && n=1; pwd; echo running $n tests"
    [f] = (await gate(ws, changed, tests=(proof_of(command),))).findings
    assert f.source == "gate:red-proof"
    assert f.scenario.endswith(" The output of that run:\n./repo\nrunning 0 tests")


async def test_a_command_that_fails_on_the_change_is_a_finding_and_does_not_run_on_the_old_code(
    ws: Workspaces, changed: DevRunRow
) -> None:
    folder = ws.folder(changed.id)
    command = "echo ran >> ../log; pwd; echo two; exit 3"
    result = await gate(ws, changed, tests=(proof_of(command, path=f"{folder.repo}/{PROOF}"),))
    [f] = result.findings
    assert (f.source, f.severity, f.path) == ("gate:proof-command", "important", PROOF)
    assert f.detail == {"scenario": "SC-1", "name": "test_a", "command": command}
    assert f.scenario == (
        f"The command of the test test_a fails on the change: `{command}`\nexit 3\n./repo\ntwo"
    )
    assert (folder.root / "log").read_text() == "ran\n"
    assert result.notes == [red(0, 1), NO_LOCK]


async def test_a_command_that_hangs_on_the_old_code_is_red(
    ws: Workspaces, changed: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(redproof, "EXTRA_SECONDS", 0.5)
    pid = ws.folder(changed.id).root / "pid"
    hangs = f"[ -f src/new.txt ] || {{ sleep 60 & echo $! > {pid}; wait; }}"
    # a test after it still runs: the run goes on
    tests = (proof_of(hangs), proof_of("grep -q . src/a.txt", name="test_b"))
    began = time.monotonic()
    result = await gate(ws, changed, tests=tests)
    assert time.monotonic() - began < 30
    assert [f.detail["name"] for f in result.findings] == ["test_b"]
    assert result.notes == [red(1, 2), NO_LOCK]
    assert gone(int(pid.read_text())) and at_head(ws, changed)


async def test_the_gates_deadline_still_ends_the_gate(ws: Workspaces, changed: DevRunRow) -> None:
    with pytest.raises(TimeoutError, match="time limit of the run"):
        await gate(ws, changed, seconds=4, tests=(proof_of("[ -f src/new.txt ] || sleep 60"),))
    assert at_head(ws, changed)


async def test_the_gates_deadline_is_never_a_red_test(ws: Workspaces, changed: DevRunRow) -> None:
    async def call(command: str, until: float) -> tuple[int, str]:
        if not (ws.folder(changed.id).repo / "src/new.txt").exists():
            raise TimeoutError("the gate's limit")
        return 0, ""

    assert changed.base_sha is not None
    with pytest.raises(TimeoutError, match="the gate's limit"):
        await red_proof(
            changed, ws, [proof_of("x")], base=changed.base_sha, head=await ws.head(changed),
            call=call, deadline=asyncio.get_running_loop().time() + 60,
        )  # fmt: skip
    assert at_head(ws, changed)


async def test_one_command_of_two_scenarios_runs_once(ws: Workspaces, changed: DevRunRow) -> None:
    command = "echo ran >> ../log; grep -q . src/a.txt"
    tests = (proof_of(command), proof_of(command, scenario="SC-2"))
    result = await gate(ws, changed, tests=tests)
    # once on the new code and once on the old code; one test, a finding for each scenario
    assert (ws.folder(changed.id).root / "log").read_text() == "ran\nran\n"
    assert [f.detail["scenario"] for f in result.findings] == ["SC-1", "SC-2"]
    assert result.notes == [red(0, 1), NO_LOCK]


async def test_a_report_with_no_commands_gives_a_note_and_no_finding(
    ws: Workspaces, changed: DevRunRow
) -> None:
    old = {"tests": [{"scenario": "SC-1", "path": PROOF, "name": "test_a"}]}
    result = await gate(ws, changed, tests=tuple(proof_tests(old, ["SC-1"])))
    assert result == GateResult(
        [], ["Red proof: not done (the report has no test commands)", NO_LOCK]
    )
    # a work order with no proof, and a test of no proof scenario: neither a note nor a finding
    assert proof_tests(old, []) == proof_tests(old, ["SC-2"]) == proof_tests(None, ["SC-1"]) == []
    assert await gate(ws, changed) == GateResult([], [NO_LOCK])


async def test_the_scans_after_the_proof_read_the_head(
    ws: Workspaces, changed: DevRunRow, bin_dir: Path, tmp_path: Path
) -> None:
    log, clone = tmp_path / "scan.log", ws.folder(changed.id).repo
    tool(
        bin_dir, "gitleaks",
        f'cat "{clone}/src/a.txt" > "{log}"\n'
        'while [ $# -gt 0 ]; do [ "$1" = --report-path ] && printf "[]" > "$2"; shift; done\n',
    )  # fmt: skip
    tool(
        bin_dir, "semgrep",
        f'cat src/a.txt >> "{log}"\nprintf \'{{"results": [], "errors": []}}\'\n',
    )  # fmt: skip
    result = await gate(ws, changed, tests=(proof_of("echo x > src/a.txt"),))
    assert [f.source for f in result.findings] == ["gate:red-proof"]
    assert log.read_text() == "new\nnew\n"


async def test_the_tests_stay_while_the_old_code_is_in(ws: Workspaces, changed: DevRunRow) -> None:
    folder = ws.folder(changed.id)
    commit(folder.repo, {"tests/helper.txt": "x\n", "checks/named.txt": "x\n", "lib/b.txt": "x\n"})
    command = "ls src tests checks lib > ../log 2>&1; grep -q new src/a.txt"
    test = proof_of(command, path=f"{os.path.realpath(folder.repo)}/checks/named.txt")
    assert (await gate(ws, changed, tests=(test,))).notes == [red(1, 1), NO_LOCK]
    seen = (folder.root / "log").read_text()
    for name in ("helper.txt", "test_a.sh", "named.txt", "gone.txt"):
        assert name in seen
    assert "new.txt" not in seen and "b.txt" not in seen


async def test_only_the_old_code_runs_with_no_python_bytecode(
    ws: Workspaces, changed: DevRunRow
) -> None:
    command = 'echo "[$PYTHONDONTWRITEBYTECODE]" >> ../log'
    [f] = (await gate(ws, changed, tests=(proof_of(command),))).findings
    assert (ws.folder(changed.id).root / "log").read_text() == "[]\n[1]\n"
    assert f.detail["command"] == command and f"Command: `{command}`." in f.scenario


def imported_cap(clone: Path) -> str:
    show = [sys.executable, "-c", "import cap; print(cap.CAP)"]
    return subprocess.run(
        show, cwd=clone, check=True, capture_output=True, text=True
    ).stdout.strip()


async def test_after_the_proof_python_imports_the_heads_code(
    ws: Workspaces, origin: Path, bin_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    commit(origin, {"cap.py": "CAP = 10\n"})
    run = await start(ws, origin)
    clone = ws.folder(run.id).repo
    commit(clone, {"cap.py": "CAP = 20\n", PROOF: "x\n"})  # the same size
    os.utime(clone / "cap.py", (1_000_000_000, 1_000_000_000))  # the agent wrote it long ago
    code = "import os, cap; print(int(os.stat('cap.py').st_mtime), file=open('../time', 'w'))"
    command = f'"{sys.executable}" -c "{code}; assert cap.CAP == 20"'
    assert (await gate(ws, run, tests=(proof_of(command),))).notes == [red(1, 1), NO_LOCK]
    # Python compares the size and the whole second: the head came back in the second of the old
    old = int((ws.folder(run.id).root / "time").read_text())
    os.utime(clone / "cap.py", (old, old))
    assert imported_cap(clone) == "20"


async def test_a_proof_command_needs_srt(
    ws: Workspaces, changed: DevRunRow, bin_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "srt" else which(n))
    with pytest.raises(GateUnavailable, match="needs srt"):
        await gate(ws, changed, tests=(proof_of("true"),))


# -- the planted bugs step


class FakeTool:
    """A tool for `.txt` files that a test scripts."""

    language = "text"

    def __init__(self, script: Callable[[Bench], Awaitable[Tried]]) -> None:
        self.script = script
        self.targets: list[Target] = []

    def takes(self, path: str) -> bool:
        return path.endswith(".txt")

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        self.targets = list(targets)
        return await self.script(bench)


async def test_a_planted_bug_that_no_test_catches_is_a_finding(
    ws: Workspaces, changed: DevRunRow
) -> None:
    root = ws.folder(changed.id).root
    seen: list[bool] = []
    outs: list[Path] = []

    async def plants(bench: Bench) -> Tried:
        outs.append(bench.out)
        seen.append((root / ".meridian-old-code").is_file())  # a hard stop can be repaired
        code, tail = await bench.shell(
            f"echo bug > src/a.txt; echo '{{}}' > {bench.out}/report.json; echo hi; exit 3",
            bench.deadline,
        )
        assert (code, tail, bench.read("report.json")) == (3, "hi", "{}\n")
        assert (bench.repo / "src/a.txt").read_text() == "bug\n"
        return Tried(
            (
                Bug("src/a.txt", 1, "`new` was changed to `bug`", "not_caught"),
                Bug("src/a.txt", 1, "`new` was changed to `old`", "caught"),
            )
        )

    tool, proof = FakeTool(plants), proof_of("grep -q new src/a.txt")
    result = await gate(ws, changed, "echo left > src/new.txt", tests=(proof,), adapters=(tool,))
    # `src/new.txt` is `src/gone.txt` under a new name: no line of it changed
    assert tool.targets == [Target("src/a.txt", (1,))]
    [f] = result.findings
    assert (f.source, f.path, f.line, f.quote) == ("gate:planted-bug", "src/a.txt", 1, "new")
    assert result.notes == [red(1, 1), "Planted bugs: 1 of 2 caught. 1 finding.", NO_LOCK]
    [stats] = result.planted
    assert (stats.language, stats.caught, stats.not_caught) == ("text", 1, 1)
    assert seen == [True] and at_head(ws, changed)
    assert outs[0].parent == root and not outs[0].exists()


@pytest.mark.parametrize(
    ("ends", "text"),
    [
        ("not done", "the report cannot be read"),
        ("time", "the time limit"),
        ("error", "the tool stopped on an error"),
    ],
)
async def test_a_tool_that_fails_gives_a_note_and_a_green_gate(
    ws: Workspaces, changed: DevRunRow, ends: str, text: str
) -> None:
    async def fails(bench: Bench) -> Tried:
        (bench.repo / "src/a.txt").write_text("bug\n")
        (bench.repo / "junk.txt").write_text("j\n")
        if ends == "not done":
            raise NotDone("report", text)
        if ends == "error":
            raise ValueError("boom")
        await bench.shell("sleep 60", asyncio.get_running_loop().time() + 0.5)
        raise AssertionError("never")

    result = await gate(ws, changed, adapters=(FakeTool(fails),))
    assert result.findings == []
    assert result.notes == [f"Planted bugs: not done ({text})", NO_LOCK]
    assert at_head(ws, changed)


async def test_a_cancel_of_the_planted_bugs_puts_the_clone_back(
    ws: Workspaces, changed: DevRunRow
) -> None:
    entered = asyncio.Event()

    async def hangs(bench: Bench) -> Tried:
        (bench.repo / "src/a.txt").write_text("bug\n")
        entered.set()
        await bench.shell("sleep 60", bench.deadline)
        raise AssertionError("never")

    task = asyncio.create_task(gate(ws, changed, adapters=(FakeTool(hangs),)))
    await asyncio.wait_for(entered.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert at_head(ws, changed)


async def test_a_tool_starts_at_the_head_when_a_check_left_changes(
    ws: Workspaces, changed: DevRunRow
) -> None:
    seen: list[str] = []

    async def reads(bench: Bench) -> Tried:
        seen.append((bench.repo / "src/a.txt").read_text())
        return Tried(())

    await gate(ws, changed, "echo left > src/a.txt", adapters=(FakeTool(reads),))
    assert seen == ["new\n"]


@pytest.mark.parametrize("red_part", ["check", "plan", "proof"])
async def test_red_checks_start_no_tool(ws: Workspaces, changed: DevRunRow, red_part: str) -> None:
    tool = FakeTool(lambda _: pytest.fail("the tool ran"))
    result = await gate(
        ws, changed, "exit 1" if red_part == "check" else "",
        ("exit 1",) if red_part == "plan" else (),
        tests=(proof_of("exit 1"),) if red_part == "proof" else (), adapters=(tool,),
    )  # fmt: skip
    assert [f.source for f in result.findings] == [
        "gate:proof-command" if red_part == "proof" else "gate:check"
    ]
    assert "Planted bugs: not done (the checks fail)" in result.notes


async def test_a_test_that_proves_nothing_does_not_stop_the_planted_bugs(
    ws: Workspaces, changed: DevRunRow
) -> None:
    async def none(bench: Bench) -> Tried:
        return Tried(())

    result = await gate(ws, changed, tests=(proof_of("true"),), adapters=(FakeTool(none),))
    assert [f.source for f in result.findings] == ["gate:red-proof"]
    assert "Planted bugs: 0 of 0 caught. 0 findings." in result.notes


async def test_only_a_command_that_asks_for_local_ports_gets_them(
    ws: Workspaces, changed: DevRunRow, tmp_path: Path
) -> None:
    seen: list[dict[str, object]] = []

    async def asks(bench: Bench) -> Tried:
        for local_ports in (False, True, False):
            await bench.shell("true", bench.deadline, local_ports=local_ports)
            seen.append(json.loads((tmp_path / "srt.log.settings").read_text()))
        return Tried(())

    await gate(ws, changed, adapters=(FakeTool(asks),))
    plain, ports, again = seen
    assert plain == again and "allowLocalBinding" not in plain["network"]  # type: ignore[operator]
    assert ports["network"] == {**plain["network"], "allowLocalBinding": True}  # type: ignore[dict-item]
    assert {**ports, "network": plain["network"]} == plain  # no certificate service


async def test_the_planted_bugs_of_a_csharp_repo_get_both_permissions(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path
) -> None:
    commit(origin, {"Shop.csproj": "x\n", "src/a.txt": "old\n"})
    run = await start(ws, origin)
    commit(ws.folder(run.id).repo, {"src/a.txt": "new\n"})
    seen: list[dict[str, object]] = []

    async def asks(bench: Bench) -> Tried:
        for local_ports in (False, True):
            await bench.shell("true", bench.deadline, local_ports=local_ports)
            seen.append(json.loads((tmp_path / "srt.log.settings").read_text()))
        return Tried(())

    await gate(ws, run, adapters=(FakeTool(asks),))
    plain, ports = seen
    assert plain == ports and ports["enableWeakerNetworkIsolation"] is True
    assert ports["network"]["allowLocalBinding"] is True  # type: ignore[index]


async def test_the_checks_and_each_proof_start_with_nothing_that_a_command_left(
    ws: Workspaces, changed: DevRunRow
) -> None:
    """A left container can make a check green, or answer for the old code with the new code. A
    check can start the services of the next check."""
    log = ws.folder(changed.id).root / "log"

    async def fresh() -> None:
        with log.open("a") as file:
            file.write("fresh\n")

    def says(name: str) -> str:
        return f'echo "{name} $(cat src/a.txt)" >> ../log; grep -q new src/a.txt'

    tests = tuple(proof_of(says(x), scenario=x) for x in ("one", "two"))

    async def plants(bench: Bench) -> Tried:
        for name in ("bug one", "bug two"):
            await bench.shell(says(name), bench.deadline)
        return Tried(())

    result = await gate(
        ws, changed, says("up"), (says("check"),), tests=tests, fresh=fresh,
        adapters=(FakeTool(plants),),
    )  # fmt: skip
    assert result.findings == []
    assert log.read_text().splitlines() == [
        "fresh", "up new", "check new",
        "fresh", "one new", "fresh", "two new",
        "fresh", "one old", "fresh", "two old",
        "fresh", "bug one new", "bug two new",
    ]  # fmt: skip


async def test_each_command_of_the_gate_reads_the_switch_for_local_services(
    ws: Workspaces, changed: DevRunRow, tmp_path: Path
) -> None:
    """The switch goes off at once: the next command has no Docker."""
    seen: list[tuple[dict[str, object], bool]] = []
    folder, docker = tmp_path / "sockets", tmp_path / "docker.sock"
    now = Access(True, docker, {"DOCKER_HOST": f"unix://{docker}", "GOCACHE": "/x"})

    async def access() -> Access:
        return now

    async def asks(bench: Bench) -> Tried:
        nonlocal now
        for sockets in (None, folder, None):
            await bench.shell("true", bench.deadline, sockets=sockets)
            network = json.loads((tmp_path / "srt.log.settings").read_text())["network"]
            env = (tmp_path / "srt.log.env").read_text().splitlines()
            seen.append((network, {f"DOCKER_HOST=unix://{docker}", "GOCACHE=/x"} <= set(env)))
            if sockets:
                now = Access()
        return Tried(())

    await gate(ws, changed, adapters=(FakeTool(asks),), access=access)
    (first, _), (second, _), (last, _) = seen
    assert [env for _, env in seen] == [True, True, False]
    assert first == {**last, "allowLocalBinding": True, "allowUnixSockets": [str(docker)]}
    assert second["allowUnixSockets"] == [str(folder), str(docker)]
    assert last.keys() == {"allowedDomains", "deniedDomains"}


@pytest.mark.parametrize("gradle", [False, True])
async def test_only_a_command_that_gives_a_folder_for_sockets_gets_it(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path, gradle: bool
) -> None:
    """Its tests have the local ports that the other commands of the repo have."""
    commit(origin, {"gradlew": "x\n"} if gradle else {"a.txt": "x\n"})
    run = await start(ws, origin)
    commit(ws.folder(run.id).repo, {"src/a.txt": "new\n"})
    seen: list[dict[str, dict[str, object]]] = []
    folder = tmp_path / "sockets"

    async def asks(bench: Bench) -> Tried:
        for sockets in (None, folder, folder, None):
            await bench.shell("true", bench.deadline, sockets=sockets)
            seen.append(json.loads((tmp_path / "srt.log.settings").read_text()))
        return Tried(())

    result = await gate(ws, run, adapters=(FakeTool(asks),))
    assert "Planted bugs: 0 of 0 caught. 0 findings." in result.notes
    plain, own, twice, again = seen
    assert plain == again and own == twice and "allowUnixSockets" not in plain["network"]
    assert plain["network"].get("allowLocalBinding", False) is gradle
    assert own["network"] == {**plain["network"], "allowUnixSockets": [str(folder)]}
    write = [str(ws.folder(run.id).root), str(folder)]
    assert own["filesystem"] == {**plain["filesystem"], "allowWrite": write}


@pytest.mark.parametrize("report", ["absent", "link", "pipe", "large"])
async def test_a_report_that_is_no_plain_file_is_not_read(
    ws: Workspaces, changed: DevRunRow, report: str, tmp_path: Path
) -> None:
    (tmp_path / "secret").write_text("s3cr3t")

    async def reads(bench: Bench) -> Tried:
        path = bench.out / "report.json"
        if report == "link":
            path.symlink_to(tmp_path / "secret")
        elif report == "pipe":
            os.mkfifo(path)
        elif report == "large":
            with path.open("wb") as file:
                file.truncate(50 * 1024 * 1024 + 1)
        bench.read("report.json")
        raise AssertionError("never")

    result = await asyncio.wait_for(gate(ws, changed, adapters=(FakeTool(reads),)), 30)
    [stats] = result.planted
    assert (stats.done, stats.reason) == (False, "report")


@pytest.mark.parametrize("left", ["file", "link", "folder"])
async def test_a_tools_file_is_written_only_to_a_new_place(
    ws: Workspaces, changed: DevRunRow, left: str, tmp_path: Path
) -> None:
    """The tests of the agent can write the folder of the reports."""
    outside = tmp_path / "outside"
    outside.mkdir()

    async def writes(bench: Bench) -> Tried:
        bench.write("a.json", "x")
        assert bench.read("a.json") == "x"
        if left == "file":
            (bench.out / "b.json").touch()
        elif left == "link":
            (bench.out / "b.json").symlink_to(outside / "b.json")
        else:
            bench.out.rename(bench.out.with_name("other"))
            bench.out.symlink_to(outside)
        bench.write("b.json", "y")
        raise AssertionError("never")

    result = await gate(ws, changed, adapters=(FakeTool(writes),))
    assert result.notes == [
        "Planted bugs: not done (a file of the tool cannot be written)", NO_LOCK
    ]  # fmt: skip
    assert list(outside.iterdir()) == []


async def test_planted_bugs_that_are_off_need_no_srt(
    ws: Workspaces, changed: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "srt" else which(n))
    tool = FakeTool(lambda _: pytest.fail("the tool ran"))
    off = PlantedBugsSettings(severity="off")
    assert await gate(ws, changed, adapters=(tool,), planted=off) == GateResult([], [NO_LOCK])
    with pytest.raises(GateUnavailable, match="needs srt"):
        await gate(ws, changed, adapters=(tool,))
