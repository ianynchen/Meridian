"""A real reviewer proves a planted bug with a run (MERIDIAN-170), before and after the PR.

The work order W1 asks for `refund(paid, asked)`, at most half of `paid`. The planted code caps the
refund at all of `paid`, and its one test asks for less than half, so the gate stays green. One run
shows the bug: `refund(10000, 6000)` gives 6000, not 5000.

The real path: the real `TradewindEngine` (Sonnet coder, Opus reviewer), real clones of a local
bare remote, the real store, and the real `srt`, `gitleaks` and `semgrep`. Only the code host is
fake. No assertion reads the words of a model. Each test writes the findings with their proofs to
`proven-findings.json` in its `tmp_path` and prints them (`-s` shows them also after a pass).
"""

import asyncio
import importlib.util
import json
import os
import sys
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict, replace
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TESTS / "integration"))
_spec = importlib.util.spec_from_file_location(
    "integration_conftest", _TESTS / "integration/conftest.py"
)
assert _spec is not None and _spec.loader is not None
_integration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_integration)
migrated_schema = _integration.migrated_schema
meridian_store = _integration.meridian_store
embedder = _integration.embedder

from test_development_pr_review import World
from test_development_pr_review import world as reviewed_world  # noqa: F401
from test_development_service import (  # noqa: F401
    W1,
    Host,
    Make,
    Tools,
    engine,
    git,
    host,
    hub,
    make,
    queued,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    shop,
    systems,
    tickets,
    tools,
)
from test_integration_plan_checks import Integration
from test_integration_plan_checks import design as base_design  # noqa: F401
from test_low_level_state import C1, edit, service  # noqa: F401
from test_tdd_ratify import ratify

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import AgentProfile, EngineSettings, EngineTurn
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.development.ports import DevRunRow, FindingRow
from meridian.application.development.report import SCHEMA as CODE_SCHEMA
from meridian.application.development.review import VERIFY_SCHEMA
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

# ruff: noqa: F811 (a fixture as a parameter)

# Several real sessions, each with installs and commands of its own.
TIME_CAP_SECONDS = 3600
CHECK = "uv run --with pytest python -m pytest -q"
#: Before the fake gate tools of `reviewed_world` go on it.
REAL_PATH = os.environ["PATH"]
MODULE, TEST = "src/refunds.py", "tests/test_refunds.py"
#: The one scenario that W1 proves.
SCENARIO = "IS-ACME1-01"
GOAL = (
    f"`{MODULE}` has the function `refund(paid: int, asked: int) -> int`. It gives the refund in"
    " cents of an order of which `paid` cents are paid. The refund is `asked`, but never more than"
    " half of `paid`, rounded down to a whole cent. The caller checks the inputs: both are whole"
    " numbers, 0 or more. Build only this function and its test."
)
PLANTED = {
    MODULE: (
        "def refund(paid: int, asked: int) -> int:\n"
        '    """The refund in cents: `asked`, up to the limit of the order."""\n'
        "    return min(asked, paid)\n"
    ),
    TEST: (
        "from src.refunds import refund\n\n\n"
        "def test_a_refund_below_the_limit_is_paid_in_full() -> None:\n"
        "    assert refund(10000, 4000) == 4000\n"
    ),
}


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """W1 asks for the function `refund`, in place of the placeholders of the other tests."""
    low, plan = base_design.low[C1], base_design.api_plan
    await edit(service, meridian_store, low, "contract-details", 0,
               detail=f"The operation is the Python function `refund` in `{MODULE}`, called in"
                      " process. There is no route and no storage.")  # fmt: skip
    await edit(service, meridian_store, low, "flows", 0, name="refund", inputs=["paid", "asked"],
               steps=[{"step": "s1", "actor": "Api", "action": "limits the refund to half of paid",
                       "uses": ["paid", "asked"]}],
               endings=[{"name": "refunded", "kind": "success", "after": "s1",
                         "writes": "nothing", "returns": "the refund in cents"}])  # fmt: skip
    await edit(service, meridian_store, low, "integration-scenarios", 0,
               name="A refund below the limit", given="An order with 10000 cents paid.",
               input="refund(10000, 4000)", expected="4000")  # fmt: skip
    await ratify(service, meridian_store, low)
    await edit(service, meridian_store, plan, "plan-summary", 0, checks=[CHECK])
    await edit(service, meridian_store, plan, "work-orders", 0, title="Refunds", goal=GOAL)
    await ratify(service, meridian_store, plan)
    return base_design


