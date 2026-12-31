"""The start checks between the waves (MERIDIAN-293) through the real service and store; the fake
`srt` runs `sh start.sh` of the present `main` for real."""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from metric_recorder import MetricRecorder
from span_recorder import SpanRecorder
from test_development_service import (  # noqa: F401
    LIMITS,
    FakeEngine,
    Host,
    LocalDocker,
    Make,
    docker,
    engine,
    gate_tools,
    git,
    green,
    host,
    make,
    merge_all,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    tickets_done,
    tools,
    view_of,
    with_services,
)
from test_development_store import make_tdd, new_run
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import Hub, hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.application.development import startslot
from meridian.application.development.ports import DevRunRow, StartCheckRow
from meridian.application.development.service import (
    PAUSED,
    DevelopmentRefused,
    DevelopmentService,
)
from meridian.application.development.services import LocalServices, project_name
from meridian.application.development.standing import Standing, StartView
from meridian.application.development.startrun import SWITCH_OFF
from meridian.application.development.workspace import Workspaces
from meridian.application.docmodel.placement import Step
from meridian.application.identity import operator
from meridian.application.ports import RepoRow
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService

ME = operator()
RED = "echo port 8080 is in use\nexit 1\n"
GREEN = "exit 0\n"


@dataclass
class World:
    make: Make
    tdd: UUID
    store: MeridianStore
    host: Host
    systems: SystemsService
    remotes: Path
    tmp: Path
    dev: DevelopmentService

    async def repo(self, name: str) -> RepoRow:
        found = await self.systems.system_named("Shop")
        assert found is not None
        return next(r for r in found[1] if r.name == name)

    async def command(self, name: str, command: str | None = "sh start.sh") -> None:
        repo = await self.repo(name)
        await self.systems.confirm_check(repo.id, "make check", False, command)

    def app(self, name: str, body: str) -> str:
        """The short commit of the new `main` of the repo, with this `start.sh`."""
        remote = self.remotes / f"{name}.git"
        (remote / "start.sh").write_text(body)
        git(remote, "add", "start.sh")
        git(remote, "commit", "-q", "--allow-empty", "-m", "the app")
        return git(remote, "rev-parse", "HEAD")[:7]

    async def merged(self, dev: DevelopmentService | None = None) -> None:
        """Each open PR is merged on GitHub; then one poll, and all that follows from it."""
        await merge_all(self.store, self.host, self.tdd)
        await self.polled(dev)

    async def polled(self, dev: DevelopmentService | None = None) -> None:
        dev = dev or self.dev
        await dev.poll_once()
        await asyncio.wait_for(dev.wait_idle(), 60)

    async def checks(self) -> list[StartCheckRow]:
        return await self.store.start_checks(self.tdd)

    async def starts(self) -> tuple[StartView, ...]:
        return (await view_of(self.dev, self.tdd)).starts

    async def standing(self) -> Standing:
        found = await self.dev.standing(self.tdd)
        assert found is not None
        return found

    async def wave_2(self) -> DevRunRow | None:
        runs = await self.store.dev_runs(self.tdd)
        return next((r for r in runs if r.work_order == W2), None)

    async def red(self) -> StartCheckRow:
        """Wave 1 is merged, and `api` does not start."""
        await self.command("api")
        self.app("api", RED)
        await self.merged()
        [check] = await self.checks()
        assert check.state == "red"
        return check

    def folder(self, check_id: UUID) -> Path:
        return Workspaces(self.tmp / "work").folder(check_id).root


@pytest.fixture
async def world(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    systems: SystemsService, remotes: Path, tmp_path: Path,  # noqa: F811
) -> World:  # fmt: skip
    """Wave 1 (`api`, `web`) has its open PRs; wave 2 is one work order in `store`."""
    dev = await run_wave(make, ready)
    return World(make, ready.tdd, meridian_store, host, systems, remotes, tmp_path, dev)


