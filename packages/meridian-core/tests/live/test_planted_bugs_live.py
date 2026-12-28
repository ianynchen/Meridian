"""The planted bugs step with the real tools, in the sandbox of a run: real `srt`, real registries.

It calls no model. It skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import json
import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development.gremlins import _TOOL
from meridian.application.development.plantedbugs import Planted, planted_bugs
from meridian.application.development.planters import ADAPTERS
from meridian.application.development.ports import PLANTED_BUG, DevRunRow, FindingRow
from meridian.application.development.redproof import ProofTest
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS, PlantedBugsSettings
from meridian.application.development.workspace import Permissions, Workspaces, swift_temp_globs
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
        self.sockets: list[Path] = []

    async def start(
        self, files: dict[str, str], base: dict[str, str] | None = None,
        links: dict[str, str] | None = None,
    ) -> None:  # fmt: skip
        origin = self.tmp / "origin"
        origin.mkdir()
        git(origin, "init", "-q", "-b", "main")
        commit(origin, {"README.md": "x\n"} | (base or {}))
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
        for name, target in (links or {}).items():
            (self.folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder.repo / name).symlink_to(target)
        commit(self.folder.repo, files)

    def settings(self, permissions: Permissions, sockets: Path | None = None) -> Path:
        own = self.tmp / f"own-{permissions.local_ports}"
        own.mkdir(exist_ok=True)
        (own / "srt-settings.json").unlink(missing_ok=True)
        return self.workspaces.srt_settings(
            self.run, own, allowed_domains=DEFAULT_DOMAINS,
            permissions=permissions, sockets=sockets,
        )  # fmt: skip

    async def npm_install(self) -> None:
        """What the coding agent did; git ignores the result."""
        await self.before("npm install --no-audit --no-fund")

    async def before(self, command: str) -> None:
        """A command before the step, so outside its time."""
        code, output = await shell(
            command, srt=exe("srt"),
            settings=self.settings(Permissions()), folder=self.folder, hide=(),
            deadline=asyncio.get_running_loop().time() + 300, lines=40,
        )  # fmt: skip
        assert code == 0, output

    async def go(
        self, command: str, known: Sequence[FindingRow] = (),
        limit: Callable[[str], float] = lambda command: 300, seconds: float = 600,
    ) -> Planted:  # fmt: skip
        """`limit`: the seconds that a command of the step gets; `seconds`: those of the step."""
        repo = await self.workspaces.permissions(self.run, swift_temp=True)
        time = asyncio.get_running_loop().time

        async def call(
            command: str, until: float, local_ports: bool, sockets: Path | None
        ) -> tuple[int, str]:
            assert local_ports == ("stryker" in command)
            assert (sockets is not None) == ("pitest.mutationtest" in command)
            self.sockets += [sockets] if sockets else []
            began = time()
            try:
                return await shell(
                    command, srt=exe("srt"),
                    settings=self.settings(
                        replace(repo, local_ports=repo.local_ports or local_ports), sockets
                    ),
                    folder=self.folder, hide=(),
                    deadline=min(until, began + limit(command)), lines=40,
                )  # fmt: skip
            finally:
                kind = next(
                    (
                        w
                        for w in (
                            "init ",
                            "exec ",
                            "dump.",
                            "stryker",
                            "gremlins",
                            "go test",
                            "pitest.",
                            "mvn",
                            "gradle",
                            "cargo install",
                            "cargo-mutants",
                            "cargo build",
                            "curl",
                            "xcmutate run",
                            " describe ",
                        )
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
            deadline=time() + 2 * seconds,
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


GO_MOD = "module example.com/{}\n\ngo 1.22\n"
GO_TEST = 'package {}\n\nimport "testing"\n\nfunc TestAll(t *testing.T) {{\n{}\n}}\n'
FEE = """package app

func Fee(a, b int) int {
	x := a
	// one
	// two
	y := b
	return x + y
}
"""
SIZE = """package app

func Size(n int) string {
	switch {
	case n > 100:
		return "big"
	case n > 10:
		return "mid"
	}
	return "small"
}
"""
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
FORMS = """package tools

import "example.com/svc/calc"

type cmd struct {
	size int
	run  func(int) int
}

func New(n int) *cmd {
	return &cmd{
		run:  func(a int) int { return a + n },
		size: n * 4,
	}
}

var Untested = func(n int) int { return n + 1 }

func Low(n uint8) uint8 {
	var most uint8 = 254 + 1
	return n & most
}

