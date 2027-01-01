"""The problems outside the task that an agent reports (MERIDIAN-296), through the real service,
store and clone, with a scripted engine."""

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from metric_recorder import MetricRecorder
from test_development_service import (  # noqa: F401 (fixtures)
    FakeEngine,
    Make,
    Script,
    Tools,
    Turn,
    answer,
    commit,
    engine,
    found_in,
    gate_tools,
    git,
    good,
    host,
    kinds,
    make,
    part_of,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    tool,
    tools,
)
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_integration_runs import GAP, TEST, World, full, report, world, writes  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.development.loop import LoopOutcome, ReviewLoop
from meridian.application.development.outsideproblems import problem_key
from meridian.application.development.ports import DevRunRow, FindingRow, NewFinding, ProblemRow
from meridian.application.development.report import FIX_SCHEMA
from meridian.application.development.workspace import Workspaces
from meridian.application.identity import operator

# ruff: noqa: F811 (a fixture as a parameter)

OLD = "billing/invoice.py"


def outside(n: int, **over: object) -> dict[str, object]:
    return {
        "path": OLD, "line": n, "quote": f"total = {n}", "problem": f"PROBLEM-{n}",
        "effect": f"effect {n}",
    } | over  # fmt: skip


def says(*problems: object, **over: object) -> Script:
    """A session with one commit, and these problems in its report."""

    async def script(t: Turn) -> EngineTurn:
        commit(t.cwd)
        return answer(t.proof, outside_problems=list(problems), **over)

    return script


@pytest.fixture
def old_code(remotes: Path) -> Path:
    """The file of the defects is in `api` before each run: line n is `total = n`."""
    api = remotes / "api.git"
    (api / OLD).parent.mkdir()
    (api / OLD).write_text("".join(f"    total = {n}\n" for n in range(1, 9)))
    git(api, "add", OLD)
    git(api, "commit", "-q", "-m", "invoice")
    return api