async def until(done: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(30):
        while not await done():
            await asyncio.sleep(0.02)


def held(path: Path, end: str = GREEN) -> str:
    """An app whose start says that it is there, and waits for `path`."""
    return f'touch "{path}.in"\nwhile [ ! -f "{path}" ]; do sleep 0.05; done\n{end}'


async def there(path: Path) -> bool:
    return path.exists()


# -- a wave ends


async def test_a_green_check_starts_the_next_wave_with_no_press(world: World) -> None:
    await world.command("api")
    sha = world.app("api", GREEN)
    assert await world.starts() == ()
    await world.merged()
    [check] = await world.checks()
    assert (check.state, check.actor, check.reason) == ("passed", "meridian", None)
    run = await world.wave_2()
    assert run is not None and check.ended_at is not None and run.created_at > check.ended_at
    assert (await world.store.dev_events(run.id))[0].actor == "meridian"
    assert not world.folder(check.id).exists()

    # in the middle of wave 2 the Plans page keeps the line, and the Projects page has none
    api = await world.repo("api")
    assert await world.starts() == (
        StartView(api.id, "api", "passed", f"api starts on main ({sha})", check.id, check.output,
                  check.ended_at, "main"),
    )  # fmt: skip
    assert (await world.standing()).starts == ()
    await world.polled()
    assert len(await world.checks()) == 1


async def test_a_red_check_holds_the_next_wave_also_for_a_press(world: World) -> None:
    await world.command("api")
    sha = world.app("api", RED)
    await world.merged()
    await world.polled()
    [check] = await world.checks()  # the second poll makes no new one
    line = f"api does not start on main ({sha})"
    view = await view_of(world.dev, world.tdd)
    assert (view.start.wave, view.start.on, view.start.why) == (2, False, line)
    assert isinstance(view.start.why, Step)
    with pytest.raises(DevelopmentRefused, match=f"^{re.escape(line)}$"):
        await world.dev.start_wave(world.tdd, 2, ME)
    assert await world.wave_2() is None
    [start] = view.starts
    assert (start.state, start.check_id) == ("red", check.id)
    assert start.output.splitlines()[-1] == "port 8080 is in use"
    assert start.text == f"{line}: exit 1. {SWITCH_OFF}"
    assert (await world.standing()).starts == (start,)


async def test_a_red_check_without_a_clone_has_no_brackets(world: World) -> None:
    await world.command("api")
    git(world.remotes / "api.git", "branch", "-m", "gone")
    await world.merged()
    view = await view_of(world.dev, world.tdd)
    assert view.start.why == "api does not start on main"
    assert view.starts[0].text.startswith("api does not start on main: ")


async def test_the_last_wave_gets_a_check(world: World) -> None:
    await world.merged()
    assert await world.checks() == []  # `api` has no start command
    await world.command("store")
    sha = world.app("store", RED)
    await world.merged()
    [check] = await world.checks()
    assert (check.state, check.repo_id) == ("red", (await world.repo("store")).id)
    standing = await world.standing()
    assert (standing.start.wave, standing.start.why) == (
        None, f"store does not start on main ({sha})",
    )  # fmt: skip
    assert [s.state for s in standing.starts] == ["red"]


async def test_two_repos_start_one_after_the_other(world: World) -> None:
    log = world.tmp / "log"
    for name in ("api", "web"):
        await world.command(name)
        world.app(name, f'echo in >> "{log}"\nsleep 0.3\necho out >> "{log}"\n')
    await world.merged()
    assert log.read_text().split() == ["in", "out", "in", "out"]
    assert [c.state for c in await world.checks()] == ["passed", "passed"]
    assert await world.wave_2() is not None


async def test_a_check_takes_no_slot_of_the_coding_runs(world: World) -> None:
    await world.dev.aclose()
    other = await make_tdd(world.store, "Other")
    await world.store.start_development(other, 1, [new_run("WO-X")])
    assert await world.store.take_waiting(1) is not None  # a run of another TDD has the one slot
    await world.command("api")
    world.app("api", GREEN)
    await world.merged(world.make(parallel=1))
    assert [c.state for c in await world.checks()] == ["passed"]
    run = await world.wave_2()
    assert run is not None and run.state == "waiting"


async def test_a_work_order_added_to_a_wave_with_merges_starts_with_no_check(
    make: Make, ready: Integration, meridian_store: MeridianStore, host: Host,  # noqa: F811
    systems: SystemsService, remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    dev = make()
    world = World(make, ready.tdd, meridian_store, host, systems, remotes, tmp_path, dev)
    await world.command("api")
    world.app("api", GREEN)
    order = next(o for o in (await view_of(dev, ready.tdd)).runs if o.work_order == W1)
    api = await world.repo("api")
    only = replace(new_run(W1, order.plan_id), component=order.component, repo_id=api.id)
    [run] = await meridian_store.start_development(ready.tdd, 1, [only])
    now = run.created_at
    assert await meridian_store.change_run(run.id, "waiting", "merged", None, ended_at=now)
    await world.polled()
    assert {W1B, W3} <= {r.work_order for r in await meridian_store.dev_runs(ready.tdd)}
    assert await world.checks() == []


async def test_a_paused_tdd_makes_no_check_until_it_goes_on(world: World) -> None:
    await world.command("api")
    world.app("api", GREEN)
    await world.dev.pause(world.tdd, ME)
    await world.merged()
    assert await world.checks() == []
    [start] = await world.starts()
    assert (start.state, start.text, start.check_id) == ("due", "Meridian starts api on main", None)
    await world.dev.resume(world.tdd, ME)
    await world.polled()
    assert [c.state for c in await world.checks()] == ["passed"]


@pytest.mark.parametrize(("body", "state"), [(RED, "red"), (GREEN, "passed")])
async def test_a_merge_that_is_not_recorded_yet_holds_the_next_wave(
    world: World, monkeypatch: pytest.MonkeyPatch, body: str, state: str
) -> None:
    """The owner merges two PRs one after the other: the step after the first one reads the ticket
    of the second one as done, while the run of the second one is still `pr_open`."""
    await world.command("web")
    world.app("web", body)
    for run in await world.store.dev_runs(world.tdd):
        assert run.pr_number is not None
        world.host.states[run.pr_number] = green(run)
    await world.polled()

    async def merge(wo: str) -> None:
        run = await run_of(world.store, world.tdd, wo)
        assert run.head_sha is not None
        await world.dev.merge(world.tdd, wo, sha=run.head_sha, overrule=True, actor=ME)

    await merge(W1)
    await world.dev.wait_idle()
    web = (await run_of(world.store, world.tdd, W3)).id
    window, stepped = asyncio.Event(), asyncio.Event()
    remove, read_status, step = Workspaces.remove, TicketService.read_status, world.dev._step

    async def slow_remove(self: Workspaces, run_id: UUID) -> None:
        if run_id == web:  # its ticket is done, `merged` is not written
            window.set()
            await stepped.wait()
        await remove(self, run_id)

    async def late_status(self: TicketService, row: Any) -> Any:
        if row.work_order == W3:
            await window.wait()
        return await read_status(self, row)

    async def the_step(tdd_id: UUID) -> None:
        await step(tdd_id)
        assert (await run_of(world.store, world.tdd, W3)).state == (
            "merged" if stepped.is_set() else "pr_open"
        )
        stepped.set()

    monkeypatch.setattr(Workspaces, "remove", slow_remove)
    monkeypatch.setattr(TicketService, "read_status", late_status)
    monkeypatch.setattr(world.dev, "_step", the_step)
    async with asyncio.timeout(60):
        await merge(W1B)
        await merge(W3)
        await world.dev.wait_idle()
    [check] = await world.checks()
    assert check.state == state
    wave_2 = await world.wave_2()
    if state == "red":
        assert wave_2 is None
    else:
        assert wave_2 is not None and check.ended_at is not None
        assert wave_2.created_at > check.ended_at


async def test_a_ticket_that_github_closed_first_holds_the_next_wave(
    world: World, tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    await world.command("api")
    world.app("api", GREEN)
    await merge_all(world.store, world.host, world.tdd)
    run = await run_of(world.store, world.tdd, W1B)
    assert run.pr_number is not None
    world.host.states[run.pr_number] = green(run)  # Meridian reads it before the merge
    await tickets_done(tickets, hub, world.tdd, W1, W1B, W3)
    await world.polled()
    line = f"The pull request of {W1B} is not merged or closed yet"
    with pytest.raises(DevelopmentRefused, match=f"^{line}$"):
        await world.dev.start_wave(world.tdd, 2, ME)
    # W1 of the same repo is merged: its check would not have the code of W1B
    assert (await world.checks(), await world.wave_2()) == ([], None)
    await world.merged()
    assert [c.state for c in await world.checks()] == ["passed"]
    assert await world.wave_2() is not None


# -- the presses


async def test_check_again_on_a_repaired_main_starts_the_next_wave(world: World) -> None:
    red = await world.red()
    world.app("api", GREEN)
    await world.dev.check_start_again(world.tdd, red.id, ME)
    await asyncio.wait_for(world.dev.wait_idle(), 60)
    assert [(c.state, c.actor) for c in await world.checks()] == [
        ("red", "meridian"), ("passed", ME.as_str()),
    ]  # fmt: skip
    assert await world.wave_2() is not None
    with pytest.raises(DevelopmentRefused, match="^The start check is passed$"):  # an old page
        await world.dev.check_start_again(world.tdd, red.id, ME)
    with pytest.raises(LookupError):
        await world.dev.check_start_again(world.tdd, uuid4(), ME)


async def test_continue_without_the_check_starts_the_next_wave(world: World) -> None:
    red = await world.red()
    await world.dev.skip_start(world.tdd, red.id, ME)
    await asyncio.wait_for(world.dev.wait_idle(), 60)
    [check] = await world.checks()
    assert (check.state, check.skipped_by) == ("skipped", ME.as_str())
    [start] = await world.starts()
    assert start.text == "api: continued without the start check"
    assert await world.wave_2() is not None
    with pytest.raises(DevelopmentRefused, match="^The start check is skipped$"):
        await world.dev.skip_start(world.tdd, red.id, ME)


async def test_a_paused_tdd_takes_continue_but_not_check_again(world: World) -> None:
    red = await world.red()
    await world.dev.pause(world.tdd, ME)
    with pytest.raises(DevelopmentRefused, match=f"^{PAUSED}$"):
        await world.dev.check_start_again(world.tdd, red.id, ME)
    await world.dev.skip_start(world.tdd, red.id, ME)
    await world.dev.wait_idle()
    assert [c.state for c in await world.checks()] == ["skipped"]
    assert await world.wave_2() is None


async def test_check_again_is_refused_while_the_project_is_marked(world: World) -> None:
    red = await world.red()

    async def hold(_: UUID) -> str | None:
        return "The project is marked as done"

    world.dev.use_hold(hold)
    with pytest.raises(DevelopmentRefused, match="^The project is marked as done$"):
        await world.dev.check_start_again(world.tdd, red.id, ME)
    assert [c.id for c in await world.checks()] == [red.id]


async def test_no_start_command_now_ends_the_hold(world: World) -> None:
    await world.red()
    await world.command("api", None)
    assert await world.starts() == ()
    assert (await view_of(world.dev, world.tdd)).start.on
    await world.polled()
    assert await world.wave_2() is not None


# -- a stop and an error


async def test_a_restart_in_the_middle_of_check_again_runs_it_again(world: World) -> None:
    red = await world.red()
    go = world.tmp / "go"
    world.app("api", held(go))
    await world.dev.check_start_again(world.tdd, red.id, ME)
    await until(lambda: there(Path(f"{go}.in")))
    [start] = await world.starts()
    assert (start.state, start.text) == ("running", "Meridian starts api on main")
    assert (await view_of(world.dev, world.tdd)).start.why == "Meridian starts api on main first"
    await world.dev.aclose()
    checks = await world.checks()
    assert [c.state for c in checks] == ["red", "interrupted"]
    assert not world.folder(checks[1].id).exists()

    world.app("api", RED)
    world.dev = world.make()
    await world.dev.start()
    await world.polled()
    assert [c.state for c in await world.checks()] == ["red", "interrupted", "red"]
    assert await world.wave_2() is None


async def test_the_start_cleans_the_check_that_a_hard_stop_left(
    world: World, docker: LocalDocker,  # noqa: F811
) -> None:  # fmt: skip
    await world.command("api")
    world.app("api", GREEN)
    await world.dev.aclose()
    api = await world.repo("api")
    assert await world.store.add_start_check(world.tdd, api.id, "meridian") is not None
    left = await world.store.take_start_check()
    assert left is not None
    (world.folder(left.id) / "repo").mkdir(parents=True)
    docker.set("projects", json.dumps([{"Name": project_name(left.id)}]))
    world.dev = world.make()
    await world.dev.start()
    await asyncio.wait_for(world.dev.wait_idle(), 60)
    assert (await world.checks())[0].state == "interrupted"
    assert not world.folder(left.id).exists()
    assert docker.downs(left.id) == 1


@pytest.mark.parametrize("fails", [False, True])
async def test_no_check_starts_before_the_old_containers_are_gone(
    world: World, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    await world.command("api")
    world.app("api", GREEN)
    await world.dev.aclose()
    api = await world.repo("api")
    assert await world.store.add_start_check(world.tdd, api.id, "meridian") is not None
    entered, go = asyncio.Event(), asyncio.Event()

    async def clean_left(*_: object) -> None:
        entered.set()
        await go.wait()
        if fails:
            raise OSError("no answer")

    monkeypatch.setattr(LocalServices, "clean_left", clean_left)
    world.dev = world.make()
    await world.dev.start()
    await asyncio.wait_for(entered.wait(), 30)
    await world.dev._fill()
    assert [c.state for c in await world.checks()] == ["waiting"]
    go.set()
    await asyncio.wait_for(world.dev.wait_idle(), 60)  # with no poll
    assert [c.state for c in await world.checks()] == ["passed"]


async def test_the_next_check_starts_also_when_the_step_after_one_fails(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("api", "web"):
        await world.command(name)
        world.app(name, GREEN)
        repo = await world.repo(name)
        assert await world.store.add_start_check(world.tdd, repo.id, "meridian") is not None

    async def fails(_: UUID) -> None:
        raise OSError("the store is down")

    monkeypatch.setattr(world.dev, "_step", fails)
    world.dev._fill_soon()
    await asyncio.wait_for(world.dev.wait_idle(), 60)
    assert [c.state for c in await world.checks()] == ["passed", "passed"]


async def test_a_waiting_check_that_cannot_run_now_does_not_block_the_next(world: World) -> None:
    await world.command("web")
    world.app("web", GREEN)
    for repo_id in ((await world.repo("api")).id, uuid4(), (await world.repo("web")).id):
        assert await world.store.add_start_check(world.tdd, repo_id, "meridian") is not None
    await world.polled()
    assert [c.state for c in await world.checks()] == ["interrupted", "interrupted", "passed"]


async def test_an_error_of_the_check_is_red_with_its_first_clean_line(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(check: StartCheckRow, *_: object) -> None:
        raise RuntimeError(f"no {world.folder(check.id)}/x\nmore")

    monkeypatch.setattr(startslot, "run_start", fails)
    await world.command("api")
    await world.merged()
    [check] = await world.checks()
    assert (check.state, check.sha, check.output) == ("red", None, "")
    assert check.reason and check.reason.startswith("no ") and "more" not in check.reason
    assert str(world.tmp) not in check.reason


class Flaky:
    """The real store, whose first write of the end of a check fails."""

    def __init__(self, store: MeridianStore) -> None:
        self._store, self.failed = store, 0

    def __getattr__(self, name: str) -> object:
        return getattr(self._store, name)

    async def end_start_check(self, *args: Any, **fields: Any) -> None:
        if not self.failed:
            self.failed += 1
            raise OSError("the store is down")
        await self._store.end_start_check(*args, **fields)


async def test_the_end_of_a_check_is_written_again_after_a_store_error(world: World) -> None:
    await world.command("api")
    world.app("api", GREEN)
    flaky = Flaky(world.store)
    await world.merged(world.make(store=flaky, poll=0.01))
    assert flaky.failed == 1
    assert [c.state for c in await world.checks()] == ["passed"]


async def test_the_switches_cannot_go_on_while_a_check_runs(
    world: World, docker: LocalDocker,  # noqa: F811
) -> None:  # fmt: skip
    go, on = world.tmp / "go", with_services(world.tmp, True)
    await world.command("api")
    world.app("api", held(go))
    await merge_all(world.store, world.host, world.tdd)
    await world.dev.poll_once()
    await until(lambda: there(Path(f"{go}.in")))
    assert str(world.dev.refusal(on)).startswith("Docker and local services can go on only when")
    go.touch()
    await asyncio.wait_for(world.dev.wait_idle(), 60)
    assert world.dev.refusal(on) is None


async def test_a_check_is_one_trace_and_counts_once(
    world: World, spans: SpanRecorder, measured: MetricRecorder
) -> None:
    await world.red()
    span = spans.one("start check")
    assert span.parent is None
    found, sent = measured.metrics()
    points: list[Any] = list(found["meridian.start_checks"].data.data_points)
    assert [(dict(p.attributes), p.value) for p in points] == [({"meridian.result": "red"}, 1)]
    times: list[Any] = list(found["meridian.start_checks.duration"].data.data_points)
    assert [(dict(p.attributes), p.count) for p in times] == [({}, 1)]
    assert "api" not in sent
