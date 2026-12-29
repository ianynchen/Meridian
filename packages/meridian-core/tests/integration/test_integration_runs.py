"""An integration run through the real service, store and clone, with a scripted engine
(MERIDIAN-158): the system tests come from an agent that did not write the code."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID

import pytest
from test_development_service import (  # noqa: F401
    Ask,
    FakeEngine,
    Make,
    Script,
    Turn,
    answer,
    brief_of,
    commit,
    engine,
    gate_tools,
    git,
    host,
    kinds,
    make,
    one_repo,
    remotes,
    reviewed_prs,
    run_of,
    tickets_done,
    tools,
)
from test_integration_plan_checks import (  # noqa: F401
    IWO,
    SYS,
    W1B,
    Integration,
    design,
    reviewed_all,
)
from test_low_level_state import edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_ticket_service import Hub, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import (
    integration_test_prompt,
    integration_test_system,
)
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.development.ports import (
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    IntegrationRecord,
    NewFinding,
)
from meridian.application.development.report import TESTER_SCHEMA
from meridian.application.development.service import DevelopmentService
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService

TEST = "tests/test_it.py"
PRICE = "src/price.py"
BREAK = {"scenario": SYS, "path": PRICE, "old": "return 2", "new": "return 3", "why": "Too much."}
GAP = {"missing": "The fee.", "touches": SYS, "question": "Is the fee kept?"}


async def no_review(ask: Ask) -> None:
    """The run fails after its session, so the owner can press "Start again"."""
    raise RuntimeError("no reviewer")


@dataclass
class World:
    dev: DevelopmentService
    store: MeridianStore
    engine: FakeEngine
    tdd: UUID
    tmp_path: Path

    async def start(self, script: Script) -> DevRunRow:
        self.engine.scripts[IWO] = script
        await self.dev.start_wave(self.tdd, 3, operator())
        return await self.end()

    async def again(self, script: Script) -> DevRunRow:
        self.engine.scripts[IWO] = script
        await self.dev.start_again((await self.run()).id, operator())
        return await self.end()

    async def end(self) -> DevRunRow:
        await self.dev.wait_idle()
        return await self.run()

    async def run(self) -> DevRunRow:
        return await run_of(self.store, self.tdd, IWO)

    async def coded(self) -> int:
        return (await kinds(self.store, (await self.run()).id)).count("coded")

    async def finding(self, source: str, text: str, path: str | None = None) -> UUID:
        run = await self.run()
        new = NewFinding(source, "important", text, path=path)
        [row] = await self.store.add_findings(run.id, [new], round=0, sha=None, actor="meridian")
        return row.id

    async def correction(self, path: str) -> None:
        """A commit of the correction agent that Meridian checked."""
        run, clone = await self.run(), self.engine.of(IWO)[0].workspace.cwd
        assert run.integration is not None
        write(clone, path, "FEE = 1\n")
        moved = replace(run.integration, head=git(clone, "rev-parse", "HEAD"))
        assert await self.store.change_run(run.id, run.state, run.state, None, integration=moved)

    @property
    def sessions(self) -> int:
        return len(self.engine.of(IWO))

    @property
    def prompts(self) -> list[str]:
        return self.engine.of(IWO)[-1].prompts


@pytest.fixture
async def world(
    make: Make, queued: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    tickets: TicketService, hub: Hub, systems: SystemsService, remotes: Path,  # noqa: F811
    tmp_path: Path,
) -> World:  # fmt: skip
    """The integration work order is next: each component is built and merged by hand."""
    write(remotes / "api.git", PRICE, "def price():\n    return 2\n")
    api = await one_repo(meridian_store)
    await press(tickets, queued.tdd)
    await systems.confirm_check(api.id, "make check", False)
    await tickets_done(tickets, hub, queued.tdd, W1, W1B, W2, W3)
    engine.reviews[IWO] = no_review
    return World(make(), meridian_store, engine, queued.tdd, tmp_path)


def write(clone: Path, path: str, text: str) -> None:
    file = clone / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    git(clone, "add", path)
    git(clone, "commit", "-q", "-m", f"change {path}")


def report(command: str = "true", **over: object) -> EngineTurn:
    test = {"scenario": SYS, "path": TEST, "name": "test_it", "command": command,
            "services": "none"}  # fmt: skip
    return answer([], **({"tests": [test], "breaks": [BREAK]} | over))  # type: ignore[arg-type]


def writes(*paths: str, turn: Callable[[], EngineTurn] = report) -> Script:
    async def script(t: Turn) -> EngineTurn:
        for path in paths:
            commit(t.cwd, path)
        return turn()

    return script


def record(run: DevRunRow, *protected: str) -> IntegrationRecord:
    """The record after a checked session: the head and the plan revision of the run now."""
    assert run.head_sha is not None
    return IntegrationRecord(protected, run.plan_revision_id, run.head_sha)


async def never(t: Turn) -> EngineTurn:
    raise AssertionError("no session has work")


def stops() -> EngineTurn:
    return report(status="design_gap", tests=[], breaks=[], gap=GAP)


async def answered(world: World, service: AuthoringService, text: str) -> None:  # noqa: F811
    run = await world.run()
    assert run.state == "stopped" and run.gap_thread_id is not None
    await service.reply(run.gap_thread_id, text, operator())
    await service.accept_item(run.gap_thread_id, operator())


async def test_the_test_agent_writes_the_tests_and_its_files_are_protected(world: World) -> None:
    run = await world.start(writes(TEST, "tests/compose.yml", "package.json"))
    assert await world.coded() == 1 and run.error is not None and "no reviewer" in run.error
    assert run.integration == record(run, "tests/compose.yml", TEST)
    assert run.report is not None
    assert (run.report["breaks"], run.report["tests"][0]["services"]) == ([BREAK], "none")

    [opened] = world.engine.opened
    assert opened["system_prompt"] == integration_test_system()
    assert opened["output_schema"] is TESTER_SCHEMA
    assert opened["session_id"] == run.session_id
    folder = world.tmp_path / "work" / "runs" / str(run.id)
    assert world.prompts == [
        integration_test_prompt(
            "api", run.branch, "main", str(folder / "brief.md"), str(folder / "report.md")
        )
    ]


async def test_a_red_system_test_is_a_good_result(world: World) -> None:
    run = await world.start(writes(TEST, turn=lambda: report("false")))
    assert (await world.coded(), len(world.prompts)) == (1, 1)
    assert run.integration == record(run, TEST)


async def test_a_change_of_the_product_and_a_wrong_break_go_back(world: World) -> None:
    async def script(t: Turn) -> EngineTurn:
        if t.n == 1:
            commit(t.cwd, TEST)
            git(t.cwd, "mv", PRICE, "tests/price.py")
            git(t.cwd, "commit", "-q", "-m", "move")
            return report()
        if t.n == 2:
            git(t.cwd, "revert", "--no-edit", "HEAD")
            return report(breaks=[BREAK | {"old": "return 9"}])
        return report()

    run = await world.start(script)
    assert f"not for tests: {PRICE}." in world.prompts[1]
    assert f"`old` is 0 times in {PRICE}" in world.prompts[2]
    assert len(world.prompts) == 3
    assert run.integration == record(run, TEST)


async def test_a_stop_of_the_test_agent_with_a_change_of_the_product_goes_back(
    world: World,
) -> None:
    run = await world.start(writes("src/fee.py", turn=stops))
    assert (run.state, run.integration) == ("failed", None)
    assert "not for tests: src/fee.py." in world.prompts[1]
    assert "break" not in world.prompts[1]


async def test_a_failed_session_leaves_no_record_and_the_next_one_answers_for_its_commits(
    world: World,
) -> None:
    run = await world.start(writes("tests/helper.py", "src/fee.py", turn=lambda: report(tests=[])))
    assert (run.state, run.integration, await world.coded()) == ("failed", None, 0)

    async def script(t: Turn) -> EngineTurn:
        if t.n == 1:
            commit(t.cwd, TEST)
        else:
            git(t.cwd, "rm", "-q", "src/fee.py")
            git(t.cwd, "commit", "-q", "-m", "undo")
        return report()

    run = await world.again(script)
    assert "not for tests: src/fee.py." in world.prompts[1]
    assert (world.sessions, len(world.prompts)) == (2, 2)
    assert run.integration == record(run, "tests/helper.py", TEST)


async def test_start_again_with_no_work_opens_no_session(world: World) -> None:
    first = await world.start(writes(TEST))
    run = await world.again(never)
    assert (world.sessions, await world.coded()) == (1, 2)
    assert (run.report, run.integration) == (first.report, first.integration)


async def test_start_again_gives_the_test_agent_only_its_own_findings(world: World) -> None:
    first = await world.start(writes(TEST))
    await world.correction("src/fee.py")
    await world.finding(SCENARIO_TEST, "The price is wrong.", TEST)
    await world.again(never)
    assert world.sessions == 1

    weak = await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)
    run = await world.again(writes("tests/test_more.py"))
    assert (world.sessions, len(world.prompts)) == (2, 1)  # the correction is not its work
    brief = brief_of(world.tmp_path, run)
    assert "The test proves nothing." in brief and "The price is wrong." not in brief
    assert run.integration == record(run, TEST, "tests/test_more.py")

    # a session that fails takes neither the accepted report nor the protected files away
    run = await world.again(writes(turn=lambda: report(tests=[])))
    assert (world.sessions, run.state) == (3, "failed")
    assert run.report == first.report and run.integration is not None
    await world.store.set_finding(weak, "fixed")
    await world.again(never)
    assert await world.coded() == 4


async def test_the_next_session_answers_for_the_commits_of_a_failed_one(world: World) -> None:
    first = await world.start(writes(TEST))
    await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)
    bad = writes("tests/helper.py", "src/fee.py", turn=lambda: report(tests=[]))
    run = await world.again(bad)
    assert (run.state, run.integration) == ("failed", first.integration)

    async def script(t: Turn) -> EngineTurn:
        if t.n > 1:
            git(t.cwd, "rm", "-q", "src/fee.py")
            git(t.cwd, "commit", "-q", "-m", "undo")
        return report()

    run = await world.again(script)
    assert "not for tests: src/fee.py." in world.prompts[1]
    assert run.integration == record(run, TEST, "tests/helper.py")


async def test_a_new_plan_revision_opens_a_session(
    world: World,
    queued: Integration,  # noqa: F811
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
) -> None:
    first = await world.start(writes(TEST))
    await edit(service, world.store, queued.plan, "system-scenarios", 0, expected="Two orders.")
    await reviewed_all(service, queued.plan)
    await ratify(service, world.store, queued.plan)
    await queue.build(queued.tdd, operator())
    run = await world.again(writes())
    assert run.plan_revision_id != first.plan_revision_id
    assert (world.sessions, await world.coded()) == (2, 2)
    assert "Two orders." in brief_of(world.tmp_path, run)
    assert run.integration == record(run, TEST)
    await world.again(never)
    assert world.sessions == 2


async def test_a_missing_service_keeps_the_accepted_report_and_protects_the_new_test(
    world: World,
) -> None:
    first = await world.start(writes(TEST))
    await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)
    needs = {"scenario": SYS, "service": "PostgreSQL"}
    run = await world.again(
        writes("tests/test_more.py",
               turn=lambda: report(status="needs_services", tests=[], breaks=[], needs=needs))
    )  # fmt: skip
    assert run.state == "failed" and run.error is not None
    assert run.error.startswith(f"{SYS} needs PostgreSQL.")
    assert run.report == first.report
    assert run.integration == record(run, TEST, "tests/test_more.py")


async def test_a_question_that_cannot_be_raised_keeps_the_record(
    world: World,
    service: AuthoringService,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await world.start(writes(TEST))
    await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)

    async def down(*args: object, **kw: object) -> None:
        raise RuntimeError("the store is down")

    monkeypatch.setattr(service, "raise_items", down)
    run = await world.again(writes("tests/late.py", turn=stops))
    assert (run.state, run.report) == ("failed", first.report)
    assert run.error == "Meridian cannot raise the design gap: the store is down"
    assert run.integration == record(run, TEST, "tests/late.py")


async def test_an_answer_of_the_owner_opens_one_session(
    world: World,
    service: AuthoringService,  # noqa: F811
) -> None:
    run = await world.start(writes("tests/helper.py", turn=stops))
    assert run.integration is None  # no accepted report
    await answered(world, service, "Yes, it is kept.")
    run = await world.again(writes(TEST))
    assert "Answer: Yes, it is kept." in brief_of(world.tmp_path, run)
    assert run.integration == record(run, "tests/helper.py", TEST)

    weak = await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)
    run = await world.again(writes("tests/late.py", turn=stops))
    assert run.report is not None and run.report["status"] == "done"
    assert run.integration == record(run, "tests/helper.py", TEST, "tests/late.py")
    await world.store.set_finding(weak, "fixed")
    await answered(world, service, "Only for one order.")
    run = await world.again(writes())
    assert world.sessions == 4
    assert "Answer: Only for one order." in brief_of(world.tmp_path, run)

    await world.again(never)  # the test agent read each answer
    assert world.sessions == 4
