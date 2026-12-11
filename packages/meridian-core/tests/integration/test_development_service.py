"""The coding runs through the real store, the real authoring and ticket services and real git
clones; the engine is a fake whose sessions commit in the run's clone (development stage spec,
"The flow of one work order", "A design gap", "Restart")."""

import asyncio
import re
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_development_store import make_tdd, new_run
from test_integration_plan_checks import IWO, W1B, Integration, design  # noqa: F401
from test_low_level_state import C1, service  # noqa: F401
from test_ticket_service import TRACKERS, Hub, drop, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn, Workspace
from meridian.application.assistants.prompts import code_fresh_prompt, code_prompt, code_system
from meridian.application.authoring import AuthoringService
from meridian.application.development.coding import CodingRun
from meridian.application.development.ports import DevRunRow, FindingRow, NewEvent
from meridian.application.development.readiness import NOT_SET_UP
from meridian.application.development.report import SCHEMA
from meridian.application.development.review import findings_text
from meridian.application.development.service import (
    DevelopmentLocked,
    DevelopmentRefused,
    DevelopmentService,
    DevelopmentView,
)
from meridian.application.development.settings import DEFAULT_DOMAINS, DevelopmentSettings
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService, Tag
from meridian.application.tickets.service import TicketService

BUILT = Tag("work", "coded", "waits for the review")
LIMITS = {"code": Limits(time_cap_seconds=60.0, tool_calls=400, max_attempts=3)}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(cwd: Path, path: str = "tests/test_it.py", message: str = "add a test") -> str:
    file = cwd / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"# {uuid4()}\n")
    git(cwd, "add", path)
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


def answer(proof: list[str], path: str = "tests/test_it.py", **over: object) -> EngineTurn:
    tests = [{"scenario": p, "path": path, "name": "test_it"} for p in proof]
    report = {"status": "done", "summary": "Built.", "calls": [], "tests": tests, "gap": None}
    return EngineTurn(True, report | over, None, {"input_tokens": 10})


@dataclass
class Turn:
    engine: "FakeEngine"
    session: "FakeSession"
    prompt: str
    n: int  # the turn of the session, from 1

    @property
    def cwd(self) -> Path:
        return self.session.workspace.cwd

    @property
    def wo(self) -> str:
        return self.session.wo

    @property
    def proof(self) -> list[str]:
        text = (self.cwd.parent / "brief.md").read_text()
        found = re.search(r"^proof: (.+)$", text, re.MULTILINE)
        return found.group(1).split(", ") if found else []

    async def hold(self) -> None:
        if (gate := self.engine.gates.get(self.wo)) is not None:
            await gate.wait()


type Script = Callable[[Turn], Awaitable[EngineTurn]]


async def good(t: Turn) -> EngineTurn:
    await t.hold()
    commit(t.cwd)
    return answer(t.proof)


class FakeSession:
    def __init__(self, engine: "FakeEngine", workspace: Workspace) -> None:
        self.engine, self.workspace = engine, workspace
        self.wo = (workspace.cwd.parent / "brief.md").read_text().split(":", 1)[0][2:]
        self.tool_limit_reached = False
        self.lines: list[str] = []  # the refusals
        self.prompts: list[str] = []
        self.closed = False

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        self.engine.entered.setdefault(self.wo, asyncio.Event()).set()
        script = self.engine.scripts.get(self.wo, good)
        return await script(Turn(self.engine, self, prompt, len(self.prompts)))

    async def web_calls(self) -> list[str]:
        return []

    async def refusals(self) -> list[str]:
        return list(self.lines)

    async def pages(self) -> dict[str, str]:
        return {}

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeEngine:
    scripts: dict[str, Script] = field(default_factory=dict)
    gates: dict[str, asyncio.Event] = field(default_factory=dict)
    entered: dict[str, asyncio.Event] = field(default_factory=dict)
    opened: list[dict[str, object]] = field(default_factory=list)
    sessions: list[FakeSession] = field(default_factory=list)
    fail: Exception | None = None

    async def open_session(self, **kw: object) -> FakeSession:
        if self.fail is not None:
            raise self.fail
        workspace = kw["workspace"]
        assert isinstance(workspace, Workspace)
        self.opened.append(kw)
        session = FakeSession(self, workspace)
        self.sessions.append(session)
        return session

    def capabilities(self, verb: str) -> object:
        raise NotImplementedError

    def hold(self, *wos: str) -> asyncio.Event:
        gate = asyncio.Event()
        for wo in wos:
            self.gates[wo] = gate
        return gate

    async def started(self, wo: str) -> None:
        await asyncio.wait_for(self.entered.setdefault(wo, asyncio.Event()).wait(), 30)

    def of(self, wo: str) -> list[FakeSession]:
        return [s for s in self.sessions if s.wo == wo]


