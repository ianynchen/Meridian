"""The coding runs through the real store, the real authoring and ticket services and real git
clones; the engine is a fake whose sessions commit in the run's clone (development stage spec,
"The flow of one work order", "A design gap", "Restart")."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder
from test_development_store import make_tdd, new_run
from test_frd import accept_all, latest
from test_integration_plan_checks import (  # noqa: F401
    IWO,
    SYS,
    W1B,
    Integration,
    design,
    reviewed_all,
)
from test_low_level_state import C1, C2, service  # noqa: F401
from test_tdd_ratify import add, ratify
from test_ticket_service import Hub, drop, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn, Workspace
from meridian.application.assistants.prompts import code_fresh_prompt, code_prompt, code_system
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.decisions.links import LinkedDecision
from meridian.application.development import service as development_service
from meridian.application.development.coding import CodingRun, Job
from meridian.application.development.decisioncheck import CHECK_SCHEMA
from meridian.application.development.earlierlinks import Link
from meridian.application.development.plantedbugs import (
    Adapter,
    Bench,
    NotDone,
    Target,
    Tried,
)
from meridian.application.development.plantedfindings import Bug, Result
from meridian.application.development.ports import (
    CiJob,
    CiRun,
    DevRunRow,
    FindingRow,
    NewEvent,
    NewFinding,
    NewRun,
    PullRequest,
    PullState,
    PullText,
)
from meridian.application.development.readiness import NOT_SET_UP
from meridian.application.development.report import FIX_SCHEMA, SCHEMA, TESTER_SCHEMA, FixOutcome
from meridian.application.development.review import (
    BRIEF_SCHEMA,
    LENS_SCHEMA,
    RE_REVIEW_SCHEMA,
    REVIEW_SCHEMA,
    VERIFY_SCHEMA,
    findings_text,
)
from meridian.application.development.service import (
    CLOSE_PR,
    LEFT,
    DevelopmentLocked,
    DevelopmentRefused,
    DevelopmentService,
    DevelopmentView,
    _ticket,
)
from meridian.application.development.services import project_name
from meridian.application.development.settings import (
    DEFAULT_DOMAINS,
    DevelopmentSettings,
    PlantedBugsSettings,
)
from meridian.application.development.verdict import counted
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import RepoRow
from meridian.application.systems.service import SystemsService, Tag
from meridian.application.tickets.service import TicketService


@pytest.fixture(autouse=True)
def reviewed_prs(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """The PRs of these tests were reviewed already: a run that comes to `pr_open` carries a
    `pr_review_sha`, so the taker never gives it to a PR review. `@pytest.mark.unreviewed`
    turns it off. The same for the brief: a run that gets a `verdict_sha` also gets the
    `brief_sha` of that head, unless `@pytest.mark.unbriefed`."""
    unreviewed = request.node.get_closest_marker("unreviewed") is not None
    unbriefed = request.node.get_closest_marker("unbriefed") is not None
    change_run = MeridianStore.change_run

    async def reviewed(self: MeridianStore, run_id: UUID, expect: Any, state: Any,
                       event: Any, **fields: object) -> bool:  # fmt: skip
        if state == "pr_open" and not unreviewed and expect not in (
            "pr_open", "pr_review", "pr_brief", "pr_decisions",
        ):  # fmt: skip
            fields.setdefault("pr_review_sha", "reviewed")
        if "verdict_sha" in fields and not unbriefed:
            fields.setdefault("brief_sha", fields["verdict_sha"])
        return await change_run(self, run_id, expect, state, event, **fields)

    monkeypatch.setattr(MeridianStore, "change_run", reviewed)


BUILT = Tag("work", "coded", "waits for a slot for the review")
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


#: A good red proof with no code: green on the new code, red while the old code is in the clone.
PROVES = "test ! -f ../.meridian-old-code"
#: In a fake `srt`: run the command of a proof test (`test`, `grep`, `sh`) for real.
RUNS_PROOF = 'case "$5" in *"; test "*|*"; grep "*|*"; sh "*) shift 2; exec "$@";; esac\n'


def entries(
    proof: list[str], path: str = "tests/test_it.py", command: str = PROVES
) -> list[dict[str, str]]:
    return [{"scenario": p, "path": path, "name": "test_it", "command": command} for p in proof]


def answer(
    proof: list[str], path: str = "tests/test_it.py", command: str = PROVES, **over: object
) -> EngineTurn:
    tests = entries(proof, path, command)
    report = {"status": "done", "summary": "Built.", "calls": [], "tests": tests, "gap": None,
              "needs": None, "changed_tests": [], "outside_problems": []}  # fmt: skip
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


IDS = re.compile(r'"id": "([0-9a-f-]{36})"')


def found_in(prompt: str) -> list[dict[str, Any]]:
    """The findings of a prompt: its first JSON list of objects."""
    rows: list[dict[str, Any]] = json.JSONDecoder().raw_decode(prompt, prompt.index("[\n  {"))[0]
    return rows


def fix_answer(t: Turn, action: str = "fixed") -> EngineTurn:
    """Each finding of the round's prompt fixed in one new commit, or disputed."""
    sha = commit(t.cwd, "src/fix.py", "fix it") if action == "fixed" else ""
    answers = [
        {
            "id": i,
            "action": action,
            "commit": sha[:7],
            "evidence": "" if sha else "src/a.py:1 holds it",
        }
        for i in IDS.findall(t.prompt)
    ]
    return EngineTurn(
        True,
        {"answers": answers, "tests": [], "proof": [], "changed_tests": []},
        None,
        {"input_tokens": 10},
    )


async def good(t: Turn) -> EngineTurn:
    await t.hold()
    if t.session.schema is FIX_SCHEMA:
        return fix_answer(t)
    commit(t.cwd)
    if t.session.schema is TESTER_SCHEMA:
        # red with the break, and there is no old code in the scenario step
        green = entries(t.proof, command='grep -q "# " README.md')
        tests = [e | {"services": "none"} for e in green]
        breaks = [
            {"scenario": p, "path": "README.md", "old": "# ", "new": "", "why": "w"}
            for p in t.proof
        ]
        return answer([], tests=tests, breaks=breaks)
    return answer(t.proof)


class FakeSession:
    def __init__(self, engine: "FakeEngine", workspace: Workspace, schema: object = SCHEMA) -> None:
        self.engine, self.workspace, self.schema = engine, workspace, schema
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
class Ask:
    """One reviewer turn: `kind` is "review", "re_review", "lens", "verify", "brief", "check" (of
    the decisions) or "answer"."""

    kind: str
    wo: str
    profile: str
    prompt: str
    clone: Path
    system: str = ""
    run: Callable[..., Awaitable[str]] | None = None  # the tool `run`, when the session has it

    @property
    def ids(self) -> list[str]:
        """The finding ids of the prompt (a fix report names them again)."""
        return list(dict.fromkeys(IDS.findall(self.prompt)))

    def line(self, path: str, n: int = 1) -> str:
        return (self.clone / path).read_text().splitlines()[n - 1]


#: The output of the turn; an `EngineTurn` is the turn itself (a turn with no output).
type Reviewing = Callable[[Ask], Awaitable[dict[str, object] | EngineTurn | None]]


async def clean_review(ask: Ask) -> dict[str, object] | None:
    return None


def part_of(prompt: str, heading: str) -> str:
    """The text of one part of a prompt."""
    return prompt.split(f"\n# {heading}\n", 1)[1].split("\n# ", 1)[0]


def decisions_in(ask: Ask) -> list[str]:
    """The ids of the decisions of a check."""
    return re.findall(r"^- (\S+): ", part_of(ask.prompt, "The decisions"), re.MULTILINE)


def check_answer(
    ask: Ask, differences: dict[str, list[dict[str, object]]] | None = None
) -> dict[str, object]:
    """`differences` by decision id; each other decision is not touched. An earlier finding holds
    when a difference names it, else it is gone."""
    found = differences or {}
    held = {d["same_as"] for ds in found.values() for d in ds}
    return {
        "results": [
            {
                "decision_id": i, "result": "not_obeyed" if i in found else "not_touched",
                "path": None, "line": None, "note": "n", "differences": found.get(i, []),
            }
            for i in decisions_in(ask)
        ],
        "earlier": [
            {"id": i, "verdict": "holds" if i in held else "gone"}
            for i in IDS.findall(part_of(ask.prompt, "The earlier findings"))
        ],
    }  # fmt: skip


def default_review(ask: Ask) -> dict[str, object]:
    """A clean review, each finding addressed, each dispute kept, no decision touched."""
    if ask.kind == "review":
        return {"spec": [], "findings": []}
    if ask.kind == "re_review":
        verdicts = [{"id": i, "verdict": "addressed", "note": "gone"} for i in ask.ids]
        return {"verdicts": verdicts, "new": []}
    if ask.kind == "lens":
        return {"findings": [], "unchecked": []}
    if ask.kind == "verify":
        return {"entries": [], "duplicates": []}
    if ask.kind == "check":
        return check_answer(ask)
    return {"decision": "keep", "reason": "the defect stands"}


class ReviewSession:
    """A reviewer session (no workspace): its clone is the one source of its read tools."""

    def __init__(self, engine: "FakeEngine", kw: dict[str, object]) -> None:
        schema = kw["output_schema"]
        self.kind = (
            "review" if schema is REVIEW_SCHEMA
            else "re_review" if schema is RE_REVIEW_SCHEMA
            else "lens" if schema is LENS_SCHEMA
            else "verify" if schema is VERIFY_SCHEMA
            else "brief" if schema is BRIEF_SCHEMA
            else "check" if schema is CHECK_SCHEMA else "answer"
        )  # fmt: skip
        self.system = str(kw["system_prompt"])
        tools = kw["tools"]
        assert isinstance(tools, list) and kw.get("workspace") is None
        [(clone, _)] = tools[0].handler.__self__.sources.values()
        self.clone, self.profile = Path(clone), str(kw["profile"])
        self.run = next((t.handler for t in tools if t.name == "run"), None)
        self.wo = (self.clone.parent / "brief.md").read_text().split(":", 1)[0][2:]
        self.engine = engine
        self.closed = False
        engine.reviewers.append(self)

    async def turn(self, prompt: str) -> EngineTurn:
        ask = Ask(self.kind, self.wo, self.profile, prompt, self.clone, self.system, self.run)
        self.engine.asks.append(ask)
        out = await self.engine.reviews.get(self.wo, clean_review)(ask)
        if isinstance(out, EngineTurn):
            return out
        return EngineTurn(True, out or default_review(ask), None, {"input_tokens": 5})

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeEngine:
    scripts: dict[str, Script] = field(default_factory=dict)
    reviews: dict[str, Reviewing] = field(default_factory=dict)
    gates: dict[str, asyncio.Event] = field(default_factory=dict)
    entered: dict[str, asyncio.Event] = field(default_factory=dict)
    opened: list[dict[str, object]] = field(default_factory=list)
    sessions: list[FakeSession] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    reviewers: list[ReviewSession] = field(default_factory=list)
    fail: Exception | None = None

    async def open_session(self, **kw: object) -> FakeSession | ReviewSession:
        if self.fail is not None:
            raise self.fail
        workspace = kw.get("workspace")
        if workspace is None:
            return ReviewSession(self, kw)
        assert isinstance(workspace, Workspace)
        self.opened.append(kw)
        session = FakeSession(self, workspace, kw["output_schema"])
        self.sessions.append(session)
        return session

    def of_kind(self, wo: str) -> list[str]:
        return [a.kind for a in self.asks if a.wo == wo]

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
        await systems.confirm_check(repo.id, "make check", False)
    return queued


Make = Callable[..., DevelopmentService]
TEMP = Path("/temp/of/the/account")
SWIFT_GLOBS = tuple(
    str(TEMP / n)
    for n in (
        "swbuild.tmp.*", "swbuild.tmp.*/**/*", "TemporaryDirectory.*",
        "TemporaryDirectory.*/**/*", "dsymutil-*", "dsymutil-*/**/*",
        "swift-generated-sources", "TemporaryItems", "xcmutate-*.log",
    )
)  # fmt: skip
ORIGIN = "https://portal.test"


