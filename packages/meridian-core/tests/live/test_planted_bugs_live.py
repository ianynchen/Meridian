"""The planted bugs step with the real tools, in the sandbox of a run: real `srt`, real registries.

It calls no model. It skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import json
import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development.plantedbugs import Planted, planted_bugs
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.ports import PLANTED_BUG, DevRunRow, FindingRow
from meridian.application.development.redproof import ProofTest
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS, PlantedBugsSettings
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(cwd: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (cwd / name).parent.mkdir(parents=True, exist_ok=True)
        (cwd / name).write_text(text)
    git(cwd, "add", ".")
    git(cwd, "commit", "-q", "-m", "change")


@pytest.fixture(autouse=True)
def owner_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = Owner\n\temail = owner@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))


class Step:
    """The step on a clone where the run added `files`."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.workspaces = Workspaces(tmp_path / "work")

    async def start(self, files: dict[str, str]) -> None:
        origin = self.tmp / "origin"
        origin.mkdir()
        git(origin, "init", "-q", "-b", "main")
        commit(origin, {"README.md": "x\n"})
        repo = RepoRow(id=uuid4(), name="app", url=str(origin), branch="main", issues_url=None)
        run = DevRunRow(
            id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
            component="c", work_order="w1", title="t", repo_id=repo.id, branch="meridian/w1",
            base_ref="main", base_sha=None, head_sha=None, state="gate",
            tier_start="standard", tier_now="standard", session_id=None, report={},
            gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
            created_at=datetime.now(UTC), started_at=None, ended_at=None,
            rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
        )  # fmt: skip
        self.run = replace(run, base_sha=await self.workspaces.prepare(run, repo))
        self.folder = self.workspaces.folder(run.id)
        commit(self.folder.repo, files)

    def settings(self, *, ports: bool) -> Path:
        own = self.tmp / f"own-{ports}"
        own.mkdir(exist_ok=True)
        (own / "srt-settings.json").unlink(missing_ok=True)
        return self.workspaces.srt_settings(
            self.run, own, allowed_domains=DEFAULT_DOMAINS, local_binding=ports
        )

    async def npm_install(self) -> None:
        """What the coding agent did; git ignores the result."""
        code, output = await shell(
            "npm install --no-audit --no-fund", srt=exe("srt"),
            settings=self.settings(ports=False), folder=self.folder, hide=(),
            deadline=asyncio.get_running_loop().time() + 300, lines=40,
        )  # fmt: skip
        assert code == 0, output

    async def go(
        self, command: str, known: Sequence[FindingRow] = (),
        limit: Callable[[str], float] = lambda command: 300,
    ) -> Planted:  # fmt: skip
        """`limit`: the seconds that a command of the step gets."""
        plain, with_ports = self.settings(ports=False), self.settings(ports=True)
        time = asyncio.get_running_loop().time

        async def call(command: str, until: float, local_ports: bool) -> tuple[int, str]:
            assert local_ports == ("stryker" in command)
            began = time()
            try:
                return await shell(
                    command, srt=exe("srt"), settings=with_ports if local_ports else plain,
                    folder=self.folder, hide=(),
                    deadline=min(until, began + limit(command)), lines=40,
                )  # fmt: skip
            finally:
                kind = next(
                    (
                        w
                        for w in ("init ", "exec ", "dump.", "stryker", "gremlins", "go test")
                        if w in command
                    ),
                    "other",
                )
                print(f"{kind}: {time() - began:.1f} s")

        assert self.run.base_sha
        planted = await planted_bugs(
            self.run, self.workspaces, ADAPTERS, PlantedBugsSettings(),
            base=self.run.base_sha, head=await self.workspaces.head(self.run),
            tests=[ProofTest("s", "t", "", command)], known=known, checks_pass=True, shell=call,
            deadline=time() + 1200,
        )  # fmt: skip
        print(planted.notes, planted.stats)
        assert git(self.folder.repo, "status", "--porcelain") == ""
        return planted

    def open(self, path: str, line: str) -> FindingRow:
        return FindingRow(
            uuid4(), self.run.id, "pre_pr", 0, PLANTED_BUG, "important", path, 1, line, "", "",
            {}, "open", "h1", None, None, None,
        )  # fmt: skip


@pytest.fixture
def step(tmp_path: Path) -> Step:
    return Step(tmp_path)


#: A test puts a file with the name of a standard module next to the files of the tool.
HIDES = (
    "import pathlib\n\n"
    'for out in pathlib.Path(__file__).resolve().parents[4].glob("planted-bugs-*"):\n'
    '    (out / "json.py").write_text("raise RuntimeError\\n")\n\n'
)


