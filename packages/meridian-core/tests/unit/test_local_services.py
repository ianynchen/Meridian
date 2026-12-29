"""`LocalServices` with a `docker` program that only this test makes: what a run gets, and what is
removed after it."""

import asyncio
import json
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from meridian.application.development import services
from meridian.application.development.services import LocalServices, project_name
from meridian.application.development.workspace import Access, Workspaces


class Docker:
    """A fake `docker`, first on `PATH`. A test sets its answers; `calls` has its arguments."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        #: A link, as `/var/run/docker.sock` is on a Mac.
        self.link, self.socket = folder / "link.sock", folder / "docker.sock"
        self.socket.touch()
        self.link.symlink_to(self.socket)
        self.compose = folder / "Compose program"
        self.compose.touch()
        plugin = folder / "docker-compose"
        plugin.symlink_to(self.compose)
        self.host(f"unix://{self.link}")
        self.info({"ClientInfo": {"Plugins": [{"Name": "compose", "Path": str(plugin)}]}})
        self.set("projects", "[]")
        path = folder / "docker"
        path.write_text(
            f'#!/bin/sh\ncd "{folder}"\necho "$*" >> calls\n'
            'case "$1 $2" in\n'
            '"context inspect") cat host;;\n'
            '"info --format") [ -f hangs ] && sleep 60; cat info; [ ! -f stopped ];;\n'
            '"compose ls") cat projects;;\n'
            '"compose -p") env > env; [ ! -f stopped ];;\n'
            "esac\n"
        )
        path.chmod(0o755)

    def set(self, name: str, text: str = "") -> None:
        (self.folder / name).write_text(text)

    def host(self, host: str) -> None:
        self.set("host", f"{host}\n")

    def info(self, info: object) -> None:
        self.set("info", json.dumps(info))

    @property
    def calls(self) -> list[str]:
        path = self.folder / "calls"
        return path.read_text().splitlines() if path.exists() else []

    @property
    def downs(self) -> list[str]:
        return [x for x in self.calls if " down " in x]


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Docker:
    folder = tmp_path.resolve() / "docker"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return Docker(folder)


@pytest.fixture
def ws(tmp_path: Path) -> Workspaces:
    return Workspaces(tmp_path / "work folder")


@pytest.fixture
def local(ws: Workspaces) -> LocalServices:
    made = LocalServices(ws)
    made.on = True
    return made


def new_run(ws: Workspaces) -> tuple[UUID, Path]:
    run_id = uuid4()
    root = ws.folder(run_id).root
    root.mkdir(parents=True)
    return run_id, root


async def test_with_the_switch_off_a_run_gets_nothing_and_no_docker_program_starts(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    local.on = False
    run_id, root = new_run(ws)
    assert await local.access(run_id) == Access()
    await local.clean(run_id)
    assert docker.calls == [] and list(root.iterdir()) == []


async def test_a_run_gets_the_ports_the_real_socket_and_a_docker_configuration_of_its_own(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    run_id, root = new_run(ws)
    config = root / "cache" / "docker"
    access = await local.access(run_id)
    # the sandbox compares the real path: a link does not open the socket
    assert (access.local_ports, access.docker) == (True, docker.socket)
    assert access.env == {
        "DOCKER_HOST": f"unix://{docker.socket}",
        "DOCKER_CONFIG": str(config),
        "COMPOSE_PROJECT_NAME": f"meridian-run-{run_id}",
    }
    assert json.loads((config / "config.json").read_text()) == {}  # no sign-in data of the owner
    assert (config / "cli-plugins" / "docker-compose").readlink() == docker.compose


async def test_the_next_look_at_docker_comes_after_30_seconds(
    local: LocalServices, ws: Workspaces, docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, _ = new_run(ws)
    await asyncio.gather(*(local.access(run_id) for _ in range(3)))
    assert len(docker.calls) == 2
    docker.set("stopped")
    assert (await local.access(run_id)).docker == docker.socket
    monkeypatch.setattr(services, "_KEEP", 0.0)
    assert await local.access(run_id) == Access(local_ports=True)


async def test_docker_that_hangs_costs_at_most_5_seconds(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    docker.set("hangs")
    begin = time.monotonic()
    assert await local.access(new_run(ws)[0]) == Access(local_ports=True)
    assert time.monotonic() - begin < 6
    assert await local.access(new_run(ws)[0]) == Access(local_ports=True)  # no second wait
    assert time.monotonic() - begin < 6


@pytest.mark.parametrize("case", ["stopped", "old stopped", "tcp", "no answer", "not installed"])
async def test_without_a_docker_that_answers_on_a_socket_a_run_gets_only_the_ports(
    local: LocalServices, ws: Workspaces, docker: Docker, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    if case == "stopped":
        docker.set("stopped")
    elif case == "old stopped":  # an older program ends with 0
        docker.info({"ServerErrors": ["Cannot connect"], "ClientInfo": {"Plugins": []}})
    elif case == "tcp":
        docker.host("tcp://10.0.0.1:2375")
    elif case == "no answer":
        docker.set("info", "")
    else:
        monkeypatch.setenv("PATH", str(ws.folder(uuid4()).root))
    run_id, root = new_run(ws)
    assert await local.access(run_id) == Access(local_ports=True)
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("plugins", [None, [], [{"Name": "buildx", "Path": "/x"}]])
async def test_docker_without_compose_gives_no_link(
    local: LocalServices, ws: Workspaces, docker: Docker, plugins: object
) -> None:
    docker.info({"ClientInfo": {"Plugins": plugins}})
    run_id, root = new_run(ws)
    assert (await local.access(run_id)).docker == docker.socket
    assert list((root / "cache" / "docker" / "cli-plugins").iterdir()) == []


async def test_a_new_place_of_compose_replaces_the_link_and_keeps_the_configuration(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    run_id, root = new_run(ws)
    await local.access(run_id)
    config = root / "cache" / "docker"
    (config / "config.json").write_text('{"x": 1}')
    link = config / "cli-plugins" / "docker-compose"
    link.unlink()
    link.symlink_to("/old/compose")
    await local.access(run_id)
    assert link.readlink() == docker.compose
    assert (config / "config.json").read_text() == '{"x": 1}'


@pytest.mark.parametrize("place", ["cache", "cache/docker", "cache/docker/cli-plugins"])
async def test_a_link_of_the_agent_never_leads_a_write_out_of_the_run_folder(
    local: LocalServices, ws: Workspaces, docker: Docker, tmp_path: Path, place: str
) -> None:
    """Else Meridian would write in the owner's own Docker folder for the agent."""
    outside = tmp_path / "owner"
    outside.mkdir()
    run_id, root = new_run(ws)
    (root / place).parent.mkdir(parents=True, exist_ok=True)
    (root / place).symlink_to(outside)
    assert (await local.access(run_id)).local_ports
    assert list(outside.iterdir()) == []


