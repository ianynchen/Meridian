"""The check command on the base commit before the first coding session (MERIDIAN-184), through the
real store, the real services and real git. The fake `srt` runs `sh check.sh` for real."""

import asyncio
import os
import re
from pathlib import Path

import pytest
from test_development_service import (  # noqa: F401
    RUNS_PROOF,
    FakeEngine,
    Host,
    Make,
    Tools,
    Turn,
    answer,
    engine,
    folder_of,
    gate_tools,
    git,
    good,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    run_of,
    run_wave,
    tool,
    tools,
    view_of,
)
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import drop, hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.development.ports import DevEventRow
from meridian.application.development.service import (
    DevelopmentRefused,
    DevelopmentService,
    OrderView,
)
from meridian.application.identity import operator
from meridian.application.systems.service import SystemsService

GREEN = "exit 0\n"
RED = "echo broken\nexit 1\n"


def check(remotes: Path, body: str, *names: str) -> None:  # noqa: F811
    """A new commit on `main` of each repo (default all) with this `check.sh`."""
    for name in names or ("api", "store", "web"):
        repo = remotes / f"{name}.git"
        (repo / "check.sh").write_text(body)
        (repo / ".gitignore").write_text("ignored/\n")
        git(repo, "add", "check.sh", ".gitignore")
        git(repo, "commit", "-q", "-m", "the check")


@pytest.fixture
async def checked(
    ready: Integration, systems: SystemsService, tools: Tools,  # noqa: F811
) -> Integration:  # fmt: skip
    """`ready` with the check command `sh check.sh`, which the fake `srt` runs."""
    tool(tools(), "srt", RUNS_PROOF + "exit 0\n")  # the checks of the plan are green
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await systems.confirm_check(repo.id, "sh check.sh", False)
    return ready


async def sessions_of(store: MeridianStore, run_id: object) -> list[DevEventRow]:
    """The `started` events of the sessions of a run."""
    events = await store.dev_events(run_id)  # type: ignore[arg-type]
    return [e for e in events if e.kind == "started" and "session" in e.detail]


