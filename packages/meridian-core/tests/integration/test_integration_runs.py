"""An integration run through the real service, store and clone, with a scripted engine
(MERIDIAN-158): the system tests come from an agent that did not write the code."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_development_service import (  # noqa: F401
    RUNS_PROOF,
    Ask,
    FakeEngine,
    Host,
    LocalDocker,
    Make,
    Script,
    Tools,
    Turn,
    answer,
    brief_of,
    commit,
    docker,
    engine,
    found_in,
    gate_tools,
    git,
    host,
    kinds,
    make,
    milestones,
    one_repo,
    remotes,
    reviewed_prs,
    run_of,
    tickets_done,
    tool,
    tools,
)
from test_integration_plan_checks import (  # noqa: F401
    IWO,
    SYS,
    W1B,
    Integration,
    add,
    design,
    latest,
    reviewed_all,
)
from test_low_level_state import edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_ticket_service import Hub, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import (
    code_system,
    integration_test_prompt,
    integration_test_system,
)
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.development.loop import LoopOutcome, ReviewLoop
from meridian.application.development.ports import (
    CAP,
    SCENARIO_BREAK,
    SCENARIO_TEST,
    DevRunRow,
    IntegrationRecord,
    NewFinding,
)
from meridian.application.development.report import INTEGRATION_FIX_SCHEMA, TESTER_SCHEMA
from meridian.application.development.service import DevelopmentService
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService

TEST = "tests/test_it.py"
PRICE = "src/price.py"
BREAK = {"scenario": SYS, "path": PRICE, "old": "return 2", "new": "return 3", "why": "Too much."}
GAP = {"missing": "The fee.", "touches": SYS, "question": "Is the fee kept?"}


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
    def clone(self) -> Path:
        return self.engine.of(IWO)[0].workspace.cwd

    @property
    def agents(self) -> list[str]:
        """The agent of each session: the first one of the run, the test agent or the correction
        agent."""
        return [
            "first" if kw["output_schema"] is TESTER_SCHEMA
            else "tester" if kw["system_prompt"] == integration_test_system()
            else "corrector"
            for kw in self.engine.opened
        ]  # fmt: skip

    async def sources(self) -> dict[str, list[str]]:
        """The states of the findings of each source."""
        found: dict[str, list[str]] = {}
        for f in await self.store.findings((await self.run()).id):
            found.setdefault(f.source, []).append(f.state)
        return found

    @property
    def sessions(self) -> int:
        return len(self.engine.of(IWO))

    @property
    def prompts(self) -> list[str]:
        return self.engine.of(IWO)[-1].prompts


@pytest.fixture
async def full(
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
    return World(make(), meridian_store, engine, queued.tdd, tmp_path)


@pytest.fixture
def world(full: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """The run fails after its session, so the owner can press "Start again"."""

    async def no_review(loop: ReviewLoop) -> LoopOutcome:
        return LoopOutcome("failed", "no reviewer", "review")

    monkeypatch.setattr(ReviewLoop, "drive", no_review)
    return full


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


async def test_the_next_session_starts_without_the_commits_of_a_failed_one(world: World) -> None:
    first = await world.start(writes(TEST))
    await world.finding(SCENARIO_BREAK, "The test proves nothing.", TEST)
    bad = writes("tests/helper.py", "src/fee.py", turn=lambda: report(tests=[]))
    run = await world.again(bad)
    assert (run.state, run.integration) == ("failed", first.integration)
    assert run.head_sha != first.head_sha

    async def script(t: Turn) -> EngineTurn:
        assert git(t.cwd, "rev-parse", "HEAD") == first.head_sha
        return report()

    run = await world.again(script)
    assert len(world.prompts) == 1
    assert run.integration == record(run, TEST) and run.head_sha == first.head_sha


async def test_a_hard_stop_during_a_break_leaves_a_clean_clone(world: World) -> None:
    first = await world.start(writes(TEST))
    # what the stop leaves: the broken file, and the note of the head for the repair
    clone = world.clone
    (clone / PRICE).write_text("def price():\n    return 3\n")
    assert first.head_sha is not None
    (clone.parent / ".meridian-old-code").write_text(first.head_sha)
    run = await world.again(never)
    assert (world.sessions, git(clone, "status", "--porcelain")) == (1, "")
    assert run.head_sha == first.head_sha == git(clone, "rev-parse", "HEAD")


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


# -- the loop before the pull request

#: A change that each test of `prices` finds.
RENAMED = BREAK | {"old": "def price", "new": "def cost"}


def prices(amount: int) -> str:
    """The command of a test that wants this price."""
    wanted = f"grep -q 'def price' {PRICE} && grep -q 'return {amount}' {PRICE}"
    return f'sh -c "{wanted} || {{ echo wrong price; exit 1; }}"'


def first(amount: int, **over: object) -> Script:
    """The first session: one test, which wants this price."""
    return writes(TEST, turn=lambda: report(prices(amount), **({"breaks": [RENAMED]} | over)))


def answers(t: Turn, action: str = "fixed", sha: str = "", **over: object) -> EngineTurn:
    said = "" if action == "fixed" else f"{action}: the fee is kept"
    rows = [
        {"id": f["id"], "action": action, "commit": sha[:7], "evidence": said}
        for f in found_in(t.prompt)
    ]
    out: dict[str, object] = {"answers": rows, "tests": [], "proof": [], "breaks": []}
    return EngineTurn(True, out | over, None, {"input_tokens": 10})


def costs(t: Turn, amount: int) -> str:
    """The product gives this price from now on, in a new commit."""
    write(t.cwd, PRICE, f"# {uuid4()}\ndef price():\n    return {amount}\n")
    return git(t.cwd, "rev-parse", "HEAD")


async def corrects(t: Turn) -> EngineTurn:
    return answers(t, sha=costs(t, 5))


def turns(*scripts: Script) -> Script:
    """Each session of the run has its own script, in this order."""

    async def script(t: Turn) -> EngineTurn:
        return await scripts[t.engine.sessions.index(t.session)](t)

    return script


def about(ask: Ask, path: str, why: str) -> dict[str, object]:
    return {"severity": "important", "path": path, "line": 1, "quote": ask.line(path),
            "scenario": why, "why": "wrong", "proof": None}  # fmt: skip


async def test_green_tests_go_to_the_review_the_gate_and_the_pull_request(
    full: World,
    host: Host,  # noqa: F811
) -> None:
    counted = f"sh -c \"echo x >> ../calls; grep -q 'return 2' {PRICE}\""
    run = await full.start(writes(TEST, turn=lambda: report(counted)))
    assert (run.state, full.agents, await full.sources()) == ("pr_open", ["first"], {})
    steps = await milestones(full.store, run.id)
    assert steps[-4:] == ["review", "gate", "push", "pr_opened"]
    # the head and the break: the gate is at the same head, so it runs nothing again
    assert (full.clone.parent / "calls").read_text() == "x\nx\n"
    assert "System scenarios: 1 of 1 tests pass. The tests found 1 of 1" in host.body(IWO)
    [review] = [a for a in full.engine.asks if a.kind == "review"]
    part = review.prompt.split("## The breaks that Meridian tried", 1)[1]
    assert f"{SYS}, in `{PRICE}`. Why: Too much." in part and "return 3" in part
    checks = [a for a in full.engine.asks if a.kind == "check"]
    assert checks == []  # no decisions in this service


async def test_a_red_test_gets_a_correction_from_another_agent(full: World) -> None:
    run = await full.start(turns(first(5), corrects))
    assert (run.state, run.rounds_pre, full.agents) == ("pr_open", 1, ["first", "corrector"])
    tester, corrector = full.engine.opened
    assert (corrector["system_prompt"], corrector["output_schema"]) == (
        code_system(), INTEGRATION_FIX_SCHEMA,
    )  # fmt: skip
    assert run.session_id == tester["session_id"] != corrector["session_id"]
    assert run.integration == replace(
        record(run, TEST), corrector_session=str(corrector["session_id"])
    )
    [prompt] = full.prompts
    assert f"- `{TEST}`" in prompt and "Docker: no. Local services: no. This replaces" in prompt
    assert "wrong price" in prompt and str(full.clone.parent / "brief.md") in prompt
    assert git(full.clone, "log", "--format=%s", "--", TEST) == "add a test"
    assert await full.sources() == {SCENARIO_TEST: ["fixed"]}
    happened = await kinds(full.store, run.id)
    assert happened.count("review") == 1 and happened.index("fix") < happened.index("review")


async def test_the_test_agent_repairs_a_test_that_does_not_find_its_break(full: World) -> None:
    async def better(t: Turn) -> EngineTurn:
        if t.n == 1:
            commit(t.cwd, "tests/more.py")
            commit(t.cwd, "src/fee.py")
            return answers(t, breaks=[RENAMED | {"old": "return 9"}])
        git(t.cwd, "rm", "-q", "src/fee.py")
        git(t.cwd, "commit", "-q", "-m", "undo")
        return answers_again(t, breaks=[RENAMED])

    def answers_again(t: Turn, **over: object) -> EngineTurn:
        return answers(replace(t, prompt=t.session.prompts[0]), **over)  # type: ignore[arg-type]

    weak = f"grep -q 'def price' {PRICE}"
    run = await full.start(turns(writes(TEST, turn=lambda: report(weak)), better))
    assert (run.state, run.rounds_pre, full.agents) == ("pr_open", 1, ["first", "tester"])
    assert "passes also with this change" in full.prompts[0]
    assert "not for tests: src/fee.py." in full.prompts[1]
    assert f"`old` is 0 times in {PRICE}" in full.prompts[1]
    ids = {kw["session_id"] for kw in full.engine.opened}
    assert ids == {run.session_id}  # its own session goes on, and there is no other one
    assert run.integration == record(run, TEST, "tests/more.py")
    assert run.report is not None and run.report["breaks"] == [RENAMED]
    assert await full.sources() == {SCENARIO_BREAK: ["fixed"]}


async def test_a_better_test_that_is_red_goes_to_the_correction_agent(full: World) -> None:
    async def better(t: Turn) -> EngineTurn:
        changed = report(prices(5)).structured_output
        assert changed is not None
        return answers(t, proof=changed["tests"], breaks=[RENAMED])

    weak = f"grep -q 'def price' {PRICE}"

    async def later(t: Turn) -> EngineTurn:
        assert (await full.sources())[SCENARIO_BREAK] == ["open"]  # it waits for a green test
        return await corrects(t)

    run = await full.start(turns(writes(TEST, turn=lambda: report(weak)), better, later))
    assert (run.state, run.rounds_pre) == ("pr_open", 2)
    assert full.agents == ["first", "tester", "corrector"]
    assert [f["source"] for f in found_in(full.prompts[0])] == [SCENARIO_TEST]
    assert await full.sources() == {SCENARIO_BREAK: ["fixed"], SCENARIO_TEST: ["fixed"]}


async def test_the_test_agent_goes_first_when_both_have_findings(full: World) -> None:
    async def two(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        return {"spec": [], "findings": [about(ask, PRICE, "a slow price"),
                                         about(ask, TEST, "a mock")]}  # fmt: skip

    async def test_too(t: Turn) -> EngineTurn:
        return answers(t, sha=commit(t.cwd, TEST))

    full.engine.reviews[IWO] = two
    run = await full.start(turns(first(2), test_too, lambda t: slow(t)))

    assert (run.state, run.rounds_pre) == ("pr_open", 2)
    assert full.agents == ["first", "tester", "corrector"]
    of = [[f["scenario"] for f in found_in(s.prompts[0])] for s in full.engine.of(IWO)[1:]]
    assert of == [["a mock"], ["a slow price"]]


async def slow(t: Turn) -> EngineTurn:
    return answers(t, sha=costs(t, 2))


async def test_a_correction_that_changes_a_protected_file_is_put_back(
    full: World,
    host: Host,  # noqa: F811
) -> None:
    async def cheats(t: Turn) -> EngineTurn:
        costs(t, 5)
        return answers(replace(t, prompt=t.session.prompts[0]), sha=commit(t.cwd, TEST))

    run = await full.start(turns(first(5), cheats))
    assert (run.state, run.error) == (
        "failed", f"The correction agent changed the protected file {TEST}",
    )  # fmt: skip
    assert f"You changed the protected file {TEST}." in full.prompts[1]
    head = git(full.clone, "rev-parse", "HEAD")
    assert run.integration is not None and head == run.integration.head == run.head_sha
    assert git(full.clone, "log", "--format=%s", "-1") == "add a test"
    assert host.opened == []


async def test_the_correction_agent_cannot_change_the_command_of_a_test(full: World) -> None:
    async def cheats(t: Turn) -> EngineTurn:
        if t.n > 1:
            return await corrects(replace(t, prompt=t.session.prompts[0]))
        easy = report("true").structured_output
        assert easy is not None
        return answers(t, proof=easy["tests"])

    run = await full.start(turns(first(5), cheats))
    assert "`proof` and `breaks` must be empty" in full.prompts[1]
    assert run.state == "pr_open" and run.report is not None
    assert run.report["tests"][0]["command"] == prices(5)


async def test_the_correction_agent_gives_a_finding_to_the_test_agent_one_time(
    full: World,
) -> None:
    async def gives(t: Turn) -> EngineTurn:
        return answers(t, "other_agent")

    async def takes(t: Turn) -> EngineTurn:
        if t.n == 1:
            return answers(t, "other_agent")
        right = report(prices(2)).structured_output
        assert right is not None
        return answers(replace(t, prompt=t.session.prompts[0]), proof=right["tests"])

    run = await full.start(turns(first(5), gives, takes))
    assert (run.state, full.agents) == ("pr_open", ["first", "corrector", "tester"])
    assert run.rounds_pre == 1  # a round that only gives a finding away does not count
    [found] = found_in(full.prompts[0])
    assert found["handed_over"] == "other_agent: the fee is kept"
    assert "was given already" in full.prompts[1]
    assert await full.sources() == {SCENARIO_TEST: ["fixed"]}


async def test_the_test_agent_gives_a_finding_to_the_correction_agent_one_time(
    full: World,
) -> None:
    async def one(ask: Ask) -> dict[str, object] | None:
        found = {"spec": [], "findings": [about(ask, TEST, "the price is slow")]}
        return found if ask.kind == "review" else None

    async def gives(t: Turn) -> EngineTurn:
        return answers(t, "other_agent")

    async def takes(t: Turn) -> EngineTurn:
        if t.n == 1:
            return answers(t, "other_agent")
        return await slow(replace(t, prompt=t.session.prompts[0]))

    full.engine.reviews[IWO] = one
    run = await full.start(turns(first(2), gives, takes))
    assert (run.state, full.agents) == ("pr_open", ["first", "tester", "corrector"])
    assert run.rounds_pre == 1
    assert found_in(full.prompts[0])[0]["handed_over"] == "other_agent: the fee is kept"
    assert "was given already" in full.prompts[1]


#: A test with a fault of its own: it reads a file that is not there.
LOST = "sh -c 'test -f tests/no.json || { echo no such file; exit 1; }'"


async def hands_over(t: Turn) -> EngineTurn:
    return answers(t, "other_agent")


async def repairs(t: Turn) -> EngineTurn:
    """The test reads the right file now, and wants the right price."""
    right = report(prices(5)).structured_output
    assert right is not None
    return answers(t, proof=right["tests"])


async def test_a_repaired_test_that_shows_a_defect_goes_back_to_the_correction_agent(
    full: World,
) -> None:
    async def then(t: Turn) -> EngineTurn:
        if t.n == 1:  # it was given one time already
            return answers(t, "other_agent")
        return await corrects(replace(t, prompt=t.session.prompts[0]))

    wrong = writes(TEST, turn=lambda: report(LOST, breaks=[RENAMED]))
    run = await full.start(turns(wrong, hands_over, repairs, then))
    assert full.agents == ["first", "corrector", "tester", "corrector"]
    assert (run.state, run.rounds_pre, run.reviewed_sha) == ("pr_open", 2, run.head_sha)
    assert "was given already" in full.prompts[1]
    assert await full.sources() == {SCENARIO_TEST: ["fixed"]}


async def test_a_check_that_shows_another_fault_goes_back_to_the_correction_agent(
    full: World,
    tools: Tools,  # noqa: F811
) -> None:
    check = (
        f"[ ! -f {TEST} ] || [ -f tests/clean.py ] || {{ echo a lint fault; exit 1; }}\n"
        f"[ ! -f {TEST} ] || [ -f src/clean.py ] || {{ echo a type fault; exit 1; }}\n"
    )
    tool(tools(), "srt", f'case "$5" in *"make check"*)\n{check};; esac\n{RUNS_PROOF}exit 0\n')

    def adds(path: str) -> Script:
        async def script(t: Turn) -> EngineTurn:
            return answers(t, sha=commit(t.cwd, path))

        return script

    script = turns(first(2), hands_over, adds("tests/clean.py"), adds("src/clean.py"))
    run = await full.start(script)
    assert full.agents == ["first", "corrector", "tester", "corrector"]
    assert (run.state, await full.sources()) == ("pr_open", {"gate:check": ["fixed"]})


@pytest.mark.parametrize("red", [False, True])
async def test_a_break_that_is_not_valid_any_more_goes_back_to_the_test_agent(
    full: World, red: bool
) -> None:
    """`red`: the test is red after the hand-over, so the break waits while the product changes."""

    async def gives(t: Turn) -> EngineTurn:
        stronger = report(prices(5)).structured_output
        assert stronger is not None
        return answers(t, "other_agent", proof=stronger["tests"] if red else [])

    async def new_break(t: Turn) -> EngineTurn:
        assert "is not valid any more" in found_in(t.prompt)[0]["scenario"]
        return answers(t, breaks=[RENAMED])

    weak = writes(TEST, turn=lambda: report(f"grep -q 'def price' {PRICE}"))
    run = await full.start(turns(weak, gives, corrects, new_break))
    assert full.agents == ["first", "tester", "corrector", "tester"]
    assert run.state == "pr_open", run.error


async def test_a_test_repaired_after_a_stop_of_meridian_is_a_repaired_test(
    full: World,
    make: Make,  # noqa: F811
) -> None:
    waits = asyncio.Event()

    async def hangs(t: Turn) -> EngineTurn:
        waits.set()
        await asyncio.Event().wait()
        raise AssertionError

    wrong = writes(TEST, turn=lambda: report(LOST, breaks=[RENAMED]))

    async def right(t: Turn) -> EngineTurn:
        return report(prices(5), breaks=[RENAMED])

    script = turns(wrong, hands_over, hangs, right, corrects)
    full.engine.scripts[IWO] = script
    await full.dev.start_wave(full.tdd, 3, operator())
    await asyncio.wait_for(waits.wait(), 30)
    await full.dev.aclose()
    full.dev = make()
    run = await full.again(script)
    assert full.agents == ["first", "corrector", "tester", "first", "corrector"]
    assert run.state == "pr_open", run.error


async def test_the_test_agent_repairs_a_test_that_the_owner_calls_wrong(
    full: World,
    service: AuthoringService,  # noqa: F811
) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return answers(t, "disputed")

    async def leaves(t: Turn) -> EngineTurn:
        return report(LOST, breaks=[RENAMED])

    async def honest(t: Turn) -> EngineTurn:
        turn = answers(replace(t, prompt=t.session.prompts[0]), "other_agent")
        assert turn.structured_output is not None
        for row in turn.structured_output["answers"]:
            row["evidence"] = "tests/test_it.py:7 reads lost.txt, and no commit has it. " * 9
        return turn

    async def right(t: Turn) -> EngineTurn:
        return report(prices(2), breaks=[RENAMED])

    wrong = writes(TEST, turn=lambda: report(LOST, breaks=[RENAMED]))
    script = turns(wrong, disputes, leaves, honest, right)
    await full.start(script)
    await answered(full, service, "The test is wrong: it reads another file.")
    run = await full.again(script)
    assert run.state == "failed" and run.error is not None
    assert "Press Start again: the test agent then corrects the test." in run.error
    assert "tests/test_it.py:7 reads lost.txt" in run.error

    run = await full.again(script)
    assert full.agents == ["first", "corrector", "first", "corrector", "first"]
    brief = brief_of(full.tmp_path, run)
    assert (
        "The owner answered the dispute: The test is wrong" in brief and '"refused": true' in brief
    )
    assert run.state == "pr_open", run.error
    assert git(full.clone, "diff", "--name-only", "origin/main") == TEST


async def test_a_question_about_two_tests_gives_what_each_scenario_expects(
    full: World,
    queued: Integration,  # noqa: F811
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
) -> None:
    [old] = (await latest(full.store, queued.plan)).structured["system-scenarios"]
    more = {k: v for k, v in old.items() if k not in ("id", "block_id")}
    await add(service, full.store, queued.plan, "system-scenarios",
              more | {"name": "Read a price", "expected": "The price."})  # fmt: skip
    ids = [s["id"] for s in (await latest(full.store, queued.plan)).structured["system-scenarios"]]
    await edit(service, full.store, queued.plan, "integration-work-orders", 0, proof=ids)
    await reviewed_all(service, queued.plan)
    await ratify(service, full.store, queued.plan)
    await queue.build(queued.tdd, operator())

    def both() -> EngineTurn:
        test = {"path": TEST, "name": "test_it", "command": prices(5), "services": "none"}
        return report(
            tests=[test | {"scenario": i, "name": i} for i in ids],
            breaks=[RENAMED | {"scenario": i} for i in ids],
        )

    async def disputes(t: Turn) -> EngineTurn:
        return answers(t, "disputed")

    run = await full.start(turns(writes(TEST, turn=both), disputes))
    assert run.state == "stopped", run.error
    [asked] = [
        m for m in await service.thread_messages(full.tdd) if m.thread_id == run.gap_thread_id
    ]
    for scenario, expected in zip(ids, ("The order.", "The price."), strict=True):
        assert f"The scenario: {scenario}\nWhat it expects: {expected}" in asked.body


async def test_the_owner_decides_a_dispute_about_a_system_test_one_time(
    full: World,
    service: AuthoringService,  # noqa: F811
    host: Host,  # noqa: F811
) -> None:
    async def disputes(t: Turn) -> EngineTurn:
        return answers(t, "disputed")

    async def stays(t: Turn) -> EngineTurn:
        return report(prices(5), breaks=[RENAMED])

    async def obeys(t: Turn) -> EngineTurn:
        if t.n < 3:
            return answers(replace(t, prompt=t.session.prompts[0]),
                           "disputed" if t.n == 1 else "other_agent")  # fmt: skip
        return await corrects(replace(t, prompt=t.session.prompts[0]))

    script = turns(first(5), disputes, stays, obeys)
    run = await full.start(script)
    assert (run.state, run.rounds_pre, host.opened) == ("stopped", 0, [])
    assert run.gap_document_id == full.tdd and run.gap_thread_id is not None
    assert run.stop_reason is not None
    assert run.stop_reason.startswith("Waiting on the TDD: Which one is right")
    [asked] = [
        m for m in await service.thread_messages(full.tdd) if m.thread_id == run.gap_thread_id
    ]
    for part in (SYS, "The order.", "wrong price", "disputed: the fee is kept"):
        assert part in asked.body
    thread = await service.thread(run.gap_thread_id)
    view = await service.document_view(full.tdd)
    assert view.latest_revision is not None
    [flow] = view.latest_revision.content["structured"]["key-flows"]
    assert (thread.block_id, thread.kind, thread.state) == (flow["block_id"], "question", "open")

    await answered(full, service, "The test is right: 5.")
    run = await full.again(script)
    assert full.agents == ["first", "corrector", "first", "corrector"]
    assert "Answer: The test is right: 5." in brief_of(full.tmp_path, run)
    [found] = found_in(full.prompts[0])
    assert found["refused"] is True
    assert "The owner answered the dispute: The test is right: 5." in found["scenario"]
    assert "the owner answered the question about this system test" in full.prompts[1]
    assert "the owner answered the question about this system test" in full.prompts[2]
    assert (run.state, await full.sources()) == ("pr_open", {SCENARIO_TEST: ["fixed", "fixed"]})


async def test_each_round_from_the_third_is_a_new_session_and_the_cap_opens_a_pull_request(
    full: World,
    host: Host,  # noqa: F811
) -> None:
    async def tries(t: Turn) -> EngineTurn:
        return answers(t, sha=costs(t, 4))

    run = await full.start(turns(first(5), *[tries] * CAP))
    assert (run.state, run.rounds_pre, run.reviewed_sha) == ("pr_open", CAP, run.head_sha)
    assert full.agents == ["first", *["corrector"] * CAP]
    ids = [kw["session_id"] for kw in full.engine.opened]
    assert ids[1] == ids[2] and len(set(ids)) == CAP
    assert run.session_id == ids[0]
    assert run.integration is not None and run.integration.corrector_session == ids[-1]
    tiers = [s.workspace.profile for s in full.engine.of(IWO)]
    assert tiers == ["sonnet"] * 3 + ["opus"] * 3
    assert f"The test of {SYS} fails" in host.body(IWO)
    assert await full.sources() == {SCENARIO_TEST: ["open"]}


async def test_the_switch_goes_off_between_the_session_and_the_scenario_step(
    full: World,
    make: Make,  # noqa: F811
    docker: LocalDocker,  # noqa: F811
) -> None:
    full.dev = make(local_services=True)

    async def off(t: Turn) -> EngineTurn:
        commit(t.cwd)
        test = {"scenario": SYS, "path": TEST, "name": "test_it", "command": prices(2),
                "services": "docker"}  # fmt: skip
        for local in full.dev._services.values():
            local.on = False
        return report(tests=[test], breaks=[RENAMED])

    run = await full.start(off)
    assert (run.state, run.error) == (
        "failed",
        f"{SYS} needs Docker. Switch on 'Docker and local services in runs' on the Settings page,"
        + " then press Start again.",
    )
    assert (await full.coded(), await full.sources()) == (1, {})


@pytest.mark.parametrize(
    ("agent", "commits"), [("tester", True), ("corrector", True), ("corrector", False)]
)
async def test_a_stop_of_meridian_in_a_session_loses_its_commits(
    full: World,
    make: Make,  # noqa: F811
    agent: str,
    commits: bool,
) -> None:
    waits = asyncio.Event()

    async def hangs(t: Turn) -> EngineTurn:
        if commits:
            commit(t.cwd, "tests/late.py", "not checked")
        else:
            (t.cwd / PRICE).write_text("half")
        waits.set()
        await asyncio.Event().wait()
        raise AssertionError

    weak = f"grep -q 'def price' {PRICE}"
    start = first(5) if agent == "corrector" else writes(TEST, turn=lambda: report(weak))
    full.engine.scripts[IWO] = turns(start, hangs)
    await full.dev.start_wave(full.tdd, 3, operator())
    await asyncio.wait_for(waits.wait(), 30)
    await full.dev.aclose()
    run = await full.run()
    assert run.state == "interrupted" and run.integration is not None
    checked = run.integration.head
    assert (git(full.clone, "rev-parse", "HEAD") != checked) == commits

    async def goes_on(t: Turn) -> EngineTurn:
        assert git(t.cwd, "rev-parse", "HEAD") == checked
        if agent == "corrector":
            return await corrects(t)
        return report(prices(2), breaks=[RENAMED])

    full.dev = make()
    run = await full.again(turns(start, hangs, goes_on))
    assert run.state == "pr_open", run.error
    assert "not checked" not in git(full.clone, "log", "--format=%s")
    assert full.agents == ["first", agent, "corrector" if agent == "corrector" else "first"]
    ids = [kw["session_id"] for kw in full.engine.opened]
    assert ids[2] not in ids[:2]  # no session goes on that remembers these commits
