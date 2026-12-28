"""A real coder builds and tests an iPhone app with only what its prompt says (MERIDIAN-280).

The work order W1 asks for one missing function of a small app. The repo has no check command, and the
check of the plan only builds the app, as the planner writes it: so nothing but the system prompt of
the coder names `meridian-app-test`.

The real path: `DevelopmentService`, the real `TradewindEngine` (Sonnet), a real clone of a local bare
remote, the real store, and the real `srt`, Xcode, `gitleaks` and `semgrep`. The reviewers and the
code host are fakes. No assertion reads the words of a model.

It needs `MERIDIAN_RUN_AGENT_LIVE=1`, `MERIDIAN_TEST_DSN`, and a Mac with Xcode and an iOS simulator.
"""

import asyncio
import json
from pathlib import Path

import pytest
from test_app_gate_live import CHECKS, Gates
from test_app_tests_live import left
from test_languages_live import xcode
from test_proven_findings_live import (  # noqa: F401
    C1,
    W1,
    Host,
    Integration,
    Make,
    OnlyW1,
    base_design,
    edit,
    embedder,
    engine,
    evidence,
    git,
    host,
    hub,
    make,
    meridian_store,
    migrated_schema,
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
)
from test_tdd_ratify import ratify
from xcode_app import SMALL

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

# ruff: noqa: F811 (a fixture as a parameter)

pytestmark = xcode
TIME_CAP_SECONDS = 3600
SIGNATURE = "func total(of lines: [Line]) -> Int"
GOAL = (
    f"`Demo/Order.swift` has the function `{SIGNATURE}`. It gives the price of an order in cents:"
    " the sum of the price of one piece times the number of pieces, for all lines. When this sum is"
    " more than 10000 cents, the customer gets 1000 cents off: 10001 cents cost 9001 cents. An order of exactly 10000 cents has no discount, and an order with"
    " no lines costs 0. The caller checks the inputs. Build only this function and its unit test in"
    " the target `DemoTests`. The app is for the iPhone; the scheme is `Demo`."
)
#: Our own test of the function, never seen by the agent.
RIGHT = """import XCTest
@testable import Demo

final class RightTests: XCTestCase {
    func testTheTotal() {
        XCTAssertEqual(total(of: []), 0)
        XCTAssertEqual(total(of: [Line(cents: 250, count: 3), Line(cents: 5, count: 1)]), 755)
        XCTAssertEqual(total(of: [Line(cents: 5000, count: 2)]), 10000)
        XCTAssertEqual(total(of: [Line(cents: 10001, count: 1)]), 9001)
        XCTAssertEqual(total(of: [Line(cents: 9999, count: 1), Line(cents: 10, count: 1)]), 9009)
    }
}
"""


@pytest.fixture
async def design(
    service: AuthoringService, meridian_store: MeridianStore, base_design: Integration
) -> Integration:
    """W1 asks for the function `total`, in place of the placeholders of the other tests."""
    low, plan = base_design.low[C1], base_design.api_plan
    await edit(service, meridian_store, low, "contract-details", 0,
               detail=f"The operation is the Swift function `{SIGNATURE}` in `Demo/Order.swift` of"
                      " the iPhone app, called in process. There is no route and no storage.")  # fmt: skip
    await edit(service, meridian_store, low, "flows", 0, name="total of an order",
               inputs=["lines"],
               steps=[{"step": "s1", "actor": "Api", "uses": ["lines"],
                       "action": "adds the lines and takes the discount off"}],
               endings=[{"name": "total", "kind": "success", "after": "s1", "writes": "nothing",
                         "returns": "the price of the order in cents"}])  # fmt: skip
    await edit(service, meridian_store, low, "integration-scenarios", 0,
               name="A large order has a discount", given="One line: 2 pieces for 6000 cents each.",
               input="total(of:) for this line", expected="11000.")  # fmt: skip
    await ratify(service, meridian_store, low)
    build = CHECKS["ios"].partition(" && ")[0]
    await edit(service, meridian_store, plan, "plan-summary", 0, checks=[build])
    await edit(service, meridian_store, plan, "work-orders", 0, title="Order total", goal=GOAL)
    await ratify(service, meridian_store, plan)
    return base_design