func Two(n int) int { return calc.Off(n) * 2 }
"""


async def test_the_go_modules_of_a_repo(step: Step) -> None:
    """Three in a `go.work`. A `.gremlins.yaml` would turn the runs off."""
    await step.start(
        base={"go.mod": GO_MOD.format("app"), "fee.go": FEE},
        files={
            "go.work": "go 1.22\n\nuse (\n\t.\n\t./svc\n\t./tools\n)\n",
            ".gremlins.yaml": "unleash:\n  dry-run: true\n",
            # two edits with unchanged lines between them
            "fee.go": FEE.replace("x := a", "x := a + 1").replace("y := b", "y := b * 2"),
            "size.go": SIZE,
            "app_test.go": GO_TEST.format(
                "app",
                "\tFee(1, 2)\n\tfor n, want := range map[int]string{101: "
                '"big", 100: "mid", 11: "mid", 10: "small"} {\n'
                "\t\tif Size(n) != want {\n\t\t\tt.Fatal(n)\n\t\t}\n\t}",
            ),
            "svc/go.mod": "// Licence: x\n\n" + GO_MOD.format("svc"),
            "svc/calc/off it's.go": OFF,
            "svc/calc/other_windows.go": "package calc\n\nfunc Other(n int) int { return n + 1 }\n",
            "svc/calc/made (1),b.go": "// Code generated by x. DO NOT EDIT.\n\npackage calc\n\n"
            "func Made(n int) int { return n + 1 }\n",
            "svc/api/testdata/v1.txt": "x",
            # it reads a file through a link
            "svc/api/off_test.go": 'package api\n\nimport (\n\t"os"\n\t"testing"\n\n'
            '\t"example.com/svc/calc"\n)\n\nfunc TestOff(t *testing.T) {\n'
            '\tif _, err := os.ReadFile("testdata/latest.txt"); err != nil {\n\t\tt.Fatal(err)\n\t}\n'
            "\tif calc.Off(200) != 190 || calc.Off(50) != 50 {\n\t\tt.Fatal()\n\t}\n}\n",
            "tools/go.mod": GO_MOD.format("tools")
            + "\nrequire example.com/svc v0.0.0\n\nreplace example.com/svc => ../svc\n",
            "tools/a.go": FORMS,
            "tools/a_test.go": GO_TEST.format(
                "tools",
                "\tc := New(3)\n\tif c.size != 12 || c.run(1) != 4 || Low(255) != 255 || Two(1) != 2 {\n"
                "\t\tt.Fatal()\n\t}",
            ),
        },
        links={"svc/api/testdata/latest.txt": "v1.txt"},
    )
    planted = await step.go("go test ./...")

    off, asks = "svc/calc/off it's.go", "and no test failed. Add or correct"
    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == {
        ("fee.go", 4), ("fee.go", 7), (off, 6), (off, None), ("tools/a.go", None),
    }  # fmt: skip
    assert found["fee.go", 7].startswith(f"`y := b * 2` was changed to `y := b / 2`, {asks}")
    assert found[off, 6].startswith(
        f"`if total > Most {{` was changed to `if total >= Most {{`, {asks}"
    )
    assert found[off, None].startswith("No test runs some changed lines of this file.\nLines: 13.")
    assert "\nLines: 17." in found["tools/a.go", None]
    [stats] = planted.stats
    assert (stats.done, stats.not_caught, stats.no_test) == (True, 3, 2)
    assert planted.notes == [
        f"Planted bugs: {stats.caught} of {stats.caught + 5} caught. 5 findings."
    ]


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {"_examples/a.go": "package app\n\nfunc F(n int) int { return n + 1 }\n"},
            "the build leaves the changed files out",
        ),
        (
            {
                "go.mod": GO_MOD.format("app") + "\nrequire example.com/private/dep v1.0.0\n",
                "a.go": "package app\n\nvar N = 1 + 2\n",
            },
            "Go cannot download, build or test the module",
        ),
        (
            {
                "a.go": "package app\n\nvar N = 1 + 2\n",
                "a_test.go": GO_TEST.format("app", "\tt.Fatal()"),
            },
            "the tests fail before a bug is planted",
        ),
    ],
)
async def test_the_reason_for_a_go_module_with_no_result(
    step: Step, files: dict[str, str], reason: str
) -> None:
    base = {"go.mod": GO_MOD.format("app"), "a.go": "package app\n\nvar N = 1 + 1\n"}
    await step.start(files, base)
    planted = await step.go("go test ./...")
    assert planted.notes == [f"Planted bugs: not done ({reason})"]


async def test_one_go_bug_at_a_time(step: Step) -> None:
    """The tests of two bugs would share a file with a fixed name in the temporary folder, and
    fail: a false "caught"."""
    names = ("Add", "Sum", "More")
    functions = (f"func {n}(a, b int) int {{\n\treturn a + b\n}}\n" for n in names)
    await step.start(
        {
            "go.mod": GO_MOD.format("app"),
            "a.go": "package app\n\n" + "\n".join(functions),
            "a_test.go": 'package app\n\nimport (\n\t"os"\n\t"path/filepath"\n\t"strconv"\n'
            '\t"testing"\n\t"time"\n)\n\nfunc TestStore(t *testing.T) {\n'
            f"\t{'; '.join(f'{n}(1, 2)' for n in names)}\n"
            '\tp, id := filepath.Join(os.TempDir(), "app-test.txt"), strconv.Itoa(os.Getpid())\n'
            "\tos.WriteFile(p, []byte(id), 0o600)\n\ttime.Sleep(300 * time.Millisecond)\n"
            "\tif b, _ := os.ReadFile(p); string(b) != id {\n\t\tt.Fatal()\n\t}\n}\n",
        }
    )
    planted = await step.go("go test ./...")
    assert planted.notes[0].startswith("Planted bugs: 0 of 3 caught.")


@pytest.mark.parametrize(
    ("slow", "seconds"),
    [("Next(1) == 2", 30), ("Next(1) != 2", 50)],
    ids=["the first run of the tests", "a planted bug"],
)
async def test_the_time_limit_stops_the_tests_of_gremlins(
    step: Step, slow: str, seconds: float
) -> None:
    """No process and no file of the tool stays behind."""
    await step.start(
        {
            "go.mod": GO_MOD.format("app"),
            "next.go": "package app\n\nfunc Next(n int) int { return n + 1 }\n",
            # a planted bug gets 5 times the time of the tests: 40 s
            "next_test.go": 'package app\n\nimport (\n\t"fmt"\n\t"os"\n\t"testing"\n\t"time"\n)\n\n'
            f"func TestNext(t *testing.T) {{\n\tif {slow} {{\n"
            '\t\tseen := fmt.Sprint(os.Getpid(), "\\n", os.Args[0])\n'
            '\t\tos.WriteFile(os.Getenv("GOPATH")+"/seen.txt", []byte(seen), 0o600)\n'
            "\t\ttime.Sleep(10 * time.Minute)\n\t}\n\ttime.Sleep(8 * time.Second)\n}\n",
        }
    )
    # else the build of the tool can take all the time of the step on a busy computer
    await step.before(f"go install {_TOOL}")
    planted = await step.go("go test ./...", seconds=seconds)

    assert planted.notes == ["Planted bugs: not done (the time limit)"]
    pid, program = Path(step.folder.env["GOPATH"], "seen.txt").read_text().split("\n")
    assert not Path(program).exists()
    assert list(step.folder.root.glob("planted-bugs-*")) == []
    alive = subprocess.run(["ps", "-p", pid], check=False, capture_output=True)  # noqa: ASYNC221
    assert alive.returncode == 1


PLACES = {"mvn test": "Maven", "gradle test": "Gradle"}
JUNIT_5 = "org.junit.jupiter:junit-jupiter:5.13.4"


def jvm(command: str, modules: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """The build files of a repo: the needs of each module, `:name` for another module."""
    if command == "gradle test":
        kind = {"junit:junit:4.13.2": "useJUnit()", "org.testng:testng:7.11.0": "useTestNG()"}
        files = {"settings.gradle.kts": f"include({', '.join(f'"{m}"' for m in modules)})\n"}
        for name, needs in modules.items():
            lines = [
                f'implementation(project("{n}"))' if n[0] == ":" else f'testImplementation("{n}")'
                for n in needs
            ]
            if JUNIT_5 in needs:
                lines.append('testRuntimeOnly("org.junit.platform:junit-platform-launcher")')
            use = next((kind[n] for n in needs if n in kind), "useJUnitPlatform()")
            files[f"{name}/build.gradle.kts"] = (
                "plugins { `java-library` }\nrepositories { mavenCentral() }\n"
                f"dependencies {{\n{'\n'.join(lines)}\n}}\ntasks.test {{ {use} }}\n"
            )
        return files
    head = '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>'
    own = "<groupId>x</groupId><artifactId>{}</artifactId><version>1</version>"
    files = {
        "pom.xml": f"{head}{own.format('root')}<packaging>pom</packaging><properties>"
        "<maven.compiler.release>17</maven.compiler.release><project.build.sourceEncoding>UTF-8"
        "</project.build.sourceEncoding></properties><modules>"
        f"{''.join(f'<module>{m}</module>' for m in modules)}</modules></project>"
    }
    for name, needs in modules.items():
        parts = [n.split(":") if n[0] != ":" else ["x", n[1:], "1"] for n in needs]
        dependencies = "".join(
            f"<dependency><groupId>{g}</groupId><artifactId>{a}</artifactId><version>{v}</version>"
            f"{'' if g == 'x' else '<scope>test</scope>'}</dependency>"
            for g, a, v in parts
        )
        files[f"{name}/pom.xml"] = (
            f"{head}<parent>{own.format('root')}</parent><artifactId>{name}</artifactId>"
            f"<dependencies>{dependencies}</dependencies></project>"
        )
    return files


PRICE = """package {0};

public class Price {{
    public static int off(int total) {{
        if (total > 100) {{
            return total - 10;
        }}
        return total;
    }}

    public static int twice(int n) {{
        return n * 2;
    }}

    public static int unused(int n) {{
        return n + 1;
    }}
}}
"""
JAVA_FORMS = """package core;

import java.util.List;
import java.util.function.IntSupplier;

public class Forms {
    enum Kind { SMALL, LARGE }

    record Item(String name, int price) {
        Item {
            if (price < 0) {
                throw new IllegalArgumentException();
            }
        }
    }

    class Inner {
        IntSupplier late(int n) {
            return () -> n + 1;
        }
    }

    static List<Integer> cheap(List<Integer> prices, int most) {
        return prices.stream().filter(p -> p < most).toList();
    }

    static int size(Kind kind) {
        return switch (kind) {
            case SMALL -> 1;
            case LARGE -> 2;
        };
    }
}

