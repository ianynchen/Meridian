"""The review brief (`PrBrief`), with the real store, the real authoring and ticket services, real
git (a local repo reached by its SSH URL) and a scripted reviewer that answers the brief session
by `BRIEF_SCHEMA`. The run comes to `pr_open` by the real path (a wave), gets a passing verdict
on its head, and the store's taker moves it to `pr_brief` as the service does."""

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_development_service import (  # noqa: F401
    LIMITS,
    Ask,
    FakeEngine,
    Make,
    _Decided,
    engine,
    gate_tools,
    git,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    settings,
    tools,
)
from test_integration_plan_checks import Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.development.coding import Job, hide_of
from meridian.application.development.ports import DevRunRow, NewEvent, NewFinding
from meridian.application.development.prbrief import PrBrief
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel import load_declaration
from meridian.application.ports import RepoRow
from meridian.application.systems.service import SystemsService

pytestmark = pytest.mark.unbriefed

FINDING = "A second hold on one book is lost"


@dataclass
class World:
    store: MeridianStore
    engine: FakeEngine
    authoring: AuthoringService
    job: Job
    repo: RepoRow
    remote: Path
    tmp: Path
    run_id: object
    head: str
    mark: int = 0
    asked: int = 0

    async def run(self) -> DevRunRow:
        run = await self.store.dev_run(self.run_id)  # type: ignore[arg-type]
        assert run is not None
        return run

    async def take(self) -> DevRunRow:
        taken = await self.store.take_waiting(5)
        assert taken is not None and (taken.id, taken.state) == (self.run_id, "pr_brief")
        return taken

    async def drive(self, run: DevRunRow) -> DevRunRow:
        async def read() -> RepoRow:
            return self.repo

        brief = PrBrief(self.store, self.authoring, load_declaration(), run, read, self.job)
        await asyncio.wait_for(brief.drive(), 60)
        return await self.run()

    def push_outside(self, files: dict[str, str]) -> str:
        """A commit on the PR branch of the remote from another clone (the owner)."""
        branch = f"meridian/{W1.lower()}"
        other = self.tmp / f"other-{uuid4().hex[:6]}"
        git(self.tmp, "clone", "-q", "-b", branch, str(self.remote), str(other))
        for path, text in files.items():
            (other / path).parent.mkdir(parents=True, exist_ok=True)
            (other / path).write_text(text)
            git(other, "add", path)
        git(other, "commit", "-q", "-m", "the owner's change")
        git(other, "push", "-q", "origin", branch)
        return git(other, "rev-parse", "HEAD")

    async def events(self, kind: str) -> list[dict[str, object]]:
        return [
            {"sha": e.sha, **e.detail}
            for e in (await self.store.dev_events(self.run_id))[self.mark :]  # type: ignore[arg-type]
            if e.kind == kind
        ]

    def asks(self) -> list[Ask]:
        return [a for a in self.engine.asks[self.asked :] if a.kind == "brief"]


@pytest.fixture
async def world(
    make: Make, ready: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    service: AuthoringService, systems: SystemsService, remotes: Path,  # noqa: F811
    tmp_path: Path,
) -> World:  # fmt: skip
    """W1 at `pr_open` with a passing verdict on its head, which waits for its brief; the
    service is stopped."""
    dev = await run_wave(make, ready)
    await dev.aclose()
    run = await run_of(meridian_store, ready.tdd, W1)
    assert run.state == "pr_open" and run.head_sha is not None
    head = run.head_sha
    report = {
        "calls": ["Held books are kept in the loans table"],
        "tests": [{"scenario": "a hold", "path": "tests/test_hold.py", "name": "test_hold"}],
    }
    assert await meridian_store.change_run(
        run.id, "pr_open", "pr_open", NewEvent("meridian", "gate", head, {"step": "unit tests"}),
        verdict="passes", verdict_sha=head, report=report,
    )  # fmt: skip
    await meridian_store.add_findings(
        run.id, [NewFinding("reviewer:spec", "important", FINDING, "it breaks", "a.py", 1, "x")],
        round=0, sha=head, actor="agent:opus", stage="pr",
    )  # fmt: skip
    found = await systems.system_named("Shop")
    assert found is not None
    repo = next(r for r in found[1] if r.id == run.repo_id)
    sets = settings(tmp_path)
    job = Job(engine, sets, Workspaces(sets.work_dir), LIMITS)
    world = World(
        meridian_store, engine, service, job, replace(repo, has_ci=True), remotes / "api.git",
        tmp_path, run.id, head,
    )  # fmt: skip
    world.mark = len(await meridian_store.dev_events(run.id))
    world.asked = len(engine.asks)
    return world