class Coder:
    """The real engine for the coder of W1, and the fake reviewers; `calls`: each tool call of the
    coder and the start of its answer."""

    def __init__(self, real: TradewindEngine, reviewers: object) -> None:
        self._real, self._reviewers = OnlyW1(real), reviewers
        self.calls: dict[str, list[dict[str, str]]] = {}

    async def open_session(self, **kw: object) -> object:
        if kw.get("workspace") is None:
            return await self._reviewers.open_session(**kw)  # type: ignore[attr-defined]
        return _Seen(await self._real.open_session(**kw), self.calls)


class _Seen:
    def __init__(self, inner: object, calls: dict[str, list[dict[str, str]]]) -> None:
        self._inner, self._calls = inner, calls

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def turn(self, prompt: str) -> EngineTurn:
        try:
            out: EngineTurn = await self._inner.turn(prompt)  # type: ignore[attr-defined]
            return out
        finally:
            sid = self._inner._session_id  # type: ignore[attr-defined]
            seen: list[dict[str, str]] = []
            for m in await self._inner._tw.history(sid):  # type: ignore[attr-defined]
                if m.kind == "tool_use":
                    given = m.content.get("input") or {}
                    seen.append({"tool": str(m.content["name"]), "input": json.dumps(given)})
                elif m.kind == "tool_result" and seen:
                    seen[-1]["answer"] = str(m.content.get("content"))[-1500:]
            self._calls[sid] = seen


async def test_a_real_coder_tests_an_iphone_app_by_itself(
    make: Make, ready: Integration, real: TradewindEngine, engine: object,
    meridian_store: MeridianStore, host: Host, remotes: Path, systems: SystemsService, tmp_path: Path,
) -> None:  # fmt: skip
    remote = remotes / "api.git"
    for name, text in SMALL.items():
        (remote / name).parent.mkdir(parents=True, exist_ok=True)
        (remote / name).write_text(str(text))
    git(remote, "add", ".")
    git(remote, "commit", "-q", "-m", "the app")
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await meridian_store.confirm_check(repo.id, " ", False)
    coder = Coder(real, engine)
    async with asyncio.timeout(TIME_CAP_SECONDS):
        dev = make(engine=coder, limits={}, app_tests=True)
        try:
            await dev.start_wave(ready.tdd, 1, operator())
            await dev.wait_idle()
        finally:
            print(
                json.dumps(coder.calls, indent=2)
            )  # pytest shows it after a failure, and with `-s`

    run = await run_of(meridian_store, ready.tdd, W1)
    shown = await evidence(meridian_store, run, await meridian_store.findings(run.id), tmp_path)
    assert run.state == "pr_open" and [o["head"] for o in host.opened] == [run.branch], shown
    commands = [c["input"] for calls in coder.calls.values() for c in calls if c["tool"] == "Bash"]
    assert any("build-for-testing" in c for c in commands), commands
    tested = [c for c in commands if "meridian-app-test" in c]
    assert tested, commands
    assert any("--platform ios" in c for c in tested), tested  # its options can have another order
    events = await meridian_store.dev_events(run.id)
    coded = next(i for i, e in enumerate(events) if e.kind == "coded")
    own = [e.detail for e in events[:coded] if e.kind == "app_tests"]  # before the gate
    assert own and own[-1]["exit"] == 0 and int(str(own[-1]["ran"])) > 0, shown
    assert not await left(str(run.id))

    # the code is right
    workspaces = Workspaces(tmp_path / "work")
    clone = workspaces.folder(run.id).repo
    (clone / "DemoTests/RightTests.swift").write_text(RIGHT)
    git(clone, "add", "DemoTests/RightTests.swift")
    git(clone, "commit", "-q", "-m", "our own test")
    gates = Gates(workspaces)
    only = f"{CHECKS['ios']} --only DemoTests/RightTests"
    found_wrong = await gates.check(run, only)
    assert found_wrong == "", found_wrong
    assert gates.events == [(run.id, "ios", 0, 1)]
