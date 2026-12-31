"""One start check (MERIDIAN-293) with real git and real processes. The fake `srt` runs
`sh start.sh` for real; the fake `docker` keeps its calls."""

import asyncio
import os
import shutil
import socket
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from test_development_service import (  # noqa: F401
    RUNS_PROOF,
    LocalDocker,
    Tools,
    docker,
    git,
    remotes,
    tool,
    tools,
)

from meridian.application.assistants.budget import Limits
from meridian.application.development.coding import Job
from meridian.application.development.ports import StartCheckRow
from meridian.application.development.services import LocalServices
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.startrun import StartResult, run_start
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow

OFF = "Docker and local services in runs is off (Settings)."


@dataclass
class World:
    remote: Path
    job: Job
    services: LocalServices
    docker: LocalDocker
    repo: RepoRow
    check: StartCheckRow

    @property
    def folder(self) -> Path:
        return self.job.workspaces.folder(self.check.id).root

    def app(self, body: str) -> str:
        """The new `main`, with this `start.sh`."""
        (self.remote / "start.sh").write_text(body)
        git(self.remote, "add", "start.sh")
        git(self.remote, "commit", "-q", "-m", "the app")
        return git(self.remote, "rev-parse", "HEAD")

    def limit(self, seconds: float) -> None:
        limits = {"code": Limits(time_cap_seconds=seconds, tool_calls=1, max_attempts=1)}
        self.job = replace(self.job, limits=limits)

    async def run(self) -> StartResult:
        """The result; nothing is left after it."""
        result = await run_start(self.check, self.repo, self.job)
        self.nothing_left()
        return result

    def nothing_left(self) -> None:
        assert not self.folder.exists()
        # a check that never got Docker has no containers
        assert self.docker.downs(self.check.id) == (1 if self.services.on else 0)

    async def until(self, path: Path) -> None:
        async with asyncio.timeout(30):
            while not path.exists():
                await asyncio.sleep(0.02)


@pytest.fixture
def world(remotes: Path, docker: LocalDocker, tmp_path: Path) -> World:  # noqa: F811
    ws = Workspaces(tmp_path / "work")
    services = LocalServices(ws)
    services.on = True
    settings = DevelopmentSettings(work_dir=tmp_path / "work", coder={})
    now = datetime.now(UTC)
    return World(
        remote=remotes / "api.git",
        job=Job(None, settings, ws, {}, services=services),  # type: ignore[arg-type]
        services=services,
        docker=docker,
        repo=RepoRow(
            uuid4(), "api", "git@github.com:acme/api.git", "main", None,
            start_command="sh start.sh", start_confirmed_at=now,
        ),
        check=StartCheckRow(
            id=uuid4(), tdd_id=uuid4(), repo_id=uuid4(), state="running", sha=None, reason=None,
            output="", actor="meridian", skipped_by=None, created_at=now, started_at=now,
            ended_at=None,
        ),
    )  # fmt: skip


async def test_an_app_that_starts_is_passed_on_the_present_main(world: World) -> None:
    world.app("exit 1\n")
    sha = world.app("git branch --show-current\n")
    branch = f"meridian/start-{str(world.check.id)[:8]}"
    assert await world.run() == StartResult("passed", sha, None, branch)
    [(network, env)] = world.docker.commands(world.folder)
    assert network["allowUnixSockets"] == [str(world.docker.socket)]
    assert f"COMPOSE_PROJECT_NAME=meridian-run-{world.check.id}\n" in env


async def test_an_app_that_stops_is_red_with_its_output_and_the_logs(world: World) -> None:
    lines = 'i=1; while [ $i -le 50 ]; do echo "line $i"; i=$((i+1)); done\n'
    sha = world.app(f"{lines}pwd\nexit 7\n")
    logs = [f"{name}-1 | log {i}" for name in ("api", "db") for i in range(40)]
    world.docker.set("logs", "".join(f"{x} /Users/bob/x\n" for x in logs))
    result = await world.run()
    assert (result.state, result.sha, result.reason) == ("red", sha, "exit 7")
    assert result.output.splitlines() == [
        *(f"line {i}" for i in range(12, 51)), "./repo",
        *(f"{x} <path>" for x in logs),
    ]  # fmt: skip


