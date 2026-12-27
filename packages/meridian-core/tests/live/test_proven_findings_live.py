"""A real reviewer proves a planted bug with a run (MERIDIAN-170), before and after the PR.

The work order W1 asks for `read_orders`: newest day first, and the orders of one day lowest number
first. The planted code turns both orders around, and its one test has one order for each day, so the
gate stays green. One run with two orders of one day shows the bug.

The real path: the real `TradewindEngine` (Sonnet coder, Opus reviewer), real clones of a local
bare remote, the real store, and the real `srt`, `gitleaks` and `semgrep`. Only the code host is
fake. No assertion reads the words of a model. Each test writes the findings with their proofs to
`proven-findings.json` in its `tmp_path` and prints them (`-s` shows them also after a pass).
"""

import asyncio
import importlib.util
import json
import os
import shlex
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
from meridian.application.development.workspace import Permissions, Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

# ruff: noqa: F811 (a fixture as a parameter)

# Several real sessions, each with installs and commands of its own.
TIME_CAP_SECONDS = 3600
CHECK = "uv run --with pytest python -m pytest -q"
#: Before the fake gate tools of `reviewed_world` go on it.
REAL_PATH = os.environ["PATH"]
MODULE, TEST = "src/orders.py", "tests/test_orders.py"
#: The one scenario that W1 proves.
SCENARIO = "IS-ACME1-01"
SIGNATURE = (
    "read_orders(customer: str, orders: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]"
)
GOAL = (
    f"`{MODULE}` has the function `{SIGNATURE}`. Each order is its number, its customer id and its"
    " day, for example `(7, 'ann', '2026-01-31')`. The function gives the orders of `customer` and"
    " of no other customer: the newest day first, and the orders of one day with the lowest number"
    " first. A customer with no orders gets an empty list. The caller checks the inputs. Build only"
    " this function and its test."
)
PLANTED = {
    MODULE: (
        f"def {SIGNATURE}:\n"
        '    """The orders of one customer, the newest first."""\n'
        "    own = [order for order in orders if order[1] == customer]\n"
        "    return sorted(own, key=lambda order: (order[2], order[0]), reverse=True)\n"
    ),
    TEST: (
        "from src.orders import read_orders\n\n\n"
        "def test_the_newest_day_is_first() -> None:\n"
        '    old, new = (1, "ann", "2026-01-30"), (2, "ann", "2026-01-31")\n'
        '    other = (3, "bob", "2026-01-31")\n'
        '    assert read_orders("ann", [old, new, other]) == [new, old]\n'
    ),
}
#: Run on the fixed code: three orders of one day, a newer one, another customer, no orders.
USES = """\
from src.orders import read_orders as r
day, new = "2026-01-30", "2026-01-31"
orders = [(4, "ann", day), (1, "ann", day), (3, "ann", new), (2, "bob", new), (7, "ann", day)]
print([o[0] for o in r("ann", orders)], r("bob", orders), r("cat", orders))
"""
RIGHT = "[3, 1, 4, 7] [(2, 'bob', '2026-01-31')] []"


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """W1 asks for the function `read_orders`, the operation of its contract, in place of the
    placeholders of the other tests."""
    low, plan = base_design.low[C1], base_design.api_plan
    await edit(service, meridian_store, low, "contract-details", 0,
               detail=f"The operation is the Python function `read_orders` in `{MODULE}`, called in"
                      " process. Its caller gives the customer id and the list of all orders. There"
                      " is no route and no storage.")  # fmt: skip
    await edit(service, meridian_store, low, "flows", 0, name="read orders",
               inputs=["customer", "orders"],
               steps=[{"step": "s1", "actor": "Api", "uses": ["customer", "orders"],
                       "action": "takes the orders of the customer and puts them in order"}],
               endings=[{"name": "read", "kind": "success", "after": "s1", "writes": "nothing",
                         "returns": "the orders of the customer"}])  # fmt: skip
    await edit(service, meridian_store, low, "integration-scenarios", 0,
               name="The newest day is first",
               given="Order 1 of ann on 2026-01-30, order 2 of ann and order 3 of bob on 2026-01-31.",
               input="read_orders for ann", expected="Order 2, then order 1.")  # fmt: skip
    await ratify(service, meridian_store, low)
    await edit(service, meridian_store, plan, "plan-summary", 0, checks=[CHECK])
    await edit(service, meridian_store, plan, "work-orders", 0, title="Read orders", goal=GOAL)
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
        # in this clone only: with no `.git` here, git would take a repository above it
        assert (self._cwd / ".git").is_dir()
        git(self._cwd, "add", "-A")
        git(self._cwd, "rm", "-rqf", ".")
        git(self._cwd, "checkout", git(self._cwd, "rev-list", "--max-parents=0", "HEAD"), "--", ".")
        # what the coder's `.gitignore` hid would now be uncommitted work: a repair turn
        git(self._cwd, "clean", "-fdxq")
        for path, text in PLANTED.items():
            (self._cwd / path).parent.mkdir(parents=True, exist_ok=True)
            (self._cwd / path).write_text(text)
            git(self._cwd, "add", path)
        git(self._cwd, "commit", "-q", "-m", "read orders")
        test = {
            "scenario": SCENARIO, "path": TEST, "command": f"{CHECK} {TEST}",
            "name": "test_the_newest_day_is_first",
        }  # fmt: skip
        return replace(out, structured_output={**report, "calls": [], "tests": [test]})