def script(world: World, **over: object):  # type: ignore[no-untyped-def]
    """The brief session answers with `over` on a base answer."""

    async def brief(ask: Ask) -> dict[str, object] | EngineTurn | None:
        if ask.kind != "brief":
            return None
        if callable(over.get("answer")):
            return over["answer"](ask)  # type: ignore[no-any-return, operator]
        return {
            "overview": "It holds books.",
            "tests": "One test.",
            "security": "Nothing.",
            "effort": 2,
            "effort_why": "Small.",
            "walk": [],
        } | over  # type: ignore[return-value]

    world.engine.reviews[W1] = brief


async def test_the_brief_is_stored_with_its_sha_and_the_run_is_back_in_pr_open(
    world: World,
) -> None:
    script(world)
    before = await world.run()
    run = await world.take()
    after = await world.drive(run)
    assert (after.state, after.brief_sha, after.rounds_post) == (
        "pr_open", world.head, before.rounds_post,
    )  # fmt: skip
    assert after.brief is not None
    assert (after.brief["sha"], after.brief["effort"]) == (world.head, 2)
    assert await world.events("brief") == [{"sha": world.head, "effort": 2}]
    assert await world.store.take_waiting(5) is None


async def test_the_walk_is_checked_against_the_diff(world: World) -> None:
    run = await world.take()
    ws = world.job.workspaces
    await ws.reset(run, world.repo, world.head)
    stat = await ws.numstat(run, await ws.fork(run, world.repo), world.head)
    *named, left_out = stat
    walk = [{"path": "nowhere.py", "group": "G", "sentence": "S"}]
    walk += [{"path": p, "group": "G", "sentence": "S"} for p in named]
    script(world, walk=walk)
    after = await world.drive(run)
    assert after.brief is not None
    steps = after.brief["walk"]
    assert [s["path"] for s in steps] == [*named, left_out]  # type: ignore[index, union-attr]
    assert steps[-1] == {  # type: ignore[index]
        "path": left_out, "group": "Other files", "sentence": "",
        "added": stat[left_out][0], "removed": stat[left_out][1],
    }  # fmt: skip


async def test_the_prompt_has_the_findings_gate_calls_and_tests(world: World) -> None:
    script(world)
    await world.drive(await world.take())
    [ask, *_] = world.asks()
    assert FINDING in ask.prompt
    assert "unit tests" in ask.prompt
    assert "Held books are kept in the loans table" in ask.prompt
    assert "tests/test_hold.py" in ask.prompt


async def test_the_prompt_has_no_decisions_part(world: World) -> None:
    decided = _Decided([SimpleNamespace(decision_id="d1", outcome="Use X", scenario="s")])
    world.job = replace(world.job, decisions=decided)  # type: ignore[arg-type]
    script(world)
    await world.drive(await world.take())
    assert world.asks() and all("Decisions in force" not in a.prompt for a in world.asks())


async def test_the_stored_brief_is_cleaned(world: World) -> None:
    run = await world.take()
    folder = world.job.workspaces.folder(run.id)
    script(world, overview=f"See {folder.root}/notes.md")
    after = await world.drive(run)
    assert after.brief is not None
    assert str(folder.root) not in str(after.brief) and "./notes.md" in str(after.brief)
    assert hide_of(folder)


async def test_a_failed_turn_records_failed_and_goes_back_to_pr_open(world: World) -> None:
    async def nothing(ask: Ask) -> EngineTurn | None:
        return EngineTurn(False, None, None, {"input_tokens": 5})

    world.engine.reviews[W1] = nothing
    after = await world.drive(await world.take())
    assert (after.state, after.brief_sha, after.brief) == ("pr_open", None, None)
    [failed] = await world.events("failed")
    assert failed["sha"] == world.head and failed["brief"] is True
    assert str(failed["reason"]).startswith("The brief gave no answer")
    assert await world.store.take_waiting(5) is None


async def test_an_owner_push_during_the_turn_keeps_the_old_sha(world: World) -> None:
    pushed: list[str] = []

    async def push(ask: Ask) -> dict[str, object] | None:
        if ask.kind == "brief" and not pushed:
            pushed.append(world.push_outside({"loans/new.py": "x = 1\n"}))
        return {
            "overview": "o",
            "tests": "t",
            "security": "s",
            "effort": 1,
            "effort_why": "w",
            "walk": [],
        }

    world.engine.reviews[W1] = push
    after = await world.drive(await world.take())
    assert (after.state, after.brief_sha) == ("pr_open", world.head)
    new = pushed[0]
    assert await world.store.change_run(
        after.id, "pr_open", "pr_open", None, head_sha=new, verdict="passes", verdict_sha=new
    )  # the poll
    again = await world.store.take_waiting(5)
    assert again is not None and (again.id, again.state) == (after.id, "pr_brief")


async def test_an_owner_push_before_the_turn_moves_the_head(world: World) -> None:
    script(world)
    run = await world.take()
    tip = world.push_outside({"loans/new.py": "x = 1\n"})
    after = await world.drive(run)
    assert (after.state, after.head_sha, after.brief_sha) == ("pr_open", tip, None)
    assert await world.events("push") == [{"sha": tip, "outside": True}]
    assert await world.events("brief") == [] and world.asks() == []