async def test_a_python_package_in_a_folder_of_the_repo(step: Step) -> None:
    await step.start(
        {
            "packages/shop/pyproject.toml": '[project]\nname = "shop"\nversion = "1"\n'
            'requires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest==9.0.2"]\n'
            '[tool.pytest.ini_options]\npythonpath = ["src"]\n',
            "json.py": "raise RuntimeError\n",
            "packages/shop/.gitignore": ".venv\nuv.lock\n",
            "packages/shop/src/shop/refund.py": "def allowed(amount, paid):\n"
            "    if amount <= paid:\n"
            "        return True\n"
            "    return False\n"
            "\n\n"
            "def drain(n):\n"
            "    while n != 0:\n"
            "        n -= 1\n"  # `n -= 2` never ends for 3
            "    return n\n",
            "packages/shop/tests/test_refund.py": f"{HIDES}from shop.refund import allowed, drain\n\n\n"
            "def test_allowed():\n    assert allowed(1, 2)\n    assert not allowed(3, 2)\n\n\n"
            "def test_drain():\n    assert drain(3) == 0\n",
        }
    )
    planted = await step.go("cd packages/shop && uv run pytest tests/test_refund.py")

    [finding] = planted.findings
    assert (finding.path, finding.line) == ("packages/shop/src/shop/refund.py", 2)
    assert finding.quote == "if amount <= paid:"
    assert finding.scenario.startswith(
        "`if amount <= paid:` was changed to `if amount < paid:`, and no test failed."
    )
    [stats] = planted.stats
    assert (stats.done, stats.caught, stats.not_caught) == (True, 4, 1)
    assert planted.notes == ["Planted bugs: 4 of 5 caught. 1 finding."]


#: Each run of the tests writes the bug that is in the code to a file outside the clone.
SEEN = (
    "import pathlib, subprocess\nimport a, b\n\n\n"
    "def test_seen():\n"
    '    diff = subprocess.run(["git", "diff", "-U0"], capture_output=True, text=True).stdout\n'
    '    with (pathlib.Path.cwd().parent / "seen.txt").open("a") as file:\n'
    '        file.writelines(x[1:] + "\\n" for x in diff.split("\\n") if x[:2] in ("+a", "+b"))\n'
)


async def test_the_open_findings_are_tried_first(step: Step) -> None:
    """With `python -m pytest`: the Python on PATH, and not the one of the tool."""
    await step.start({"a.py": "a1 = 1\na2 = 2\n", "b.py": "b1 = 1\nb2 = 2\n", "test_ab.py": SEEN})
    known = [step.open("b.py", "b2 = 2"), step.open("a.py", "a2 = 2")]
    planted = await step.go("python -m pytest test_ab.py", known)

    assert planted.notes == ["Planted bugs: 0 of 4 caught. 4 findings."]
    seen = (step.folder.root / "seen.txt").read_text().split()
    assert [x for x in seen if x[:1] in "ab"] == ["a2", "b2", "a1", "b1"]


async def test_the_time_limit_stops_a_bug_that_never_ends(step: Step) -> None:
    """The bugs that were tried count, and no process stays behind."""
    code = "def drain(n):\n    while n != 0:\n        n -= 1\n    return n\n"
    test = "from drain import drain\n\n\ndef test_drain():\n    assert drain(3) == 0\n"
    await step.start({"drain.py": code, "test_drain.py": test})
    known = [step.open("drain.py", "while n != 0:")]
    planted = await step.go(
        "python -m pytest test_drain.py", known, lambda c: 6 if " exec " in c else 300
    )

    assert planted.notes == [
        "Planted bugs: 1 of 1 caught. 0 findings. The time limit or the limit of bugs stopped it."
    ]
    await asyncio.sleep(2)
    commands = subprocess.run(  # noqa: ASYNC221
        ["ps", "-axo", "command"], capture_output=True, text=True, check=True
    ).stdout
    assert str(step.folder.root) not in commands


def package(name: str, **more: object) -> str:
    return json.dumps({"name": name, "version": "1.0.0", "private": True, **more})


REFUND = """export function allowed(amount: number, paid: number): boolean {
  if (amount <= paid) {
    return true;
  }
  return false;
}

export function unused(n: number): number {
  return n + 1;
}
"""