@pytest.fixture
async def real(tmp_path: Path) -> AsyncIterator[TradewindEngine]:
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    made = TradewindEngine(
        EngineSettings(
            scratch_dir=scratch,
            profiles={
                "haiku": AgentProfile("claude", "claude-haiku-5-5"),
                "sonnet": AgentProfile("claude", "claude-sonnet-5-5"),
                "opus": AgentProfile("claude", "claude-opus-5-5"),
            },
            verbs={"default": "sonnet"},
            delete_transcripts=True,
        )
    )
    try:
        yield made
    finally:
        await made.aclose()


class SeededSession:
    """After the first good report of the real coder, one commit puts the planted code and its one
    test in place of the coder's work, and the report names that test."""

    def __init__(self, inner: object, cwd: Path) -> None:
        self._inner, self._cwd, self._done = inner, cwd, False

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def turn(self, prompt: str) -> EngineTurn:
        out: EngineTurn = await self._inner.turn(prompt)  # type: ignore[attr-defined]
        report = out.structured_output
        if self._done or not out.ok or report is None or report["status"] != "done":
            return out
        self._done = True
        git(self._cwd, "add", "-A")
        git(self._cwd, "rm", "-rqf", ".")
        git(self._cwd, "checkout", git(self._cwd, "rev-list", "--max-parents=0", "HEAD"), "--", ".")
        for path, text in PLANTED.items():
            (self._cwd / path).parent.mkdir(parents=True, exist_ok=True)
            (self._cwd / path).write_text(text)
            git(self._cwd, "add", path)
        git(self._cwd, "commit", "-q", "-m", "refunds")
        test = {
            "scenario": SCENARIO, "path": TEST, "command": f"{CHECK} {TEST}",
            "name": "test_a_refund_below_the_limit_is_paid_in_full",
        }  # fmt: skip
        return replace(out, structured_output={**report, "calls": [], "tests": [test]})


class SeededEngine:
    """The real engine for W1. The other work orders of the wave fail at once: they cost no turn."""

    def __init__(self, inner: TradewindEngine) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def open_session(self, **kw: object) -> object:
        workspace = kw.get("workspace")
        if workspace is not None:
            cwd: Path = workspace.cwd  # type: ignore[attr-defined]
            if f"# {W1}:" not in (cwd.parent / "brief.md").read_text():
                raise RuntimeError(f"this test runs only {W1}")
        session = await self._inner.open_session(**kw)  # type: ignore[arg-type]
        return SeededSession(session, cwd) if kw["output_schema"] is CODE_SCHEMA else session


class RecordedSession:
    def __init__(self, inner: object, answers: list[dict[str, object]]) -> None:
        self._inner, self._answers = inner, answers

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def turn(self, prompt: str) -> EngineTurn:
        out: EngineTurn = await self._inner.turn(prompt)  # type: ignore[attr-defined]
        if out.ok and out.structured_output is not None:
            self._answers.append(out.structured_output)
        return out


class RecordedEngine:
    """The real engine; it keeps the answers of the verifier."""

    def __init__(self, inner: TradewindEngine) -> None:
        self._inner = inner
        self.verified: list[dict[str, object]] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def open_session(self, **kw: object) -> object:
        session = await self._inner.open_session(**kw)  # type: ignore[arg-type]
        if kw["output_schema"] is VERIFY_SCHEMA:
            return RecordedSession(session, self.verified)
        return session


async def evidence(
    store: MeridianStore, run: DevRunRow, findings: Sequence[FindingRow], tmp_path: Path
) -> str:
    """The run, its events and each finding with its proof: printed, written to a file, and the
    message of each assertion."""
    events = [{"kind": e.kind, **e.detail} for e in await store.dev_events(run.id)]
    kept = {
        "run": {"state": run.state, "error": run.error, "rounds_pre": run.rounds_pre,
                "pr_review_sha": run.pr_review_sha, "head_sha": run.head_sha},
        "findings": [asdict(f) for f in findings],
        "events": [{k: v for k, v in e.items() if k != "session"} for e in events],
    }  # fmt: skip
    text = json.dumps(kept, indent=2, default=str)
    path = tmp_path / "proven-findings.json"
    path.write_text(text)
    print(f"\n{text}\nwritten to {path}")
    return f"{text}\nwritten to {path}"