class Second {
    static int plus(int a) {
        assert a != 7;
        return a + 1;
    }
}
"""
TEST_5 = "import org.junit.jupiter.api.*;\nimport static org.junit.jupiter.api.Assertions.*;\n"
OFF_TEST = "assertEquals(190, Price.off(200)); assertEquals(5, Price.off(5));"


@pytest.mark.parametrize("command", PLACES)
async def test_the_java_modules_of_a_repo(step: Step, command: str) -> None:
    """The three test libraries, and a class that only the tests of another module run."""
    modules = {
        "core": (JUNIT_5,), "app": (":core", JUNIT_5), "old": ("junit:junit:4.13.2",),
        "ng": ("org.testng:testng:7.11.0",), "bare": (),
    }  # fmt: skip
    source = "{0}/src/main/java/{0}/Price.java".format
    test = "{0}/src/test/java/{0}/{1}.java".format
    before = PRICE.format("app")
    await step.start(
        base={**jvm(command, modules), ".gitignore": "target/\nbuild/\n.gradle/\n",
              source("app"): before},
        files={
            **{source(m): PRICE.format(m) for m in ("core", "old", "ng", "bare")},
            # only the changed line gets bugs
            source("app"): before.replace("n * 2", "core.Price.twice(n) + 4"),
            "core/src/main/java/core/Forms.java": JAVA_FORMS,
            "core/src/main/java/core/Made.java": "package core;\n\n@Deprecated\n// x\n"
            "@javax.annotation.processing.Generated(\"x\")\n"
            "class Made {\n    int n() { return 1 + 2; }\n}\n",
            test("core", "PriceTest"): f"package core;\n{TEST_5}class PriceTest {{\n"
            f"@Nested class In {{ @Test void t() {{ {OFF_TEST} }} }}\n}}\n",
            test("core", "FormsTest"): f"package core;\nimport java.util.List;\n{TEST_5}"
            "class FormsTest {\n@org.junit.jupiter.api.io.TempDir java.io.File dir;\n@Test void t() {\n"
            "assertTrue(dir.isDirectory());\n"
            "assertThrows(IllegalArgumentException.class, () -> new Forms.Item(\"a\", -1));\n"
            "new Forms.Item(\"a\", 0);\n"
            "assertEquals(3, new Forms().new Inner().late(2).getAsInt());\n"
            "assertEquals(List.of(1), Forms.cheap(List.of(1, 5, 9), 5));\n"
            "assertEquals(1, Forms.size(Forms.Kind.SMALL));\n"
            "assertEquals(2, Forms.size(Forms.Kind.LARGE));\n"
            "assertEquals(2, Second.plus(1));\n}\n}\n",
            test("app", "AppTest"): f"package app;\n{TEST_5}class AppTest {{\n"
            "@Test void t() { assertEquals(8, Price.twice(2)); }\n}\n",
            test("old", "PriceTest"): "package old;\nimport org.junit.*;\n"
            "import static org.junit.Assert.*;\npublic class PriceTest {\n"
            f"@Test public void t() {{ {OFF_TEST} }}\n}}\n",
            test("ng", "PriceTest"): "package ng;\nimport org.testng.annotations.*;\n"
            "import static org.testng.Assert.*;\npublic class PriceTest {\n"
            f"@Test public void t() {{ {OFF_TEST} }}\n}}\n",
        },
    )  # fmt: skip
    planted = await step.go(command)

    weak = {(source(m), 5) for m in ("core", "old", "ng")}
    untested = {(source(m), None) for m in ("core", "old", "ng", "bare")}
    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == weak | untested
    assert found[source("core"), 5].startswith(
        "In `if (total > 100) {`, the limit of the comparison was changed (for example `<` to `<=`),"
        " and no test failed. Add or correct"
    )
    lines = {m: found[source(m), None].partition("\n")[2][:16] for m in modules if m != "app"}
    assert lines == {
        "core": "Lines: 16. Add a", "old": "Lines: 12, 16. A", "ng": "Lines: 12, 16. A",
        "bare": "Lines: 5-6, 8, 1",
    }  # fmt: skip
    [stats] = planted.stats
    assert (stats.done, stats.not_caught) == (True, 3)
    [note] = planted.notes
    assert note.startswith(f"Planted bugs: {stats.caught} of ") and note.endswith(
        " 7 findings. PIT planted no bug in core/src/main/java/core/Made.java: the file says that it is"
        " generated."
    )


FAILS = "package core;\nimport org.junit.jupiter.api.*;\nclass {} {{ @Test void t() {{ {} }} }}\n"
SERVER = 'Assertions.fail("it needs a server");'


@pytest.mark.parametrize("command", PLACES)
@pytest.mark.parametrize(
    ("files", "more", "reason"),
    [
        (
            {"app/src/test/java/core/RedTest.java": FAILS.format("RedTest", SERVER)},
            (),
            "in the module app: the tests fail before a bug is planted",
        ),
        (
            {"app/src/main/java/app/A.java": "package app;\n\nclass A { int n = missing; }\n"},
            (),
            "{} cannot download or build the code",
        ),
        ({}, ("com.example.private:dep:1.0.0",), "{} cannot download or build the code"),
    ],
    ids=["a red test of another module", "code that does not compile", "no dependency"],
)
async def test_the_reason_for_java_code_with_no_result(
    step: Step, command: str, files: dict[str, str], more: tuple[str, ...], reason: str
) -> None:
    build = jvm(command, {"core": (JUNIT_5,), "app": (":core", JUNIT_5, *more)})
    await step.start({"core/src/main/java/core/Price.java": PRICE.format("core"), **files}, build)
    planted = await step.go(command)
    assert planted.notes == [f"Planted bugs: not done ({reason.format(PLACES[command])})"]


@pytest.mark.parametrize("command", PLACES)
async def test_an_integration_test_that_maven_does_not_run(step: Step, command: str) -> None:
    """Gradle runs it: it is in the folder of the tests."""
    path = "core/src/main/java/core/Price.java"
    await step.start(
        {
            path: PRICE.format("core"),
            "core/src/test/java/core/PriceTest.java": FAILS.format(
                "PriceTest", "Assertions.assertEquals(190, Price.off(200));"
            ),
            "core/src/test/java/core/PriceIT.java": FAILS.format(
                "PriceIT", "Assertions.assertEquals(4, Price.twice(2));"
            ),
        },
        jvm(command, {"core": (JUNIT_5,)}),
    )
    planted = await step.go(command)
    [note] = planted.notes
    text = next(f.scenario for f in planted.findings if f.line is None)
    if command == "mvn test":
        assert note.endswith(". PIT did not run the integration tests (`*IT`).")
        assert "\nLines: 8, 12, 16. " in text
    else:
        assert "integration" not in note and "\nLines: 8, 16. " in text


@pytest.mark.parametrize("command", PLACES)
async def test_the_time_limit_stops_the_tests_of_pit(step: Step, command: str) -> None:
    """No process and no file of the tool stays behind."""
    await step.start(
        {
            "core/src/main/java/core/Price.java": PRICE.format("core"),
            "core/src/test/java/core/PriceTest.java": FAILS.format(
                "PriceTest", "Price.off(2); Thread.sleep(600_000);"
            ).replace("void t()", "void t() throws Exception"),
        },
        jvm(command, {"core": (JUNIT_5,)}),
    )
    planted = await step.go(command, limit=lambda c: 12 if "pitest.mutationtest" in c else 300)

    assert planted.notes == ["Planted bugs: not done (the time limit)"]
    await asyncio.sleep(1)
    commands = subprocess.run(  # noqa: ASYNC221
        ["ps", "-axo", "command"], capture_output=True, text=True, check=True
    ).stdout
    assert str(step.folder.root) not in commands
    assert step.sockets and not any(folder.exists() for folder in step.sockets)
    assert list(step.folder.root.glob("planted-bugs-*")) == []


@pytest.mark.parametrize("command", PLACES)
async def test_the_time_limit_in_the_tests_of_another_module(step: Step, command: str) -> None:
    """Those tests could catch the bugs that are left: no finding, and the old ones stay. So do
    those of a file that says that a tool made it."""
    build = jvm(command, {"core": (JUNIT_5,), "app": (":core", JUNIT_5)})
    path, made = (f"core/src/main/java/core/{name}.java" for name in ("Price", "Made"))
    await step.start(
        {
            path: PRICE.format("core"),
            made: "package core;\n\n@Generated\nclass Made {\n    int n() { return 1 + 2; }\n}\n"
            "\n@interface Generated {}\n",
            "core/src/test/java/core/PriceTest.java": FAILS.format(
                "PriceTest", f"Assertions.{OFF_TEST.replace('; a', '; Assertions.a')}"
            ),
            "app/src/test/java/core/SlowTest.java": FAILS.format(
                "SlowTest", "Thread.sleep(600_000);"
            ).replace("void t()", "void t() throws Exception"),
        },
        build,
    )
    line, other = (
        step.open(path, "if (total > 100) {"),
        step.open(made, "int n() { return 1 + 2; }"),
    )
    file = replace(
        line, id=uuid4(), line=None, quote=None,
        scenario="No test runs some changed lines of this file.\nLines: 16.",
    )  # fmt: skip
    slow = f"cd {step.folder.repo}/app"
    planted = await step.go(
        command, [line, other, file],
        limit=lambda c: 15 if "pitest.mutationtest" in c and slow in c else 300,
    )  # fmt: skip
    why = "not all modules that use this code tried it"
    assert planted.notes == [
        (
            "Planted bugs: 4 of 4 caught. 0 findings. The time limit or the limit of bugs stopped it."
            f" 5 bugs of {path} do not count: {why}."
            f" PIT planted no bug in {made}: the file says that it is generated."
        )
    ]
    assert planted.untried == {
        line.id: why, file.id: why, other.id: "the file says that it is generated",
    }  # fmt: skip


CATEGORY = """<build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId>
<version>3.5.4</version><configuration><excludedGroups>old.Slow</excludedGroups>
</configuration></plugin></plugins></build></project>"""
MOCKITO = "org.mockito:mockito-core:5.20.0"
SUREFIRE = """<build><plugins><plugin><groupId>org.jacoco</groupId>
<artifactId>jacoco-maven-plugin</artifactId><version>0.8.14</version><executions><execution><goals>
<goal>prepare-agent</goal></goals></execution></executions></plugin>
<plugin><artifactId>maven-dependency-plugin</artifactId><executions><execution><goals>
<goal>properties</goal></goals></execution></executions></plugin>
<plugin><artifactId>maven-surefire-plugin</artifactId><version>3.5.4</version><configuration>
<argLine>@{argLine}
  -javaagent:${org.mockito:mockito-core:jar}</argLine>