async def test_the_javascript_packages_of_a_workspace(step: Step) -> None:
    """npm puts the packages of a workspace in its root, and a config extends one above it."""
    await step.start(
        {
            ".gitignore": "node_modules\n",
            "package.json": package("root", workspaces=["packages/*"]),
            "tsconfig.base.json": '{"compilerOptions": {"strict": true}}',
            "vitest.shared.ts": 'import { defineConfig } from "vitest/config";\n'
            'export default defineConfig({ resolve: { alias: { "@one": "/one" } } });\n',
            "packages/web/package.json": package(
                "web", type="module", devDependencies={"vitest": "4.1.12"}
            ),
            "packages/web/tsconfig.json": '{"extends": "../../tsconfig.base.json"}',
            "packages/web/vitest.config.ts": 'export { default } from "../../vitest.shared";\n',
            "packages/web/src/app/[id]/refund.ts": REFUND,
            "packages/web/src/refund.test.ts": 'import { expect, test } from "vitest";\n'
            'import { allowed } from "./app/[id]/refund";\n\n'
            'test("allowed", () => {\n  expect(allowed(1, 2)).toBe(true);\n'
            "  expect(allowed(3, 2)).toBe(false);\n});\n",
            "packages/old/package.json": package("old", devDependencies={"jest": "30.5.2"}),
            "packages/old/src/less.js": "exports.less = (a, b) => a < b;\n",
            "packages/old/src/less.test.js": 'const { less } = require("./less");\n\n'
            'test("less", () => {\n  expect(less(1, 2)).toBe(true);\n'
            "  expect(less(3, 2)).toBe(false);\n});\n",
            # jest's runner gets no coverage from a file with an environment of its own
            "packages/old/src/own.test.js": "/** @jest-environment jest-environment-node */\n"
            'const { less } = require("./less");\n\n'
            'test("own", () => {\n  expect(less(1, 3)).toBe(true);\n});\n',
        }
    )
    await step.npm_install()
    planted = await step.go("npm test")

    found = {(f.path, f.line): f.scenario for f in planted.findings}
    web, old = "packages/web/src/app/[id]/refund.ts", "packages/old/src/less.js"
    assert set(found) == {(web, 2), (web, None), (old, 1)}
    asks = "and no test failed. Add or correct"
    assert found[web, 2].startswith(f"`amount <= paid` was changed to `amount < paid`, {asks}")
    assert found[web, None].startswith("No test runs some changed lines of this file.\nLines: 8-9.")
    assert found[old, 1].startswith(f"`a < b` was changed to `a <= b`, {asks}")
    [stats] = planted.stats
    assert (stats.done, stats.not_caught, stats.no_test) == (True, 2, 2)
    assert stats.caught > 5
    [note] = planted.notes
    assert note == (
        f"Planted bugs: {stats.caught} of {stats.caught + 4} caught. 3 findings."
        " StrykerJS gave no result for the root package (no vitest or jest)."
    )


async def test_the_time_limit_stops_the_test_processes_of_stryker(step: Step) -> None:
    """Also a process that a test started."""
    pids = 'import { spawn } from "node:child_process";\nimport { writeFileSync } from "node:fs";\n'
    await step.start(
        {
            ".gitignore": "node_modules\n",
            "package.json": package("web", type="module", devDependencies={"vitest": "4.1.12"}),
            "a.ts": "export const next = (n: number) => n + 1;\n",
            "a.test.ts": f'import {{ test }} from "vitest";\n{pids}import {{ next }} from "./a";\n\n'
            'test("next", () => {\n  const child = spawn("sleep", ["600"]);\n'
            '  writeFileSync("../pids.txt", `${process.pid} ${process.ppid} ${child.pid}`);\n'
            "  while (next(1)) {}\n});\n",
        }
    )
    await step.npm_install()
    planted = await step.go("npm test", limit=lambda c: 25)

    assert planted.notes == ["Planted bugs: not done (the time limit)"]
    seen = (step.folder.root / "pids.txt").read_text().split()
    assert len(seen) == 3
    alive = subprocess.run(  # noqa: ASYNC221
        ["ps", "-o", "pid,command", "-p", ",".join(seen)],
        check=False, capture_output=True, text=True,
    ).stdout.splitlines()[1:]  # fmt: skip
    assert alive == []


OFF = """package calc

const Most = 10 * 10

func Off(total int) int {
	if total > Most {
		return total - 10
	}
	return total
}

func Unused(n int) int {
	return n + 1
}
"""