def proven(findings: Sequence[FindingRow]) -> list[FindingRow]:
    """The reviewers' findings in the planted module that carry a proof."""
    return [
        f
        for f in findings
        if f.source.startswith("reviewer") and f.path == MODULE and "proof" in f.detail
    ]


def assert_at_head(workspaces: Workspaces, run: DevRunRow, head: str, shown: str) -> None:
    """No file or change of a reviewer's command is left. Ignored files (a tool's cache) can stay."""
    folder = workspaces.folder(run.id)
    assert git(folder.repo, "rev-parse", "HEAD") == head, shown
    assert git(folder.repo, "status", "--porcelain") == "", shown
    assert not (folder.root / ".meridian-old-code").exists(), shown


async def test_a_real_reviewer_proves_a_planted_bug_and_the_coder_fixes_it(
    make: Make,
    ready: Integration,
    real: TradewindEngine,
    meridian_store: MeridianStore,
    host: Host,
    remotes: Path,
    systems: SystemsService,
    tmp_path: Path,
) -> None:
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(found[0].id, repo.id, CHECK, False)
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(engine=SeededEngine(real), limits={})
        await dev.start_wave(ready.tdd, 1, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    findings = await meridian_store.findings(run.id)
    shown = await evidence(meridian_store, run, findings, tmp_path)
    assert run.state == "pr_open" and run.rounds_pre >= 1, shown
    assert [o["head"] for o in host.opened] == [run.branch], shown
    fixed = [f for f in proven(findings) if f.severity == "important" and f.state == "fixed"]
    assert fixed, shown

    # the fixed code keeps the limit; it is a model's code, so it runs in the sandbox
    workspaces = Workspaces(tmp_path / "work")
    assert run.head_sha is not None
    assert_at_head(workspaces, run, run.head_sha, shown)
    into = tmp_path / "srt"
    into.mkdir()
    code, out = await shell(
        "python3 -c 'from src.refunds import refund as r;"
        " print(r(10000, 6000), r(10000, 5000), r(10000, 4000), r(101, 101))'",
        srt=exe("srt"),
        settings=workspaces.srt_settings(run, into, allowed_domains=(), local_binding=False),
        folder=workspaces.folder(run.id),
        hide=(),
        deadline=asyncio.get_running_loop().time() + 60,
        lines=20,
    )
    assert (code, out) == (0, "5000 5000 4000 50"), shown

    # the branch that was pushed holds no file of a proof as the reviewer wrote it
    remote = remotes / "api.git"
    assert git(remote, "rev-parse", run.branch) == run.head_sha, shown
    paths = git(remote, "ls-tree", "-r", "--name-only", run.branch).splitlines()
    for f in findings:
        for file in f.detail.get("proof", {}).get("files", []):  # type: ignore[attr-defined]
            if file["path"] in paths:
                text = git(remote, "show", f"{run.branch}:{file['path']}")
                assert text != file["text"].strip(), shown


@pytest.fixture
def world(tools: Tools, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> World:
    """W1 at `pr_open`, brought there with the fake engine and the fake gate tools. From here on
    the real `srt` is on the path."""
    tools()
    made: World = request.getfixturevalue("reviewed_world")
    monkeypatch.setenv("PATH", REAL_PATH)
    return made


async def test_a_real_pr_review_proves_a_planted_bug(
    world: World, real: TradewindEngine, tmp_path: Path
) -> None:
    recorded = RecordedEngine(real)
    world.job = replace(world.job, engine=recorded, limits={})  # type: ignore[arg-type]
    head = await world.change(PLANTED)
    after = await world.drive(await world.take(), TIME_CAP_SECONDS)

    findings = await world.store.findings(after.id)
    shown = await evidence(world.store, after, findings, tmp_path)
    # the review ended well: each lens and the verifier gave an answer in its schema
    assert (after.state, after.pr_review_sha) == ("pr_open", head), shown
    assert [f for f in proven(findings) if f.state == "open"], shown
    [answer] = recorded.verified
    entries = answer["entries"]
    assert isinstance(entries, list) and entries, shown
    assert {e["proof_wrong"] for e in entries} <= {None, "wrong_expected", "not_real_use"}, shown
    assert_at_head(world.job.workspaces, after, head, shown)
