"""The check command on the base commit before the first session (MERIDIAN-184), in the real `srt`.

The real path: real clones of local remotes, the real store and the real `srt`, which runs
`python3 -m unittest` on a small repo. The engine is a fake, so no model is called. Its session gives
no report: the run ends before the review and the gate, so no other command of the plan runs.
"""

import asyncio
import importlib.util
import sys
from pathlib import Path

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
    W1,
    FakeEngine,
    Make,
    Turn,
    engine,
    git,
    host,
    hub,
    make,
    queued,
    ready,
    remotes,
    run_of,
    run_wave,
    shop,
    systems,
    tickets,
)
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

# ruff: noqa: F811 (a fixture as a parameter)

TIME_CAP_SECONDS = 300
CHECK = "python3 -m unittest"
TEST = """\
import unittest

from orders import total


class Orders(unittest.TestCase):
    def test_the_total_of_two_lines(self) -> None:
        self.assertEqual(total([250, 500]), {total})
"""


def push(repo: Path, total: int) -> str:
    """A new commit on `main` whose one test expects `total`; the code gives 750."""
    (repo / "orders.py").write_text("def total(lines: list[int]) -> int:\n    return sum(lines)\n")
    (repo / "test_orders.py").write_text(TEST.replace("{total}", str(total)))
    git(repo, "add", "orders.py", "test_orders.py")
    git(repo, "commit", "-q", "-m", f"the total is {total}")
    return git(repo, "rev-parse", "HEAD")


async def no_report(t: Turn) -> EngineTurn:
    return EngineTurn(False, None, "down", {"input_tokens": 1})


async def test_a_red_test_on_main_stops_the_run_and_a_repaired_one_lets_it_start(
    make: Make,
    ready: Integration,
    engine: FakeEngine,
    meridian_store: MeridianStore,
    systems: SystemsService,
    remotes: Path,
) -> None:
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(found[0].id, repo.id, CHECK, False)
    for name in ("api", "store", "web"):
        push(
            remotes / f"{name}.git", 1000
        )  # not 3 digits: Python keeps bytecode by size and second
    red = git(remotes / "api.git", "rev-parse", "HEAD")
    engine.scripts[W1] = no_report

    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = await run_wave(make, ready)
        run = await run_of(meridian_store, ready.tdd, W1)
        assert engine.sessions == []
        assert (run.state, run.base_sha) == ("failed", None), run.error
        assert run.error == (
            f"The check command is red on main ({red[:7]}) before any change: `{CHECK}`, exit 1"
        )
        failed = (await meridian_store.dev_events(run.id))[-1]
        assert (failed.kind, failed.detail["base_check"]) == ("failed", "failed")
        assert "test_the_total_of_two_lines" in str(failed.detail["output"])

        green = push(remotes / "api.git", 750)
        await dev.start_again(run.id, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    assert engine.of(W1), run.error
    assert run.base_sha == green
    events = await meridian_store.dev_events(run.id)
    started = next(e for e in events if e.kind == "started" and "session" in e.detail)
    assert started.detail["base_check"] == "passed"