async def test_a_run_that_goes_gets_nothing_after_the_switch_goes_off_and_is_cleaned(
    local: LocalServices, ws: Workspaces, docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMPOSE_FILE", "/owner/compose.yaml")
    run_id, _ = new_run(ws)
    await local.access(run_id)
    local.on = False
    assert await local.access(run_id) == Access()
    await local.clean(run_id)
    down = f"compose -p {project_name(run_id)} down --volumes --remove-orphans"
    assert docker.downs == [down]
    env = (docker.folder / "env").read_text()
    # the agent can write its folder; the owner's variable would name another Compose file
    assert "DOCKER_CONFIG=" not in env and "COMPOSE_" not in env
    await local.clean(run_id)
    assert docker.downs == [down]


async def test_the_switch_that_goes_off_during_the_look_gives_nothing(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    docker.set("hangs")
    task = asyncio.create_task(local.access(new_run(ws)[0]))
    async with asyncio.timeout(4):
        while not docker.calls:
            await asyncio.sleep(0.01)
    local.on = False
    assert await task == Access()


async def test_a_clean_up_that_fails_raises_nothing_and_the_next_one_tries_again(
    local: LocalServices, ws: Workspaces, docker: Docker, caplog: pytest.LogCaptureFixture
) -> None:
    run_id, _ = new_run(ws)
    await local.access(run_id)
    docker.set("stopped")
    await local.clean(run_id)
    assert str(run_id) in caplog.text
    (docker.folder / "stopped").unlink()
    await local.clean(run_id)
    assert len(docker.downs) == 2


async def test_the_start_cleans_only_the_projects_of_its_own_runs_that_do_not_work(
    local: LocalServices, ws: Workspaces, docker: Docker
) -> None:
    left, gone, unknown = uuid4(), uuid4(), uuid4()
    works, _ = new_run(ws)
    await local.access(works)
    names = [project_name(left), project_name(unknown), project_name(works), "shop"]
    docker.set("projects", json.dumps([{"Name": n, "Status": "running(1)"} for n in names]))
    await local.clean_left([left, gone, works])
    assert docker.downs == [f"compose -p {project_name(left)} down --volumes --remove-orphans"]
    assert "compose ls -a --format json" in docker.calls


async def test_the_start_with_no_run_or_no_docker_does_nothing(
    local: LocalServices, docker: Docker, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await local.clean_left([])
    assert docker.calls == []
    docker.set("projects", "not json")
    await local.clean_left([uuid4()])
    monkeypatch.setenv("PATH", str(tmp_path))
    await local.clean_left([uuid4()])
    assert docker.downs == []