def settings(tmp_path: Path, parallel: int = 2) -> DevelopmentSettings:
    coder = {"small": "haiku", "standard": "sonnet", "complex": "opus"}
    return DevelopmentSettings(tmp_path / "work", coder, parallel)  # type: ignore[arg-type]


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def remotes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real origin for api, store and web, reached by their SSH URLs through `insteadOf`."""
    root = tmp_path / "remotes"
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = Owner\n\temail = owner@example.com\n"
        f'[url "{root}/"]\n\tinsteadOf = git@github.com:acme/\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("api", "store", "web"):
        path = root / f"{name}.git"
        path.mkdir(parents=True)
        git(path, "init", "-q", "-b", "main")
        commit(path, "README.md", "first")
    return root


@pytest.fixture
async def ready(
    queued: Integration,  # noqa: F811
    tickets: TicketService,  # noqa: F811
    systems: SystemsService,  # noqa: F811
    remotes: Path,
) -> Integration:
    """`queued` with each ticket made and each check command confirmed."""
    await press(tickets, queued.tdd)
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(found[0].id, repo.id, "make check", False)
    return queued


Make = Callable[..., DevelopmentService]


@pytest.fixture
async def make(
    meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
    tickets: TicketService,  # noqa: F811
    engine: FakeEngine,
    tmp_path: Path,
) -> AsyncIterator[Make]:
    made: list[DevelopmentService] = []

    def build(
        engine: FakeEngine = engine,
        parallel: int = 2,
        limits: dict[str, Limits] = LIMITS,
        poll: float = 60.0,
        set_up: bool = True,
        store: object = meridian_store,
    ) -> DevelopmentService:
        dev = DevelopmentService(
            store, service, tickets, TRACKERS, load_declaration(), engine,  # type: ignore[arg-type]
            settings(tmp_path, parallel) if set_up else None, limits, poll_seconds=poll,
        )  # fmt: skip
        made.append(dev)
        return dev

    yield build
    for dev in made:
        await dev.aclose()


async def view_of(dev: DevelopmentService, tdd: UUID) -> DevelopmentView:
    view = await dev.view(tdd)
    assert view is not None
    return view


def states(view: DevelopmentView) -> dict[str, tuple[str | None, Tag]]:
    return {r.work_order: (r.state, r.tag) for r in view.runs}


async def run_of(store: MeridianStore, tdd: UUID, wo: str) -> DevRunRow:
    return next(r for r in await store.dev_runs(tdd) if r.work_order == wo)


async def kinds(store: MeridianStore, run_id: UUID) -> list[str]:
    return [e.kind for e in await store.dev_events(run_id)]


async def tickets_done(tickets: TicketService, hub: Hub, tdd: UUID, *wos: str) -> None:  # noqa: F811
    view = await tickets.tickets_view(tdd)
    assert view is not None
    for ticket in view.tickets:
        if ticket.work_order in wos and ticket.url:
            hub.status[ticket.url] = "done"


# -- readiness


async def test_the_start_reasons_through_the_service(
    make: Make,
    queued: Integration,  # noqa: F811
    tickets: TicketService,  # noqa: F811
    systems: SystemsService,  # noqa: F811
    remotes: Path,
    meridian_store: MeridianStore,
) -> None:
    dev = make()
    view = await view_of(dev, queued.tdd)
    assert (view.start.wave, view.start.on) == (1, False)
    assert view.start.why == "Confirm the check command of api"
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(found[0].id, repo.id, "make check", False)
    view = await view_of(dev, queued.tdd)
    assert view.start.why == f"Make the tickets first: {W1} has no ticket"
    with pytest.raises(DevelopmentRefused, match=f"^Make the tickets first: {W1} has no ticket$"):
        await dev.start_wave(queued.tdd, 1, operator())
    assert await meridian_store.dev_runs(queued.tdd) == []
    await press(tickets, queued.tdd)
    assert (await view_of(dev, queued.tdd)).start.on
    with pytest.raises(DevelopmentRefused, match="^Wave 1 is not complete$"):
        await dev.start_wave(queued.tdd, 2, operator())

    off = make(set_up=False)
    view = await view_of(off, queued.tdd)
    assert (view.start.on, view.start.why, view.parallel) == (False, NOT_SET_UP, 0)
    with pytest.raises(DevelopmentRefused, match=f"^{NOT_SET_UP}$"):
        await off.start_wave(queued.tdd, 1, operator())


async def test_no_queue_is_no_view(
    make: Make,
    design: Integration,  # noqa: F811
) -> None:
    dev = make()
    assert await dev.view(design.tdd) is None
    with pytest.raises(DevelopmentRefused, match="^No work queue yet$"):
        await dev.start_wave(design.tdd, 1, operator())


# -- a run


async def test_a_wave_runs_each_work_order_to_coded(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    remotes: Path, tmp_path: Path,
) -> None:  # fmt: skip
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    view = await view_of(dev, ready.tdd)
    assert states(view) == {
        W1: ("coded", BUILT),
        W1B: ("coded", BUILT),
        W3: ("coded", BUILT),
        W2: (None, Tag("none", "not started", "waits for wave 1")),
        IWO: (None, Tag("none", "not built yet", "integration work orders are built by hand")),
    }
    assert (view.started_from, view.paused, view.running, view.waiting, view.parallel) == (
        1, False, 0, 0, 2,
    )  # fmt: skip
    assert (view.start.wave, view.start.on, view.start.why) == (
        1,
        False,
        "Each work order of wave 1 has a run",
    )

    run = await run_of(meridian_store, ready.tdd, W1)
    root = tmp_path / "work" / "runs" / str(run.id)
    clone = root / "repo"
    assert run.branch == "meridian/wo-acme1-01"
    assert run.base_sha == git(remotes / "api.git", "rev-parse", "HEAD")
    assert run.head_sha == git(clone, "rev-parse", "HEAD") != run.base_sha
    assert run.report is not None and run.report["status"] == "done"
    assert run.ended_at is not None and run.error is None
    events = await meridian_store.dev_events(run.id)
    assert [(e.kind, e.actor) for e in events] == [
        ("started", "human:ianynchen"),
        ("started", "meridian"),
        ("commit", "agent:sonnet"),
        ("coded", "meridian"),
    ]
    assert (events[1].sha, events[2].sha) == (run.base_sha, run.head_sha)
    assert events[2].detail == {"subject": "add a test"}

    [opened] = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace)
    assert (opened["verb"], opened["system_prompt"], opened["output_schema"]) == (
        "code", code_system(), SCHEMA,
    )  # fmt: skip
    assert opened["session_id"] == run.session_id
    assert (workspace.cwd, workspace.profile, workspace.writable) == (clone, "sonnet", (root,))
    assert (workspace.base_branch, workspace.allowed_domains) == ("main", DEFAULT_DOMAINS)
    assert workspace.local_binding is False  # not a Gradle repo
    assert workspace.env["UV_CACHE_DIR"] == str(root / "cache" / "uv")
    home = (".ssh", ".zsh_history", ".bash_history", ".kube", ".gnupg", ".pgpass")
    assert {Path.home() / n for n in home} <= set(workspace.deny_read)
    assert tmp_path / "work" / "repos" in workspace.deny_read
    assert len(workspace.deny_read) == len(set(workspace.deny_read))
    [session] = engine.of(W1)
    assert session.closed
    assert session.prompts == [
        code_prompt("api", run.branch, "main", str(root / "brief.md"), str(root / "report.md"))
    ]
    assert (root / "brief.md").read_text().startswith(f"# {W1}: Serve")
    assert sorted(p.name for p in (root / "record").iterdir()) == [
        "frd.md", "low-level-tdd.md", "prd.md", "tdd.md",
    ]  # fmt: skip
    assert (root / "report.md").exists()


async def test_a_gradle_repo_gets_local_binding(
    make: Make, ready: Integration, engine: FakeEngine, remotes: Path
) -> None:
    commit(remotes / "api.git", "gradlew", "gradle")
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    [opened] = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace) and workspace.local_binding is True


async def test_two_presses_at_once_make_one_run_for_each_work_order(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    engine.hold(W1, W1B, W3)
    dev = make()  # two tabs reach the one service of the process
    done = await asyncio.gather(
        dev.start_wave(ready.tdd, 1, operator()),
        dev.start_wave(ready.tdd, 1, operator()),
        return_exceptions=True,
    )
    assert None in done
    assert all(d is None or isinstance(d, DevelopmentRefused) for d in done)  # no error page
    await engine.started(W1)
    await engine.started(W1B)
    runs = await meridian_store.dev_runs(ready.tdd)  # a list: a second run of one would show
    assert sorted((r.work_order, r.state) for r in runs) == sorted(
        [(W1, "coding"), (W1B, "coding"), (W3, "waiting")]
    )
    for run in runs:  # one press event on each run, from the press that made it
        events = [(e.kind, e.actor) for e in await meridian_store.dev_events(run.id)]
        assert events.count(("started", "human:ianynchen")) == 1


async def test_a_bad_report_goes_back_until_the_attempts_end(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    async def wrong(t: Turn) -> EngineTurn:
        if t.n == 1:  # a file that is not committed
            (t.cwd / "notes.txt").write_text("x")
        elif t.n == 2:  # the work on another branch
            git(t.cwd, "checkout", "-q", "-b", "other")
            git(t.cwd, "add", "notes.txt")
            git(t.cwd, "commit", "-q", "-m", "notes")
        else:  # back on the branch of the run, which has no commit
            git(t.cwd, "checkout", "-q", "meridian/wo-acme1-01")
        return answer(t.proof)

    async def late(t: Turn) -> EngineTurn:
        if t.n == 1:
            (t.cwd / "notes.txt").write_text("x")
            return answer(t.proof)
        commit(t.cwd)
        commit(t.cwd, "notes.txt", "notes")
        return answer(t.proof)

    engine.scripts |= {W1: wrong, W3: late}
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    [session] = engine.of(W1)
    assert "These files are not committed: notes.txt." in session.prompts[1]
    assert "The clone is on the branch other." in session.prompts[2]
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed"
    assert run.error == (
        "The agent's report has a problem: The branch has no commit since the base."
        " Commit your work."
    )
    assert run.report is not None and run.report["status"] == "done"
    w3 = await run_of(meridian_store, ready.tdd, W3)
    assert (w3.state, w3.error) == ("coded", None)
    assert len(engine.of(W3)[0].prompts) == 2


async def test_a_test_path_from_the_clone_root_or_absolute_in_the_clone_is_found(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    async def dotted(t: Turn) -> EngineTurn:
        commit(t.cwd)
        return answer(t.proof, "./tests/test_it.py")

    async def absolute(t: Turn) -> EngineTurn:
        commit(t.cwd)
        return answer(t.proof, f"{t.cwd.resolve()}/tests/test_it.py")

    async def outside(t: Turn) -> EngineTurn:
        commit(t.cwd)
        return answer(t.proof, "/etc/test_it.py")

    engine.scripts |= {W1: dotted, W1B: absolute, W3: outside}
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    for wo in (W1, W1B):
        assert (await run_of(meridian_store, ready.tdd, wo)).state == "coded", wo
    run = await run_of(meridian_store, ready.tdd, W3)
    assert run.state == "failed"
    assert run.error is not None and "is outside the clone" in run.error
    assert "relative to the root of the clone" in engine.of(W3)[0].prompts[1]


async def test_the_caps_an_error_and_the_refusals(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    made: dict[str, str] = {}

    async def slow(t: Turn) -> EngineTurn:
        made[t.wo] = commit(t.cwd, message="feat: part one from https://bob:pw@x.org/a")
        t.session.lines += [
            "git push origin HEAD", "cat /Users/bob/.ssh/id_rsa", "Read: /Users/bob/.ssh/id_rsa"
        ]  # fmt: skip
        await asyncio.Event().wait()  # the time cap ends it
        raise AssertionError

    async def busy(t: Turn) -> EngineTurn:
        commit(t.cwd)
        t.session.tool_limit_reached = True
        return answer(t.proof)

    engine.scripts |= {W1: slow, W1B: busy}
    # the cap holds every run of the test: 5 s lets the normal run W3 end on a busy machine
    dev = make(parallel=3, limits={"code": Limits(time_cap_seconds=5, tool_calls=400)})
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()

    slow_run = await run_of(meridian_store, ready.tdd, W1)
    assert (slow_run.state, slow_run.error) == (
        "failed", "The session reached its time limit of 5 seconds."
    )  # fmt: skip
    events = await meridian_store.dev_events(slow_run.id)
    assert [(e.kind, e.sha, dict(e.detail)) for e in events if e.kind in ("commit", "refused")] == [
        ("commit", made[W1], {"subject": "feat: part one from https://x.org/a"}),
        ("refused", None, {"command": "git push origin HEAD"}),
        ("refused", None, {"command": "cat <path>"}),
        ("refused", None, {"command": "Read: <path>"}),
    ]
    assert slow_run.head_sha == made[W1]
    busy_run = await run_of(meridian_store, ready.tdd, W1B)
    assert (busy_run.state, busy_run.error) == (
        "failed", "The session reached its limit of 400 tool calls."
    )  # fmt: skip
    assert all(s.closed for s in engine.sessions)
    w3 = await run_of(meridian_store, ready.tdd, W3)
    assert (w3.state, w3.error) == ("coded", None)


async def test_an_engine_that_raises_fails_the_run_with_one_clean_line(
    make: Make, ready: Integration, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    broken = FakeEngine(fail=RuntimeError(f"no sign-in under {tmp_path}/claude\nTraceback (x)"))
    dev = make(engine=broken, parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    for wo in (W1, W1B, W3):
        run = await run_of(meridian_store, ready.tdd, wo)
        assert (run.state, run.error) == (
            "failed", "The run stopped on an error: no sign-in under <path>"
        )  # fmt: skip
        assert (await kinds(meridian_store, run.id))[-1] == "failed"
    view = await view_of(dev, ready.tdd)
    [w1] = [r for r in view.runs if r.work_order == W1]
    assert w1.tag == Tag("you", "failed", "The run stopped on an error: no sign-in under <path>")
    assert w1.again is not None and (w1.again.on, w1.again.why) == (True, None)


# -- the slots


async def test_the_limit_counts_the_runs_of_every_tdd(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    other = await make_tdd(meridian_store, "Other")
    await meridian_store.start_development(other, 1, [new_run("WO-X")])
    assert await meridian_store.take_waiting(5) is not None  # a run of another TDD codes
    gate = engine.hold(W1)
    dev = make(parallel=2)
    await dev.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    view = await view_of(dev, ready.tdd)
    assert (view.running, view.waiting) == (2, 2)
    assert {wo: s for wo, (s, _) in states(view).items() if s} == {
        W1: "coding", W1B: "waiting", W3: "waiting",
    }  # fmt: skip
    # the line of a coding run: its tier and the profile of its session; the session's start
    coding = next(r for r in view.runs if r.work_order == W1)
    assert coding.run_id is not None
    run = await run_of(meridian_store, ready.tdd, W1)
    session = [e for e in await meridian_store.dev_events(coding.run_id) if e.kind == "started"][-1]
    profile = {"small": "haiku", "standard": "sonnet", "complex": "opus"}[run.tier_now]
    assert (coding.tag, coding.started_at, coding.commits) == (
        Tag("work", "coding", f"{run.tier_now} · {profile}"),
        session.at,
        0,
    )
    assert all(r.started_at is None for r in view.runs if r.state != "coding")
    gate.set()
    await dev.wait_idle()
    assert {r.work_order: r.state for r in await meridian_store.dev_runs(ready.tdd)} == {
        W1: "coded", W1B: "coded", W3: "coded",
    }  # fmt: skip
    assert len({s.wo for s in engine.sessions}) == 3


async def test_pause_with_one_run_going_and_one_waiting(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    gate = engine.hold(W1)
    dev = make(parallel=1)
    await dev.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    await dev.pause(ready.tdd, operator())
    gate.set()
    await dev.wait_idle()
    view = await view_of(dev, ready.tdd)
    assert view.paused
    assert states(view)[W1] == ("coded", BUILT)
    assert states(view)[W1B] == (
        "waiting",
        Tag("none", "waiting for a slot", "Development is paused"),
    )
    [w1] = [r for r in view.runs if r.work_order == W1]
    await dev.resume(ready.tdd, operator())
    await dev.wait_idle()
    assert {r.work_order: r.state for r in await meridian_store.dev_runs(ready.tdd)} == {
        W1: "coded", W1B: "coded", W3: "coded",
    }  # fmt: skip
    assert w1.again is None


async def test_a_settings_save_does_not_change_a_run_that_goes(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:  # fmt: skip
    gate = engine.hold(W1)
    dev = make(parallel=1)
    await dev.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    second = FakeEngine()
    dev.use_engine(second, settings(tmp_path, 1), LIMITS)
    gate.set()
    await dev.wait_idle()
    assert [s.wo for s in engine.sessions] == [W1]
    assert sorted(s.wo for s in second.sessions) == sorted([W1B, W3])

    dev.use_engine(second, None, LIMITS)
    view = await view_of(dev, ready.tdd)
    assert (view.start.why, view.parallel) == (NOT_SET_UP, 0)


# -- restart


async def test_a_restart_interrupts_two_runs_and_starts_the_waiting_one(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:  # fmt: skip
    first: dict[str, str] = {}

    async def half(t: Turn) -> EngineTurn:
        first[t.wo] = commit(t.cwd, "src/part.py", "part one")
        await t.hold()
        raise AssertionError  # never: the stop cancels it

    engine.scripts |= {W1: half, W1B: half}
    engine.hold(W1, W1B)
    dev = make(parallel=2)
    await dev.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    await engine.started(W1B)
    await dev.aclose()
    runs = {r.work_order: r for r in await meridian_store.dev_runs(ready.tdd)}
    assert {wo: r.state for wo, r in runs.items()} == {
        W1: "interrupted", W1B: "interrupted", W3: "waiting",
    }  # fmt: skip
    for wo in (W1, W1B):
        assert runs[wo].stop_reason == "Meridian stopped"
        assert (await kinds(meridian_store, runs[wo].id)).count("interrupted") == 1
    assert all(s.closed for s in engine.sessions)

    fresh = FakeEngine()
    again = make(engine=fresh, parallel=2)
    await again.start()
    await again.wait_idle()
    w3 = await run_of(meridian_store, ready.tdd, W3)
    assert (w3.state, w3.error) == ("coded", None)
    view = await view_of(again, ready.tdd)
    [w1] = [r for r in view.runs if r.work_order == W1]
    assert w1.tag == Tag("you", "interrupted", "Meridian stopped")
    assert w1.again is not None and w1.again.on

    await again.start_again(runs[W1].id, operator())
    await again.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.base_sha) == ("coded", runs[W1].base_sha)
    events = await meridian_store.dev_events(run.id)
    assert ("again", "human:ianynchen") in [(e.kind, e.actor) for e in events]
    commits = [e.sha for e in events if e.kind == "commit"]
    assert commits[0] == first[W1] and len(commits) == 2  # the first session's commit stays
    clone = tmp_path / "work" / "runs" / str(run.id) / "repo"
    assert git(clone, "log", "--format=%s", "-2").splitlines() == ["add a test", "part one"]


async def test_a_start_after_a_crash_interrupts_the_runs_that_were_coding(
    make: Make, ready: Integration, meridian_store: MeridianStore, tmp_path: Path,
    systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    # the process that crashed: the press made the runs, two took a slot, each agent committed
    await make(parallel=0).start_wave(ready.tdd, 1, operator())
    found = await systems.system_named("Shop")
    assert found is not None
    [api] = [r for r in found[1] if r.name == "api"]
    workspaces = Workspaces(tmp_path / "work")
    made: dict[str, str] = {}
    for _ in range(2):
        run = await meridian_store.take_waiting(2)
        assert run is not None and run.repo_id == api.id
        await workspaces.prepare(run, api)
        made[run.work_order] = commit(workspaces.folder(run.id).repo, "src/part.py", "part one")
    assert sorted(made) == sorted([W1, W1B])

    fresh = FakeEngine()
    dev = make(engine=fresh, parallel=2)
    await dev.start()
    await dev.wait_idle()
    runs = {r.work_order: r for r in await meridian_store.dev_runs(ready.tdd)}
    assert {wo: r.state for wo, r in runs.items()} == {
        W1: "interrupted", W1B: "interrupted", W3: "coded",
    }  # fmt: skip
    for wo in (W1, W1B):
        assert runs[wo].stop_reason == "Meridian stopped"
        assert (await kinds(meridian_store, runs[wo].id)).count("interrupted") == 1

    await dev.start_again(runs[W1].id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "coded"
    commits = [e.sha for e in await meridian_store.dev_events(run.id) if e.kind == "commit"]
    assert commits[0] == made[W1] and len(commits) == 2  # the commit of the crashed session stays


class FlakyStore:
    """The real store, whose first write of a `coded` end fails."""

    def __init__(self, store: MeridianStore) -> None:
        self._store, self.failed = store, 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._store, name)

    async def change_run(
        self, run_id: UUID, expect: str, state: str, *a: object, **kw: object
    ) -> bool:
        if state == "coded" and not self.failed:
            self.failed += 1
            raise OSError("the store is down")
        return await self._store.change_run(run_id, expect, state, *a, **kw)  # type: ignore[arg-type]


class GoneStore(FlakyStore):
    """The real store; another serve interrupts each run just before its session starts."""

    async def change_run(
        self, run_id: UUID, expect: str, state: str, *a: object, **kw: object
    ) -> bool:
        event = a[0]
        if (
            getattr(event, "kind", None) == "started"
            and getattr(event, "actor", None) == "meridian"
        ):
            await self._store.interrupt_runs("Meridian stopped")
        return await self._store.change_run(run_id, expect, state, *a, **kw)  # type: ignore[arg-type]


async def test_a_run_that_another_serve_interrupted_ends_without_a_session(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    dev = make(parallel=1, store=GoneStore(meridian_store))
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    assert engine.sessions == []  # no agent works in a clone that "Start again" can reuse
    for run in await meridian_store.dev_runs(ready.tdd):
        assert (run.state, run.error) == ("interrupted", None)
        assert await kinds(meridian_store, run.id) == ["started", "interrupted"]


async def test_a_second_serve_on_the_same_database_changes_nothing(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    gate = engine.hold(W1, W1B)
    first = make(parallel=2)
    await first.start()
    await first.start_wave(ready.tdd, 1, operator())
    await engine.started(W1)
    await engine.started(W1B)
    other = FakeEngine()
    second = make(engine=other, parallel=2)
    line = "Another meridian serve uses this database: development does not start here."
    with pytest.raises(DevelopmentLocked, match=f"^{re.escape(line)}$"):
        await second.start()
    await second.aclose()
    assert {r.work_order: r.state for r in await meridian_store.dev_runs(ready.tdd)} == {
        W1: "coding", W1B: "coding", W3: "waiting",
    }  # fmt: skip
    assert other.sessions == []
    gate.set()
    await first.aclose()
    third = make(engine=FakeEngine())
    await third.start()  # the stop of the first serve gives the lock back


async def test_the_end_of_a_run_is_written_again_after_a_store_error(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    flaky = FlakyStore(meridian_store)
    dev = make(parallel=1, poll=0.01, store=flaky)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    assert flaky.failed == 1
    assert {r.work_order: r.state for r in await meridian_store.dev_runs(ready.tdd)} == {
        W1: "coded", W1B: "coded", W3: "coded",
    }  # fmt: skip


async def test_start_again_is_off_with_its_reason(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
    tmp_path: Path,
) -> None:  # fmt: skip
    broken = FakeEngine(fail=RuntimeError("down"))
    dev = make(engine=broken, parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    dev.use_engine(broken, None, LIMITS)
    with pytest.raises(DevelopmentRefused, match=f"^{NOT_SET_UP}$"):
        await dev.start_again(run.id, operator())
    dev.use_engine(broken, settings(tmp_path, 3), LIMITS)
    await dev.pause(ready.tdd, operator())
    with pytest.raises(DevelopmentRefused, match="^Development is paused$"):
        await dev.start_again(run.id, operator())
    await dev.resume(ready.tdd, operator())
    await drop(service, meridian_store, ready.api_plan, W1B)  # the queue is out of date now
    with pytest.raises(DevelopmentRefused, match="^The queue is out of date: rebuild it first$"):
        await dev.start_again(run.id, operator())
    await service.build_queue(ready.tdd, operator())
    w1b = await run_of(meridian_store, ready.tdd, W1B)
    with pytest.raises(DevelopmentRefused, match=f"^{W1B} is not in a wave of the queue$"):
        await dev.start_again(w1b.id, operator())


# -- a design gap


async def test_a_design_gap_stops_the_run_until_its_item_is_closed(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    gap = {"missing": "The timeout of the call.", "touches": "The call to Billing.",
           "question": "How long may GET /orders/{id} wait for Billing?"}  # fmt: skip

    async def asks(t: Turn) -> EngineTurn:
        commit(t.cwd, "src/part.py", "part one")
        return answer([], status="design_gap", gap=gap)

    engine.scripts[W1] = asks
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    waiting = "Waiting on the low-level TDD: How long may GET /orders/{id} wait for Billing?"
    assert (run.state, run.stop_reason, run.gap_document_id) == ("stopped", waiting, ready.low[C1])
    assert run.gap_thread_id is not None
    thread = await service.thread(run.gap_thread_id)
    assert (thread.kind, thread.severity, thread.state) == ("question", "blocking", "open")
    [message] = [
        m for m in await service.thread_messages(ready.low[C1]) if m.thread_id == thread.id
    ]
    assert message.author == "agent:coder"
    assert message.body == (
        "How long may GET /orders/{id} wait for Billing?\n\nWhat is missing: The timeout of the call.\n"
        f"What it touches: The call to Billing.\nThe work order: {W1} (Serve)"
    )
    assert "1 blocking item open" in (await service.gate(ready.low[C1])).reasons
    view = await view_of(dev, ready.tdd)
    [w1] = [r for r in view.runs if r.work_order == W1]
    assert w1.tag == Tag("you", "stopped", waiting)
    assert (w1.gap_document_id, w1.gap_thread_id) == (ready.low[C1], thread.id)
    assert w1.again is not None and (w1.again.on, w1.again.why) == (False, waiting)
    with pytest.raises(DevelopmentRefused, match=f"^{re.escape(waiting)}$"):
        await dev.start_again(run.id, operator())

    await service.reply(thread.id, "Ten seconds at most.", operator())
    await service.accept_item(thread.id, operator())
    view = await view_of(dev, ready.tdd)
    [w1] = [r for r in view.runs if r.work_order == W1]
    assert w1.tag == Tag("you", "stopped", "The item on the low-level TDD is closed")
    assert w1.again is not None and w1.again.on
    del engine.scripts[W1]
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.gap_thread_id, run.stop_reason) == ("coded", None, None)
    brief = (Path(engine.of(W1)[1].workspace.cwd).parent / "brief.md").read_text()
    assert (
        "Question: How long may GET /orders/{id} wait for Billing?\nAnswer: Ten seconds at most."
        in brief
    )


async def test_a_gap_that_cannot_be_raised_fails_the_run_and_keeps_the_report(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    gap = {"missing": "The timeout.", "touches": "The call to Billing.", "question": "How long?"}

    async def asks(t: Turn) -> EngineTurn:
        return answer([], status="design_gap", gap=gap)

    async def down(*a: object, **kw: object) -> object:
        raise RuntimeError("the store is down")

    engine.scripts[W1] = asks
    monkeypatch.setattr(service, "raise_items", down)
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.error) == (
        "failed", "Meridian cannot raise the design gap: the store is down"
    )  # fmt: skip
    assert run.report is not None and run.report["gap"] == gap
    assert run.gap_thread_id is None


# -- the poll


async def test_the_poll_starts_the_next_wave_when_the_tickets_read_done(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3, poll=0.01)
    await dev.start()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    await engine.started(W2)
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W2)
    assert run.state == "coded"
    assert (await meridian_store.dev_events(run.id))[0].actor == "meridian"
    view_ = await view_of(dev, ready.tdd)
    assert states(view_)[W1][1] == Tag("ok", "done outside Meridian")


async def test_a_poll_error_in_one_tdd_does_not_stop_the_others(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    other = await make_tdd(meridian_store, "Other")
    # its plan is no document: its poll step raises, before or after the TDD's (by id order)
    await meridian_store.start_development(other, 1, [new_run("WO-X")])
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    await dev.poll_once()
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W2)).state == "coded"


async def test_the_poll_starts_no_wave_of_a_paused_queue(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    await dev.pause(ready.tdd, operator())
    await dev.poll_once()
    await dev.wait_idle()
    assert W2 not in [r.work_order for r in await meridian_store.dev_runs(ready.tdd)]
    assert (await view_of(dev, ready.tdd)).paused


async def test_the_ticket_status_is_read_once_a_minute(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    reads: list[str] = []
    real = tickets.read_status

    async def counted(link):  # type: ignore[no-untyped-def]
        reads.append(link.work_order)
        return await real(link)

    monkeypatch.setattr(tickets, "read_status", counted)
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())  # reads fresh
    await dev.wait_idle()
    assert sorted(reads) == sorted([W1, W1B, W3])  # only the lowest wave that is not complete
    reads.clear()
    await dev.view(ready.tdd)
    assert reads == []  # read less than a minute ago

    eager = make(parallel=3, poll=0.0)  # each status is old at once
    await tickets_done(tickets, hub, ready.tdd, W1)
    await eager.view(ready.tdd)
    assert sorted(reads) == sorted([W1, W1B, W3])
    reads.clear()
    view = await view_of(eager, ready.tdd)
    assert sorted(reads) == sorted([W1B, W3])  # a done ticket is not read again
    assert states(view)[W1] == ("coded", Tag("ok", "done outside Meridian"))

    reads.clear()
    hub.refuse.add("github.com")  # a ticket that cannot be read is not done
    view = await view_of(eager, ready.tdd)
    assert sorted(reads) == sorted([W1B, W3])
    assert states(view)[W1B] == ("coded", BUILT)


async def test_a_run_whose_work_order_left_the_plan_stops(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.stop_reason) == ("stopped", "The work order left the plan")
    assert (await kinds(meridian_store, run.id))[-1] == "stopped"
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "coded"


# -- fix rounds


def finding(run: DevRunRow) -> FindingRow:
    return FindingRow(
        uuid4(), run.id, "pre_pr", 1, "reviewer", "important", "src/a.py", 3, "x = 1",
        "S1", "wrong", {}, "open", None, None, None, None,
    )  # fmt: skip


async def fixing(
    make: Make, ready: Integration, store: MeridianStore, service: AuthoringService,  # noqa: F811
    tickets: TicketService, tier: str = "standard",  # noqa: F811
) -> tuple[CodingRun, DevRunRow]:  # fmt: skip
    """A coded run of W1 put in `fixing`, and the CodingRun that fixes it."""
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(store, ready.tdd, W1)
    if tier != run.tier_now:
        assert await store.change_run(
            run.id, "coded", "coded", NewEvent("meridian", "tier_bump"), tier_now=tier
        )
    assert await store.change_run(run.id, "coded", "fixing", NewEvent("meridian", "fixing"))
    run = await run_of(store, ready.tdd, W1)
    read = await tickets.read(ready.tdd)
    assert read and read.found
    repo = next(r for r in read.found[1] if r.id == run.repo_id)
    assert dev._job is not None
    coding = CodingRun(store, service, load_declaration(), run, repo, dev._job, state="fixing")
    return coding, run


def fixed_with_commit(sha: list[str], fid: list[UUID]) -> Script:
    async def script(t: Turn) -> EngineTurn:
        sha[:] = [commit(t.cwd, "src/a.py", "fix it")]
        report = {
            "answers": [
                {"id": str(fid[0]), "action": "fixed", "commit": sha[0][:7], "evidence": ""}
            ],
            "tests": [],
        }
        return EngineTurn(True, report, None, {"input_tokens": 10})

    return script


@pytest.mark.parametrize(
    "tier,profile,bump",
    [
        ("standard", "sonnet", "complex"),
        ("small", "haiku", "standard"),
        ("complex", "opus", "complex"),
    ],
)
async def test_fix_rounds(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService, tmp_path: Path,  # noqa: F811
    tier: str, profile: str, bump: str,
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, tickets, tier)
    f = finding(run)
    sha: list[str] = []
    engine.scripts[W1] = fixed_with_commit(sha, [f.id])
    n = len(engine.opened)
    out = await coding.fix(1, [f])
    assert out.failed is None and out.answers == {f.id: ("fixed", sha[0][:7])}
    one = engine.opened[n]
    assert one["session_id"] == run.session_id and one["verb"] == "code"
    assert isinstance(one["workspace"], Workspace) and one["workspace"].profile == profile

    sha.clear()
    out = await coding.fix(3, [f])
    assert out.failed is None
    three = engine.opened[n + 1]
    got = await run_of(meridian_store, ready.tdd, W1)
    assert got.tier_now == bump and three["session_id"] == got.session_id != run.session_id
    assert (
        three["workspace"].profile
        == {"small": "sonnet", "standard": "opus", "complex": "opus"}[tier]
    )  # type: ignore[attr-defined]
    [bump_event] = [
        e
        for e in await meridian_store.dev_events(run.id)
        if e.kind == "tier_bump" and e.detail.get("round") == 3
    ]
    assert bump_event.detail == {"from": tier, "to": bump, "round": 3}


async def test_round_two_resumes_and_a_lost_session_starts_a_new_one(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService,  # noqa: F811
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, tickets)
    f = finding(run)
    sha: list[str] = []
    good_turn = fixed_with_commit(sha, [f.id])

    async def lost_then_bad_then_good(t: Turn) -> EngineTurn:
        if t.session is engine.sessions[n] and t.n == 1:
            return EngineTurn(False, None, "API refusal", {}, session_lost=True)
        if t.n == 1:  # the new session: a bad answer first, the repair turn then
            return EngineTurn(True, {"answers": [], "tests": []}, None, {})
        return await good_turn(t)

    n = len(engine.opened)
    engine.scripts[W1] = lost_then_bad_then_good
    out = await coding.fix(2, [f])
    assert out.failed is None and out.answers == {f.id: ("fixed", sha[0][:7])}
    first, second = engine.opened[n], engine.opened[n + 1]
    assert first["session_id"] == run.session_id  # round 2 resumes
    got = await run_of(meridian_store, ready.tdd, W1)
    assert second["session_id"] == got.session_id != run.session_id
    assert got.tier_now == run.tier_now
    assert second["workspace"].profile == first["workspace"].profile  # type: ignore[attr-defined]
    s1, s2 = engine.sessions[n], engine.sessions[n + 1]
    assert "Fix round 2" in s1.prompts[0] and "Fix round 2" not in s2.prompts[0]
    assert s2.prompts[0] == code_fresh_prompt(
        2, 2, 5, str(coding._folder.brief), str(coding._folder.report), run.base_sha or "",
        findings_text([f]),
    )  # fmt: skip
    assert s2.prompts[1].startswith("Meridian checked your answer")  # the repair turn