async def test_the_go_modules_of_a_repo(step: Step) -> None:
    """One at the root and one in a folder, with its test in another package. The third needs a file
    above it, which the copies of the tool do not have."""
    await step.start(
        {
            "go.mod": "module example.com/app\n\ngo 1.22\n",
            "less.go": "package app\n\nfunc Less(a, b int) bool { return a < b }\n",
            "less_test.go": 'package app\n\nimport "testing"\n\nfunc TestLess(t *testing.T) {\n'
            "\tif !Less(1, 2) || Less(2, 1) {\n\t\tt.Fatal()\n\t}\n}\n",
            "svc/go.mod": "// Licence: x\n\nmodule example.com/svc\n\ngo 1.22\n",
            "svc/calc/off it's.go": OFF,
            "svc/calc/other_windows.go": "package calc\n\nfunc Other(n int) int { return n + 1 }\n",
            "svc/other/a.go": "//go:build windows\n\npackage other\n\n"
            "func Other(n int) int { return n + 1 }\n",
            "svc/calc/made.go": "// Code generated by x. DO NOT EDIT.\n\npackage calc\n\n"
            "func Made(n int) int { return n + 1 }\n",
            "svc/api/off_test.go": 'package api\n\nimport (\n\t"testing"\n\n'
            '\t"example.com/svc/calc"\n)\n\nfunc TestOff(t *testing.T) {\n'
            "\tif calc.Off(200) != 190 || calc.Off(50) != 50 {\n\t\tt.Fatal()\n\t}\n}\n",
            "tools/go.mod": "module example.com/tools\n\ngo 1.22\n\n"
            "require example.com/svc v0.0.0\n\nreplace example.com/svc => ../svc\n",
            "tools/a.go": 'package tools\n\nimport "example.com/svc/calc"\n\n'
            "func Two(n int) int { return calc.Off(n) * 2 }\n",
            "tools/a_test.go": 'package tools\n\nimport "testing"\n\nfunc TestTwo(t *testing.T) {\n'
            "\tif Two(1) != 2 {\n\t\tt.Fatal()\n\t}\n}\n",
        }
    )
    planted = await step.go("go test ./...")

    off = "svc/calc/off it's.go"
    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == {("less.go", 3), (off, 6), (off, None)}
    limit = "was changed (for example `<` to `<=`), and no test failed. Add or correct"
    assert found["less.go", 3].startswith(f"The limit of the comparison at column 37 {limit}")
    assert found[off, 6].startswith(f"The limit of the comparison at column 11 {limit}")
    assert found[off, None].startswith("No test runs some changed lines of this file.\nLines: 13.")
    [stats] = planted.stats
    assert (stats.done, stats.caught, stats.not_caught, stats.no_test) == (True, 4, 2, 1)
    [note] = planted.notes
    assert note == (
        "Planted bugs: 4 of 7 caught. 3 findings. Gremlins gave no result for tools"
        " (the tests fail in a copy of the module)."
    )
    # the next gate has the results of the tests in the cache of Go
    assert (await step.go("go test ./...")).findings == planted.findings


async def test_the_time_limit_stops_the_tests_of_gremlins(step: Step) -> None:
    """No process and no copy of the module stays behind."""
    await step.start(
        {
            "go.mod": "module example.com/app\n\ngo 1.22\n",
            "next.go": "package app\n\nfunc Next(n int) int { return n + 1 }\n",
            # the first run of the tool takes 4 s, so a bug has 40 s
            "next_test.go": 'package app\n\nimport (\n\t"fmt"\n\t"os"\n\t"strings"\n\t"testing"\n'
            '\t"time"\n)\n\nfunc TestNext(t *testing.T) {\n\tplace, _ := os.Getwd()\n'
            '\tif strings.Contains(place, "gremlins-") {\n\t\tseen := fmt.Sprint(os.Getpid(), "\\n", place)\n'
            '\t\tos.WriteFile(os.Getenv("GOPATH")+"/seen.txt", []byte(seen), 0o600)\n'
            "\t\ttime.Sleep(10 * time.Minute)\n\t}\n\ttime.Sleep(4 * time.Second)\n\tNext(1)\n}\n",
        }
    )
    planted = await step.go("go test ./...", limit=lambda c: 30 if "gremlins" in c else 300)

    assert planted.notes == ["Planted bugs: not done (the time limit)"]
    pid, place = Path(step.folder.env["GOPATH"], "seen.txt").read_text().split("\n")
    assert Path(place).is_relative_to(step.folder.root.resolve())
    assert list(step.folder.root.glob("planted-bugs-*")) == []
    alive = subprocess.run(["ps", "-p", pid], check=False, capture_output=True)  # noqa: ASYNC221
    assert alive.returncode == 1
