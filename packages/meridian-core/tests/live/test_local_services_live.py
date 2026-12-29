"""A command of a run starts PostgreSQL with Compose and uses it through a local port, and nothing of
it is left after the run (MERIDIAN-158). Real `srt`, Docker and Compose; no model.

The containers, networks, volumes and the built image have the project name `meridian-run-<id>` of a
new run id. The pulled image stays. Opt-in with `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from test_languages_live import make_run

from meridian.application.development.ports import DevRunRow
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.services import MACOS, LocalServices, project_name
from meridian.application.development.workspace import Workspaces

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)

_COMPOSE = """\
services:
  db:
    image: pgvector/pgvector:pg18
    environment: {POSTGRES_PASSWORD: only-this-test}
    ports: ["127.0.0.1::5432"]
    volumes: ["data:/var/lib/postgresql"]
    healthcheck:
      test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres"]
      interval: 1s
      retries: 60
volumes: {data: {}}
"""
#: It writes the name of its run and reads it back, on the port that Docker chose.
_ROW = """\
import os, subprocess, psycopg
port = subprocess.check_output(["docker", "compose", "port", "db", "5432"], text=True)
port = port.strip().rpartition(":")[2]
name = os.environ["COMPOSE_PROJECT_NAME"]
where = f"host=127.0.0.1 port={port} user=postgres password=only-this-test"
with psycopg.connect(where) as db:
    db.execute("CREATE TABLE seen (name text)")
    db.execute("INSERT INTO seen VALUES (%s)", (name,))
    print("rows:", *(row[0] for row in db.execute("SELECT name FROM seen")))
"""
_IMAGE = "pgvector/pgvector:pg18"
_BUILDS = f"""\
services:
  app:
    build: {{context: ., dockerfile: Dockerfile}}
    command: ["sleep", "300"]
    init: true
  db: {{image: "{_IMAGE}", command: ["sleep", "300"], init: true}}
"""
_CONNECT = "import socket, sys; socket.create_connection(('127.0.0.1', int(sys.argv[1])), 5)"


def left(run: DevRunRow) -> list[str]:
    """The containers, networks, volumes and built images of the run's Compose project."""
    mark = f"label=com.docker.compose.project={project_name(run.id)}"
    found: list[str] = []
    for kind in (["ps", "-a"], ["network", "ls"], ["volume", "ls"], ["image", "ls"]):
        out = subprocess.check_output(["docker", *kind, "-q", "--filter", mark], text=True)
        found += out.split()
    return found


def has_image(name: str) -> bool:
    return bool(subprocess.check_output(["docker", "image", "ls", "-q", name], text=True).strip())


class Sandbox:
    def __init__(self, workspaces: Workspaces) -> None:
        self.ws, self.local = workspaces, LocalServices(workspaces)
        self.local.on = True
        self.runs: list[DevRunRow] = []

    def new_run(self) -> DevRunRow:
        run = make_run()
        repo = self.ws.folder(run.id).repo
        repo.mkdir(parents=True)
        (repo / "compose.yaml").write_text(_COMPOSE)
        (repo / "row.py").write_text(_ROW)
        self.runs.append(run)
        return run

    async def command(self, run: DevRunRow, command: str) -> tuple[int, str]:
        access = await self.local.access(run.id)
        permissions = await self.ws.permissions(run, swift_temp=False, access=access)
        with tempfile.TemporaryDirectory() as own:
            settings = self.ws.srt_settings(
                run, Path(own), allowed_domains=(), permissions=permissions
            )
            return await shell(
                command, srt=exe("srt"), settings=settings, folder=self.ws.folder(run.id), hide=(),
                deadline=asyncio.get_running_loop().time() + 300, lines=60,
                more_env=permissions.env,
            )  # fmt: skip


@pytest.fixture
async def sandbox(tmp_path: Path) -> AsyncIterator[Sandbox]:
    if not MACOS or not shutil.which("srt") or not shutil.which("docker"):
        pytest.skip("not macOS, or no srt or Docker")
    made = Sandbox(Workspaces(tmp_path / "work folder"))
    yield made
    for run in made.runs:
        await made.local.clean(run.id)
        assert left(run) == []


async def test_two_runs_use_their_own_postgresql_and_leave_nothing(sandbox: Sandbox) -> None:
    one, two = sandbox.new_run(), sandbox.new_run()
    start = f'docker compose up -d --wait 2>&1 && "{sys.executable}" row.py'
    results = await asyncio.gather(*(sandbox.command(run, start) for run in (one, two)))
    for run, (code, out) in zip((one, two), results, strict=True):
        assert code == 0, out
        # with one shared database the second run would fail, or see two rows
        assert out.splitlines()[-1] == f"rows: {project_name(run.id)}"
        assert len(left(run)) == 3  # the command ended without `down`
    sandbox.local.on = False
    await sandbox.local.clean(one.id)
    assert left(one) == [] and len(left(two)) == 3


@pytest.mark.parametrize("stopped", [False, True])
async def test_the_image_that_a_run_built_is_gone_and_the_pulled_one_stays(
    sandbox: Sandbox, stopped: bool
) -> None:
    run = sandbox.new_run()
    repo = sandbox.ws.folder(run.id).repo
    (repo / "compose.yaml").write_text(_BUILDS)
    (repo / "Dockerfile").write_text(f"FROM {_IMAGE}\nRUN echo built > /built\n")
    built = f"{project_name(run.id)}-app"
    command = "docker compose up -d 2>&1 && docker compose exec -T app cat /built"
    if stopped:  # the agent stopped its services: only the image is left
        command += " && docker compose down --volumes 2>&1"
    code, out = await sandbox.command(run, command)
    assert code == 0 and "built" in out, out
    assert has_image(built)
    await sandbox.local.clean(run.id)
    assert left(run) == []
    assert not has_image(built)
    assert has_image(_IMAGE)


async def test_the_start_of_meridian_removes_what_a_hard_stop_left(sandbox: Sandbox) -> None:
    run = sandbox.new_run()
    code, out = await sandbox.command(run, "docker compose up -d 2>&1")
    assert code == 0 and len(left(run)) == 3, out
    after = LocalServices(sandbox.ws)  # a new process knows no run
    await after.clean_left([make_run().id])
    assert len(left(run)) == 3
    await after.clean_left([run.id])
    assert left(run) == []


async def test_with_the_switch_off_docker_and_a_local_port_are_refused(sandbox: Sandbox) -> None:
    run = sandbox.new_run()
    server = await asyncio.start_server(lambda _, writer: writer.close(), "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        connect = f'"{sys.executable}" -c "{_CONNECT}" {port}'
        info = "docker version --format '{{.Server.Version}}'"
        # Docker's own address: the reason for the refusal must be the sandbox, not a wrong place
        docker = (await sandbox.local.access(run.id)).docker
        for on in (True, False):
            sandbox.local.on = on
            for command in (connect, f"DOCKER_HOST='unix://{docker}' {info}"):
                code, out = await sandbox.command(run, command)
                assert (code == 0) is on, out
                assert on or "ermi" in out, out  # "Operation not permitted", "permission denied"