async def test_a_red_base_stops_the_run_before_a_session(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    lines = 'i=1; while [ $i -le 50 ]; do echo "line $i"; i=$((i+1)); done\n'
    check(remotes, f"{lines}pwd\necho /Users/bob/x\nexit 1\n")
    await run_wave(make, checked, parallel=1)  # one slot: each failed run frees it for the next
    assert engine.sessions == []
    for wo in (W1, W1B, W3):
        assert (await run_of(meridian_store, checked.tdd, wo)).state == "failed"
    run = await run_of(meridian_store, checked.tdd, W1)
    sha = git(remotes / "api.git", "rev-parse", "HEAD")
    assert run.error == (
        f"The check command is red on main ({sha[:7]}) before any change: `sh check.sh`, exit 1"
    )
    assert run.base_sha is None and run.ended_at is not None
    event = (await meridian_store.dev_events(run.id))[-1]
    assert (event.kind, event.detail["reason"]) == ("failed", run.error)
    assert event.detail["base_check"] == "failed"
    output = event.detail["output"]
    assert isinstance(output, str)
    assert output.splitlines() == [*(f"line {i}" for i in range(13, 51)), "./repo", "<path>"]
    assert "/Users/bob" not in output and str(folder_of(tmp_path, run)) not in output


async def test_a_green_base_opens_the_session_on_a_clean_clone(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(
        remotes,
        "git checkout -q -b other\n"
        "echo more >> README.md\necho x > left.txt\nmkdir -p ignored\necho x > ignored/dep\n",
    )
    seen: list[tuple[str, str, str, bool]] = []

    async def look(t: Turn) -> EngineTurn:
        if t.n == 1:
            seen.append((
                git(t.cwd, "branch", "--show-current"),
                git(t.cwd, "status", "--porcelain"), git(t.cwd, "rev-parse", "HEAD"),
                (t.cwd / "ignored/dep").exists(),
            ))  # fmt: skip
        return await good(t)

    engine.scripts[W1] = look
    await run_wave(make, checked)
    base = git(remotes / "api.git", "rev-parse", "main")
    run = await run_of(meridian_store, checked.tdd, W1)
    assert seen == [(run.branch, "", base, True)]
    assert (run.state, run.error, run.base_sha) == ("pr_open", None, base)
    [started] = await sessions_of(meridian_store, run.id)
    assert started.detail["base_check"] == "passed"


async def test_a_repaired_base_is_checked_again(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert (run.state, engine.sessions) == ("failed", [])
    check(remotes, GREEN, "api")
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, checked.tdd, W1)
    assert (run.state, run.error) == ("pr_open", None)
    assert run.base_sha == git(remotes / "api.git", "rev-parse", "main")
    [started] = await sessions_of(meridian_store, run.id)
    assert started.detail["base_check"] == "passed"


async def test_a_run_with_a_session_is_not_checked_again(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, "echo x >> ../count\n")

    async def no_commit(t: Turn) -> EngineTurn:
        return answer(t.proof)

    engine.scripts[W1] = no_commit
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed" and run.base_sha is not None
    seen: list[str] = []

    async def count(t: Turn) -> EngineTurn:
        if t.n == 1:
            seen.append((folder_of(tmp_path, run) / "count").read_text())
        return await good(t)

    engine.scripts[W1] = count
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    assert seen == ["x\n"]
    assert (await run_of(meridian_store, checked.tdd, W1)).state == "pr_open"
    first, second = await sessions_of(meridian_store, run.id)
    assert first.detail["base_check"] == "passed" and "base_check" not in second.detail


async def test_the_check_has_its_own_time_limit(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, "echo more >> README.md\necho x > left.txt\nsleep 30\n")
    limits = {"code": Limits(time_cap_seconds=2.0, tool_calls=400, max_attempts=3)}
    await run_wave(make, checked, limits=limits)
    assert engine.sessions == []
    run = await run_of(meridian_store, checked.tdd, W1)
    sha = git(remotes / "api.git", "rev-parse", "HEAD")
    line = f"The check command did not end in 2 seconds on main ({sha[:7]})"
    assert (run.state, run.error, run.base_sha) == ("failed", line, None)
    event = (await meridian_store.dev_events(run.id))[-1]
    assert event.detail == {"reason": line, "base_check": "failed", "output": ""}
    assert git(folder_of(tmp_path, run) / "repo", "status", "--porcelain") == ""


async def test_no_check_command_no_step(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    systems: SystemsService, tools: Tools,  # noqa: F811
) -> None:  # fmt: skip
    tool(tools(), "srt", "echo x >> ../calls\n" + RUNS_PROOF + "exit 0\n")
    found = await systems.system_named("Shop")
    assert found is not None
    for repo in found[1]:
        await meridian_store.confirm_check(repo.id, " ", False)
    called: list[bool] = []

    async def look(t: Turn) -> EngineTurn:
        called.append((t.cwd.parent / "calls").exists())
        return await good(t)

    engine.scripts[W1] = look
    await run_wave(make, checked)
    assert called == [False]
    run = await run_of(meridian_store, checked.tdd, W1)
    [started] = await sessions_of(meridian_store, run.id)
    assert "base_check" not in started.detail


async def test_no_srt_fails_before_the_coding(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tools: Tools, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, GREEN)
    (tools() / "srt").unlink()
    dirs = [d for d in os.environ["PATH"].split(os.pathsep) if not (Path(d) / "srt").exists()]
    monkeypatch.setenv("PATH", os.pathsep.join(dirs))
    await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    line = "The gate needs srt: install it (see the RUNBOOK)"
    assert (run.state, run.error, run.base_sha) == ("failed", line, None)
    assert engine.sessions == []


PASSED = "It passed on the base commit before you started. A failure now comes from your change."
SKIPPED = (
    "The owner started this work order without a green check on the base commit. It must be green"
    " at the end of your work."
)


async def row_of(dev: DevelopmentService, ready: Integration) -> OrderView:  # noqa: F811
    [row] = [r for r in (await view_of(dev, ready.tdd)).runs if r.work_order == W1]
    return row


def keeps_brief(engine: FakeEngine, briefs: list[str]) -> None:  # noqa: F811
    """W1's sessions do the work and add the `brief.md` that they read to `briefs`."""

    async def script(t: Turn) -> EngineTurn:
        if t.n == 1:
            briefs.append((t.cwd.parent / "brief.md").read_text())
        return await good(t)

    engine.scripts[W1] = script


async def no_report(t: Turn) -> EngineTurn:
    return EngineTurn(False, None, "down", {"input_tokens": 1})


async def test_start_without_the_check_opens_the_session(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    briefs: list[str] = []
    keeps_brief(engine, briefs)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert (run.state, briefs) == ("failed", [])
    row = await row_of(dev, checked)
    assert row.skip_check is True and row.again is not None and row.again.on

    check(remotes, "echo still broken\nexit 1\n", "api")  # `main` moved and is still red
    await dev.start_again(run.id, operator(), skip_check=True)
    await dev.wait_idle()
    text = briefs[0]  # the red gate opens more sessions, in the fix rounds
    assert f"`sh check.sh`\n{SKIPPED}\n" in text and PASSED not in text
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.base_sha == git(remotes / "api.git", "rev-parse", "main")
    events = await meridian_store.dev_events(run.id)
    [again] = [e for e in events if e.kind == "again"]
    assert (again.actor, again.detail) == (operator().as_str(), {"base_check": "skipped"})
    started = (await sessions_of(meridian_store, run.id))[0]
    assert started.detail["base_check"] == "skipped"


async def test_the_gate_still_needs_a_green_check(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed"
    await dev.start_again(run.id, operator(), skip_check=True)
    await dev.wait_idle()
    assert "gate:check" in {f.source for f in await meridian_store.findings(run.id)}


async def test_the_skip_is_for_one_start(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)

    async def down(*_: object, **__: object) -> str:
        raise RuntimeError("no network")

    with monkeypatch.context() as m:  # the start without the check ends before a session
        m.setattr("meridian.application.development.workspace.Workspaces.prepare", down)
        await dev.start_again(run.id, operator(), skip_check=True)
        await dev.wait_idle()
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed" and run.base_sha is None and "no network" in (run.error or "")
    await dev.start_again(run.id, operator())
    await dev.wait_idle()
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed" and "is red on main" in (run.error or "")
    assert engine.sessions == []


async def test_the_minutes_count_from_the_new_start(
    make: Make, checked: Integration, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed" and run.started_at is not None
    check(remotes, "touch ../in\nwhile [ ! -e ../go ]; do sleep 0.05; done\n", "api")
    await dev.start_again(run.id, operator())
    folder = folder_of(tmp_path, run)
    async with asyncio.timeout(30):
        while not (folder / "in").exists():
            await asyncio.sleep(0.05)
    row = await row_of(dev, checked)
    [again] = [e for e in await meridian_store.dev_events(run.id) if e.kind == "again"]
    (folder / "go").touch()
    await dev.wait_idle()
    assert row.tag.why == "the check command runs on main first"
    assert row.started_at is not None and row.started_at > again.at


async def test_the_line_of_a_start_without_the_check(
    make: Make, checked: Integration, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    entered, go = asyncio.Event(), asyncio.Event()

    async def held(*_: object, **__: object) -> str:
        entered.set()
        await go.wait()
        raise RuntimeError("no network")

    monkeypatch.setattr("meridian.application.development.workspace.Workspaces.prepare", held)
    lines: list[tuple[str | None, str | None]] = []
    for skip in (True, False):  # the skip is for one start
        entered.clear()
        go.clear()
        await dev.start_again(run.id, operator(), skip_check=skip)
        await asyncio.wait_for(entered.wait(), 30)
        row, page = await row_of(dev, checked), await dev.work_order(checked.tdd, W1)
        assert page is not None and (row.state, page.state) == ("coding", "coding")
        lines.append((row.tag.why, page.tag.why))
        go.set()
        await dev.wait_idle()
    line = "the check command runs on main first"
    assert lines == [("standard · sonnet", "standard"), (line, line)]


async def test_skip_is_refused_on_another_failure(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, GREEN)
    engine.scripts[W1] = no_report
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed"
    assert (await row_of(dev, checked)).skip_check is False
    line = "The run did not stop on the check command"
    with pytest.raises(DevelopmentRefused, match=f"^{re.escape(line)}$"):
        await dev.start_again(run.id, operator(), skip_check=True)
    assert (await run_of(meridian_store, checked.tdd, W1)).state == "failed"


async def test_the_button_goes_after_another_failure(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert (await row_of(dev, checked)).skip_check is True
    engine.scripts[W1] = no_report
    await dev.start_again(run.id, operator(), skip_check=True)
    await dev.wait_idle()
    row = await row_of(dev, checked)
    assert (row.state, row.skip_check) == ("failed", False)
    assert row.again is not None and row.again.on
    briefs: list[str] = []
    keeps_brief(engine, briefs)
    await dev.start_again(run.id, operator())  # a new session of a run that skipped the check
    await dev.wait_idle()
    assert f"`sh check.sh`\n{SKIPPED}\n" in briefs[0]


async def test_the_button_is_off_with_the_reason_of_start_again(
    make: Make, checked: Integration, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, RED)
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    await dev.pause(checked.tdd, operator())
    row = await row_of(dev, checked)
    assert row.skip_check is True and row.again is not None
    assert (row.again.on, row.again.why) == (False, "Development is paused")
    with pytest.raises(DevelopmentRefused, match="^Development is paused$"):
        await dev.start_again(run.id, operator(), skip_check=True)


async def test_the_brief_says_that_the_check_passed(
    make: Make, checked: Integration, engine: FakeEngine, meridian_store: MeridianStore,  # noqa: F811
    remotes: Path, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    check(remotes, GREEN)
    engine.scripts[W1] = no_report
    dev = await run_wave(make, checked)
    run = await run_of(meridian_store, checked.tdd, W1)
    assert run.state == "failed" and run.base_sha is not None
    line = f"`sh check.sh`\n{PASSED}\n"
    assert line in (folder_of(tmp_path, run) / "brief.md").read_text()
    briefs: list[str] = []
    keeps_brief(engine, briefs)
    await dev.start_again(run.id, operator())  # the step does not run again
    await dev.wait_idle()
    [text] = briefs
    assert line in text


async def test_the_base_check_of_a_csharp_repo_gets_the_certificate_service(
    make: Make, checked: Integration, engine: FakeEngine, tools: Tools, remotes: Path,  # noqa: F811
) -> None:  # fmt: skip
    # NuGet cannot check a certificate without it, so each C# base would be red
    tool(tools(), "srt", 'grep -q \'"enableWeakerNetworkIsolation": true\' "$2"\n')
    repo = remotes / "api.git"
    (repo / "Shop.csproj").write_text("x\n")
    git(repo, "add", "Shop.csproj")
    git(repo, "commit", "-q", "-m", "C#")
    await run_wave(make, checked)
    assert engine.of(W1) and not engine.of(W3)  # W3 is in a repo with no C#


async def test_the_settings_of_the_base_check_are_outside_every_run_folder(
    make: Make, checked: Integration, tools: Tools, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    # a check can write a run folder, so it could replace a settings file there; the settings go in
    # a temporary folder outside work_dir instead
    log = tmp_path / "settings.log"
    tool(tools(), "srt", f'echo "$2" >> "{log}"\nexit 1\n')  # a red base: no other step runs
    await run_wave(make, checked)
    places = [Path(x) for x in log.read_text().splitlines()]
    assert places and not any(p.is_relative_to(tmp_path / "work") for p in places)