@pytest.fixture
def no_review(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run fails after its session, so the owner can press "Start again"."""

    async def drive(loop: ReviewLoop) -> LoopOutcome:
        return LoopOutcome("failed", "no reviewer", "review")

    monkeypatch.setattr(ReviewLoop, "drive", drive)


def shown(rows: Sequence[FindingRow]) -> list[tuple[str, str]]:
    return [(f.scenario, f.state) for f in rows if f.source == "coder"]


async def coder_rows(store: MeridianStore, run: DevRunRow) -> list[tuple[str, str]]:
    return shown(await store.findings(run.id))


@pytest.mark.usefixtures("old_code", "no_review")
async def test_a_run_keeps_the_first_three_problems_of_its_report(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.scripts[W1] = says(*(outside(n) for n in (5, 1, 2, 3, 4)))
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert "coded" in await kinds(meridian_store, run.id)
    rows = await meridian_store.findings(run.id)
    assert shown(rows) == [
        ("PROBLEM-5", "open"), ("PROBLEM-1", "open"), ("PROBLEM-2", "open"),
        ("PROBLEM-3", "dropped"), ("PROBLEM-4", "dropped"),
    ]  # fmt: skip
    first, last = rows[0], rows[-1]
    assert (first.severity, first.why, first.path, first.line, first.quote, first.raised_sha) == (
        "pre_existing", "effect 5", OLD, 5, "total = 5", run.head_sha,
    )  # fmt: skip
    assert last.detail["dropped"] == "a run keeps at most 3 problems of its agents"
    assert run.report is not None and run.report["status"] == "done"
    assert "outside_problems" not in run.report


@pytest.mark.usefixtures("old_code", "no_review")
async def test_a_bad_problem_gives_no_second_turn(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:  # fmt: skip
    async def script(t: Turn) -> EngineTurn:
        commit(t.cwd)
        mine = (t.cwd / "tests/test_it.py").read_text().strip()
        return answer(t.proof, outside_problems=[
            outside(99),
            outside(1, quote="other"),
            outside(1, path="tests/test_it.py", quote=mine),
            outside(2, path="/etc/hosts"),
            outside(3, path=str(t.cwd / OLD), problem=f"Bad\n in {t.cwd.parent}/x"),
            outside(3),
        ])  # fmt: skip

    engine.scripts[W1] = script
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    [session] = engine.of(W1)
    assert len(session.prompts) == 1 and "coded" in await kinds(meridian_store, run.id)
    kept, *removed = await meridian_store.findings(run.id)
    assert (kept.state, kept.path, kept.scenario) == ("open", OLD, "Bad in ./x")
    assert {f.state for f in removed} == {"dropped"}
    assert [f.detail["dropped"] for f in removed] == [
        f"{OLD}:99 is not a line at the head",
        f"the quote does not match {OLD}:1",
        "<path>:2 is not a line at the head",
        "the change of the run added tests/test_it.py:1",
        "the report has this problem two times",
    ]


@pytest.mark.parametrize(
    ("second", "stored"), [((), "PROBLEM-1"), ((2,), "PROBLEM-2")], ids=["empty", "new"]
)
@pytest.mark.usefixtures("old_code", "no_review")
async def test_the_repair_of_a_report_does_not_lose_its_problems(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    second: tuple[int, ...], stored: str,
) -> None:  # fmt: skip
    turns: list[str] = []

    async def script(t: Turn) -> EngineTurn:
        turns.append("")
        if len(turns) == 1:
            return await says(outside(1), tests=[])(t)  # refused: no proof test
        return answer(t.proof, outside_problems=[outside(n) for n in second])

    engine.scripts[W1] = script
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert len(turns) == 2 and "coded" in await kinds(meridian_store, run.id)
    assert await coder_rows(meridian_store, run) == [(stored, "open")]


@pytest.mark.usefixtures("old_code")
async def test_start_again_gives_the_re_review_no_problem_outside_the_task(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    async def review(ask: Any) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        old = {"severity": "pre_existing", "path": OLD, "line": 1, "quote": ask.line(OLD, 1),
               "scenario": "s", "why": "w", "proof": None}  # fmt: skip
        return {"spec": [], "findings": [old]}

    async def script(t: Turn) -> EngineTurn:
        if len(engine.of(W1)) > 1:
            return answer(t.proof, outside_problems=[])  # Start again: nothing more to commit
        return await says()(t)

    async def broken(loop: ReviewLoop) -> bool:
        raise RuntimeError("the gate broke")

    engine.scripts[W1] = script
    engine.reviews[W1] = review
    with monkeypatch.context() as m:
        m.setattr(ReviewLoop, "_gate", broken)
        dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed" and run.reviewed_sha is not None
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
    assert [a.kind for a in engine.asks if a.wo == W1] == ["review"]


@pytest.mark.usefixtures("old_code", "no_review")
async def test_a_malformed_problem_does_not_stop_the_run_or_lose_the_good_one(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.scripts[W1] = says(outside(2) | {"line": "12-14"}, outside(1))
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    [session] = engine.of(W1)
    assert len(session.prompts) == 1 and "coded" in await kinds(meridian_store, run.id)
    assert await coder_rows(meridian_store, run) == [("PROBLEM-1", "open")]


@pytest.mark.usefixtures("old_code")
async def test_the_agent_and_the_reviewer_can_report_the_same_problem(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    async def review(ask: Any) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        same = {"severity": "pre_existing", "path": OLD, "line": 1, "quote": ask.line(OLD, 1),
                "scenario": "Other words.", "why": "w", "proof": None}  # fmt: skip
        return {"spec": [], "findings": [same]}

    engine.scripts[W1] = says(outside(1))
    engine.reviews[W1] = review
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    found = await meridian_store.findings(run.id)
    assert [(f.source, f.quote, f.state) for f in found] == [
        ("coder", "total = 1", "open"), ("reviewer", "    total = 1", "open"),
    ]  # fmt: skip
    assert len({problem_key(run.repo_id, f) for f in found}) == 1


@pytest.mark.usefixtures("old_code", "no_review")
async def test_the_quote_corrects_a_wrong_line_number_of_the_agent(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    async def script(t: Turn) -> EngineTurn:
        commit(t.cwd)
        mine = (t.cwd / "tests/test_it.py").read_text().strip()
        own = outside(9, path="tests/test_it.py", quote=mine, problem="OWN")
        return answer(t.proof, outside_problems=[outside(8, line=9), own])

    engine.scripts[W1] = script
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    kept, own = await meridian_store.findings(run.id)
    assert (kept.scenario, kept.line, kept.state) == ("PROBLEM-8", 8, "open")
    # the line that the run wrote is known by its real number
    assert own.detail["dropped"] == "the change of the run added tests/test_it.py:1"


@pytest.mark.usefixtures("old_code", "no_review")
async def test_start_again_keeps_the_limit_and_the_known_problems_of_the_run(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.scripts[W1] = says(outside(1), outside(2), outside(99))
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    reviewer = NewFinding("reviewer", "pre_existing", "Same.", path=OLD, line=5, quote="total = 5")
    await meridian_store.add_findings(run.id, [reviewer], round=0, sha=None, actor="r")
    engine.scripts[W1] = says(outside(1), outside(5), outside(3), outside(4))
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (await kinds(meridian_store, run.id)).count("coded") == 2
    assert (await coder_rows(meridian_store, run))[3:] == [
        ("PROBLEM-3", "open"), ("PROBLEM-1", "dropped"), ("PROBLEM-5", "dropped"),
        ("PROBLEM-4", "dropped"),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("press", "state"),
    [("dropped", "dropped"), ("ticket", "dropped"), ("pending", "open"), ("failed", "open")],
)
@pytest.mark.usefixtures("old_code", "no_review")
async def test_a_problem_that_the_owner_decided_on_another_run_does_not_come_back(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    press: Any, state: str,
) -> None:  # fmt: skip
    async def script(t: Turn) -> EngineTurn:
        run = await run_of(meridian_store, ready.tdd, W1)
        other = await run_of(meridian_store, ready.tdd, W3)
        new = NewFinding("reviewer", "pre_existing", "Same.", path=OLD, line=7, quote=" total = 1")
        [f] = await meridian_store.add_findings(other.id, [new], round=0, sha=None, actor="r")
        row = ProblemRow(
            problem_key(run.repo_id, new), run.repo_id, OLD, "total = 1", other.id, f.id, press, "o"
        )
        await meridian_store.write_problem(row, None)
        return await says(outside(1))(t)

    engine.scripts[W1] = script
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert await coder_rows(meridian_store, run) == [("PROBLEM-1", state)]


@pytest.mark.usefixtures("old_code")
async def test_a_design_gap_also_keeps_its_problems(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.scripts[W1] = says(outside(1), status="design_gap", tests=[], gap=GAP)
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "stopped"
    assert await coder_rows(meridian_store, run) == [("PROBLEM-1", "open")]
    assert run.report is not None and "outside_problems" not in run.report


@pytest.mark.usefixtures("old_code", "no_review")
async def test_a_refused_report_keeps_no_problem(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.scripts[W1] = says(outside(1), tests=[])
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed" and await coder_rows(meridian_store, run) == []
    assert run.report is not None and "outside_problems" not in run.report


async def test_the_test_agent_also_reports_problems(world: World) -> None:
    async def script(t: Turn) -> EngineTurn:
        commit(t.cwd, TEST)
        first = (t.cwd / "src/price.py").read_text().splitlines()[0]
        return report(outside_problems=[outside(1, path="src/price.py", quote=first), outside(2)])

    run = await world.start(script)
    assert await world.coded() == 1
    assert await coder_rows(world.store, run) == [("PROBLEM-1", "open"), ("PROBLEM-2", "dropped")]
    assert run.report is not None and "outside_problems" not in run.report
    assert run.report["breaks"]


@pytest.mark.usefixtures("old_code", "no_review")
async def test_an_error_while_the_problems_are_stored_does_not_stop_the_run(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    async def broken(*_: object) -> str:
        raise RuntimeError("no diff")

    monkeypatch.setattr(Workspaces, "diff0", broken)
    engine.scripts[W1] = says(outside(1))
    with caplog.at_level(logging.WARNING, logger="meridian.application.development.coding"):
        await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert "coded" in await kinds(meridian_store, run.id)
    assert await coder_rows(meridian_store, run) == []
    assert "no diff" in caplog.text


@pytest.mark.usefixtures("old_code")
async def test_the_first_review_knows_the_problems_and_each_new_one_is_counted_once(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, measured: MetricRecorder,
) -> None:  # fmt: skip
    result = (
        '{"results": [{"check_id": "r", "path": "README.md", "start": {"line": 1},'
        ' "extra": {"message": "m"}}], "errors": []}'
    )
    tool(tools(), "semgrep", f"printf '{result}'\n")

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return await good(t)
        with (t.cwd / "README.md").open("a") as readme:  # line 1 stays: the base has the result
            readme.write("more\n")
        git(t.cwd, "commit", "-q", "-am", "readme")
        return await says(outside(1), outside(2), outside(99))(t)

    async def review(ask: Any) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        old = {"severity": "pre_existing", "path": OLD, "scenario": "s", "why": "w", "proof": None}
        return {"spec": [], "findings": [
            old | {"line": 3, "quote": ask.line(OLD, 3)}, old | {"line": 4, "quote": "no"},
            old | {"line": 5, "quote": ask.line(OLD, 5), "severity": "nit"},
        ]}  # fmt: skip

    engine.scripts[W1] = script
    engine.reviews[W1] = review
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open"
    [first] = [a for a in engine.asks if a.wo == W1 and a.kind == "review"]
    known = found_in(part_of(first.prompt, "The findings that are known already"))
    assert [(f["source"], f["scenario"]) for f in known] == [
        ("coder", "PROBLEM-1"), ("coder", "PROBLEM-2"),
    ]  # fmt: skip
    assert "PROBLEM-99" not in first.prompt
    points: list[Any] = list(measured.metrics()[0]["meridian.outside_problems"].data.data_points)
    assert {
        (p.attributes["meridian.source"], p.attributes["meridian.result"]): p.value for p in points
    } == {("coder", "reported"): 2, ("reviewer", "reported"): 1, ("gate", "reported"): 1}