<systemPropertyVariables><shop.name>a, b c</shop.name></systemPropertyVariables>
<excludedGroups>slow &amp; !quick, integration</excludedGroups>
</configuration></plugin></plugins></build></project>"""
TEST_TASK = f"""
val agent = configurations.create("agent")
dependencies {{ agent("{MOCKITO}") {{ isTransitive = false }} }}
tasks.test {{
    jvmArgs("-javaagent:${{agent.asPath}}")
    systemProperty("shop.name", "a, b c")
    useJUnitPlatform {{ excludeTags("slow & !quick", "integration") }}
}}
"""


@pytest.mark.parametrize("command", PLACES)
async def test_the_tests_have_the_settings_of_the_build(step: Step, command: str) -> None:
    """Mockito cannot start its agent itself in the sandbox. The agent of JaCoCo has no use. The
    tests with a tag or a category that the build leaves out need a server."""
    build = jvm(command, {"core": (JUNIT_5, MOCKITO), "old": ("junit:junit:4.13.2",)})
    if command == "mvn test":
        build[".mvn/maven.config"] = "-T4\n"
        for name, more in (("core", SUREFIRE), ("old", CATEGORY)):
            build[f"{name}/pom.xml"] = build[f"{name}/pom.xml"].replace("</project>", more)
    else:
        build["old/build.gradle.kts"] += (
            '\ntasks.test { useJUnit { excludeCategories("old.Slow") } }\n'
        )
        text = build["core/build.gradle.kts"]
        build["core/build.gradle.kts"] = text.replace("{ `java", "{ jacoco; `java") + TEST_TASK
    test = (
        "Assertions.assertNotNull(org.mockito.Mockito.mock(Price.class)); "
        'Assertions.assertEquals("a, b c", System.getProperty("shop.name")); '
        "Assertions.assertEquals(190, Price.off(200)); Assertions.assertEquals(100, Price.off(100));"
    )
    await step.start(
        {
            "core/src/main/java/core/Price.java": PRICE.format("core"),
            "core/src/test/java/core/PriceTest.java": FAILS.format("PriceTest", test),
            **{
                f"core/src/test/java/core/{tag}Test.java": FAILS.format(
                    f"{tag}Test", SERVER
                ).replace("@Test", f'@Test @Tag("{tag}")')
                for tag in ("slow", "integration")
            },
            "old/src/main/java/old/A.java": "package old;\n\nclass A {\n    int n() { return 7; }\n}\n",
            "old/src/test/java/old/Slow.java": "package old;\n\ninterface Slow {}\n",
            "old/src/test/java/old/SlowTest.java": "package old;\nimport org.junit.*;\n"
            "@org.junit.experimental.categories.Category(Slow.class)\npublic class SlowTest {\n"
            f"@Test public void t() {{ {SERVER.replace('Assertions', 'Assert')} }}\n}}\n",
            "old/src/test/java/old/ATest.java": "package old;\nimport org.junit.*;\n"
            "public class ATest {\n@Test public void t() { Assert.assertEquals(7, new A().n()); }\n}\n",
        },
        build,
    )
    planted = await step.go(command)
    assert planted.notes == ["Planted bugs: 6 of 10 caught. 1 finding."]


KOTLIN = "2.5.0"
KOTLIN_TEST = f"org.jetbrains.kotlin:kotlin-test-junit5:{KOTLIN}"
KOTEST = "io.kotest:kotest-runner-junit5-jvm:6.3.0"
COROUTINES = "org.jetbrains.kotlinx:kotlinx-coroutines-test:1.11.0"


def kotlin(command: str, modules: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """`jvm` with the Kotlin plugin; each module can have files of both languages."""
    files = jvm(command, modules)
    more = {
        "org.jetbrains.kotlinx:kotlinx-coroutines-core:1.11.0",
        "org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0",
    }
    if command == "gradle test":
        needs = "".join(f'implementation("{n}")\n' for n in more)
        for name in modules:
            files[f"{name}/build.gradle.kts"] = (
                files[f"{name}/build.gradle.kts"]
                .replace("`java-library`", 'kotlin("jvm"); kotlin("plugin.serialization")')
                .replace("dependencies {\n", f"dependencies {{\n{needs}")
            )
        plugins = (
            f'kotlin("{p}") version "{KOTLIN}" apply false' for p in ("jvm", "plugin.serialization")
        )
        return {**files, "build.gradle.kts": f"plugins {{ {'; '.join(plugins)} }}\n"}
    more.add(f"org.jetbrains.kotlin:kotlin-stdlib:{KOTLIN}")
    needs = "".join(
        "<dependency><groupId>{}</groupId><artifactId>{}</artifactId><version>{}</version>"
        "</dependency>".format(*n.split(":"))
        for n in sorted(more)
    )
    # as in the guide of Kotlin: its compiler first, for the Java code that uses the Kotlin code
    first = "".join(
        f"<execution><id>{goal}</id><phase>{phase}</phase><goals><goal>{goal}</goal></goals>"
        "<configuration><sourceDirs>"
        f"{''.join(f'<sourceDir>src/{of}/{x}</sourceDir>' for x in ('kotlin', 'java'))}"
        "</sourceDirs></configuration></execution>"
        for goal, phase, of in (
            ("compile", "process-sources", "main"),
            ("test-compile", "process-test-sources", "test"),
        )
    )
    files["pom.xml"] = files["pom.xml"].replace(
        "</project>",
        f"<dependencies>{needs}</dependencies><build><plugins><plugin>"
        "<groupId>org.jetbrains.kotlin</groupId><artifactId>kotlin-maven-plugin</artifactId>"
        f"<version>{KOTLIN}</version><configuration><jvmTarget>17</jvmTarget><compilerPlugins>"
        "<plugin>kotlinx-serialization</plugin></compilerPlugins></configuration><dependencies>"
        "<dependency><groupId>org.jetbrains.kotlin</groupId><artifactId>kotlin-maven-serialization"
        f"</artifactId><version>{KOTLIN}</version></dependency></dependencies>"
        f"<executions>{first}</executions></plugin></plugins></build></project>",
    )
    return files


FORMS_KT = """package core

import kotlinx.coroutines.delay

data class Order(val id: Int, val name: String?, val tags: List<String> = listOf())

sealed interface Shape {
    val side: Int
    fun around(): Int = side * 4
}
data object Dot : Shape { override val side = 0 }
class Square(override val side: Int) : Shape

enum class Kind { SMALL, LARGE }

object Counter {
    fun up(n: Int) = n + 2
}

class Late {
    lateinit var name: String
    private lateinit var own: String
    fun size() = name.length

    companion object {
        fun twice(n: Int) = n * 2
    }
}

@JvmInline
value class Cents(val n: Int) {
    fun plus(other: Cents) = Cents(n + other.n)
}

fun area(shape: Shape): Int = when (shape) {
    is Dot -> 0
    is Square -> shape.side * shape.side
}

fun size(kind: Kind): Int = when (kind) {
    Kind.SMALL -> 1
    Kind.LARGE -> 2
}

fun label(order: Order): String = order.name?.trim() ?: "none"

fun total(orders: List<Order>): Int = orders.filter { it.id > 1 }.sumOf { it.id }

fun adder(k: Int): (Int) -> Int = { it + k }

fun greet(name: String, times: Int = 2): String {
    require(times > 0) { "times" }
    return "hi $name".repeat(times)
}

fun String.loud(): String = uppercase() + "!"

fun file(path: java.io.File): String = path.absoluteFile.name

internal fun hidden(n: Int): Int = n - 1

inline fun both(f: () -> Int): Int = f() + f()

interface Repo {
    suspend fun put(n: Int)
    suspend fun get(n: Int): Int?
}

suspend fun later(repo: Repo, n: Int): Int {
    val a = repo.get(n) ?: return -1
    delay(1)
    return a + 1
}

suspend fun save(repo: Repo, n: Int) {
    repo.put(n)
    repo.put(n + 1)
}

suspend fun last(repo: Repo, n: Int) {
    repo.put(n)
}

fun weak(a: String, b: String, n: Int): Int = if (a == b && n > 3) 1 else 2

fun both(n: Int): Int = n * 2

suspend fun never(n: Int): Int {
    delay(1)
    return n + 1
}
"""
FORMS_TEST = """package core

import kotlinx.coroutines.test.runTest
import kotlin.test.*

class Fake : Repo {
    val all = mutableListOf<Int>()
    override suspend fun put(n: Int) { all.add(n) }
    override suspend fun get(n: Int): Int? = if (n == 0) null else n * 10
}

class FormsTest {
    @Test fun `all forms`() {
        val orders = listOf(Order(1, null), Order(2, " a "), Order(3, ""))
        assertEquals(listOf(0, 9), listOf(Dot, Square(3)).map { area(it) })
        assertEquals(12, Square(3).around())
        assertEquals(listOf(1, 2), Kind.entries.map { size(it) })
        assertEquals(listOf("none", "a", ""), orders.map { label(it) })
        assertEquals(5, total(orders))
        assertEquals(5, adder(2)(3))
        assertEquals("hi ahi a", greet("a")); assertEquals("hi a", greet("a", 1))
        assertFailsWith<IllegalArgumentException> { greet("a", 0) }
        assertEquals("A!", "a".loud()); assertEquals("A", file(java.io.File("x/A")))
        assertEquals(1, hidden(2)); assertEquals(2, both { 1 }); assertEquals(3, Counter.up(1))
        assertEquals(3, Late().also { it.name = "abc" }.size()); assertEquals(4, Late.twice(2))
        assertEquals(3, Cents(1).plus(Cents(2)).n)
    }

