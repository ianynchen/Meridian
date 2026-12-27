"""A real coding agent proves a `rule` scenario, and the gate plants bugs in its code (MERIDIAN-240).

The work order W1 asks for `Trip`, the seats of a boat trip. Its proof has a positive, a negative
and a `rule` scenario: the people of the groups with a place are never more than the seats.

The real path, as in `test_proven_findings_live.py`: the real `TradewindEngine`, real clones, the
real store, and the real `srt`, `gitleaks`, `semgrep` and Cosmic Ray. Only the code host is fake. No
assertion reads the words of a model. The test writes what happened to `rule-scenario.json` in its
`tmp_path` and prints it (`-s` shows it also after a pass).
"""

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

import pytest
from test_proven_findings_live import (  # noqa: F401
    TIME_CAP_SECONDS,
    W1,
    AuthoringService,
    Host,
    Integration,
    Make,
    MeridianStore,
    OnlyW1,
    SystemsService,
    TradewindEngine,
    base_design,
    embedder,
    engine,
    git,
    host,
    hub,
    make,
    meridian_store,
    migrated_schema,
    operator,
    queued,
    ready,
    real,
    remotes,
    reviewed_prs,
    run_of,
    service,
    shop,
    systems,
    tickets,
    tools,
)

# isort: split
# the import above puts tests/integration on the path
from test_frd import latest
from test_low_level_state import C1, edit
from test_tdd_ratify import add, ratify

from meridian.application.development.planters import ADAPTERS
from meridian.application.development.ports import PROOF_COMMAND, RED_PROOF
from meridian.application.development.workspace import Workspaces

# ruff: noqa: F811 (a fixture as a parameter)

CHECK = "uv run pytest -q"
MODULE = "src/trips.py"
GOAL = (
    f"`{MODULE}` has the class `Trip`: the seats of one boat trip. `Trip(seats: int)` starts with"
    " all seats free. `book(people: int) -> bool` takes the seats of one group: the whole group gets"
    " its places and the answer is `True`, or there are too few free seats, the trip does not change"
    " and the answer is `False`. After a refused group, a smaller group can still get places. A"
    " group of fewer than 1 person raises `ValueError`, and the trip does not change. `free` is a"
    " read-only property with the number of free seats. The caller checks `seats`. Nothing is"
    " stored. Build only this class and its tests."
)
PROJECT = {
    "pyproject.toml": (
        '[project]\nname = "trips"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n'
        'dependencies = []\n\n[dependency-groups]\ndev = ["pytest"]\n\n'
        '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests"]\n'
    ),
    ".gitignore": ".venv/\n__pycache__/\n.pytest_cache/\n.hypothesis/\n",
}


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """W1 asks for `Trip`, in place of the placeholders of the other tests."""
    store, low, plan = meridian_store, base_design.low[C1], base_design.api_plan
    await edit(service, store, low, "contract-details", 0,
               detail=f"The operation is the Python class `Trip` in `{MODULE}`, called in process."
                      " There is no route and no storage.")  # fmt: skip
    await edit(service, store, low, "flows", 0, name="book a group", inputs=["people"],
               steps=[{"step": "s1", "actor": "Api", "uses": ["people"],
                       "action": "takes the seats of the group when there are enough free seats"}],
               endings=[{"name": "answered", "kind": "success", "after": "s1", "writes": "nothing",
                         "returns": "whether the group has its places"}])  # fmt: skip
    await edit(service, store, low, "integration-scenarios", 0,
               name="Groups get the seats that are free", kind="positive",
               given="A trip of 10 seats.", input="A group of 4, then a group of 6.",
               expected="Both groups get places, and 0 seats are free.")  # fmt: skip
    for scenario in (
        {"name": "A group that is too large gets no place", "kind": "negative",
         "given": "A trip of 10 seats with a group of 4.",
         "input": "A group of 7, then a group of 5.",
         "expected": "The group of 7 gets no place, the group of 5 gets places, and 1 seat is"
                     " free."},
        {"name": "A trip never has more people than seats", "kind": "rule",
         "given": "A trip with 1 to 50 seats and no group.",
         "input": "1 to 20 groups of 1 to 60 people, one after the other.",
         "expected": "The people of all groups that got places are never more than the seats."},
    ):  # fmt: skip
        await add(service, store, low, "integration-scenarios", scenario)
    await ratify(service, store, low)
    scenarios = (await latest(store, low)).structured["integration-scenarios"]
    await edit(service, store, plan, "plan-summary", 0, checks=[CHECK])
    await edit(service, store, plan, "work-orders", 0, title="Book seats of a trip", goal=GOAL,
               proof=[str(s["id"]) for s in scenarios])  # fmt: skip
    await ratify(service, store, plan)
    return base_design