@dataclass
class Host:
    """The fake GitHub of the pull requests; numbers count from 1. The poll's answers are
    scripted: the state of each PR, no CI run and no status; each write, and each read of a
    PR or of its CI, is kept in `calls`."""

    opened: list[dict[str, str]] = field(default_factory=list)
    pulls: dict[str, PullRequest] = field(default_factory=dict)
    states: dict[int, PullState] = field(default_factory=dict)  # by PR number
    broken: set[int] = field(default_factory=set)  # PR numbers whose read raises
    ci: dict[str, list[CiRun]] = field(default_factory=dict)  # by head sha
    jobs: dict[int, list[CiJob]] = field(default_factory=dict)  # the failed jobs, by CI run id
    logs: dict[int, str] = field(default_factory=dict)  # by job id
    unsettled: int = 0  # this many reads of a PR give `mergeable` null first
    refusal: Exception | None = None  # what a merge or a close raises, with the PR unchanged
    lost: Exception | None = None  # what a merge or a close raises after GitHub did it
    merging: asyncio.Event = field(default_factory=asyncio.Event)  # set when a merge call came
    gate: asyncio.Event | None = None  # a merge call waits for it
    calls: list[tuple[Any, ...]] = field(default_factory=list)

    async def find_pull(self, owner: str, repo: str, branch: str) -> PullRequest | None:
        return self.pulls.get(branch)

    async def open_pull(
        self, owner: str, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        self.opened.append({"repo": f"{owner}/{repo}", "head": head, "base": base, "body": body})
        n = len(self.opened)
        self.pulls[head] = PullRequest(n, f"https://github.com/{owner}/{repo}/pull/{n}")
        return self.pulls[head]

    async def pull(self, owner: str, repo: str, number: int) -> PullState:
        self.calls.append(("pull", number))
        if number in self.broken:
            raise RuntimeError("GitHub answered 502")
        state = self.states[number]  # a PR with no script: KeyError, logged by the poll
        if self.unsettled:
            self.unsettled -= 1
            return replace(state, mergeable=None, mergeable_state="unknown")
        return state

    async def merge_pull(self, owner: str, repo: str, number: int, *, sha: str) -> None:
        self.calls.append(("merge_pull", number, sha))
        self.merging.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.refusal is not None:
            raise self.refusal
        self.states[number] = replace(
            self.states[number], state="closed", merged=True, merged_by="github:me", merged_at=AT
        )
        if self.lost is not None:
            raise self.lost

    async def close_pull(self, owner: str, repo: str, number: int) -> None:
        self.calls.append(("close_pull", number))
        if self.refusal is not None:
            raise self.refusal
        self.states[number] = replace(self.states[number], state="closed")
        if self.lost is not None:
            raise self.lost

    async def pull_text(self, owner: str, repo: str, number: int) -> PullText:
        return PullText("", "", [])

    async def ci_runs(self, owner: str, repo: str, sha: str) -> list[CiRun]:
        self.calls.append(("ci_runs", sha))
        return self.ci.get(sha, [])

    async def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[CiJob]:
        return self.jobs.get(run_id, [])

    async def job_log(self, owner: str, repo: str, job_id: int) -> str | None:
        return self.logs.get(job_id)

    async def statuses(self, owner: str, repo: str, sha: str) -> dict[str, str]:
        return {}

    async def set_status(
        self, owner: str, repo: str, sha: str, *, state: str, description: str, target_url: str
    ) -> None:
        self.calls.append(("set_status", sha, state, description, target_url))

    async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int:
        self.calls.append(("add_comment", number, body))
        return 100 + len(self.calls)

    async def edit_comment(self, owner: str, repo: str, comment_id: int, body: str) -> bool:
        self.calls.append(("edit_comment", comment_id, body))
        return True

    def named(self, name: str) -> list[tuple[Any, ...]]:
        return [c for c in self.calls if c[0] == name]

    def body(self, wo: str) -> str:
        return next(o["body"] for o in self.opened if o["head"] == f"meridian/{wo.lower()}")


@pytest.fixture
def host() -> Host:
    return Host()


@pytest.fixture
async def make(
    meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
    tickets: TicketService,  # noqa: F811
    engine: FakeEngine,
    host: Host,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Make]:
    made: list[DevelopmentService] = []

    def build(
        engine: FakeEngine = engine,
        parallel: int = 2,
        limits: dict[str, Limits] = LIMITS,
        poll: float = 60.0,
        set_up: bool = True,
        store: object = meridian_store,
        decisions: object = None,
        links: object = None,
        deferrals: object = None,
        promoted: object = None,
        adapters: tuple[Adapter, ...] = (),  # never the real tools: they need the network
        severity: Literal["important", "nit"] = "important",
        swift_temp: bool = True,
        app_tests: bool = False,
        local_services: bool = False,
    ) -> DevelopmentService:
        monkeypatch.setattr(development_service, "Job", partial(Job, adapters=adapters))
        sets = replace(
            settings(tmp_path, parallel),
            planted_bugs=PlantedBugsSettings(severity=severity),
            swift_temp_folder=swift_temp,
            app_tests_outside_sandbox=app_tests,
            local_services=local_services,
        )
        dev = DevelopmentService(
            store, service, tickets,  # type: ignore[arg-type]
            load_declaration(), engine, sets if set_up else None,  # type: ignore[arg-type]
            limits, poll_seconds=poll, hosts={"github.com": host}, portal_origin=ORIGIN,
            decisions=decisions, links=links, deferrals=deferrals,  # type: ignore[arg-type]
            promoted=promoted,  # type: ignore[arg-type]
            secret_files=(tmp_path / "meridian.toml",),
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
        await systems.confirm_check(repo.id, "make check", False)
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


async def test_a_wave_runs_each_work_order_through_coded_to_an_open_pr(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    remotes: Path, tmp_path: Path,
) -> None:  # fmt: skip
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    view = await view_of(dev, ready.tdd)
    assert {wo: (s, t.text) for wo, (s, t) in states(view).items() if s} == {
        W1: ("pr_open", "checking"), W1B: ("pr_open", "checking"), W3: ("pr_open", "checking"),
    }  # fmt: skip
    assert {wo: st for wo, st in states(view).items() if st[0] is None} == {
        W2: (None, Tag("none", "not started", "waits for wave 1")),
        IWO: (
            None,
            Tag(
                "none",
                "not built yet",
                "built by hand: its components are in more than one repo (api, store)",
            ),
        ),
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
    assert run.ended_at is None and run.error is None  # the PR is open: not ended
    events = await meridian_store.dev_events(run.id)
    assert [(e.kind, e.actor) for e in events][:4] == [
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
    assert (workspace.local_binding, workspace.certificate_service) == (False, False)
    assert workspace.env == Workspaces(tmp_path / "work").folder(run.id).env
    home = (".ssh", ".zsh_history", ".bash_history", ".kube", ".gnupg", ".pgpass",
            ".cargo/credentials.toml", ".m2/settings.xml", ".m2/settings-security.xml",
            ".gradle/gradle.properties", ".nuget/NuGet", ".microsoft/usersecrets", "Library/Keychains")  # fmt: skip
    assert {Path.home() / n for n in home} <= set(workspace.deny_read)
    assert tmp_path / "meridian.toml" in workspace.deny_read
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


@pytest.mark.parametrize(("name", "certificates"), [("gradlew", False), ("Shop.csproj", True)])
async def test_a_gradle_or_a_csharp_repo_gets_its_permissions(
    make: Make, ready: Integration, engine: FakeEngine, remotes: Path, name: str,
    certificates: bool,
) -> None:  # fmt: skip
    commit(remotes / "api.git", name, "build")
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    [opened] = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace)
    assert (workspace.local_binding, workspace.certificate_service) == (True, certificates)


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
    assert (w3.state, w3.error) == ("pr_open", None)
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
        assert (await run_of(meridian_store, ready.tdd, wo)).state == "pr_open", wo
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
    assert (w3.state, w3.error) == ("pr_open", None)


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
        W1: "pr_open", W1B: "pr_open", W3: "pr_open",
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
        W1: "pr_open", W1B: "pr_open", W3: "pr_open",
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
    dev.use_engine(second, settings(tmp_path, 1), LIMITS, secret_files=(tmp_path / "new.key",))
    gate.set()
    await dev.wait_idle()
    assert [s.wo for s in engine.sessions] == [W1]
    assert sorted(s.wo for s in second.sessions) == sorted([W1B, W3])
    for opened in second.opened:  # the files of the start stay refused: their tokens are in use
        denied = opened["workspace"].deny_read  # type: ignore[attr-defined]
        assert {tmp_path / "meridian.toml", tmp_path / "new.key"} <= set(denied)

    dev.use_engine(second, None, LIMITS, secret_files=())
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
    assert (w3.state, w3.error) == ("pr_open", None)
    view = await view_of(again, ready.tdd)
    [w1] = [r for r in view.runs if r.work_order == W1]
    assert w1.tag == Tag("you", "interrupted", "Meridian stopped")
    assert w1.again is not None and w1.again.on

    await again.start_again(runs[W1].id, operator())
    await again.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.base_sha) == ("pr_open", runs[W1].base_sha)
    events = await meridian_store.dev_events(run.id)
    assert ("again", "human:ianynchen") in [(e.kind, e.actor) for e in events]
    commits = [e.sha for e in events if e.kind == "commit"]
    assert commits[0] == first[W1] and len(commits) == 2  # the first session's commit stays
    clone = tmp_path / "work" / "runs" / str(run.id) / "repo"
    assert git(clone, "log", "--format=%s", "-2").splitlines() == ["add a test", "part one"]


async def session_base(store: MeridianStore, run: DevRunRow, base: str) -> None:
    """What the first session of a run stores before its agent can commit."""
    assert await store.change_run(run.id, run.state, run.state, None, base_sha=base)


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
        await session_base(meridian_store, run, await workspaces.prepare(run, api))
        made[run.work_order] = commit(workspaces.folder(run.id).repo, "src/part.py", "part one")
    assert sorted(made) == sorted([W1, W1B])

    fresh = FakeEngine()
    dev = make(engine=fresh, parallel=2)
    await dev.start()
    await dev.wait_idle()
    runs = {r.work_order: r for r in await meridian_store.dev_runs(ready.tdd)}
    assert {wo: r.state for wo, r in runs.items()} == {
        W1: "interrupted", W1B: "interrupted", W3: "pr_open",
    }  # fmt: skip
    for wo in (W1, W1B):
        assert runs[wo].stop_reason == "Meridian stopped"
        assert (await kinds(meridian_store, runs[wo].id)).count("interrupted") == 1

    await dev.start_again(runs[W1].id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open"
    commits = [e.sha for e in await meridian_store.dev_events(run.id) if e.kind == "commit"]
    assert commits[0] == made[W1] and len(commits) == 2  # the commit of the crashed session stays


async def test_serve_repairs_the_clones_before_its_first_run(
    make: Make, ready: Integration, meridian_store: MeridianStore, tmp_path: Path,
    systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    # a process that died inside `old_code`: the clone of W1 holds the code before its commit
    await make(parallel=0).start_wave(ready.tdd, 1, operator())
    found = await systems.system_named("Shop")
    assert found is not None
    [api] = [r for r in found[1] if r.name == "api"]
    workspaces = Workspaces(tmp_path / "work")
    run = await meridian_store.take_waiting(1)
    assert run is not None and run.repo_id == api.id
    base = await workspaces.prepare(run, api)
    await session_base(meridian_store, run, base)
    clone = workspaces.folder(run.id).repo
    head = commit(clone, "src/part.py", "part one")
    stuck = workspaces.old_code(run, base, head, lambda _: False)  # kept: a drop would leave it
    await stuck.__aenter__()
    assert not (clone / "src/part.py").exists()

    seen: dict[str, bool] = {}

    async def look(t: Turn) -> EngineTurn:
        seen[t.wo] = (t.cwd / "src/part.py").exists()
        return await good(t)

    fresh = FakeEngine(scripts={run.work_order: look})
    dev = make(engine=fresh, parallel=2)
    await dev.start()
    await dev.wait_idle()
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    assert seen == {run.work_order: True}
    assert not (workspaces.folder(run.id).root / ".meridian-old-code").exists()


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
        W1: "pr_open", W1B: "pr_open", W3: "pr_open",
    }  # fmt: skip


async def test_start_again_is_off_with_its_reason(
    queue: WorkQueueService, make: Make, ready: Integration, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
    tmp_path: Path,
) -> None:  # fmt: skip
    broken = FakeEngine(fail=RuntimeError("down"))
    dev = make(engine=broken, parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    dev.use_engine(broken, None, LIMITS, secret_files=())
    with pytest.raises(DevelopmentRefused, match=f"^{NOT_SET_UP}$"):
        await dev.start_again(run.id, operator())
    dev.use_engine(broken, settings(tmp_path, 3), LIMITS, secret_files=())
    await dev.pause(ready.tdd, operator())
    with pytest.raises(DevelopmentRefused, match="^Development is paused$"):
        await dev.start_again(run.id, operator())
    await dev.resume(ready.tdd, operator())
    await drop(service, meridian_store, ready.api_plan, W1B)  # the queue is out of date now
    with pytest.raises(DevelopmentRefused, match="^The queue is out of date: rebuild it first$"):
        await dev.start_again(run.id, operator())
    await queue.build(ready.tdd, operator())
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
    assert (run.state, run.gap_thread_id, run.stop_reason) == ("pr_open", None, None)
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
    assert run.state == "pr_open"
    assert (await meridian_store.dev_events(run.id))[0].actor == "meridian"
    view_ = await view_of(dev, ready.tdd)
    assert states(view_)[W1][1] == Tag("ok", "done outside Meridian")


async def test_an_order_built_by_hand_does_not_hold_the_next_wave(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    row = await meridian_store.queue(ready.tdd)
    assert row is not None
    waves = {W1: 1, IWO: 2, W1B: 3, W3: 3, W2: 4}  # no move gives a wave with only the IWO
    moved = [replace(e, wave=waves[e.work_order]) for e in row.entries]
    await meridian_store.save_queue_entries(ready.tdd, moved, row.built_at)
    await tickets_done(tickets, hub, ready.tdd, W1, W1B)
    view = await view_of(make(), ready.tdd)
    assert (view.start.wave, view.start.on) == (3, True)
    assert states(view)[IWO][1].text == "not built yet"
    assert states(view)[W1B][1] == Tag("ok", "done outside Meridian")
    assert states(view)[W3][1] == Tag("none", "not started")


async def test_the_poll_starts_a_wave_past_an_open_order_built_by_hand(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    row = await meridian_store.queue(ready.tdd)
    assert row is not None
    waves = {W1: 1, IWO: 2, W1B: 3, W3: 3, W2: 4}
    moved = [replace(e, wave=waves[e.work_order]) for e in row.entries]
    await meridian_store.save_queue_entries(ready.tdd, moved, row.built_at)
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await tickets_done(tickets, hub, ready.tdd, W1)
    await dev.poll_once()
    await dev.wait_idle()
    runs = {r.work_order for r in await meridian_store.dev_runs(ready.tdd)}
    assert runs == {W1, W1B, W3}  # not the order built by hand, and not wave 4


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
    assert (await run_of(meridian_store, ready.tdd, W2)).state == "pr_open"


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
    assert states(view)[W1] == ("pr_open", Tag("ok", "done outside Meridian"))

    reads.clear()
    hub.refuse.add("github.com")  # a ticket that cannot be read is not done
    view = await view_of(eager, ready.tdd)
    assert sorted(reads) == sorted([W1B, W3])
    assert states(view)[W1B][1].text == "checking"


async def test_a_run_whose_work_order_left_the_plan_stops(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    async def broken(ask: Ask) -> dict[str, object] | None:
        raise RuntimeError("the reviewer broke")

    engine.reviews[W1B] = broken  # a failed run (no PR) is stopped by the poll
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.stop_reason) == ("stopped", "The work order left the plan")
    assert (await kinds(meridian_store, run.id))[-1] == "stopped"
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"


async def drop_item(
    service: AuthoringService, store: MeridianStore, plan: UUID, section: str, block: str,  # noqa: F811
) -> None:  # fmt: skip
    """Delete an item of the plan."""
    base = await store.latest_revision(plan)
    assert base is not None
    run = await service.start_run(plan, "revise", base.id)
    change = {"section": section, "action": "delete", "block_id": block}
    await service.submit_suggestions(
        plan, [("Not needed.", [change])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan)


async def one_repo(store: MeridianStore) -> RepoRow:
    """Each module that has a repo is in api. Systems has no action that moves one."""
    api = next(r for r in await store.repos() if r.name == "api")
    async with store._tx() as conn:
        await conn.execute(
            store._q("UPDATE {s}.module SET repo_id = %s WHERE repo_id IS NOT NULL"), (api.id,)
        )
    return api


@pytest.mark.unreviewed
async def test_the_integration_order_of_a_system_with_one_repo_runs_as_the_others(
    make: Make, queued: Integration, tickets: TicketService, hub: Hub,  # noqa: F811
    systems: SystemsService, remotes: Path, meridian_store: MeridianStore,  # noqa: F811
    service: AuthoringService, tmp_path: Path, engine: FakeEngine,  # noqa: F811
) -> None:  # fmt: skip
    api = await one_repo(meridian_store)
    await press(tickets, queued.tdd)
    await systems.confirm_check(api.id, "make check", False)
    decided = _Decided([SimpleNamespace(decision_id="d1", outcome="Use X", scenario="s")])
    dev = make(**decided.parts)
    view = await view_of(dev, queued.tdd)
    assert states(view)[IWO] == (None, Tag("none", "not started", "waits for wave 1"))
    await tickets_done(tickets, hub, queued.tdd, W1, W1B, W2, W3)
    await dev.start_wave(queued.tdd, 3, operator())  # a wave with only the integration order
    await dev.wait_idle()
    run = await run_of(meridian_store, queued.tdd, IWO)
    assert (run.component, run.repo_id, run.branch) == (
        "integration", api.id, f"meridian/{IWO.lower()}",
    )  # fmt: skip
    root = folder_of(tmp_path, run)
    brief = (root / "brief.md").read_text()
    assert "## Scenarios" in brief and "Store asks Api for the orders." in brief
    assert "- `make e2e`" in brief
    assert "Not found" not in brief and "Questions for the review" not in brief
    assert {f.name for f in (root / "record").iterdir()} == {
        "tdd.md", "frd.md", "prd.md", f"low-level-tdd-{C1}.md", f"low-level-tdd-{C2}.md",
    }  # fmt: skip
    low = (root / "record" / f"low-level-tdd-{C2}.md").read_text()
    header = (await latest(meridian_store, queued.low[C2])).document_header
    assert header in low
    assert dev._job is not None
    coder = CodingRun(meridian_store, service, load_declaration(), run, api, dev._job)
    made = await coder.read_brief(decisions=False)
    assert "Questions for the review" not in made.text and made.checks == ["make e2e"]
    asks = {(a.kind, "Questions for the review" in a.prompt) for a in engine.asks if a.wo == IWO}
    assert asks == {("review", True), ("lens", True), ("check", False)}  # not the decision check
    assert SYS in made.proof

    await dev.poll_once()
    assert (await run_of(meridian_store, queued.tdd, IWO)).stop_reason != LEFT

    # the plan gets another integration work order in place of this one
    plan = await latest(meridian_store, queued.plan)
    [old] = plan.structured["integration-work-orders"]
    await add(service, meridian_store, queued.plan, "integration-work-orders",
              {"title": "Again", "goal": "Again.", "proof": [SYS], "waits": [W1, W1B, W2]})  # fmt: skip
    await drop_item(service, meridian_store, queued.plan, "integration-work-orders",
                    old["block_id"])  # fmt: skip
    await reviewed_all(service, queued.plan)
    await ratify(service, meridian_store, queued.plan)
    await dev.poll_once()
    run = await run_of(meridian_store, queued.tdd, IWO)
    assert (run.state, run.stop_reason) == ("stopped", LEFT)


# -- the open PRs


def green(run: DevRunRow) -> PullState:
    """The PR of `run` open at the run's head, mergeable (the repo has no CI: the gate counts)."""
    assert run.head_sha is not None
    return PullState("open", False, None, None, run.head_sha, True, "clean")


async def open_runs(store: MeridianStore, tdd: UUID) -> list[DevRunRow]:
    return [r for r in await store.dev_runs(tdd) if r.state == "pr_open"]


async def test_the_poll_gives_an_open_pr_its_verdict(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    host.states[run.pr_number] = green(run)  # the other PRs have no script: their poll fails
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.verdict, run.verdict_sha) == ("pr_open", "passes", run.head_sha)
    link = f"{ORIGIN}/projects/{await project_of(service, ready.tdd)}/plans"
    assert host.named("set_status") == [
        ("set_status", run.head_sha, "success", "Passes: ready to merge", link)
    ]
    [(_, number, body)] = host.named("add_comment")
    assert number == run.pr_number and body.startswith("<!-- meridian-verdict -->")
    view = await view_of(dev, ready.tdd)
    assert states(view)[W1] == ("pr_open", Tag("you", "passes", "ready to merge"))
    assert states(view)[W3] == ("pr_open", Tag("work", "checking", "CI is running"))


AT = datetime(2026, 12, 12, 9, 30, tzinfo=UTC)


async def merge_all(store: MeridianStore, host: Host, tdd: UUID) -> None:
    """Each open PR of the TDD is merged on GitHub by octocat."""
    for run in await open_runs(store, tdd):
        assert run.pr_number is not None
        host.states[run.pr_number] = replace(
            green(run), state="closed", merged=True, merged_by="github:octocat", merged_at=AT
        )


async def ticket_of(tickets: TicketService, tdd: UUID, wo: str) -> str:  # noqa: F811
    """The URL of the made ticket of `wo`."""
    read = await tickets.read(tdd)
    assert read is not None
    [url] = [r.url for r in read.links if r.work_order == wo and r.state == "made"]
    assert url is not None
    return url


def folder_of(tmp_path: Path, run: DevRunRow) -> Path:
    return Workspaces(tmp_path / "work").folder(run.id).root


async def test_a_merge_seen_at_the_first_poll_starts_the_next_wave(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    tickets: TicketService, hub: Hub, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await dev.aclose()
    await merge_all(meridian_store, host, ready.tdd)  # on GitHub, while Meridian is stopped
    before = await run_of(meridian_store, ready.tdd, W1)
    assert folder_of(tmp_path, before).exists()
    dev = make()
    await dev.start()
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.merged_by, run.merged_at) == ("merged", "github:octocat", AT)
    assert run.ended_at is not None and (await kinds(meridian_store, run.id))[-1] == "merged"
    url = await ticket_of(tickets, ready.tdd, W1)
    assert [c for c in hub.of("complete") if c[1] == url] == [
        ("complete", url, f"Merged in {run.pr_url}")
    ]
    assert not folder_of(tmp_path, run).exists()
    w2 = await run_of(meridian_store, ready.tdd, W2)  # the same poll started wave 2
    first = (await meridian_store.dev_events(w2.id))[0]
    assert (first.kind, first.actor) == ("started", "meridian")
    await dev.wait_idle()


async def test_advance_starts_the_next_wave_and_fills_the_slots(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await tickets_done(tickets, hub, ready.tdd, W1, W1B, W3)
    await dev._advance(ready.tdd)
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W2)).state == "pr_open"


async def test_a_paused_queue_starts_nothing_after_a_merge(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    tickets: TicketService, hub: Hub, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await merge_all(meridian_store, host, ready.tdd)
    await dev.pause(ready.tdd, operator())
    await dev.poll_once()
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "merged" and not folder_of(tmp_path, run).exists()
    assert hub.status[await ticket_of(tickets, ready.tdd, W1)] == "done"
    assert W2 not in [r.work_order for r in await meridian_store.dev_runs(ready.tdd)]


async def test_a_pr_closed_on_github_is_not_started_again(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host
) -> None:
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    for run in await open_runs(meridian_store, ready.tdd):
        assert run.pr_number is not None
        merged = run.work_order != W1
        host.states[run.pr_number] = replace(green(run), state="closed", merged=merged)
    await dev.poll_once()  # the runs end
    await dev.poll_once()  # wave 1 is not complete, and its closed run does not start again
    await dev.wait_idle()
    runs = await meridian_store.dev_runs(ready.tdd)
    assert [r.state for r in runs if r.work_order == W1] == ["closed"]
    assert W2 not in [r.work_order for r in runs]
    assert states(await view_of(dev, ready.tdd))[W1] == (
        "closed", Tag("none", "closed", "the wave waits for its ticket"),
    )  # fmt: skip
    page = await dev.work_order(ready.tdd, W1)
    assert page is not None and page.tag == Tag("none", "closed", "the wave waits for its ticket")


async def test_a_pr_open_run_whose_work_order_left_the_plan_stops_with_a_comment(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    before = await run_of(meridian_store, ready.tdd, W1B)
    assert before.state == "pr_open" and before.pr_number is not None
    host.states[before.pr_number] = green(before)
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.stop_reason) == ("stopped", "The work order left the plan")
    assert run.ended_at is not None and run.verdict is None  # stopped before the watch
    assert (await kinds(meridian_store, run.id))[-1] == "stopped"
    assert host.named("add_comment") == [(
        "add_comment", before.pr_number,
        "Meridian stopped this run: the work order left the plan. Close this PR.",
    )]  # fmt: skip
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"


async def test_a_stopped_run_with_a_pr_is_read_only_for_its_end(
    queue: WorkQueueService, make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    service: AuthoringService, systems: SystemsService, tickets: TicketService,  # noqa: F811
    hub: Hub, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await with_ci(systems)
    before = await run_of(meridian_store, ready.tdd, W1B)
    assert before.pr_number is not None
    host.states[before.pr_number] = green(before)
    await drop(service, meridian_store, ready.api_plan, W1B)
    await queue.build(ready.tdd, operator())  # the queue has no W1B now
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1B)).state == "stopped"
    host.calls.clear()
    await dev.poll_once()
    numbers = {r.pr_number for r in await meridian_store.dev_runs(ready.tdd)}
    # the other PRs have no script: their poll ends at the read
    assert sorted(host.calls) == sorted(("pull", n) for n in numbers)
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.verdict) == ("stopped", None)

    host.states[before.pr_number] = replace(green(before), state="closed")
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert run.state == "closed" and not folder_of(tmp_path, run).exists()
    # no wave of the queue waits for it
    assert states(await view_of(dev, ready.tdd))[W1B] == ("closed", Tag("none", "closed"))
    page = await dev.work_order(ready.tdd, W1B)
    assert page is not None and page.tag == Tag("none", "closed")
    # its made ticket, though the queue has no W1B
    url = await ticket_of(tickets, ready.tdd, W1B)
    text = (
        f"The PR was closed without a merge: {run.pr_url}."
        " Close this ticket when the work is merged in another PR."
    )
    assert hub.of("comment")[-1] == ("comment", url, text)
    host.calls.clear()
    await dev.poll_once()
    assert ("pull", run.pr_number) not in host.calls  # an ended run is not read again


async def test_the_newest_made_ticket_of_a_work_order_that_left_the_queue(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService,  # noqa: F811
) -> None:  # fmt: skip
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    read = await tickets.read(ready.tdd)
    assert read is not None
    [link] = [r for r in read.links if r.work_order == W1]
    assert link.made_at is not None
    newer = replace(link, target="github.com/acme/new", made_at=link.made_at + timedelta(days=1))
    moved = replace(newer, state="moved", made_at=link.made_at + timedelta(days=2))
    links = [link, newer, moved]
    assert _ticket(replace(read, links=links), run) == link  # its present target
    assert _ticket(replace(read, links=links, orders=[]), run) == newer


async def test_the_taker_waits_for_the_lock(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    await make_due(meridian_store, run)
    async with dev._prs:
        fill = asyncio.create_task(dev._fill())
        done, _ = await asyncio.wait({fill}, timeout=0.5)
        assert not done
        assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"
    await fill
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W1)).rounds_post == 1


async def test_a_run_that_ended_while_the_poll_waited_is_not_ended_twice(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    tickets: TicketService, hub: Hub, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    host.states[run.pr_number] = replace(green(run), state="closed")
    read, seen = tickets.read, asyncio.Event()

    async def spy(tdd_id: UUID) -> object:
        try:
            return await read(tdd_id)
        finally:
            seen.set()

    monkeypatch.setattr(tickets, "read", spy)  # the poll reads the queue after the runs
    before = len(hub.calls)
    async with dev._prs:
        poll = asyncio.create_task(dev.poll_once())
        await asyncio.wait_for(seen.wait(), 30)
        assert await meridian_store.change_run(
            run.id, "pr_open", "closed", NewEvent("meridian", "closed")
        )
    await poll
    assert hub.calls[before:] == []
    assert (await kinds(meridian_store, run.id)).count("closed") == 1


async def test_a_pr_comment_that_fails_leaves_the_run_stopped(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    async def refused(*args: object) -> int:
        raise RuntimeError("GitHub answered 502")

    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    monkeypatch.setattr(host, "add_comment", refused)
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.stop_reason) == ("stopped", "The work order left the plan")
    assert "the PR comment cannot be posted: GitHub answered 502" in caplog.text


async def test_an_error_on_one_pr_does_not_stop_the_others(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host
) -> None:
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    first, *others = await open_runs(meridian_store, ready.tdd)  # in the order of the poll
    assert first.pr_number is not None and others
    host.broken.add(first.pr_number)
    for run in others:
        assert run.pr_number is not None
        host.states[run.pr_number] = green(run)
    await dev.poll_once()
    assert (await meridian_store.dev_run(first.id)).verdict is None  # type: ignore[union-attr]
    for run in others:
        assert (await meridian_store.dev_run(run.id)).verdict == "passes"  # type: ignore[union-attr]


async def test_after_a_restart_an_open_pr_is_polled_again(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host
) -> None:
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    host.states[run.pr_number] = green(run)
    again = make()
    await again.start()
    await again.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.verdict) == ("pr_open", "passes")


# -- fix rounds


def finding(run: DevRunRow) -> FindingRow:
    return FindingRow(
        uuid4(), run.id, "pre_pr", 1, "reviewer", "important", "src/a.py", 3, "x = 1",
        "S1", "wrong", {}, "open", None, None, None, None,
    )  # fmt: skip


async def fixing(
    make: Make, ready: Integration, store: MeridianStore, service: AuthoringService,  # noqa: F811
    queue: WorkQueueService, tickets: TicketService, tier: str = "standard",  # noqa: F811
) -> tuple[CodingRun, DevRunRow]:  # fmt: skip
    """A run of W1 at `tier` (its PR open) put in `fixing`, and the CodingRun that fixes it."""
    await queue.set_tier(ready.tdd, ready.api_plan, W1, tier)
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(store, ready.tdd, W1)
    assert (run.tier_start, run.tier_now) == (tier, tier)
    assert await store.change_run(run.id, run.state, "fixing", NewEvent("meridian", "fixing"))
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
            "proof": [],
            "changed_tests": [],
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
    queue: WorkQueueService, make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService, tmp_path: Path,  # noqa: F811
    tier: str, profile: str, bump: str,
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, queue, tickets, tier)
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

    sha.clear()
    assert (await coding.fix(4, [f])).failed is None  # a fresh session again, at the same tier
    four = engine.opened[n + 2]
    last = await run_of(meridian_store, ready.tdd, W1)
    assert last.tier_now == bump and four["session_id"] == last.session_id != got.session_id
    assert four["workspace"].profile == three["workspace"].profile  # type: ignore[attr-defined]
    bumps = [e.detail for e in await meridian_store.dev_events(run.id) if e.kind == "tier_bump"]
    assert bumps == ([] if bump == tier else [{"from": tier, "to": bump, "round": 3}])


async def test_fix_round_3_bumps_from_the_base_tier(
    queue: WorkQueueService, make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService,  # noqa: F811
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, queue, tickets, "small")
    f = finding(run)
    sha: list[str] = []
    engine.scripts[W1] = fixed_with_commit(sha, [f.id])
    n = len(engine.sessions)
    assert run.head_sha is not None and run.head_sha != run.base_sha
    out = await coding.fix(3, [f], base_tier="standard", base=run.head_sha)
    assert out.failed is None
    got = await run_of(meridian_store, ready.tdd, W1)
    assert got.tier_now == "complex"
    bumps = [e.detail for e in await meridian_store.dev_events(run.id) if e.kind == "tier_bump"]
    assert bumps == [{"from": "small", "to": "complex", "round": 3}]
    assert engine.sessions[n].prompts[0] == code_fresh_prompt(
        3, 3, 5, str(coding._folder.brief), str(coding._folder.report), run.head_sha,
        findings_text([f]), "", "Docker: no. Local services: no.",
    )  # fmt: skip


async def test_a_fix_round_past_its_time_cap_fails_with_its_line(
    queue: WorkQueueService, make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService,  # noqa: F811
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, queue, tickets)
    coding._job = replace(coding._job, limits={"code": Limits(time_cap_seconds=1, tool_calls=9)})

    async def slow(t: Turn) -> EngineTurn:
        await asyncio.Event().wait()  # the time cap ends it
        raise AssertionError

    engine.scripts[W1] = slow
    n = len(engine.sessions)
    out = await coding.fix(1, [finding(run)])
    assert out == FixOutcome({}, "The session reached its time limit of 1 seconds.")
    assert engine.sessions[n].closed


async def test_round_two_resumes_and_a_lost_session_starts_a_new_one(
    queue: WorkQueueService, make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService, tickets: TicketService,  # noqa: F811
) -> None:  # fmt: skip
    coding, run = await fixing(make, ready, meridian_store, service, queue, tickets)
    f = finding(run)
    sha: list[str] = []
    good_turn = fixed_with_commit(sha, [f.id])

    async def lost_then_bad_then_good(t: Turn) -> EngineTurn:
        if t.session is engine.sessions[n] and t.n == 1:
            return EngineTurn(False, None, "API refusal", {}, session_lost=True)
        if t.n == 1:  # the new session: a bad answer first, the repair turn then
            return EngineTurn(
                True, {"answers": [], "tests": [], "proof": [], "changed_tests": []}, None, {}
            )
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
        findings_text([f]), "", "Docker: no. Local services: no.",
    )  # fmt: skip
    assert s2.prompts[1].startswith("Meridian checked your answer")  # the repair turn


# -- the review loop

MILESTONES = ("coded", "review", "gate", "push", "pr_opened")


def tool(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}")
    path.chmod(0o755)


Tools = Callable[..., Path]


@pytest.fixture(autouse=True)
def gate_tools(tools: Tools) -> None:
    """The fake gate tools for each test: a coded run goes on, by a clean review and the gate,
    to an open PR."""
    tools()


@pytest.fixture
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tools:
    """Fake `srt`, `gitleaks` and `semgrep` first on `PATH`. The fake `srt` runs in the run's
    clone: it fails once for the work order `fail` and sleeps for the work order `hold`. It runs
    the commands of the proof tests; each other command is green."""

    def install(fail: str = "", hold: str = "") -> Path:
        path = tmp_path / "bin"
        path.mkdir(exist_ok=True)
        srt = "wo=$(head -1 ../brief.md)\n"
        if hold:
            srt += f'case "$wo" in *"{hold}:"*) sleep 60;; esac\n'
        if fail:
            srt += (
                f'case "$wo" in *"{fail}:"*) [ -f ../failed ] || '
                '{ touch ../failed; echo "1 test failed"; exit 1; };; esac\n'
            )
        tool(path, "srt", srt + RUNS_PROOF + "exit 0\n")
        tool(
            path,
            "gitleaks",
            'while [ $# -gt 0 ]; do [ "$1" = --report-path ] && printf "[]" > "$2"; shift; done\n',
        )
        tool(path, "semgrep", 'printf \'{"results": [], "errors": []}\'\n')
        monkeypatch.setenv("PATH", f"{path}{os.pathsep}{os.environ['PATH']}")
        return path

    return install


def important(ask: Ask, severity: str = "important") -> dict[str, object]:
    return {
        "severity": severity, "path": "tests/test_it.py", "line": 1,
        "quote": ask.line("tests/test_it.py"), "scenario": "S1 fails", "why": "wrong",
        "proof": None,
    }  # fmt: skip


def reviewing(**by_kind: dict[str, object]) -> Reviewing:
    async def script(ask: Ask) -> dict[str, object] | None:
        return by_kind.get(ask.kind)

    return script


def raising(severity: str = "important") -> Reviewing:
    """A review with one finding on the first line of the coder's test."""

    async def script(ask: Ask) -> dict[str, object] | None:
        return (
            {"spec": [], "findings": [important(ask, severity)]} if ask.kind == "review" else None
        )

    return script


async def milestones(store: MeridianStore, run_id: UUID) -> list[str]:
    return [k for k in await kinds(store, run_id) if k in MILESTONES]


async def project_of(service: AuthoringService, document_id: UUID) -> UUID:  # noqa: F811
    while (parent := (await service.document_view(document_id)).document.parent_id) is not None:
        document_id = parent
    return document_id


async def run_wave(make: Make, ready: Integration, **kw: object) -> DevelopmentService:
    dev = make(**kw)
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    return dev


@pytest.mark.parametrize("on", [True, False])
async def test_each_command_of_a_swift_repo_gets_the_temp_folder_with_the_switch_on(
    make: Make, ready: Integration, engine: FakeEngine, remotes: Path, tools: Tools,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on: bool,
) -> None:  # fmt: skip
    # one part without it would be red in each Swift repo, and the switch must reach each part
    monkeypatch.setattr("meridian.application.development.workspace.user_temp", lambda: TEMP)
    commit(remotes / "api.git", "Package.swift", "build")
    seen = tmp_path / "seen"
    seen.mkdir()
    tool(
        tools(), "srt",
        f'printf "%s" "$5" > "{seen}/$$"\ncp "$2" "{seen}/$$.json"\n{RUNS_PROOF}exit 0\n',
    )  # fmt: skip

    async def reviews(ask: Ask) -> dict[str, object] | None:
        assert ask.run is not None
        await ask.run(command="echo reviewer", files=[])
        return None

    engine.reviews[W1] = reviews
    await run_wave(make, ready, swift_temp=on)
    [opened] = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace)
    root = workspace.cwd.parent
    # not in `writable`: that also opens the Write tool, which does not run in the sandbox
    assert workspace.writable == (root,)
    assert workspace.sandbox_writable == (SWIFT_GLOBS if on else ())
    write: dict[str, set[tuple[str, ...]]] = {}
    for path in seen.glob("*.json"):
        folders = json.loads(path.read_text())["filesystem"]["allowWrite"]
        if folders[0] == str(root):
            command = path.with_suffix("").read_text().split("; ")[-1]
            write.setdefault(command, set()).add(tuple(folders))
    assert {"make check", "echo reviewer"} <= write.keys()
    expected = (str(root), *(SWIFT_GLOBS if on else ()))
    assert set().union(*write.values()) == {expected}


async def test_a_saved_swift_switch_does_not_change_the_step_that_goes(
    make: Make, ready: Integration, engine: FakeEngine, remotes: Path, tools: Tools,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    # each step of a work order (the coding, the review with its gate) takes the settings at its start
    monkeypatch.setattr("meridian.application.development.workspace.user_temp", lambda: TEMP)
    commit(remotes / "api.git", "Package.swift", "build")
    seen = tmp_path / "seen"
    seen.mkdir()
    tool(
        tools(), "srt",
        f'case "$5" in *"echo after"*) cp "$2" "{seen}/after.json";; esac\n{RUNS_PROOF}exit 0\n',
    )  # fmt: skip
    reviewing, saved = asyncio.Event(), asyncio.Event()

    async def reviews(ask: Ask) -> dict[str, object] | None:
        assert ask.run is not None
        reviewing.set()
        await saved.wait()
        await ask.run(command="echo after", files=[])
        return None

    engine.reviews[W1] = reviews
    dev = make(parallel=1)
    await dev.start_wave(ready.tdd, 1, operator())
    await asyncio.wait_for(reviewing.wait(), 30)
    second = FakeEngine()
    dev.use_engine(
        second, replace(settings(tmp_path, 1), swift_temp_folder=False), LIMITS, secret_files=()
    )
    saved.set()
    await dev.wait_idle()
    after = json.loads((seen / "after.json").read_text())["filesystem"]["allowWrite"]
    assert SWIFT_GLOBS[0] in after
    [opened] = [o for s, o in zip(second.sessions, second.opened, strict=True) if s.wo == W1B]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace)
    assert workspace.sandbox_writable == ()


class _Decided:
    """The decision parts of a job (`parts`): a `RunDecisions` that gives `found` for each work
    order, with no link and no deferral."""

    def __init__(self, found: list[Any]) -> None:
        self.found, self.asked = found, []

    async def for_work_order(self, tdd_id: UUID, component: str) -> list[Any]:
        self.asked.append((tdd_id, component))
        return self.found

    async def among(self, decisions: list[Any]) -> list[LinkedDecision]:
        return [LinkedDecision(d, (), ()) for d in decisions]

    async def of_repo(self, repo_id: UUID, decisions: object) -> list[Any]:
        return []

    @property
    def parts(self) -> dict[str, Any]:
        return {"decisions": self, "links": self, "deferrals": self}


async def test_the_brief_of_a_coding_run_has_the_decisions_in_force(
    make: Make, ready: Integration, meridian_store: MeridianStore, tmp_path: Path,
    engine: FakeEngine,
) -> None:  # fmt: skip
    decided = _Decided([SimpleNamespace(decision_id="d1", outcome="Use X", scenario="s")])
    await run_wave(make, ready, **decided.parts)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert decided.asked and decided.asked[0][0] == ready.tdd
    brief = (folder_of(tmp_path, run) / "brief.md").read_text()
    assert "## Decisions in force\n\n```\n- d1: Use X (context: s)\n```" in brief
    # the review before the PR does not get the part: the decision check judges them
    reviews = [a for a in engine.asks if a.wo == W1 and a.kind == "review"]
    assert reviews and all("Decisions in force" not in a.prompt for a in reviews)


async def test_a_coding_run_that_cannot_obey_a_decision_stops_with_its_id(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    gap = {"missing": "d1 forbids X, and the work order needs X.", "touches": "Item of the work order.",
           "question": "Follow d1 or the work order?"}  # fmt: skip

    async def asks(t: Turn) -> EngineTurn:
        commit(t.cwd, "src/part.py", "part one")
        return answer([], status="design_gap", gap=gap)

    engine.scripts[W1] = asks
    decided = _Decided([SimpleNamespace(decision_id="d1", outcome="Use X", scenario="s")])
    await run_wave(make, ready, **decided.parts)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.gap_document_id) == ("stopped", ready.low[C1])
    assert run.gap_thread_id is not None
    [message] = [
        m for m in await service.thread_messages(ready.low[C1]) if m.thread_id == run.gap_thread_id
    ]
    assert "d1 forbids X" in message.body


async def test_the_brief_has_no_decisions_part_without_run_decisions(
    make: Make, ready: Integration, meridian_store: MeridianStore, tmp_path: Path
) -> None:
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert "Decisions in force" not in (folder_of(tmp_path, run) / "brief.md").read_text()


async def test_a_clean_review_goes_through_the_gate_to_an_open_pr(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools, remotes: Path, service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.error, run.rounds_pre) == ("pr_open", None, 0)
    assert await milestones(meridian_store, run.id) == list(MILESTONES)
    pull = host.pulls[run.branch]
    assert (run.pr_number, run.pr_url) == (pull.number, pull.url) and run.ended_at is None
    assert [o["head"] for o in host.opened].count(run.branch) == 1
    assert run.reviewed_sha == run.head_sha == git(remotes / "api.git", "rev-parse", run.branch)
    assert engine.of_kind(W1) == ["review"]
    assert {a.profile for a in engine.asks} == {"opus"}  # one tier above `standard`
    body = host.body(W1)
    project = await project_of(service, ready.tdd)
    assert f"In Meridian: {ORIGIN}/projects/{project}/plans" in body
    assert "## Pre-PR review" in body and "Fix rounds: 0 of 5" in body
    view = await view_of(dev, ready.tdd)
    [row] = [r for r in view.runs if r.work_order == W1]
    assert (row.tag, row.pr_url) == (Tag("work", "checking", "CI is running"), pull.url)
    assert view.running == 0


@pytest.mark.unreviewed
async def test_the_unreviewed_mark_gives_the_pr_to_the_pr_review(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
) -> None:  # fmt: skip
    seen: list[tuple[str, str | None]] = []

    async def lens(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "lens":
            run = await run_of(meridian_store, ready.tdd, W1)
            seen.append((run.state, run.pr_review_sha))
        return None

    engine.reviews[W1] = lens
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    # the PR opened with no review set: the taker gave it to the PR review, which set it
    assert seen and set(seen) == {("pr_review", None)}
    assert run.pr_number is not None and run.pr_review_sha == run.head_sha


@pytest.mark.unreviewed
async def test_a_pr_review_run_goes_through_pr_review(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.pr_review_sha) == ("pr_open", run.head_sha)
    assert engine.of_kind(W1) == ["review", "lens", "lens", "lens"]
    [review] = [
        e for e in await meridian_store.dev_events(run.id)
        if e.kind == "review" and e.detail.get("stage") == "pr"
    ]  # fmt: skip
    assert review.sha == run.head_sha
    assert review.detail["lenses"] == ["correctness", "spec", "security"]
    assert (await view_of(dev, ready.tdd)).running == 0  # the slot is free


@pytest.mark.unbriefed
async def test_a_passing_run_gets_one_brief_per_head(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host,
) -> None:  # fmt: skip
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    host.states[run.pr_number] = green(run)
    await dev.poll_once()
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.verdict, run.brief_sha) == ("pr_open", "passes", run.head_sha)
    assert engine.of_kind(W1).count("brief") == 1
    await dev.poll_once()
    await dev.wait_idle()
    assert engine.of_kind(W1).count("brief") == 1


async def test_an_important_finding_starts_a_round_and_the_re_review_closes_it(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    engine.reviews[W1] = raising()
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.severity, f.state, f.closed_sha) == (
        "reviewer", "important", "fixed", run.head_sha,
    )  # fmt: skip
    assert engine.of_kind(W1) == ["review", "re_review"]
    [re_review] = [a for a in engine.asks if a.wo == W1 and a.kind == "re_review"]
    assert re_review.ids == [str(f.id)]
    events = await meridian_store.dev_events(run.id)
    [fix] = [e for e in events if e.kind == "fix"]
    assert fix.detail["finding"] == str(f.id) and fix.detail["round"] == 1
    assert [e.detail.get("round") for e in events if e.kind == "review"] == [None, 1]


@pytest.mark.parametrize("proven", [True, False])
async def test_a_proven_finding_goes_into_a_fix_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore, proven: bool,
) -> None:  # fmt: skip
    files = [{"path": "tests/repro.sh", "text": "echo refund 10000\n"}]
    seen: list[str] = []
    left: list[str] = []

    async def proves(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        assert ask.run is not None
        seen.append(await ask.run(command="sh tests/repro.sh", files=files))
        proof = {"run": 1, "line": "refund 10000", "expected": "at most 5000"}
        found = important(ask) | {"proof": proof if proven else None}
        return {"spec": [], "findings": [found]}

    async def looks(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            left.append(git(t.cwd, "status", "--porcelain", "--ignored"))
        return await good(t)

    engine.reviews[W1], engine.scripts[W1] = proves, looks
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert seen == ["run 1: exit 0\nrefund 10000"]
    assert left == [""]  # the fix round started in a clone with no repro file
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    [f] = await meridian_store.findings(run.id)
    assert (f.severity, f.state) == ("important", "fixed")
    proof = {
        "command": "sh tests/repro.sh", "files": files, "line": "refund 10000",
        "expected": "at most 5000", "exit": 0, "output": seen[0],
    }  # fmt: skip
    assert f.detail == ({"proof": proof} if proven else {})


async def test_the_proof_reaches_the_coder_and_the_re_review_and_still_runs(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tmp_path: Path,
) -> None:  # fmt: skip
    text = "cap = 5000\nfor paid in (10000,):\n    if paid > cap:\n        print('refund',  paid)\n"
    files = [{"path": "tests/new/repro.py", "text": text}]
    again: list[str] = []

    async def proves(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        assert ask.run is not None
        await ask.run(command="sh -c 'python3 tests/new/repro.py'", files=files)
        proof = {"run": 1, "line": "refund 10000", "expected": "at most 5000"}
        return {"spec": [], "findings": [important(ask) | {"proof": proof}]}

    async def reproduces(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            [given] = found_in(t.prompt)
            for file in given["proven_by"]["files"]:
                path = tmp_path / "again" / file["path"]
                path.parent.mkdir(parents=True)
                path.write_text(file["text"])
            done = await asyncio.to_thread(
                subprocess.run, given["proven_by"]["command"], shell=True, cwd=tmp_path / "again", check=True,
                capture_output=True, text=True,
            )  # fmt: skip
            again.append(done.stdout)
        return await good(t)

    engine.reviews[W1], engine.scripts[W1] = proves, reproduces
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert f.state == "fixed" and again == ["refund 10000\n"]
    [re_review] = [a for a in engine.asks if a.wo == W1 and a.kind == "re_review"]
    [given] = found_in(re_review.prompt)
    assert given["proven_by"] == f.detail["proof"]
    assert (given["proven_by"]["files"], given["proven_by"]["line"]) == (files, "refund 10000")


@pytest.mark.parametrize(
    ("tier", "end"), [("standard", "complex"), ("small", "standard"), ("complex", "complex")]
)
async def test_round_three_bumps_the_tier_once_and_the_cap_leaves_findings_open(
    queue: WorkQueueService, make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, service: AuthoringService, tier: str, end: str,  # noqa: F811
) -> None:  # fmt: skip
    await queue.set_tier(ready.tdd, ready.api_plan, W1, tier)

    async def stays(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "review":
            return {"spec": [], "findings": [important(ask)]}
        verdicts = [{"id": i, "verdict": "not_addressed", "note": "still"} for i in ask.ids]
        return {"verdicts": verdicts, "new": []}

    engine.reviews[W1] = stays
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre, run.tier_now) == ("pr_open", 5, end)
    [f] = await meridian_store.findings(run.id)
    assert f.state == "open"
    assert engine.of_kind(W1) == ["review", *["re_review"] * 5]
    bumps = [
        (e.detail["round"], e.detail["from"], e.detail["to"])
        for e in await meridian_store.dev_events(run.id)
        if e.kind == "tier_bump"
    ]
    assert bumps == ([] if end == tier else [(3, tier, end)])
    assert run.tier_pr == end  # the tier when the PR opened: the rounds after it bump from it
    # rounds 3, 4 and 5: each a fresh session at the new tier
    fixes = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1][1:]
    assert len({o["session_id"] for o in fixes[2:]}) == 3
    assert {o["workspace"].profile for o in fixes[2:]} == {settings(Path("/")).coder[end]}  # type: ignore[attr-defined,index]
    body = host.body(W1)
    assert "## Open findings" in body and "S1 fails" in body
    assert "Fix rounds: 5 of 5" in body


async def test_a_dispute_is_answered_once_and_is_not_a_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip

    async def disputes(t: Turn) -> EngineTurn:
        return fix_answer(t, "disputed") if t.session.schema is FIX_SCHEMA else await good(t)

    engine.scripts[W1] = disputes
    engine.reviews[W1] = raising()
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 0)
    [f] = await meridian_store.findings(run.id)
    assert (f.state, f.dispute, f.answer) == (
        "dispute_rejected", "src/a.py:1 holds it", "the defect stands",
    )  # fmt: skip
    assert engine.of_kind(W1) == ["review", "answer"]
    trail = await kinds(meridian_store, run.id)
    assert trail.count("dispute") == 1 and trail.count("dispute_answer") == 1
    assert "fix" not in trail


async def test_a_dispute_with_a_new_commit_gets_a_re_review_of_that_commit(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    shas: list[str] = []

    async def disputes_with_a_test(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            shas.append(commit(t.cwd, "tests/test_proof.py", "a test for the dispute"))
            return fix_answer(t, "disputed")
        return await good(t)

    engine.scripts[W1] = disputes_with_a_test
    engine.reviews[W1] = raising()
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 0)  # a dispute is not a round
    assert engine.of_kind(W1) == ["review", "answer", "re_review"]
    [re_review] = [a for a in engine.asks if a.wo == W1 and a.kind == "re_review"]
    assert "a test for the dispute" in re_review.prompt
    assert run.reviewed_sha == shas[0] == run.head_sha


async def test_a_fixed_spec_finding_counts_its_entry_as_met_in_the_pr_body(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools,
) -> None:  # fmt: skip
    spec = [{"ref": "SC-9", "met": False, "where": None, "note": "no test"}]
    engine.reviews[W1] = reviewing(review={"spec": spec, "findings": []})
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert (f.detail["spec"], f.state, run.state) == ("SC-9", "fixed", "pr_open")
    body = host.body(W1)
    assert "- met SC-9: no test" in body and "Spec: 1 of 1 entries met." in body


async def test_a_weakened_check_is_raised_by_code_and_its_dispute_goes_to_the_owner(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip

    async def silences(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return fix_answer(t, "disputed")
        (t.cwd / "src").mkdir(exist_ok=True)
        (t.cwd / "src" / "app.py").write_text("import os  # noqa\n")
        git(t.cwd, "add", "src/app.py")
        return await good(t)

    engine.scripts[W1] = silences
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 0)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.severity, f.state, f.path, f.line) == (
        "weakened-check", "important", "disputed", "src/app.py", 1,
    )  # fmt: skip
    assert (f.dispute, f.answer) == ("src/a.py:1 holds it", None)
    assert engine.of_kind(W1) == ["review"]  # no reviewer answers a finding of code
    [review] = [a for a in engine.asks if a.wo == W1]
    assert str(f.id) in review.prompt  # the reviewer knows it


async def test_a_fix_round_corrects_the_test_list(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    async def renames(t: Turn) -> EngineTurn:
        if t.session.schema is not FIX_SCHEMA:
            (t.cwd / "src").mkdir(exist_ok=True)
            (t.cwd / "src" / "app.py").write_text("import os  # noqa\n")
            git(t.cwd, "add", "src/app.py")
            return await good(t)
        (t.cwd / "src" / "app.py").write_text("import os\n")
        git(t.cwd, "add", "src/app.py")
        sha = commit(t.cwd, "tests/test_renamed.py", "rename the test")
        entry = {
            "scenario": t.proof[0], "path": "tests/test_renamed.py", "name": "test_renamed",
            "command": f"{PROVES} # renamed",
        }  # fmt: skip
        [i] = IDS.findall(t.prompt)
        fixed = {"id": i, "action": "fixed", "commit": sha[:7], "evidence": ""}
        report = {"answers": [fixed], "tests": [], "proof": [entry], "changed_tests": []}
        return EngineTurn(True, report, None, {"input_tokens": 10})

    engine.scripts[W1] = renames
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    assert isinstance(run.report, dict)
    [test] = run.report["tests"]
    assert (test["path"], test["command"]) == (
        "tests/test_renamed.py",
        f"{PROVES} # renamed",
    )


def with_file(t: Turn, path: str, text: str) -> str:
    (t.cwd / path).parent.mkdir(exist_ok=True)
    (t.cwd / path).write_text(text)
    git(t.cwd, "add", path)
    git(t.cwd, "commit", "-q", "-m", f"write {path}")
    return git(t.cwd, "rev-parse", "HEAD")


def all_fixed(t: Turn, sha: str = "", proof: list[dict[str, str]] | None = None) -> EngineTurn:
    """Each finding of the prompt `fixed`, with `proof` as the changed test entries."""
    answers = [
        {"id": i, "action": "fixed", "commit": sha[:7], "evidence": ""}
        for i in dict.fromkeys(IDS.findall(t.prompt))
    ]
    report = {"answers": answers, "tests": [], "proof": proof or [], "changed_tests": []}
    return EngineTurn(True, report, None, {"input_tokens": 10})


async def test_a_test_that_proves_nothing_goes_into_a_fix_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools,
) -> None:  # fmt: skip
    async def weak_then_right(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return all_fixed(t, with_file(t, "tests/test_it.py", "grep -q . src/it.py\n"))
        with_file(t, "src/it.py", "x = 1\n")
        with_file(t, "tests/test_it.py", "grep -q . README.md\n")  # green with no change too
        return answer(t.proof, command="sh tests/test_it.py")

    engine.scripts[W1] = weak_then_right
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    found = await meridian_store.findings(run.id)
    assert {(f.source, f.path, f.state, f.closed_sha) for f in found} == {
        ("gate:red-proof", "tests/test_it.py", "fixed", run.head_sha)
    }
    gates = [e for e in await meridian_store.dev_events(run.id) if e.kind == "gate"]
    assert [e.detail["notes"][0] for e in gates] == [  # type: ignore[index]
        f"Red proof: {n} of 1 tests failed on the code before the change." for n in (0, 1)
    ]
    assert "- Red proof: 1 of 1 tests failed on the code before the change." in host.body(W1)


async def test_a_corrected_command_closes_its_finding_without_a_commit(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    async def typo_then_right(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return all_fixed(t, proof=entries(t.proof))
        commit(t.cwd)
        return answer(t.proof, command="grep -q . tests/test_itt.py")

    engine.scripts[W1] = typo_then_right
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    found = await meridian_store.findings(run.id)
    assert {(f.source, f.state, f.closed_sha) for f in found} == {
        ("gate:proof-command", "fixed", run.head_sha)
    }
    assert isinstance(run.report, dict)
    assert {t["command"] for t in run.report["tests"]} == {PROVES}
    assert (await kinds(meridian_store, run.id)).count("commit") == 1


async def test_a_second_wrong_command_is_the_one_of_the_next_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    prompts: list[str] = []

    async def wrong_twice(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            prompts.append(t.prompt)
            wrong = "grep -q . tests/second.py"
            return all_fixed(t, proof=entries(t.proof, command=PROVES if prompts[1:] else wrong))
        commit(t.cwd)
        return answer(t.proof, command="grep -q . tests/first.py")

    engine.scripts[W1] = wrong_twice
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 2)
    [f] = await meridian_store.findings(run.id)
    assert f.state == "fixed"
    assert "tests/first.py" in prompts[0]
    # the command and its output: a round never works on the error of an older command
    assert "tests/second.py" in prompts[1] and "tests/first.py" not in prompts[1]


async def disputes_the_gate(t: Turn) -> EngineTurn:
    """A change whose test is green on the old code too (a refactor); each finding disputed."""
    if t.session.schema is FIX_SCHEMA:
        return fix_answer(t, "disputed")
    with_file(t, "src/moved.py", "x = 'the moved code'\n")
    commit(t.cwd)
    return answer(t.proof, command="grep -q . tests/test_it.py")


@pytest.mark.parametrize(
    ("decision", "state"), [("accept", "dispute_accepted"), ("keep", "dispute_rejected")]
)
async def test_the_reviewers_answer_to_the_dispute_of_a_red_proof_ends_the_loop(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools, decision: str, state: str,
) -> None:  # fmt: skip
    async def once(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "answer":
            return None
        assert engine.of_kind(W1).count("answer") == 1  # a second ask would loop without end
        return {"decision": decision, "reason": "`builds` moves it"}

    engine.scripts[W1] = disputes_the_gate
    engine.reviews[W1] = once
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.error, run.rounds_pre) == ("pr_open", None, 0)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.state, f.dispute, f.answer) == (
        "gate:red-proof", state, "src/a.py:1 holds it", "`builds` moves it",
    )  # fmt: skip
    assert engine.of_kind(W1) == ["review", "answer"]  # asked once
    events = await meridian_store.dev_events(run.id)
    assert [e.detail["findings"] for e in events if e.kind == "gate"] == [1, 0]
    [answered] = [e for e in events if e.kind == "dispute_answer"]
    assert (answered.actor, answered.detail["accepted"]) == ("agent:opus", decision == "accept")
    [ask] = [a for a in engine.asks if a.wo == W1 and a.kind == "answer"]
    brief = (ask.clone.parent / "brief.md").read_text()
    assert "+x = 'the moved code'" in ask.prompt and brief in ask.prompt
    assert ("exits 0 on the code before the change" in host.body(W1)) is (decision == "keep")


async def test_the_dispute_of_a_proof_command_goes_to_the_owner(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    async def disputes(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return fix_answer(t, "disputed")
        commit(t.cwd)
        return answer(t.proof, command="grep -q . tests/test_itt.py")

    engine.scripts[W1] = disputes
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 0)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.state, f.answer) == ("gate:proof-command", "disputed", None)
    assert engine.of_kind(W1) == ["review"]


class PlantedBugs:
    """A fake tool for `.py` files: each gate takes the next of `results`, and the last one stays.
    A result is that of a bug on each line, or why the step is not done."""

    language = "python"

    def __init__(self, *results: Result | NotDone) -> None:
        self.results = list(results)
        self.gates = 0

    def takes(self, path: str) -> bool:
        return path.endswith(".py")

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        now = self.results[min(self.gates, len(self.results) - 1)]
        self.gates += 1
        if isinstance(now, NotDone):
            raise now
        return Tried(
            tuple(Bug(t.path, n, "`a` was changed to `b`", now) for t in targets for n in t.lines)
        )


class FewerBugs(PlantedBugs):
    """Two bugs on each line that no test catches; from the second gate on, only the first one."""

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        self.gates += 1
        changes = ("b", "c") if self.gates == 1 else ("b",)
        return Tried(tuple(
            Bug(t.path, n, f"`a` was changed to `{x}`", "not_caught")
            for t in targets for n in t.lines for x in changes
        ))  # fmt: skip


async def writes_code(t: Turn) -> EngineTurn:
    """One line of code and its test; each finding answered `fixed` by a better test."""
    if t.session.schema is FIX_SCHEMA:
        return all_fixed(t, commit(t.cwd, message="a better test"))
    with_file(t, "src/it.py", "x = 1\n")
    commit(t.cwd)
    return answer(t.proof)


async def test_a_planted_bug_goes_into_a_fix_round_and_is_closed_by_the_next_gate(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools, measured: MetricRecorder,
) -> None:  # fmt: skip
    engine.scripts[W1] = writes_code
    await run_wave(make, ready, adapters=(PlantedBugs("not_caught", "caught"),))
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.path, f.quote) == ("gate:planted-bug", "src/it.py", "x = 1")
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    assert "- Planted bugs: 1 of 1 caught. 0 findings." in host.body(W1)
    events = await meridian_store.dev_events(run.id)
    planted = [e.detail["planted"] for e in events if e.kind == "gate"]
    assert [[(s["language"], s["caught"], s["not_caught"]) for s in g] for g in planted] == [
        [("python", 0, 1)],
        [("python", 1, 0)],
    ]
    # once for each gate
    assert planted_steps(measured) == {("python", "done"): 2}


def planted_steps(measured: MetricRecorder) -> dict[tuple[object, object], int]:
    metric = measured.metrics()[0].get("meridian.planted_bugs.steps")
    points: list[Any] = list(metric.data.data_points) if metric else []
    return {
        (p.attributes["meridian.language"], p.attributes["meridian.result"]): p.value
        for p in points
    }


async def test_a_gate_without_the_step_has_no_planted_numbers(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, measured: MetricRecorder,
) -> None:  # fmt: skip
    engine.scripts[W1] = writes_code
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    events = await meridian_store.dev_events(run.id)
    [detail] = [e.detail for e in events if e.kind == "gate"]
    assert "planted" not in detail
    assert planted_steps(measured) == {}


async def test_a_planted_bug_that_was_not_tried_again_waits_for_the_owner(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    engine.scripts[W1] = writes_code
    tool = PlantedBugs("not_caught", NotDone("time", "the time limit"))
    await run_wave(make, ready, adapters=(tool,))
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre, tool.gates) == ("pr_open", 1, 2)  # no second round
    [f] = await meridian_store.findings(run.id)
    assert (f.state, f.closed_sha) == ("open", None)
    assert f.scenario.endswith("\nNot tried again: the time limit")
    assert counted(f)


async def disputes_the_bug(t: Turn) -> EngineTurn:
    return fix_answer(t, "disputed") if t.session.schema is FIX_SCHEMA else await writes_code(t)


@pytest.mark.parametrize("result", ["not_caught", "no_test"])  # the finding of a line, of a file
@pytest.mark.parametrize(
    ("decision", "state"), [("accept", "dispute_accepted"), ("keep", "dispute_rejected")]
)
async def test_the_reviewers_answer_to_the_dispute_of_a_planted_bug_ends_the_loop(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools, decision: str, state: str, result: Result,
) -> None:  # fmt: skip
    async def once(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "answer":
            return None
        assert engine.of_kind(W1).count("answer") == 1  # a second ask would loop without end
        return {"decision": decision, "reason": "only a log line"}

    engine.scripts[W1], engine.reviews[W1] = disputes_the_bug, once
    tool = PlantedBugs(result)
    await run_wave(make, ready, adapters=(tool,))
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.error, run.rounds_pre, tool.gates) == ("pr_open", None, 0, 2)
    [f] = await meridian_store.findings(run.id)  # the second gate has the same bug
    assert (f.source, f.state, f.dispute, f.answer) == (
        "gate:planted-bug", state, "src/a.py:1 holds it", "only a log line",
    )  # fmt: skip
    events = await meridian_store.dev_events(run.id)
    assert [e.detail["findings"] for e in events if e.kind == "gate"] == [1, 0]
    [ask] = [a for a in engine.asks if a.wo == W1 and a.kind == "answer"]
    brief = (ask.clone.parent / "brief.md").read_text()
    assert ask.prompt.startswith("# A dispute of a planted bug")
    assert "+x = 1" in ask.prompt and brief in ask.prompt
    assert [r["scenario"] for r in found_in(ask.prompt)] == [f.scenario]
    assert "src/a.py:1 holds it" in ask.prompt
    assert counted(f) is (decision == "keep")
    assert (f.scenario.split("\n")[0] in host.body(W1)) is (decision == "keep")


async def test_a_planted_bug_fixed_in_part_comes_back_with_the_changes_that_are_left(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    rounds: list[str] = []

    async def script(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            rounds.append(t.prompt)
            return await (writes_code if len(rounds) == 1 else disputes_the_bug)(t)
        return await writes_code(t)

    engine.scripts[W1] = script
    await run_wave(make, ready, adapters=(FewerBugs(),))
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert (run.state, f.state, len(rounds)) == ("pr_open", "dispute_rejected", 2)
    assert ["changed to `c`" in p for p in rounds] == [True, False]
    assert "changed to `b`" in rounds[1]


@pytest.mark.parametrize("last", [NotDone("time", "the time limit"), "caught"])
async def test_a_rejected_planted_bug_stays_rejected_until_it_was_tried(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, last: Result | NotDone,
) -> None:  # fmt: skip
    engine.scripts[W1] = disputes_the_bug
    await run_wave(make, ready, adapters=(PlantedBugs("not_caught", last),))
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert (run.state, f.state) == ("pr_open", "fixed" if last == "caught" else "dispute_rejected")
    assert f.scenario.endswith("Not tried again: the time limit") is (last != "caught")


async def test_a_nit_of_the_planted_bugs_starts_no_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    engine.scripts[W1] = writes_code
    await run_wave(make, ready, adapters=(PlantedBugs("not_caught"),), severity="nit")
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert (run.state, run.rounds_pre, f.severity, f.state) == ("pr_open", 0, "nit", "open")
    assert not counted(f)


async def test_two_equal_silencing_lines_in_one_file_are_two_findings(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip

    async def silences(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return fix_answer(t, "disputed")
        (t.cwd / "src").mkdir(exist_ok=True)
        (t.cwd / "src" / "app.py").write_text("import os  # noqa\nimport os  # noqa\n")
        git(t.cwd, "add", "src/app.py")
        return await good(t)

    engine.scripts[W1] = silences
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    found = await meridian_store.findings(run.id)
    assert sorted((f.source, f.line, f.state) for f in found) == [
        ("weakened-check", 1, "disputed"), ("weakened-check", 2, "disputed"),
    ]  # fmt: skip


async def test_the_reviewers_dropped_place_and_spec_refs_are_cleaned(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip

    async def leaky(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        bad = {
            "severity": "nit", "path": "/Users/bob/x.py", "line": 1,
            "quote": "see /Users/bob/x.py", "scenario": "S", "why": "w", "proof": None,
        }  # fmt: skip
        spec = [{"ref": "SC-1 /Users/bob/r", "met": False, "where": None, "note": "n"}]
        return {"spec": spec, "findings": [bad]}

    engine.reviews[W1] = leaky
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    found = {f.state: f for f in await meridian_store.findings(run.id)}
    dropped = found["dropped"]
    assert (dropped.path, dropped.quote) == ("<path>", "see <path>")
    assert dropped.detail["dropped"] == "<path>:1 is not a line at the head"
    assert found["fixed"].detail["spec"] == "SC-1 <path>"
    [review] = [e for e in await meridian_store.dev_events(run.id) if e.kind == "review"][:1]
    assert review.detail["unmet"] == ["SC-1 <path>"]
    assert "/Users/bob" not in repr(review.detail)


async def test_a_failing_gate_check_goes_into_the_loop_as_a_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    tools(fail=W1)
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.severity, f.state, f.closed_sha) == (
        "gate:check", "important", "fixed", run.head_sha,
    )  # fmt: skip
    assert "1 test failed" in f.scenario
    assert (await kinds(meridian_store, run.id)).count("gate") == 2
    assert engine.of_kind(W1) == ["review", "re_review"]  # the fix diff is re-reviewed


async def test_a_nit_never_starts_a_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, tools: Tools,
) -> None:  # fmt: skip
    engine.reviews[W1] = raising("nit")
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 0)
    [f] = await meridian_store.findings(run.id)
    assert (f.severity, f.state) == ("nit", "open")
    assert len(engine.of(W1)) == 1  # the coding session only
    assert "- nit, open, reviewer at tests/test_it.py:1: S1 fails" in host.body(W1)


async def until(store: MeridianStore, tdd: UUID, want: dict[str, str]) -> None:
    for _ in range(600):
        if {r.work_order: r.state for r in await store.dev_runs(tdd)} == want:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"never {want}")


async def test_a_restart_interrupts_review_fixing_and_gate_runs(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    tools(hold=W3)
    never = asyncio.Event()

    async def held_review(ask: Ask) -> dict[str, object] | None:
        await never.wait()
        return None

    async def held_fix(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            await never.wait()
        return await good(t)

    engine.reviews |= {W1: held_review, W1B: raising()}
    engine.scripts[W1B] = held_fix
    dev = make(parallel=3)
    await dev.start_wave(ready.tdd, 1, operator())
    await until(meridian_store, ready.tdd, {W1: "review", W1B: "fixing", W3: "gate"})
    view = await view_of(dev, ready.tdd)
    assert {wo: tag for wo, (_, tag) in states(view).items() if wo in (W1, W1B, W3)} == {
        W1: Tag("work", "review"),
        W1B: Tag("work", "fixing", "round 1 of 5 · standard"),
        W3: Tag("work", "gate", "the checks and the scans"),
    }
    assert view.running == 3
    await dev.aclose()
    for run in await meridian_store.dev_runs(ready.tdd):
        assert (run.state, run.stop_reason) == ("interrupted", "Meridian stopped"), run.work_order


async def test_start_again_after_a_review_re_reviews_the_new_commits(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, tmp_path: Path,
) -> None:  # fmt: skip

    async def no_fix(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return EngineTurn(
                True, {"answers": [], "tests": [], "proof": [], "changed_tests": []}, None, {}
            )
        return await good(t)

    engine.scripts[W1] = no_fix
    engine.reviews[W1] = raising()
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("failed", 1)
    assert run.error is not None and run.error.startswith("The fix round 1 gave no answer")
    [f] = await meridian_store.findings(run.id)
    assert run.reviewed_sha is not None and f.state == "open"

    del engine.scripts[W1]
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    assert engine.of_kind(W1) == ["review", "re_review"]  # no second full review
    [re_review] = [a for a in engine.asks if a.wo == W1 and a.kind == "re_review"]
    assert re_review.ids == [str(f.id)]
    [f] = await meridian_store.findings(run.id)
    assert f.state == "fixed"
    brief = (tmp_path / "work" / "runs" / str(run.id) / "brief.md").read_text()
    assert "## The findings still open" in brief and str(f.id) in brief


async def test_start_again_after_a_gate_failure_runs_the_gate_before_a_round(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    tools(fail=W1)

    async def no_fix(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return EngineTurn(
                True, {"answers": [], "tests": [], "proof": [], "changed_tests": []}, None, {}
            )
        return await good(t)

    engine.scripts[W1] = no_fix
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("failed", 1)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.state) == ("gate:check", "open")

    del engine.scripts[W1]
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)  # the gate passed: no round
    [f] = await meridian_store.findings(run.id)
    assert (f.state, f.closed_sha) == ("fixed", run.head_sha)
    assert [s.schema is FIX_SCHEMA for s in engine.of(W1)] == [False, True, False]


def srt_goes_in_review(engine: FakeEngine, tools: Tools, monkeypatch: pytest.MonkeyPatch) -> None:
    """`srt` is there for the check before the coding, and gone from the review of W1 on."""
    srt = tools() / "srt"
    dirs = [
        d for d in os.environ["PATH"].split(os.pathsep)
        if Path(d) == srt.parent or not (Path(d) / "srt").exists()
    ]  # fmt: skip
    monkeypatch.setenv("PATH", os.pathsep.join(dirs))

    async def gone(ask: Ask) -> None:
        srt.unlink(missing_ok=True)

    engine.reviews[W1] = gone


async def test_start_again_with_no_new_commit_and_no_finding_opens_no_reviewer(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    srt_goes_in_review(engine, tools, monkeypatch)
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed" and run.reviewed_sha == run.head_sha

    tools()

    async def no_commit(t: Turn) -> EngineTurn:
        return answer(t.proof)

    engine.scripts[W1] = no_commit
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open"
    assert engine.of_kind(W1) == ["review"]  # the head is the reviewed one: no re-review


async def test_a_missing_gate_tool_fails_the_run_with_its_line(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    srt_goes_in_review(engine, tools, monkeypatch)
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    line = "The gate needs srt: install it (see the RUNBOOK)"
    assert (run.state, run.error) == ("failed", line) and run.ended_at is not None
    assert (await kinds(meridian_store, run.id))[-1] == "failed"
    assert states(await view_of(dev, ready.tdd))[W1] == ("failed", Tag("you", "failed", line))


# -- the fix rounds after the PR

RUN_URL = "https://github.com/acme/api/actions/runs/1"


async def with_ci(systems: SystemsService) -> None:  # noqa: F811
    """The api repo has CI: the poll reads its runs, a round runs no gate."""
    found = await systems.system_named("Shop")
    assert found is not None
    [api] = [r for r in found[1] if r.name == "api"]
    await systems.confirm_check(api.id, "make check", True)


def ci_at(host: Host, run: DevRunRow, conclusion: str) -> None:
    """The PR of `run` open at its head, with one CI run there that ended `conclusion`."""
    assert run.pr_number is not None and run.head_sha is not None
    host.states[run.pr_number] = green(run)
    host.ci[run.head_sha] = [CiRun(1, "test", "completed", conclusion, RUN_URL)]
    host.jobs[1] = [CiJob(11, "unit", f"{RUN_URL}/job/11")]


async def red_round(
    dev: DevelopmentService, host: Host, store: MeridianStore, tdd: UUID
) -> DevRunRow:
    """One poll of the head of W1 with red CI; the round it starts runs to its end."""
    ci_at(host, await run_of(store, tdd, W1), "failure")
    await dev.poll_once()
    await dev.wait_idle()
    return await run_of(store, tdd, W1)


async def test_red_ci_on_an_open_pr_gets_a_round_then_green_closes_it(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, remotes: Path, systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await with_ci(systems)
    before = await run_of(meridian_store, ready.tdd, W1)
    assert (before.tier_pr, before.rounds_post) == ("standard", 0)
    run = await red_round(dev, host, meridian_store, ready.tdd)
    assert (run.state, run.rounds_post) == ("pr_open", 1)
    assert run.head_sha == git(remotes / "api.git", "rev-parse", run.branch) != before.head_sha
    [fix] = [s for s in engine.of(W1) if s.schema is FIX_SCHEMA]
    assert "The CI job test / unit failed" in fix.prompts[0]
    [ci] = [f for f in await meridian_store.findings(run.id) if f.source == "ci"]
    assert (ci.state, ci.stage) == ("open", "pr")  # the CI of the new head closes it

    ci_at(host, run, "success")  # the fake host's PR head is the pushed fix, its CI green
    await dev.poll_once()
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    [ci] = [f for f in await meridian_store.findings(run.id) if f.source == "ci"]
    assert ci.state == "fixed"
    assert (run.state, run.verdict, run.verdict_sha) == ("pr_open", "passes", run.head_sha)
    assert len([s for s in engine.of(W1) if s.schema is FIX_SCHEMA]) == 1


async def test_the_cap_leaves_the_findings_for_the_owner(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await with_ci(systems)
    for n in range(1, 6):
        run = await red_round(dev, host, meridian_store, ready.tdd)
        assert (run.state, run.rounds_post) == ("pr_open", n)
    run = await red_round(dev, host, meridian_store, ready.tdd)  # the 5th round's head is red
    assert (run.state, run.rounds_post, run.verdict) == ("pr_open", 5, "has_issues")
    assert len([s for s in engine.of(W1) if s.schema is FIX_SCHEMA]) == 5  # no 6th round
    assert [f.state for f in await meridian_store.findings(run.id) if f.source == "ci"] == ["open"]
    assert run.verdict_reasons[0]["text"] == "CI failed on the head: test"


async def test_start_again_is_refused_for_a_run_with_a_pr(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    assert await meridian_store.change_run(
        run.id, "pr_open", "stopped", NewEvent("meridian", "stopped"), stop_reason="stopped"
    )
    with pytest.raises(DevelopmentRefused, match="^The run has an open PR$"):
        await dev.start_again(run.id, operator())
    [row] = [r for r in (await view_of(dev, ready.tdd)).runs if r.work_order == W1]
    assert row.again is not None and (row.again.on, row.again.why) == (
        False, "The run has an open PR",
    )  # fmt: skip


async def test_a_restart_during_a_round_polls_the_pr_again(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host
) -> None:
    dev = await run_wave(make, ready)
    await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    # the process that crashed: a round had the run
    assert await meridian_store.change_run(
        run.id, "pr_open", "fixing", NewEvent("meridian", "fixing"), rounds_post=1
    )
    again = make(engine=FakeEngine())
    await again.start()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_post) == ("pr_open", 1)  # the round counts
    assert (await kinds(meridian_store, run.id))[-1] == "interrupted"
    assert run.pr_number is not None
    host.states[run.pr_number] = green(run)
    await again.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.verdict, run.verdict_sha) == ("pr_open", "passes", run.head_sha)


async def test_a_work_order_that_left_the_plan_during_a_round_is_stopped_by_the_next_poll(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    host: Host, systems: SystemsService, service: AuthoringService,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await with_ci(systems)
    gate = engine.hold(W1B)
    engine.entered.pop(W1B)  # the coding session entered: wait for the round's
    ci_at(host, await run_of(meridian_store, ready.tdd, W1B), "failure")
    await dev.poll_once()
    await engine.started(W1B)
    view = await view_of(dev, ready.tdd)
    assert states(view)[W1B] == (
        "fixing", Tag("work", "fixing", "round 1 of 5 after the PR · standard"),
    )  # fmt: skip
    await drop(service, meridian_store, ready.api_plan, W1B)
    await dev.poll_once()  # a run with a task keeps it
    assert (await run_of(meridian_store, ready.tdd, W1B)).state == "fixing"
    gate.set()
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert run.state == "pr_open"
    await dev.poll_once()
    run = await run_of(meridian_store, ready.tdd, W1B)
    assert (run.state, run.stop_reason) == ("stopped", "The work order left the plan")
    assert ("add_comment", run.pr_number, CLOSE_PR) in host.named("add_comment")


async def make_due(store: MeridianStore, run: DevRunRow) -> None:
    """The `pr_open` run is due for a fix round: a red CI job on its head."""
    found = NewFinding("ci", "important", "The CI job test / unit failed")
    await store.add_findings(
        run.id, [found], round=0, sha=run.head_sha, actor="meridian", stage="pr"
    )
    assert await store.change_run(
        run.id, "pr_open", "pr_open", None, verdict="has_issues", verdict_sha=run.head_sha
    )


async def test_a_gate_only_pass_shows_no_round(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host, tools: Tools,
    remotes: Path, tmp_path: Path,
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None and run.branch is not None
    root = folder_of(tmp_path, run)
    wait = "touch ../entered; while [ ! -f ../go ]; do sleep 0.05; done\nexit 0\n"
    tool(tools(), "srt", wait)

    # the owner pushes a commit: the gate has not passed on the new head of a repo with no CI
    other = tmp_path / "owner"
    git(tmp_path, "clone", "-q", "-b", run.branch, str(remotes / "api.git"), str(other))
    sha = commit(other, "docs/owner.md", "the owner's change")
    git(other, "push", "-q", "origin", run.branch)
    host.states[run.pr_number] = replace(green(run), head_sha=sha)
    await dev.poll_once()
    async with asyncio.timeout(20):
        while not (root / "entered").exists():
            await asyncio.sleep(0.02)

    async def shown() -> list[str | None]:
        page = await dev.work_order(ready.tdd, W1)
        assert page is not None
        [row] = [r for r in (await view_of(dev, ready.tdd)).runs if r.work_order == W1]
        assert (row.started_at, row.commits) == (None, 0)  # it has no session to count
        return [row.tag.why, page.tag.why]

    assert await shown() == ["the gate on the new head"] * 2
    await dev.add_note(ready.tdd, W1, "Rename the function", operator())  # for the next round
    assert await shown() == ["the gate on the new head"] * 2
    (root / "go").touch()
    await dev.wait_idle()


async def test_a_round_that_cannot_start_goes_back_to_pr_open(
    make: Make, ready: Integration, meridian_store: MeridianStore,
    tickets: TicketService, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    await make_due(meridian_store, run)

    async def down(tdd_id: UUID) -> None:
        raise RuntimeError("the document store is down")

    monkeypatch.setattr(tickets, "read", down)  # the round reads the run's repo first
    await dev.poll_once()  # the watch fails too; the slot takes the due run
    await dev.wait_idle()
    after = await run_of(meridian_store, ready.tdd, W1)
    assert (after.state, after.rounds_post, after.verdict_sha) == ("pr_open", 1, None)
    assert after.head_sha == run.head_sha
    last = (await meridian_store.dev_events(run.id))[-1]
    assert (last.kind, last.detail) == (
        "failed", {"round": 1, "reason": "The round stopped on an error: the document store is down"},
    )  # fmt: skip


BRIEF = {
    "sha": "abc1234", "overview": "o", "tests": "t", "security": "s", "effort": 2,
    "effort_why": "w", "walk": [{"path": "a/b.py", "group": "G", "sentence": "x", "added": 3, "removed": 1}],
}  # fmt: skip


async def test_the_view_of_a_briefed_run(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_url is not None
    sha = run.head_sha
    brief = {**BRIEF, "sha": sha}
    await meridian_store.change_run(
        run.id, "pr_open", "pr_open", None, brief=brief, report={"calls": ["use a set", "no cache"]}
    )
    # inserted in the wrong order: a closed Important, an open Nit, then an open Important
    [closed] = await meridian_store.add_findings(
        run.id, [NewFinding("reviewer", "important", "old")], round=1, sha=sha, actor="agent:x",
        stage="pr",
    )  # fmt: skip
    await meridian_store.set_finding(closed.id, "fixed", closed_sha=sha)
    [nit] = await meridian_store.add_findings(
        run.id, [NewFinding("reviewer", "nit", "meh")], round=1, sha=sha, actor="agent:x",
        stage="pr",
    )  # fmt: skip
    [bad, gone] = await meridian_store.add_findings(
        run.id,
        [NewFinding("reviewer", "important", "bad", path="a.py", line=2, quote="q"),
         NewFinding("reviewer", "nit", "gone")],
        round=2, sha=sha, actor="agent:x", stage="pr",
    )  # fmt: skip
    await meridian_store.set_finding(gone.id, "dropped")
    fid = {"finding": str(bad.id)}
    for kind, actor, d in (
        ("fix", "agent:c", {"commit": "c0ffee"}), ("dispute", "agent:c", {"evidence": "ev"}),
        ("dispute_answer", "agent:r", {"accepted": False, "reason": "no"}),
    ):  # fmt: skip
        await meridian_store.add_event(run.id, NewEvent(actor, kind, sha, {**fid, **d}))  # type: ignore[arg-type]
    for kind, d in (
        ("ci", {"result": "failing"}), ("ci", {"result": "passing"}),
        ("gate", {"steps": [{"name": "lint", "ok": True}]}),
        ("review", {"unchecked": {"security": ["the auth path"]}}),
        ("failed", {"brief": True, "reason": "it timed out"}),
    ):  # fmt: skip
        await meridian_store.add_event(run.id, NewEvent("meridian", kind, sha, d))  # type: ignore[arg-type]
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None
    assert (v.work_order, v.repo != "", v.cap, v.ci, v.rounds_pre) == (W1, True, 5, "passing", 0)
    assert [f.id for f in v.findings] == [bad.id, nit.id, closed.id]  # open first; no dropped
    assert [(f.open, f.state) for f in v.findings] == [
        (True, "open"), (True, "open"), (False, "fixed"),
    ]  # fmt: skip
    assert [h.kind for h in v.findings[0].history] == [
        "finding",
        "fix",
        "dispute",
        "dispute_answer",
    ]
    assert [h.text for h in v.findings[0].history][1:] == ["c0ffee", "ev", "kept — no"]
    assert v.brief is not None and v.brief.sha == sha and v.brief.effort == 2
    digest = hashlib.sha256(b"a/b.py").hexdigest()
    assert v.brief.walk[0].href == f"{run.pr_url}/files#diff-{digest}"
    assert v.brief_failed == "it timed out"
    assert v.unchecked == {"security": ["the auth path"]}
    assert v.calls == ("use a set", "no cache")
    assert v.gate == {"steps": [{"name": "lint", "ok": True}]} and v.gate_sha == sha
    assert [e.kind for e in v.events][:2] == ["failed", "review"]  # newest first
    assert v.model_now is not None and v.tag.kind


async def test_a_re_review_does_not_clear_the_unchecked_lines(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    for d in ({"unchecked": {"spec": ["x"]}}, {"lenses": ["spec"]}):
        await meridian_store.add_event(run.id, NewEvent("meridian", "review", run.head_sha, d))
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None and v.unchecked == {"spec": ["x"]}


async def test_a_brief_for_an_older_head_is_shown_with_its_sha(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    await meridian_store.change_run(
        run.id, "pr_open", "pr_open", None, brief={**BRIEF, "sha": "old0000"}, brief_sha="old0000",
        verdict="passes", verdict_sha=run.head_sha, pr_review_sha=run.head_sha,
    )  # fmt: skip
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None and v.brief is not None and v.brief.sha == "old0000"
    assert v.head_sha != "old0000" and v.brief_due is True


async def test_a_run_with_no_pr_has_no_brief_and_no_walk(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = make()
    await dev.start_wave(ready.tdd, 1, operator())  # no wait: the run is waiting or coding
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None
    assert (v.pr_url, v.brief, v.brief_due, v.brief_failed, v.findings, v.gate, v.ci) == (
        None, None, False, None, (), None, None,
    )  # fmt: skip
    await dev.wait_idle()


async def test_the_newest_run_of_the_work_order_is_shown(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    old = await run_of(meridian_store, ready.tdd, W1)
    await meridian_store.change_run(old.id, "pr_open", "closed", None)
    again = NewRun(
        old.plan_id, old.plan_revision_id, old.component, old.work_order, old.title,
        old.repo_id, "meridian/second", old.base_ref, old.tier_start,
    )  # fmt: skip
    [new] = await meridian_store.start_development(ready.tdd, 1, [again])
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None and v.run_id == new.id != old.id


@pytest.mark.unbriefed
async def test_brief_due_is_the_store_rule(
    make: Make, ready: Integration, meridian_store: MeridianStore
) -> None:
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    sha = run.head_sha
    await meridian_store.change_run(
        run.id, "pr_open", "pr_open", None, verdict="passes", verdict_sha=sha, pr_review_sha=sha,
        brief_sha=None,
    )  # fmt: skip
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None and v.brief_due is True
    assert await meridian_store.brief_due(run.id) is True
    await meridian_store.change_run(run.id, "pr_open", "pr_open", None, brief_sha=sha)
    v = await dev.work_order(ready.tdd, W1)
    assert v is not None and v.brief_due is False


async def test_an_unknown_work_order_is_none(make: Make, ready: Integration) -> None:
    assert await make().work_order(ready.tdd, "WO-NONE") is None


# -- Docker and local services (MERIDIAN-158)


class LocalDocker:
    """A fake `docker` that answers, and a fake `srt` that keeps the settings and the variables of
    each command."""

    def __init__(self, bin_dir: Path, folder: Path) -> None:
        self.folder, self.log = folder, folder / "calls"
        self.socket = folder / "docker.sock"
        self.set("info", json.dumps({"ClientInfo": {"Plugins": []}}))
        self.set("projects", "[]")
        self.set("logs")
        tool(
            bin_dir, "docker",
            f'cd "{folder}"\necho "$*" >> calls\ncase "$1 $2" in\n'
            f'"context inspect") echo "unix://{self.socket}";;\n"info --format") cat info;;\n'
            '"compose ls") cat projects;;\n'
            '"compose -p") [ "$4" != logs ] || { cat logs; exit; };'
            ' [ ! -f slow ] || sleep 1; echo "end $3" >> calls;'
            ' echo "clean $3" >> order;;\nesac\n',
        )  # fmt: skip
        tool(
            bin_dir, "srt",
            f'cp "$2" "{folder}/$$.json"\nenv > "{folder}/$$.env"\n'
            f'echo "$COMPOSE_PROJECT_NAME: ${{5##*; }}" >> "{folder}/order"\n{RUNS_PROOF}exit 0\n',
        )  # fmt: skip

    def set(self, name: str, text: str = "") -> None:
        (self.folder / name).write_text(text)

    @property
    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def downs(self, run_id: UUID) -> int:
        return self.calls.count(
            f"compose -p {project_name(run_id)} down --volumes --remove-orphans --rmi local"
        )

    def order(self, run_id: UUID) -> list[str]:
        """`clean` and the commands of a run, in their order."""
        name = project_name(run_id)
        lines = (self.folder / "order").read_text().splitlines()
        return [
            "clean" if x == f"clean {name}" else x.removeprefix(f"{name}: ")
            for x in lines if name in x
        ]  # fmt: skip

    def commands(self, root: Path) -> list[tuple[dict[str, Any], str]]:
        """The network part and the variables of each command of a run, the oldest first."""
        found = []
        for path in sorted(self.folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns):
            settings = json.loads(path.read_text())
            if settings["filesystem"]["allowWrite"][0] == str(root):
                found.append((settings["network"], path.with_suffix(".env").read_text()))
        return found


@pytest.fixture
def docker(tools: Tools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalDocker:
    monkeypatch.setattr("meridian.application.development.services.MACOS", True)
    monkeypatch.setattr("meridian.application.development.services._LOOK", 60.0)
    folder = tmp_path.resolve() / "docker"
    folder.mkdir()
    return LocalDocker(tools(), folder)


async def needs_postgres(t: Turn) -> EngineTurn:
    needs = {"scenario": t.proof[0], "service": "PostgreSQL"}
    return answer([], status="needs_services", needs=needs)


def brief_of(tmp_path: Path, run: DevRunRow) -> str:
    return (folder_of(tmp_path, run) / "brief.md").read_text()


async def test_a_run_that_needs_a_service_names_the_switch_and_starts_again_with_it(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    engine.scripts[W1] = needs_postgres
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    scenario = Turn(engine, engine.of(W1)[0], "", 1).proof[0]
    assert (run.state, run.error) == (
        "failed",
        f"{scenario} needs PostgreSQL."
        + " Switch on 'Docker and local services in runs' on the Settings page, then press Start again.",
    )
    assert len(engine.of(W1)[0].prompts) == 1  # a good report: no repair turn
    assert "Docker: no. Local services: no." in brief_of(tmp_path, run)

    del engine.scripts[W1]
    dev.use_engine(engine, with_services(tmp_path, True), LIMITS, secret_files=())  # type: ignore[arg-type]
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.error) == ("pr_open", None)
    assert "Docker: yes. Local services: yes." in brief_of(tmp_path, run)


async def test_a_run_that_needs_a_service_says_when_docker_does_not_answer(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr("meridian.application.development.services._KEEP", 0.0)
    answers = (docker.folder / "info").read_text()
    docker.set("info", json.dumps({"ServerErrors": ["is the daemon running?"]}))
    engine.scripts[W1] = needs_postgres
    dev = await run_wave(make, ready, local_services=True)
    run = await run_of(meridian_store, ready.tdd, W1)
    scenario = Turn(engine, engine.of(W1)[0], "", 1).proof[0]
    assert (run.state, run.error) == (
        "failed",
        f"{scenario} needs PostgreSQL, and Docker does not answer."
        + " Start Docker, then press Start again.",
    )
    assert "Docker: does not answer. Local services: yes." in brief_of(tmp_path, run)

    del engine.scripts[W1]
    docker.set("info", answers)
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    assert (await run_of(meridian_store, ready.tdd, W1)).state == "pr_open"


@pytest.mark.parametrize("stops", [True, False])
async def test_a_service_is_missing_with_docker_only_when_docker_stopped_in_the_session(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker,
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch, stops: bool,
) -> None:  # fmt: skip
    monkeypatch.setattr("meridian.application.development.services._KEEP", 0.0)

    async def asks(t: Turn) -> EngineTurn:
        if stops:
            docker.set("info", json.dumps({"ServerErrors": ["is the daemon running?"]}))
        return await needs_postgres(t)

    engine.scripts[W1] = asks
    await run_wave(make, ready, local_services=True)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed" and run.error is not None
    expected = "Docker does not answer" if stops else "the run has Docker and local services"
    assert expected in run.error
    assert len(engine.of(W1)[0].prompts) == (1 if stops else LIMITS["code"].max_attempts)


async def test_a_fix_round_reads_if_it_has_docker_now_and_not_the_old_brief(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore, host: Host, systems: SystemsService,  # noqa: F811
) -> None:  # fmt: skip
    dev = await run_wave(make, ready)
    await with_ci(systems)
    dev.use_engine(engine, with_services(tmp_path, True), LIMITS, secret_files=())  # type: ignore[arg-type]
    run = await red_round(dev, host, meridian_store, ready.tdd)
    assert (run.state, run.rounds_post) == ("pr_open", 1)
    assert "Docker: no. Local services: no." in brief_of(tmp_path, run)
    [fix] = [s for s in engine.of(W1) if s.schema is FIX_SCHEMA]
    assert fix.workspace.sockets == (docker.socket,)
    prompt = " ".join(fix.prompts[0].split())
    assert "Docker: yes. Local services: yes. This replaces the line in the brief" in prompt


async def test_the_poll_of_a_pr_does_not_ask_docker(
    make: Make, ready: Integration, docker: LocalDocker, meridian_store: MeridianStore,
    monkeypatch: pytest.MonkeyPatch, host: Host,
) -> None:  # fmt: skip
    monkeypatch.setattr("meridian.application.development.services._KEEP", 0.0)
    dev = await run_wave(make, ready, local_services=True)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.pr_number is not None
    host.states[run.pr_number] = green(run)
    before = docker.calls
    await dev.poll_once()
    assert (await run_of(meridian_store, ready.tdd, W1)).verdict == "passes"
    assert docker.calls == before


async def reviewer_command(ask: Ask) -> dict[str, object] | None:
    assert ask.run is not None
    await ask.run(command="echo reviewer", files=[])
    return None


def with_services(tmp_path: Path, on: bool) -> DevelopmentSettings:
    return replace(settings(tmp_path), local_services=on)


@pytest.mark.parametrize("on", [True, False])
async def test_each_session_and_command_of_a_run_gets_docker_only_with_the_switch_on(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore, on: bool,
) -> None:  # fmt: skip
    engine.reviews[W1] = reviewer_command
    await run_wave(make, ready, local_services=on)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open"
    folder = Workspaces(tmp_path / "work").folder(run.id)
    env = {
        "DOCKER_HOST": f"unix://{docker.socket}",
        "DOCKER_CONFIG": str(folder.root / "cache" / "docker"),
        "COMPOSE_PROJECT_NAME": project_name(run.id),
    }
    [opened] = [o for s, o in zip(engine.sessions, engine.opened, strict=True) if s.wo == W1]
    workspace = opened["workspace"]
    assert isinstance(workspace, Workspace)
    assert (workspace.local_binding, workspace.sockets) == (on, (docker.socket,) if on else ())
    assert workspace.env == folder.env | (env if on else {})
    commands = docker.commands(folder.root)
    assert len(commands) >= 3  # the check on the base commit, the reviewer, the gate
    plain: dict[str, object] = {"allowedDomains": list(DEFAULT_DOMAINS), "deniedDomains": []}
    more = {"allowLocalBinding": True, "allowUnixSockets": [str(docker.socket)]}
    for network, variables in commands:
        assert network == plain | (more if on else {})
        assert all((f"{k}={v}\n" in variables) is on for k, v in env.items())
    if on:
        # the end of the coding, then the review: its gate starts with nothing of a reviewer
        assert docker.order(run.id) == [
            "make check", "clean",
            "echo reviewer", "clean", "make check", "scripts/check.sh", "clean", PROVES, "clean", PROVES, "clean",
        ]  # fmt: skip
    else:
        assert docker.calls == []


async def test_a_run_that_goes_loses_docker_when_the_switch_goes_off_and_is_cleaned(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    dev = make(parallel=1, local_services=True)

    async def script(t: Turn) -> EngineTurn:
        dev.use_engine(engine, with_services(tmp_path, False), LIMITS, secret_files=())  # type: ignore[arg-type]
        return await good(t)

    engine.scripts[W1], engine.reviews[W1] = script, reviewer_command
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    base, *later = docker.commands(tmp_path / "work" / "runs" / str(run.id))
    assert "allowUnixSockets" in base[0] and later
    assert not any(
        network.keys() & {"allowUnixSockets", "allowLocalBinding"} for network, _ in later
    )
    assert docker.downs(run.id) == 1


@pytest.mark.parametrize("end", ["failed", "interrupted"])
async def test_the_containers_go_when_a_run_fails_or_is_cancelled(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker,
    meridian_store: MeridianStore, end: str,
) -> None:  # fmt: skip
    async def fails(t: Turn) -> EngineTurn:
        raise RuntimeError("the engine is gone")

    if end == "failed":
        engine.scripts[W1] = fails
    else:
        engine.hold(W1)
    dev = make(local_services=True)
    await dev.start_wave(ready.tdd, 1, operator())
    if end == "failed":
        await dev.wait_idle()
    else:
        await engine.started(W1)
        await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == end
    assert docker.downs(run.id) == 1
    assert docker.calls.count(f"end {project_name(run.id)}") == 1


async def test_the_next_pass_of_a_run_waits_until_its_containers_are_gone(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    """Both passes have one Compose project: a late clean-up would stop the new containers."""
    docker.set("slow")
    ends: list[int] = []

    async def review(ask: Ask) -> dict[str, object] | None:
        run = await run_of(meridian_store, ready.tdd, W1)
        ends.append(docker.calls.count(f"end {project_name(run.id)}"))
        return None

    engine.reviews[W1] = review
    dev = make(parallel=4, local_services=True)
    await dev.start_wave(ready.tdd, 1, operator())
    run = await run_of(meridian_store, ready.tdd, W1)
    async with asyncio.timeout(30):
        while not docker.downs(run.id):
            await asyncio.sleep(0.02)
    # a free slot is filled now: the store gives it the review of this run
    sets = replace(with_services(tmp_path, True), parallel=4)
    dev.use_engine(engine, sets, LIMITS, secret_files=())  # type: ignore[arg-type]
    await dev.wait_idle()
    assert ends and ends[0] == 1


async def test_local_services_go_on_only_when_no_run_works_and_only_on_a_mac(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """An agent with local ports reaches the settings API, but only while its run works."""
    dev = make()
    off, on = with_services(tmp_path, False), with_services(tmp_path, True)
    seen: list[object] = []

    async def script(t: Turn) -> EngineTurn:
        seen.extend([dev.refusal(on), dev.refusal(off), dev.refusal(None)])
        dev.use_engine(engine, on, LIMITS, secret_files=())  # type: ignore[arg-type]
        seen.append(dev.refusal(on))  # already on: another setting can be saved
        # one open switch does not open the other
        seen.append(dev.refusal(replace(on, app_tests_outside_sandbox=True)))
        return await good(t)

    engine.scripts[W1] = script
    assert dev.refusal(on) is None
    await dev.start_wave(ready.tdd, 1, operator())
    await dev.wait_idle()
    assert str(seen[0]).startswith("Docker and local services can go on only when no run works")
    assert seen[1:4] == [None, None, None]
    assert str(seen[4]).startswith("App tests can go on only when no run works")
    monkeypatch.setattr("meridian.application.development.services.MACOS", False)
    assert str(dev.refusal(on)).startswith("Docker and local services in runs work only on macOS")
    assert dev.refusal(off) is None


async def test_the_start_of_meridian_cleans_the_runs_that_a_hard_stop_left(
    make: Make, ready: Integration, engine: FakeEngine, docker: LocalDocker,
    meridian_store: MeridianStore,
) -> None:  # fmt: skip
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    other = uuid4()  # of another Meridian on this Mac
    docker.set("projects", json.dumps([{"Name": project_name(x)} for x in (run.id, other)]))
    dev = make()
    await dev.start()
    await dev.wait_idle()
    assert (docker.downs(run.id), docker.downs(other)) == (1, 0)


async def test_a_changed_earlier_test_needs_its_reason(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The first session and a fix round: each answer without the reason goes back. A file that
    the round changes needs its entry again; for one that only an earlier session changed, the
    stored entry is enough."""
    befores: list[datetime | None] = []

    async def links(*given: Any, before: datetime | None) -> list[Link]:
        if given[3].work_order == W1:
            befores.append(before)
        return [
            Link(uuid4(), "T", f"IS-OLD-{n}", {}, f"tests/test_old{n}.py", "test_it", "")
            for n in (1, 2, 3)
        ]

    monkeypatch.setattr("meridian.application.development.coding.links_of", links)

    def why(path: str) -> dict[str, str]:
        return {"path": path, "name": "test_it", "why": "The rule changed."}

    async def work(t: Turn) -> EngineTurn:
        first = [why("tests/test_old1.py"), why("tests/test_old3.py")]
        if t.session.schema is not FIX_SCHEMA:
            if t.n == 1:
                with_file(t, "src/app.py", "import os  # noqa\n")
                commit(t.cwd, "tests/test_old1.py")
                commit(t.cwd, "tests/test_old3.py")
                commit(t.cwd)
            return answer(t.proof, changed_tests=first if t.n > 1 else [])
        if t.n == 1:
            with_file(t, "src/app.py", "import os\n")
            commit(t.cwd, "tests/test_old1.py")
            commit(t.cwd, "tests/test_old2.py")
        [i] = IDS.findall(t.session.prompts[0])
        sha = git(t.cwd, "rev-parse", "HEAD")
        fixed = {"id": i, "action": "fixed", "commit": sha[:7], "evidence": ""}
        given = [why("tests/test_old2.py")]
        given += [why("tests/test_old1.py")] if t.n > 1 else []
        report = {"answers": [fixed], "tests": [], "proof": [], "changed_tests": given}
        return EngineTurn(True, report, None, {"input_tokens": 10})

    engine.scripts[W1] = work
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert (run.state, run.rounds_pre) == ("pr_open", 1)
    assert befores == [run.started_at, run.started_at] and run.started_at is not None
    first, fix = engine.of(W1)
    assert "You changed tests/test_old1.py, which has the test of IS-OLD-1." in first.prompts[1]
    repair = fix.prompts[1]
    assert "tests/test_old1.py" in repair
    assert "test_old2.py" not in repair and "test_old3.py" not in repair
    assert isinstance(run.report, dict)
    assert [e["path"] for e in run.report["changed_tests"]] == [
        "tests/test_old1.py",
        "tests/test_old3.py",
        "tests/test_old2.py",
        "tests/test_old1.py",
    ]


async def test_a_reviewer_finding_gets_the_line_of_its_quote_and_covers_its_spec_entry(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore
) -> None:
    async def review(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        spec = [{"ref": "SC-9", "met": False, "where": "tests/test_it.py:9", "note": "no test"}]
        return {"spec": spec, "findings": [important(ask) | {"line": 9}]}

    engine.reviews[W1] = review
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    # the spec entry gives no second finding: its place is the one that the reviewer gave
    [f] = await meridian_store.findings(run.id)
    assert (f.scenario, f.path, f.line, f.state) == ("S1 fails", "tests/test_it.py", 1, "fixed")


@pytest.mark.unbriefed
async def test_a_problem_outside_the_task_is_no_work_and_is_not_in_the_pr(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools, tmp_path: Path, host: Host,
) -> None:  # fmt: skip

    async def no_fix(t: Turn) -> EngineTurn:
        if t.session.schema is FIX_SCHEMA:
            return EngineTurn(
                True, {"answers": [], "tests": [], "proof": [], "changed_tests": []}, None, {}
            )
        return await good(t)

    async def review(ask: Ask) -> dict[str, object] | None:
        if ask.kind != "review":
            return None
        outside = {
            "severity": "pre_existing", "path": "README.md", "line": 1,
            "quote": ask.line("README.md"), "scenario": "OUTSIDE-PROBLEM", "why": "w",
            "proof": None,
        }  # fmt: skip
        return {"spec": [], "findings": [important(ask), outside]}

    engine.scripts[W1] = no_fix
    engine.reviews[W1] = review
    dev = await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "failed"
    assert {f.severity for f in await meridian_store.findings(run.id)} == {
        "important", "pre_existing",
    }  # fmt: skip

    del engine.scripts[W1]
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open" and run.pr_number is not None
    brief = (tmp_path / "work" / "runs" / str(run.id) / "brief.md").read_text()
    assert "S1 fails" in brief and "OUTSIDE-PROBLEM" not in brief

    [body] = [o["body"] for o in host.opened if o["head"] == run.branch]
    found = await meridian_store.findings(run.id)
    mine = [f for f in found if f.severity != "pre_existing"]
    counts = Counter(f.state for f in mine)
    assert f"Findings: {', '.join(f'{n} {s}' for s, n in sorted(counts.items()))}." in body
    assert "OUTSIDE-PROBLEM" not in body

    host.states[run.pr_number] = green(run)
    await dev.poll_once()
    await dev.wait_idle()
    comments = [c[2] for c in host.named("add_comment") if c[1] == run.pr_number]
    assert comments and all("pre_existing" not in c for c in comments)
    briefs = [a for a in engine.asks if a.wo == W1 and a.kind == "brief"]
    assert briefs and all(
        "OUTSIDE-PROBLEM" not in a.prompt and "pre_existing [" not in a.prompt for a in briefs
    )


async def test_the_gate_event_counts_no_problem_outside_the_task(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,
    tools: Tools,
) -> None:  # fmt: skip
    result = (
        '{"results": [{"check_id": "r", "path": "README.md", "start": {"line": 1},'
        ' "extra": {"message": "m"}}], "errors": []}'
    )
    tool(tools(), "semgrep", f"printf '{result}'\n")

    async def also_the_readme(t: Turn) -> EngineTurn:
        turn = await good(t)
        with (t.cwd / "README.md").open("a") as readme:  # line 1 stays: the base has the result
            readme.write("more\n")
        git(t.cwd, "commit", "-q", "-am", "readme")
        return turn

    engine.scripts[W1] = also_the_readme
    await run_wave(make, ready)
    run = await run_of(meridian_store, ready.tdd, W1)
    [f] = await meridian_store.findings(run.id)
    assert (f.source, f.severity) == ("gate:semgrep", "pre_existing")
    events = await meridian_store.dev_events(run.id)
    assert [e.detail["findings"] for e in events if e.kind == "gate"] == [0]