    @Test fun suspended() = runTest {
        val repo = Fake()
        assertEquals(-1, later(repo, 0)); assertEquals(11, later(repo, 1))
        save(repo, 1); last(repo, 3)
        assertEquals(listOf(1, 2, 3), repo.all)
    }

    @Test fun weakly() { assertEquals(1, weak("a", "a", 9)); assertEquals(2, weak("a", "b", 9)) }
}
"""
SHOP_KT = """package core

import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlinx.coroutines.*
import kotlinx.serialization.Serializable

@Serializable
data class Item(val id: Int, val name: String = "none")

interface Dao {
    suspend fun load(id: Int): Item
    suspend fun save(item: Item)
    fun find(id: Int): Result<Item>
}

class Shop(private val dao: Dao) {
    private val lock = ReentrantLock()
    private var n = 0

    suspend fun one(id: Int): Item = withContext(Dispatchers.Default) { dao.load(id) }

    suspend fun put(item: Item) = withContext(Dispatchers.Default) { dao.save(item) }

    suspend fun all(ids: List<Int>): List<Item> = coroutineScope {
        ids.map { async { dao.load(it) } }.awaitAll()
    }

    fun blocking(id: Int): Item = runBlocking {
        dao.load(id)
    }

    fun first(text: String): String = text.reader().buffered().use { it.readLine() }

    fun locked(): Int = lock.withLock { ++n }

    fun strict(id: Int): Item = dao.find(id).getOrThrow()

    suspend fun name(id: Int): String = dao.load(id).name

    suspend fun scoped(id: Int): Item = with(dao) { load(id) }

    suspend fun waited(id: Int): Item = with(dao) { load(id) }

    fun title(name: String): String {
        return "the class of $name"
    }

    companion object Rules {
        @JvmStatic
        fun cap(n: Int) = minOf(n, 3)
    }
}
"""
SHOP_TEST = """package core

import kotlinx.coroutines.delay
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlin.test.*

class Rows(private val wait: Boolean) : Dao {
    val all = mutableListOf<Item>()
    override suspend fun load(id: Int): Item { if (wait) delay(1); return Item(id, "a") }
    override suspend fun save(item: Item) { if (wait) delay(1); all.add(item) }
    override fun find(id: Int) = Result.success(Item(id))
}

class ShopTest {
    @Test fun stops() = runTest { for (wait in listOf(false, true)) {
        val rows = Rows(wait); val shop = Shop(rows); val item = Item(1, "a")
        assertEquals(item, shop.one(1)); shop.put(item); assertEquals(listOf(item), rows.all)
        assertEquals(listOf(item), shop.all(listOf(1))); assertEquals(item, shop.blocking(1))
        if (wait) assertEquals(item, shop.waited(1))
    } }

    @Test fun plain() {
        val shop = Shop(Rows(false))
        assertEquals("a", shop.first("a")); assertEquals(1, shop.locked()); assertEquals(2, Shop.cap(2))
        assertEquals("b", Item(1, "b").name)
        assertEquals(Item(1), Json.decodeFromString<Item>(Json.encodeToString(Item(1))))
    }

    @Test fun weakly() = runTest { val shop = Shop(Rows(true)); shop.strict(1); shop.name(1); Shop(Rows(false)).scoped(1) }
}
"""


@pytest.mark.parametrize("command", PLACES)
async def test_the_kotlin_modules_of_a_repo(step: Step, command: str) -> None:
    """The forms of Kotlin, the tests of Kotest, and tests in Java of Kotlin code and the reverse."""
    modules = {
        "core": (KOTLIN_TEST, COROUTINES), "mixed": (JUNIT_5, KOTLIN_TEST),
        "app": (":mixed", JUNIT_5), "kot": (KOTEST,),
    }  # fmt: skip
    forms, shop, tools = (
        f"core/src/main/kotlin/core/{n}.kt" for n in ("Forms", "Shop", "my-tools")
    )
    main = "mixed/src/main/{}/mixed/{}".format
    await step.start(
        base={**kotlin(command, modules), ".gitignore": "target/\nbuild/\n.gradle/\n.kotlin/\n"},
        files={
            forms: FORMS_KT,
            "core/src/test/kotlin/core/FormsTest.kt": FORMS_TEST,
            shop: SHOP_KT,
            "core/src/test/kotlin/core/ShopTest.kt": SHOP_TEST,
            tools: "package core\n\nfun tool(n: Int) = n + 1\n\nclass Hammer { fun hit(n: Int) = n + 2 }\n"
            "class Saw { fun cut(n: Int) = n - 2 }\n",
            "core/src/main/kotlin/core/Named.kt": '@file:JvmName("Shown")\n\npackage core\n\n'
            "fun named(n: Int) = n + 1\n",
            "core/src/main/kotlin/core/Part.kt": '@file:JvmName("Many")\n@file:JvmMultifileClass\n\n'
            "package core\n\nfun part(n: Int) = n + 1\n",
            "core/src/main/kotlin/core/Made.kt": "// Generated by a tool\npackage core\n\n"
            "fun made(n: Int) = n + 1\n",
            "core/src/test/kotlin/core/ToolsTest.kt": "package core\n\nimport kotlin.test.*\n\n"
            "class ToolsTest {\n@Test fun t() {\nassertEquals(2, tool(1)); assertEquals(3, Hammer().hit(1))\n"
            "Saw().cut(1); assertEquals(2, named(1)); part(1)\n}\n}\n",
            main("kotlin", "Tax.kt"): "package mixed\n\nclass Tax { fun of(n: Int) = n / 5 }\n\n"
            "inline fun forJava(n: Int) = n + 1\n\nfun far(n: Int) = n + 1\n",
            main("java", "Bill.java"): "package mixed;\n\npublic class Bill {\n"
            "    public static int of(int n) {\n        return n + new Tax().of(n);\n    }\n}\n",
            "mixed/src/test/java/mixed/TaxTest.java": f"package mixed;\n{TEST_5}class TaxTest {{\n"
            "@Test void t() { assertEquals(2, new Tax().of(10)); assertEquals(2, TaxKt.forJava(1)); }\n}\n",
            "mixed/src/test/kotlin/mixed/BillTest.kt": "package mixed\n\nimport kotlin.test.*\n\n"
            "class BillTest { @Test fun t() = assertEquals(12, Bill.of(10)) }\n",
            "app/src/test/java/app/FarTest.java": f"package app;\n{TEST_5}class FarTest {{\n"
            "@Test void t() { assertEquals(2, mixed.TaxKt.far(1)); }\n}\n",
            "kot/src/main/kotlin/kot/Fee.kt": "package kot\n\nfun fee(n: Int) = if (n > 100) n - 10 else n\n",
            "kot/src/test/kotlin/kot/FeeTest.kt": "package kot\n\nimport io.kotest.core.spec.style.*\n"
            "import io.kotest.matchers.shouldBe\n\n"
            'class FeeTest : StringSpec({ "a fee" { fee(200) shouldBe 190; fee(5) shouldBe 5 } })\n',
        },
    )  # fmt: skip
    line = FORMS_KT.split("\n").index
    never = line("suspend fun never(n: Int): Int {") + 2
    known = replace(step.open(forms, ""), line=None, quote=None)
    planted = await step.go(command, [known])

    found = {(f.path, f.line): f.scenario for f in planted.findings}
    weak = line("fun weak(a: String, b: String, n: Int): Int = if (a == b && n > 3) 1 else 2") + 1
    strict, name, scoped, title = (
        next(n for n, text in enumerate(SHOP_KT.split("\n"), 1) if part in text)
        for part in ("fun strict", "fun name", "fun scoped", 'return "the class')
    )
    assert set(found) == {
        (forms, weak), (forms, None), (tools, 6), ("core/src/main/kotlin/core/Part.kt", 6),
        ("kot/src/main/kotlin/kot/Fee.kt", 3), *((shop, n) for n in (strict, name, scoped, None)),
    }  # fmt: skip
    assert "the limit of the comparison was changed" in found[forms, weak]
    assert "the condition was reversed" not in found[forms, weak]
    assert f"\nLines: {never - 3}, {never}-{never + 1}. " in found[forms, None]
    assert "removed call to `ResultKt.throwOnFailure`" in found[shop, strict]
    assert "replaced return value" in found[shop, name] and "replaced return" in found[shop, scoped]
    assert f"\nLines: {title}. " in found[shop, None]
    assert [(s.language, s.done) for s in planted.stats] == [("java", True), ("kotlin", True)]
    [note] = planted.notes
    assert note.endswith(
        f" 9 findings. 2 bugs of {forms} do not count: the compiler copies the code of an `inline`"
        " function to each call. PIT planted no bug in core/src/main/kotlin/core/Made.kt: the file says"
        " that it is generated."
    )


RUST = '[package]\nname = "{}"\nversion = "0.1.0"\nedition = "2021"\n'
REFUND_RS = """pub mod net;
#[cfg(feature = "extra")]
mod extra;