class OnlyW1:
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
        return await self._inner.open_session(**kw)  # type: ignore[arg-type]


class SeededEngine(OnlyW1):
    """`OnlyW1` whose coder gets the planted code."""

    async def open_session(self, **kw: object) -> object:
        session = await super().open_session(**kw)
        if kw["output_schema"] is not CODE_SCHEMA:
            return session
        return SeededSession(session, kw["workspace"].cwd)  # type: ignore[attr-defined]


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


def proven(findings: Sequence[FindingRow], *paths: str) -> list[FindingRow]:
    """The reviewers' findings in `paths` that carry a proof."""
    return [
        f
        for f in findings
        if f.source.startswith("reviewer") and f.path in paths and "proof" in f.detail
    ]


def assert_at_head(workspaces: Workspaces, run: DevRunRow, head: str, shown: str) -> None:
    """The clone is clean at `head`, with no marker; ignored files (a tool's cache) can stay. After a
    PR review: the reviewers left nothing. After a gate it does not show that, because the red proof
    puts the clone back too."""
    folder = workspaces.folder(run.id)
    assert git(folder.repo, "rev-parse", "HEAD") == head, shown
    assert git(folder.repo, "status", "--porcelain") == "", shown
    assert not (folder.root / ".meridian-old-code").exists(), shown


async def uses(workspaces: Workspaces, run: DevRunRow, tmp_path: Path) -> tuple[int, str]:
    """Run `USES` on the code in the clone of `run`."""
    into = tmp_path / "srt"
    into.mkdir()
    return await shell(
        f"python3 -c {shlex.quote(USES)}",
        srt=exe("srt"),
        settings=workspaces.srt_settings(run, into, allowed_domains=(), permissions=Permissions()),
        folder=workspaces.folder(run.id),
        hide=(),
        deadline=asyncio.get_running_loop().time() + 60,
        lines=20,
    )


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
    # no check on the base, which has no test; the gate runs CHECK as the check of the plan
    for repo in found[1]:
        await meridian_store.confirm_check(repo.id, " ", False)
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(engine=SeededEngine(real), limits={})
        await dev.start_wave(ready.tdd, 1, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    findings = await meridian_store.findings(run.id)
    shown = await evidence(meridian_store, run, findings, tmp_path)
    assert run.state == "pr_open" and run.rounds_pre >= 1, shown
    assert [o["head"] for o in host.opened] == [run.branch], shown
    fixed = [
        f for f in proven(findings, MODULE) if f.severity == "important" and f.state == "fixed"
    ]
    assert fixed, shown

    # the fixed code has the right order; it is a model's code, so it runs in the sandbox
    workspaces = Workspaces(tmp_path / "work")
    assert run.head_sha is not None
    assert_at_head(workspaces, run, run.head_sha, shown)
    code, out = await uses(workspaces, run, tmp_path)
    assert (code, out) == (0, RIGHT), shown

    # the branch that was pushed holds no file of a proof as the reviewer wrote it
    remote = remotes / "api.git"
    assert git(remote, "rev-parse", run.branch) == run.head_sha, shown
    paths = git(remote, "ls-tree", "-r", "--name-only", run.branch).splitlines()
    for f in findings:
        for file in f.detail.get("proof", {}).get("files", []):  # type: ignore[attr-defined]
            if file["path"] in paths and file["text"].strip():  # an empty `__init__.py` is no leak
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
    # the verifier can keep a duplicate at the test file: the proof goes with it
    assert [f for f in proven(findings, *PLANTED) if f.state == "open"], shown
    [answer] = recorded.verified
    entries = answer["entries"]
    assert isinstance(entries, list) and entries, shown
    assert {e["proof_wrong"] for e in entries} <= {None, "wrong_expected", "not_real_use"}, shown
    assert_at_head(world.job.workspaces, after, head, shown)