async def test_a_real_agent_proves_a_rule_and_the_gate_plants_bugs(
    make: Make,
    ready: Integration,
    real: TradewindEngine,
    meridian_store: MeridianStore,
    host: Host,
    remotes: Path,
    systems: SystemsService,
    tmp_path: Path,
) -> None:
    remote = remotes / "api.git"
    for name, text in PROJECT.items():
        (remote / name).write_text(text)
        git(remote, "add", name)
    git(remote, "commit", "-q", "-m", "set up the project")
    found = await systems.system_named("Shop")
    assert found is not None
    # no check on the base, which has no test; the gate runs CHECK as the check of the plan
    for repo in found[1]:
        await meridian_store.confirm_check(repo.id, " ", False)
    [rule] = [
        str(s["id"])
        for s in (await latest(meridian_store, ready.low[C1])).structured["integration-scenarios"]
        if s["kind"] == "rule"
    ]
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(engine=OnlyW1(real), limits={}, adapters=ADAPTERS)
        await dev.start_wave(ready.tdd, 1, operator())
        await dev.wait_idle()

    run = await run_of(meridian_store, ready.tdd, W1)
    findings = await meridian_store.findings(run.id)
    events = await meridian_store.dev_events(run.id)
    folder = Workspaces(tmp_path / "work").folder(run.id)
    kept = {
        "run": {"state": run.state, "error": run.error, "rounds_pre": run.rounds_pre,
                "head_sha": run.head_sha, "report": run.report},
        "findings": [asdict(f) for f in findings],
        "events": [{"at": e.at, "actor": e.actor, "kind": e.kind, **e.detail} for e in events],
        "run_report": folder.report.read_text() if folder.report.exists() else None,
    }  # fmt: skip
    shown = json.dumps(kept, indent=2, default=str)
    (tmp_path / "rule-scenario.json").write_text(shown)
    print(f"\n{shown}\nwritten to {tmp_path / 'rule-scenario.json'}")
    assert run.state == "pr_open", shown
    assert [o["head"] for o in host.opened] == [run.branch], shown

    # the rule has a test with generated inputs, on the branch that was pushed
    assert isinstance(run.report, Mapping), shown
    tests = run.report["tests"]
    assert isinstance(tests, list), shown
    paths = {t["path"] for t in tests if t["scenario"] == rule}
    assert paths, shown
    for path in paths:
        text = git(remote, "show", f"{run.branch}:{path}")
        assert re.search(r"^\s*(from|import) hypothesis\b", text, re.MULTILINE), text

    # each command was green on the change and red on the code before it
    assert not [
        f for f in findings if f.source in (RED_PROOF, PROOF_COMMAND) and f.state != "fixed"
    ]
    gate = [e for e in events if e.kind == "gate"][-1].detail
    [planted] = gate["planted"]  # type: ignore[misc]
    assert (planted["language"], planted["done"]) == ("python", True), shown
    assert planted["caught"] + planted["not_caught"] + planted["no_test"] >= 1, shown
