"""The check command on the base commit before the first coding session (MERIDIAN-184), through the
real store, the real services and real git. The fake `srt` runs `sh check.sh` for real."""

import os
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
)
from test_integration_plan_checks import W1B, Integration, design  # noqa: F401
from test_low_level_state import service  # noqa: F401
from test_ticket_service import drop, hub, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W3

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.engine import EngineTurn
from meridian.application.development.ports import DevEventRow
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
        await systems.confirm_check(found[0].id, repo.id, "sh check.sh", False)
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
        "echo more >> README.md\necho x > left.txt\nmkdir -p ignored\necho x > ignored/dep\n",
    )
    seen: list[tuple[str, str, bool]] = []

    async def look(t: Turn) -> EngineTurn:
        if t.n == 1:
            seen.append((
                git(t.cwd, "status", "--porcelain"), git(t.cwd, "rev-parse", "HEAD"),
                (t.cwd / "ignored/dep").exists(),
            ))  # fmt: skip
        return await good(t)

    engine.scripts[W1] = look
    await run_wave(make, checked)
    base = git(remotes / "api.git", "rev-parse", "main")
    assert seen == [("", base, True)]
    run = await run_of(meridian_store, checked.tdd, W1)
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
