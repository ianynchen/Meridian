"""A real coded run goes through the review loop to an open PR (MERIDIAN-154, Task 11).

The real path: `DevelopmentService`, the real `TradewindEngine` (the fixture's work order is tier standard: Sonnet coder, Opus reviewer),
a real clone of a local bare remote, and the real gate tools (srt, gitleaks, semgrep). Only the
code host is fake: it records `open_pull` (the real GitHub PR is MERIDIAN-155's live test).
It reuses the fixtures of the integration tests (real store, ratified TDD, work queue, tickets).
The first coding turn is followed by one seeded commit that adds a `# noqa`, so code raises
one `weakened-check` finding that starts a fix round.
"""

import asyncio
import importlib.util
import sys
from collections.abc import AsyncIterator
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

from test_development_service import (  # noqa: F401
    TRACKERS,
    W1,
    Host,
    Hub,
    Make,
    drop,
    git,
    host,
    hub,
    make,
    press,
    queued,
    ready,
    remotes,
    run_of,
    shop,
    systems,
    tickets,
)
from test_integration_plan_checks import design  # noqa: F401
from test_low_level_state import service  # noqa: F401

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import AgentProfile, EngineSettings
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.report import SCHEMA as CODE_SCHEMA
from meridian.application.development.report import clean
from meridian.application.identity import operator

# The coder, the reviewer, one fix round and the gate (srt, a package install) need more than
# the 300 s of the other live tests.
TIME_CAP_SECONDS = 1500
# The only detail keys that are printed: no session id, reviewer text or path.
SHOWN = ("round", "tier", "from", "to", "findings", "number")
CHECK = "uv run --with pytest python -m pytest -q"


class SeededSession:
    """After the first real coding turn, one more commit that silences a linter."""

    def __init__(self, inner: object, cwd: Path) -> None:
        self._inner, self._cwd, self._done = inner, cwd, False

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def turn(self, prompt: str) -> object:
        out = await self._inner.turn(prompt)  # type: ignore[attr-defined]
        if not self._done:
            self._done = True
            (self._cwd / "src").mkdir(exist_ok=True)
            (self._cwd / "src" / "seed.py").write_text("import os  # noqa\n")
            git(self._cwd, "add", "src/seed.py")
            git(self._cwd, "commit", "-q", "-m", "seed")
        return out


class SeededEngine:
    def __init__(self, inner: TradewindEngine) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def open_session(self, **kw: object) -> object:
        session = await self._inner.open_session(**kw)  # type: ignore[arg-type]
        workspace = kw.get("workspace")
        brief = workspace.cwd.parent / "brief.md" if workspace is not None else None
        # The wave runs every work order of wave 1 for real; only W1 gets the seed.
        if (
            brief is not None
            and kw["output_schema"] is CODE_SCHEMA
            and f"# {W1}:" in brief.read_text()
        ):
            return SeededSession(session, workspace.cwd)  # type: ignore[attr-defined]
        return session


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[SeededEngine]:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    inner = TradewindEngine(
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
        yield SeededEngine(inner)
    finally:
        await inner.aclose()


async def test_a_real_review_loop_fixes_a_weakened_check_and_opens_the_pr(
    make: Make,  # noqa: F811
    ready,  # noqa: F811
    meridian_store: MeridianStore,
    host: Host,  # noqa: F811
    remotes: Path,  # noqa: F811
    systems,  # noqa: F811
) -> None:
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(found[0].id, repo.id, CHECK, False)
    for name in ("api", "store", "web"):  # the check is green on the base: no test is exit 5
        remote = remotes / f"{name}.git"
        (remote / "tests").mkdir()
        (remote / "tests/test_base.py").write_text("def test_base() -> None:\n    assert True\n")
        git(remote, "add", "tests/test_base.py")
        git(remote, "commit", "-q", "-m", "a green test")
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(limits={})
        await dev.start_wave(ready.tdd, 1, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    events = await meridian_store.dev_events(run.id)
    findings = await meridian_store.findings(run.id)
    print("\nEVENTS")
    for e in events:
        shown = {k: v for k, v in e.detail.items() if k in SHOWN and isinstance(v, int | str)}
        print(e.kind, e.actor, (e.sha or "")[:7], shown)
    print("FINDINGS", [(f.source, f.severity, f.state) for f in findings])

    assert run.state == "pr_open", (run.state, clean(run.error or "", [], prose=True))
    weak = [f for f in findings if f.source == "weakened-check"]
    assert weak and weak[0].path == "src/seed.py" and weak[0].state == "fixed"
    assert run.rounds_pre >= 1  # a real model may also bring a gate or reviewer round
    gates = [e for e in events if e.kind == "gate"]
    assert gates and not [f for f in findings if f.source.startswith("gate") and f.state == "open"]
    assert run.branch and git(remotes / "api.git", "rev-parse", f"refs/heads/{run.branch}")
    assert [o["head"] for o in host.opened if o["head"] == run.branch] == [run.branch]  # once