pub fn allowed(amount: i64, paid: i64) -> bool {
    amount <= paid
}

pub fn first<const N: usize, T: Copy>(all: [T; N]) -> Option<T> {
    fn at<T: Copy>(all: &[T], n: usize) -> Option<T> {
        all.get(n + 0).copied() // why }
    }
    at(&all, 0)
}

#[cfg(feature = "usual")]
pub fn usual(n: i64) -> i64 {
    n + 1
}

pub struct Rate(pub i64);

#[cfg(windows)]
impl Rate {
    pub fn of(&self, n: i64) -> i64 {
        n * self.0
    }
}
"""


async def test_the_rust_workspaces_of_a_repo(step: Step) -> None:
    """One in a folder, and one that uses a package of the first. A `.cargo/mutants.toml` would
    leave each file out."""
    await step.start(
        base={"svc/core/src/old.rs": "pub fn sum(a: i64, b: i64) -> i64 {\n    let c = a;\n    c + b\n}\n"},
        files={
            ".gitignore": "target\n",
            "svc/.cargo/mutants.toml": 'exclude_globs = ["**/*.rs"]\n',
            "svc/Cargo.toml": RUST.format("app") + '[dependencies]\ncore1 = { path = "core" }\n'
            '[workspace]\nmembers = ["core"]\n',
            "svc/src/main.rs": 'fn main() {\n    println!("{}", core1::allowed(2, 1));\n}\n',
            # it builds and starts the program
            "svc/tests/start.rs": "use std::process::Command;\n\n#[test]\nfn start() {\n"
            '    let out = Command::new(env!("CARGO_BIN_EXE_app")).output().unwrap();\n'
            '    assert_eq!(out.stdout, b"false\\n");\n}\n',
            "svc/core/Cargo.toml": RUST.format("core1")
            + '[features]\ndefault = ["usual"]\nusual = []\nextra = []\n',
            "svc/core/src/lib.rs": REFUND_RS + "\nmod old;\npub use old::sum;\n",
            "svc/core/src/old.rs": "pub fn sum(a: i64, b: i64) -> i64 {\n    let c = a + 0;\n    c + b\n}\n",
            "svc/core/src/extra.rs": "pub fn extra(n: i64) -> i64 {\n    n + 1\n}\n",
            "svc/core/src/net.rs": '#![cfg(target_os = "windows")]\r\n'
            "pub fn port(n: i64) -> i64 {\r\n    n + 1 // why\r\n}\r\n",
            "svc/core/tests/data/v1.txt": "x",
            "svc/core/tests/all.rs": "#[test]\nfn all() {\n"
            '    std::fs::read("tests/data/latest.txt").unwrap();\n'
            "    assert!(core1::allowed(1, 2));\n    core1::first([1, 2]);\n"
            "    assert_eq!((core1::usual(1), core1::sum(1, 2)), (2, 3));\n}\n",
            "tools/Cargo.toml": RUST.format("tools")
            + '[dependencies]\ncore1 = { path = "../svc/core" }\n',
            "tools/src/lib.rs": "pub fn cost(n: i64) -> i64 {\n    if core1::allowed(n, 5) { 7 } else { n }\n"
            "}\n\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn cost() {\n"
            "        assert_eq!((super::cost(5), super::cost(9)), (7, 9));\n    }\n}\n",
        },
        links={"svc/core/tests/data/latest.txt": "v1.txt"},
    )  # fmt: skip
    planted = await step.go("cargo test")

    lib, asks = "svc/core/src/lib.rs", "and no test failed."
    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == {(lib, 10), (lib, 11), ("svc/core/src/old.rs", 2)}
    assert found[lib, 10].startswith(f"The body of `first` was changed to `None`, {asks}")
    assert found["svc/core/src/old.rs", 2].startswith(
        f"`let c = a + 0;` was changed to `let c = a - 0;`, {asks}"
    )
    [stats] = planted.stats
    assert stats.done
    [note] = planted.notes
    assert note == (
        f"Planted bugs: {stats.caught} of {stats.caught + stats.not_caught} caught. 3 findings. Some"
        " code of svc/core/src/extra.rs, svc/core/src/lib.rs, svc/core/src/net.rs is not in the build"
        " of the tests on this system, so its bugs do not count."
    )


async def test_rust_features_and_moved_files(step: Step) -> None:
    """The tests need the features of the proof command: one that only one package has, and one
    that no package of the other workspace has. Two files moved, one from outside the workspace."""
    parts = [
        f"pub fn f{i}(a: i64) -> i64 {{\n    let b = a + {i};\n    b * 2\n}}\n" for i in range(9)
    ]
    old, new = "".join(parts), "".join(parts).replace("a + 3;", "a + 33;")
    await step.start(
        base={
            ".gitignore": "target\n",
            "shared/one.rs": old,
            "svc/a/src/two.rs": old,
            "svc/a/src/lib.rs": "",
            "svc/Cargo.toml": '[workspace]\nmembers = ["a", "b"]\n',
            "svc/a/Cargo.toml": RUST.format("a") + "[features]\nfull = []\n",
            "svc/b/Cargo.toml": RUST.format("b"),
            "svc/b/src/lib.rs": "",
            "tools/Cargo.toml": RUST.format("tools"),
        },
        files={
            "svc/a/src/one.rs": new,
            "svc/a/src/moved it.rs": new,
            "svc/a/src/lib.rs": '#[path = "moved it.rs"]\npub mod moved;\npub mod one;\n',
            "svc/a/tests/all.rs": '#![cfg(feature = "full")]\n#[test]\nfn all() {\n'
            "    assert_eq!((a::one::f3(1), a::moved::f3(1)), (68, 68));\n}\n",
            "tools/src/lib.rs": f"{ADD_RS}\n#[test]\nfn t() {{\n    assert_eq!(add(2, 3), 5);\n}}\n",
        },
    )
    for name in ("shared/one.rs", "svc/a/src/two.rs"):
        git(step.folder.repo, "rm", "-q", name)
    git(step.folder.repo, "commit", "-q", "-m", "moved")
    planted = await step.go("cd svc && cargo test --features full")
    [stats] = planted.stats
    # on each moved file: three on the body, two on the `+`; five on `add`
    assert (planted.notes, stats.caught) == (["Planted bugs: 15 of 15 caught. 0 findings."], 15)


ADD_RS = "pub fn add(a: i64, b: i64) -> i64 {\n    a + b\n}\n"
TEST_RS = "#[test]\nfn t() {{\n    {}\n}}\n"


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {"a/Cargo.toml": RUST.format("a") + '[dependencies]\nmeridian-none-such = "1"\n'},
            "Cargo cannot download or build the workspace",
        ),
        # the test of another package is red
        ({"b/src/lib.rs": TEST_RS.format("panic!();")}, "the tests fail before a bug is planted"),
        ({"Cargo.toml": '[workspace]\nmembers = ["b"]\n'}, "cargo-mutants stopped on an error"),
    ],
)
async def test_the_reason_for_a_rust_workspace_with_no_result(
    step: Step, files: dict[str, str], reason: str
) -> None:
    base = {
        ".gitignore": "target\n",
        "Cargo.toml": '[workspace]\nresolver = "2"\nmembers = ["a", "b"]\n',
        "a/Cargo.toml": RUST.format("a"), "b/Cargo.toml": RUST.format("b"),
        "a/src/lib.rs": "", "b/src/lib.rs": "",
    }  # fmt: skip
    await step.start({"a/src/lib.rs": ADD_RS} | files, base)
    planted = await step.go("cargo test")
    assert planted.notes == [f"Planted bugs: not done ({reason})"]


@pytest.mark.parametrize(
    ("slow", "note"),
    [
        ("add(1, 2) == 3", "Planted bugs: not done (the time limit)"),
        (
            "add(1, 2) == -1",
            "Planted bugs: 2 of 2 caught. 0 findings. The time limit or the limit of bugs stopped it.",
        ),
    ],
    ids=["the first run of the tests", "a planted bug"],
)
async def test_the_time_limit_stops_the_tests_of_cargo_mutants(
    step: Step, slow: str, note: str
) -> None:
    """The bugs before it count, and no process stays behind."""
    await step.start(
        {
            ".gitignore": "target\n",
            "Cargo.toml": RUST.format("app"),
            "src/lib.rs": ADD_RS + "\n#[cfg(test)]\nmod tests;\n",
            # a planted bug gets 5 times the time of the tests: 40 s
            "src/tests.rs": "use std::{env, fs, process, thread::sleep, time::Duration};\n\n"
            "#[test]\nfn add() {\n"
            f"    if super::{slow} {{\n"
            '        fs::write(env::var("CARGO_HOME").unwrap() + "/seen.txt", process::id().to_string())'
            ".unwrap();\n"
            "        sleep(Duration::from_secs(600));\n    }\n    assert_eq!(super::add(1, 2), 3);\n"
            "    sleep(Duration::from_secs(8));\n}\n",
        }
    )
    known = step.open("src/lib.rs", "a + b")
    planted = await step.go("cargo test", [known], seconds=70)

    assert planted.notes == [note]
    # two of the bugs on the line were caught, the others had no time
    assert planted.untried == {known.id: "the time limit"}
    pid = Path(step.folder.env["CARGO_HOME"], "seen.txt").read_text()
    alive = subprocess.run(["ps", "-p", pid], check=False, capture_output=True)  # noqa: ASYNC221
    assert alive.returncode == 1


def csproj(*packages: str, uses: str = "", more: str = "", sdk: str = "Microsoft.NET.Sdk") -> str:
    """`packages`: as `NUnit 5.0.0`."""
    items = "".join(
        '<PackageReference Include="{}" Version="{}" />'.format(*p.split()) for p in packages
    )
    if uses:
        items += f'<ProjectReference Include="{uses}" />'
    return (
        f'<Project Sdk="{sdk}"><PropertyGroup><TargetFramework>net11.0</TargetFramework>'
        f"{more}</PropertyGroup><ItemGroup>{items}</ItemGroup></Project>\n"
    )


TEST_SDK = "Microsoft.NET.Test.Sdk 18.13.0"
XUNIT = (TEST_SDK, "xunit 2.9.3", "xunit.runner.visualstudio 4.0.2")
NUNIT = (TEST_SDK, "NUnit 5.0.0", "NUnit3TestAdapter 6.4.0")
MSTEST = (TEST_SDK, "MSTest.TestFramework 4.5.3", "MSTest.TestAdapter 4.5.3")
XUNIT_TEST = "using Xunit;\npublic class T {{\n    [Fact] public void Checks() {{ {} }}\n}}\n"
PRICE_CS = """public static class Price {
    public static int Off(int total) {
        if (total > 100) {
            return total - 10;
        }
        return total;
    }
    public static int Fee(int n) => n + 5;
    public static int Tax(int n) => n * 2;
    public static int Unrun(int n) => n + 1;
#if WINDOWS
    public static int Old(int n) => n + 3;
#endif
}
"""

#: Its start runs once for all tests of the class.
WEB_CS = """var app = WebApplication.CreateBuilder(args).Build();
var prices = new List<int> { 5, 7 };
app.MapGet("/first", () => prices[0]);
app.MapGet("/count", () => prices.Count(p => p > 5));
app.Run();
public partial class Program;
"""
WEB_TEST = """using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;
public class T(WebApplicationFactory<Program> web) : IClassFixture<WebApplicationFactory<Program>> {
    [Fact] public async Task First() => Assert.Equal("5", await web.CreateClient().GetStringAsync("/first"));
    [Fact] public async Task Count() => Assert.Equal("1", await web.CreateClient().GetStringAsync("/count"));
}
"""


def bin_files(repo: Path) -> list[str]:
    return [str(p) for p in repo.rglob("*stryker*") if p.name != "stryker-config.json"]


async def test_the_csharp_projects_of_a_solution(step: Step) -> None:
    """Three test projects, each with a usual test library, use one project; no test project uses
    the other one. The settings of the repo would leave each file out."""
    names = ("xunit", "NUnit", "MSTest")
    solution = "".join(
        f'<Project Path="{p}" />'
        for p in ("src/Shop/Shop.csproj", "src/Alone/Alone.csproj",
                  *(f"test/{n}.Tests/{n}.Tests.csproj" for n in names))
    )  # fmt: skip
    uses = "../../src/Shop/Shop.csproj"
    await step.start(
        base={
            ".gitignore": "bin/\nobj/\n",
            "stryker-config.json": '{"stryker-config": {"mutate": ["!**/*"]}}',
            "Shop.slnx": f"<Solution>{solution}</Solution>\n",
            "src/Shop/Shop.csproj": csproj(),
            "src/Alone/Alone.csproj": csproj(),
            **{
                f"test/{n}.Tests/{n}.Tests.csproj": csproj(*packages, uses=uses)
                for n, packages in zip(names, (XUNIT, NUNIT, MSTEST), strict=True)
            },
        },
        files={
            "src/Shop/Price.cs": PRICE_CS,
            "src/Alone/A.cs": "public static class A {\n    public static int N(int n) => n + 1;\n}\n",
            "test/xunit.Tests/T.cs": XUNIT_TEST.format("Assert.Equal(191, Price.Off(201));"),
            "test/NUnit.Tests/T.cs": "using NUnit.Framework;\npublic class T {\n"
            "    [Test] public void Fee() { Assert.That(Price.Fee(1), Is.EqualTo(6)); }\n}\n",
            "test/MSTest.Tests/T.cs": "using Microsoft.VisualStudio.TestTools.UnitTesting;\n"
            "[TestClass] public class T {\n"
            "    [TestMethod] public void Tax() { Assert.AreEqual(20, Price.Tax(10)); }\n}\n",
        },
    )
    planted = await step.go("dotnet test")

    path = "src/Shop/Price.cs"
    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == {(path, 3), (path, None)}
    assert found[path, 3].startswith(
        "`total > 100` was changed to `total >= 100`, and no test failed."
    )
    assert found[path, None].startswith("No test runs some changed lines of this file.\nLines: 10.")
    # two on the condition, and one each on the lines 4, 8 and 9
    [note] = planted.notes
    assert note == (
        "Planted bugs: 5 of 7 caught. 2 findings. Stryker.NET gave no result for"
        " src/Alone/Alone.csproj (no test project refers to the project)."
    )
    assert bin_files(step.folder.repo) == []


async def test_a_csharp_web_app_that_starts_once_for_its_tests(step: Step) -> None:
    """The tool ties the code of the start to the first test only. Good tests give no finding."""
    usings = "<ImplicitUsings>enable</ImplicitUsings>"
    await step.start(
        base={
            ".gitignore": "bin/\nobj/\n",
            "Web/Web.csproj": csproj(sdk="Microsoft.NET.Sdk.Web", more=usings),
            "Web.Tests/Web.Tests.csproj": csproj(
                *XUNIT, "Microsoft.AspNetCore.Mvc.Testing 11.0.0",
                uses="../Web/Web.csproj", more=usings,
            ),
        },
        files={"Web/Program.cs": WEB_CS, "Web.Tests/T.cs": WEB_TEST},
    )  # fmt: skip
    planted = await step.go("dotnet test")
    assert planted.notes == ["Planted bugs: 6 of 6 caught. 0 findings."]


async def test_csharp_with_xunit_v3_and_no_solution(step: Step) -> None:
    await step.start(
        base={
            ".gitignore": "bin/\nobj/\n",
            "Shop/Shop.csproj": csproj(),
            "Shop.Tests/Shop.Tests.csproj": csproj(
                "xunit.v3 4.0.4", uses="../Shop/Shop.csproj", more="<OutputType>Exe</OutputType>"
            ),
        },
        files={
            "Shop/Price.cs": PRICE_CS,
            "Shop.Tests/T.cs": XUNIT_TEST.format("Assert.Equal(191, Price.Off(201));"),
        },
    )
    planted = await step.go("dotnet run --project Shop.Tests")
    assert {(f.path, f.line) for f in planted.findings} == {
        ("Shop/Price.cs", 3), ("Shop/Price.cs", None),
    }  # fmt: skip
    assert planted.notes == ["Planted bugs: 3 of 7 caught. 2 findings."]
    assert bin_files(step.folder.repo) == []


async def test_the_time_limit_stops_the_tests_of_stryker_net(step: Step) -> None:
    """No process stays behind, and the next tests run the code without a bug."""
    slow = (
        "if (Price.Tax(10) != 20) { System.IO.File.WriteAllText(System.Environment."
        'GetEnvironmentVariable("DOTNET_CLI_HOME") + "/seen.txt", $"{System.Environment.ProcessId}");'
        " System.Threading.Thread.Sleep(600000); }"
    )
    await step.start(
        base={
            ".gitignore": "bin/\nobj/\n",
            "Shop/Shop.csproj": csproj(),
            "Shop.Tests/Shop.Tests.csproj": csproj(*XUNIT, uses="../Shop/Shop.csproj"),
        },
        files={
            "Shop/Price.cs": "public static class Price {\n"
            "    public static int Tax(int n) => n * 2;\n}\n",
            # the tool gives a bug 1.5 times the time of the tests, and some seconds more
            "Shop.Tests/T.cs": XUNIT_TEST.format(f"{slow} System.Threading.Thread.Sleep(12000);"),
        },
    )
    known = step.open("Shop/Price.cs", "public static int Tax(int n) => n * 2;")
    planted = await step.go("dotnet test", [known], limit=lambda c: 54 if "stryker" in c else 300)
    assert planted.notes == ["Planted bugs: not done (the time limit)"]
    assert planted.untried == {known.id: "the time limit"}
    pid = Path(step.folder.env["DOTNET_CLI_HOME"], "seen.txt").read_text()
    alive = subprocess.run(["ps", "-p", pid], check=False, capture_output=True)  # noqa: ASYNC221
    assert alive.returncode == 1
    assert bin_files(step.folder.repo) == []
    [build] = step.folder.repo.glob("Shop/bin/Debug/*/Shop.dll")
    [used] = step.folder.repo.glob("Shop.Tests/bin/Debug/*/Shop.dll")
    assert used.read_bytes() == build.read_bytes()


SWIFT_PACKAGE = """// swift-tools-version:6.0
import PackageDescription
let package = Package(name: "{}", products: [.library(name: "{}", targets: ["{}"])],
  dependencies: [{}], targets: [{}])