async def test_without_local_ports_the_reason_names_the_switch(world: World) -> None:
    world.services.on = False
    world.app("echo no port\nexit 7\n")
    result = await world.run()
    assert (result.reason, result.output) == (f"exit 7. {OFF}", "no port")
    assert world.docker.calls == []


async def test_a_repo_that_always_has_local_ports_does_not_name_the_switch(world: World) -> None:
    world.services.on = False
    (world.remote / "build.gradle").write_text("")
    git(world.remote, "add", "build.gradle")
    world.app("exit 7\n")
    assert (await world.run()).reason == "exit 7"


@pytest.mark.parametrize("on", [True, False])
async def test_a_command_that_does_not_end_is_red_with_its_output(world: World, on: bool) -> None:
    world.services.on = on
    world.limit(2.0)
    sha = world.app("echo listening on 3000\nsleep 60\n")
    reason = "it did not end in 2 seconds" + ("" if on else f". {OFF}")
    assert await world.run() == StartResult("red", sha, reason, "listening on 3000")


@pytest.mark.parametrize("on", [True, False])
async def test_with_its_port_in_use_the_command_does_not_run(
    world: World, tmp_path: Path, on: bool
) -> None:
    world.services.on = on
    ran = tmp_path / "ran"
    sha = world.app(f'touch "{ran}"\n')
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        world.repo = replace(world.repo, start_command=f"sh start.sh http://localhost:{port}/")
        reason = f"another program uses port {port}. Stop it, or start the app on another port"
        reason += "" if on else f". {OFF}"
        assert await world.run() == StartResult("red", sha, reason, "")
        assert not ran.exists()
    # the port is free again; not `world.run`, which counts one clean-up for each check id
    assert (await run_start(world.check, world.repo, world.job)).state == "passed"
    assert ran.exists()


async def test_a_clone_that_fails_is_red(world: World) -> None:
    world.services.on = False
    world.repo = replace(world.repo, branch="gone")
    result = await world.run()
    assert (result.state, result.sha, result.output) == ("red", None, "")
    assert result.reason and "gone" in result.reason and "\n" not in result.reason
    assert str(world.folder.parent) not in result.reason and OFF not in result.reason


async def test_without_srt_the_check_is_red(
    world: World, tools: Tools, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    sha = world.app("exit 0\n")
    (tools() / "srt").unlink()
    dirs = [d for d in os.environ["PATH"].split(os.pathsep) if not (Path(d) / "srt").exists()]
    monkeypatch.setenv("PATH", os.pathsep.join(dirs))
    line = "The gate needs srt: install it (see the RUNBOOK)"
    assert await world.run() == StartResult("red", sha, line, "")


async def test_a_cancel_during_the_clone_leaves_nothing(
    world: World, tools: Tools, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    world.services.on = False
    entered = tmp_path / "entered"
    real = shutil.which("git")
    tool(
        tools(), "git",
        f'case " $* " in *" clone "*) touch "{entered}"; exec sleep 60;; esac\nexec "{real}" "$@"\n',
    )  # fmt: skip
    task = asyncio.create_task(run_start(world.check, world.repo, world.job))
    await world.until(entered)
    assert world.folder.exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    world.nothing_left()


async def test_a_cancel_leaves_nothing(world: World) -> None:
    world.app("touch ../in\nsleep 60\n")
    task = asyncio.create_task(run_start(world.check, world.repo, world.job))
    await world.until(world.folder / "in")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    world.nothing_left()


async def test_a_cancel_in_the_clean_up_does_not_stop_it(world: World) -> None:
    world.app("exit 0\n")
    world.docker.set("slow")
    task = asyncio.create_task(run_start(world.check, world.repo, world.job))
    async with asyncio.timeout(30):
        while not world.docker.downs(world.check.id):
            await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert f"end meridian-run-{world.check.id}" in world.docker.calls
    world.nothing_left()