"""
SHOP = SWIFT_PACKAGE.format(
    "Shop", "Shop", "Shop", '.package(path: "../money")',
    '.target(name: "Shop"),'
    ' .target(name: "Tax", dependencies: [.product(name: "Money", package: "money")]),'
    ' .testTarget(name: "ShopTests", dependencies: ["Shop", "Tax"])',
)  # fmt: skip
PRICE_SWIFT = """public func off(_ n: Int) -> Int {
    if n > 100 {
        return n - 10
    }
    return n
}
public func unrun(_ n: Int) -> Int { return n + 1 }
public func pick(_ a: [Int], _ i: Int) -> Int {
    if i < a.count {
        return a[i]
    }
    return -1
}
#if os(Linux)
public func onlyLinux(_ n: Int) -> Bool { return n > 3 }
#endif
// xcmutate:disable-next-line
public func quiet(_ n: Int) -> Bool { return n > 4 }
"""
SHOP_TESTS = """import XCTest
@testable import Shop
final class PriceTests: XCTestCase {
    func testOff() { XCTAssertEqual(off(200), 190); XCTAssertEqual(off(50), 50) }
    func testPick() { XCTAssertEqual(pick([1, 2], 2), -1); XCTAssertEqual(pick([1, 2], 0), 1) }
}
"""
#: Three functions whose bugs make the process of the tests crash. Each has empty tests before its
#: test: the output of a test that crashes was lost at some places, and the bug then had no result.
AT_SWIFT = "return i < a.count ? a[i] : -1"
AT = {
    **{
        f"pkgs/shop/Sources/Shop/At{k}.swift": f"public func at{k}(_ a: [Int], _ i: Int) -> Int {{\n"
        f"    {AT_SWIFT}\n}}\n"
        for k in range(3)
    },
    **{
        f"pkgs/shop/Tests/ShopTests/At{k}Tests.swift": "import XCTest\n@testable import Shop\n"
        f"final class At{k}Tests: XCTestCase {{\n"
        + "".join(f"    func test{'Long' * (j % 5)}{j}() {{}}\n" for j in range(10 + k))
        + f"    func testZ() {{ XCTAssertEqual(at{k}([1, 2], 2), -1);"
        f" XCTAssertEqual(at{k}([1, 2], 0), 1); XCTAssertEqual(at{k}([1, 2], 1), 2) }}\n}}\n"
        for k in range(3)
    },
}
swift = pytest.mark.skipif(
    not shutil.which("swift") or not swift_temp_globs(), reason="no swift, or not macOS"
)


@swift
async def test_the_swift_packages_of_a_repo(step: Step) -> None:
    """A package in a folder uses another one outside it, and has a test of XCTest and one of Swift
    Testing, also for its second target. A bug in `pick` makes the process of the tests crash. The
    settings of the repo would leave each file out, and two such files stop the tool."""
    shop, price = "pkgs/shop", "pkgs/shop/Sources/Shop/Price.swift"
    demo = "pkgs/shop/Example/Demo.swift"
    await step.start(
        base={
            ".gitignore": ".build\n",
            "xcmutate.yml": 'exclude: ["**/*.swift"]\n',
            "xcmutate.config.json": '{"exclude": ["**/*.swift"]}',
            f"{shop}/Package.swift": SHOP,
            "pkgs/money/Package.swift": SWIFT_PACKAGE.format(
                "money", "Money", "Money", "", '.target(name: "Money")'
            ),
        },
        files={
            price: PRICE_SWIFT,
            f"{shop}/Sources/Tax/Tax.swift": "import Money\n"
            "public func tax(_ n: Int) -> Int {\n    return twice(n) + 1\n}\n",
            f"{shop}/Tests/ShopTests/PriceTests.swift": SHOP_TESTS,
            f"{shop}/Tests/ShopTests/TaxTests.swift": "import Testing\nimport Tax\n"
            "@Test func taxes() { #expect(tax(4) == 9) }\n",
            "pkgs/money/Sources/Money/Money.swift": "public func twice(_ n: Int) -> Int {\n"
            "    return n * 2\n}\n",
            "App/App.swift": "let n = 1 + 2\n",
            demo: "public func demo(_ n: Int) -> Int { return n + 6 }\n",
            **AT,
        },
    )
    lines = PRICE_SWIFT.split("\n")
    linux, quiet = (step.open(price, lines[n - 1]) for n in (15, 18))
    crashes = [step.open(path, AT_SWIFT) for path in AT if "Sources" in path]
    planted = await step.go("swift test --disable-sandbox", [linux, quiet, *crashes])

    found = {(f.path, f.line): f.scenario for f in planted.findings}
    assert set(found) == {(price, 2), (price, None)}
    assert found[price, 2].startswith("`n > 100` was changed to `n >= 100`, and no test failed.")
    assert found[price, None].startswith("No test runs some changed lines of this file.\nLines: 7.")
    [stats] = planted.stats
    assert (stats.done, stats.not_caught, stats.no_test) == (True, 1, 2)
    assert stats.caught > 16
    [note] = planted.notes
    assert note == (
        f"Planted bugs: {stats.caught} of {stats.caught + 3} caught. 2 findings."
        f" xcmutate planted no bug in {demo}: the file is in no target of the package."
        " xcmutate gave no result for the root package (no Swift package for the file) and pkgs/money"
        " (no test for the code of the package)."
    )
    assert planted.untried == {
        linux.id: "not in the build of the tests on this system",
        quiet.id: "a comment turns the bugs off",
    }


@swift
async def test_the_time_limit_stops_xcmutate(step: Step) -> None:
    """In the build there is no result. After it, the bugs that were tried count. No process
    stays behind, also not of a test that never ends: `swift test` starts it in a process group of its
    own."""
    body = "".join(f"    n = n * {i}\n" for i in range(2, 62))
    package = SWIFT_PACKAGE.format(
        "Shop", "Shop", "Shop", "",
        '.target(name: "Shop"), .testTarget(name: "ShopTests", dependencies: ["Shop"])',
    )  # fmt: skip
    path = "Sources/Shop/Many.swift"
    await step.start(
        base={".gitignore": ".build\n", "Package.swift": package},
        files={
            # it comes first; `n = n + 1` never ends
            "Sources/Shop/Loop.swift": "public func drain(_ x: Int) -> Int {\n    var n = x\n"
            "    while n != 0 {\n        n = n - 1\n    }\n    return x\n}\n",
            path: f"public func many(_ x: Double) -> Double {{\n    var n = x\n{body}    return n\n}}\n",
            "Tests/ShopTests/T.swift": "import Foundation\nimport Testing\nimport Shop\n"
            "@Test func ends() { #expect(drain(3) == 3) }\n"
            "@Test func some() { Thread.sleep(forTimeInterval: 1); #expect(many(1) > 0) }\n",
        },
    )
    known = [step.open(path, f"n = n * {i}") for i in (2, 61)]
    planted = await step.go("swift test --disable-sandbox", known, seconds=18)
    assert planted.notes == ["Planted bugs: not done (the time limit)"]

    planted = await step.go("swift test --disable-sandbox", known, seconds=100)
    [stats] = planted.stats
    tried = stats.caught + stats.not_caught
    assert 1 < stats.caught < tried < 60
    assert planted.notes[0].startswith(f"Planted bugs: {stats.caught} of {tried} caught.")
    assert "The time limit or the limit of bugs stopped it." in planted.notes[0]
    assert "the time limit" in planted.untried[known[1].id]
    commands = subprocess.run(  # noqa: ASYNC221
        ["ps", "-axo", "command"], capture_output=True, text=True, check=True
    ).stdout
    assert step.folder.root.name not in commands
