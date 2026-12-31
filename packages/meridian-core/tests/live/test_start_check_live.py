"""A start check with real parts (MERIDIAN-293): a real clone, and the start command of a small HTTP
app in the real `srt`, without Docker and with Compose. Nothing of a check is left after it.

- `MERIDIAN_RUN_SANDBOX_LIVE=1`: the real `srt`, Docker and Compose; no model. The image
  `pgvector/pgvector:pg18` must be on this machine.
- `MERIDIAN_RUN_AGENT_LIVE=1`: a real agent proposes the commands of three small repos, and Meridian
  runs each start command. It needs the parts above too. Add `-s` to read the proposals.
"""

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from test_development_gate import commit
from test_development_service import git, remotes  # noqa: F401
from test_local_services_live import has_image, left

from meridian.application.assistants.check_propose import CheckProposer
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.development.coding import Job
from meridian.application.development.ports import StartCheckRow
from meridian.application.development.services import MACOS, LocalServices, project_name
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.startrun import SWITCH_OFF, StartResult, run_start
from meridian.application.development.workspace import Workspaces
from meridian.application.ports import RepoRow
from meridian.application.systems.check_files import check_files

# ruff: noqa: F811 (a fixture as a parameter)

OWN_GATE = True
in_sandbox = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)
with_agent = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_AGENT_LIVE") != "1", reason="MERIDIAN_RUN_AGENT_LIVE is not 1"
)

_IMAGE = "pgvector/pgvector:pg18"
_APP = """\
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Shop(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()


HTTPServer(("127.0.0.1", int(sys.argv[1])), Shop).serve_forever()
"""
#: The same app in Perl: the image that is on this machine has no Python, and no test pulls one.
_APP_IN_IMAGE = """\
use IO::Socket::INET;
$| = 1;
print "shop reads its settings\\n";
$ENV{SHOP_CURRENCY} or die "shop: SHOP_CURRENCY is not set\\n";
my $server = IO::Socket::INET->new(LocalPort => 8080, Listen => 5, ReuseAddr => 1) or die $!;
while (my $client = $server->accept) {
    my $status = <$client> =~ m{^GET /health } ? "200 OK" : "404 Not Found";
    while (<$client>) { last if /^\\r?$/ }
    print $client "HTTP/1.1 $status\\r\\nContent-Length: 0\\r\\nConnection: close\\r\\n\\r\\n";
    close $client;
}
"""
_COMPOSE = """\
services:
  web:
    build: .
    init: true
    environment: {%s}
    ports: ["127.0.0.1:%d:8080"]
  worker:
    image: %s
    init: true
    command: ["sh", "-c", "for i in $$(seq 60); do echo job $$i; done; exec sleep 300"]
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def compose_app(port: int, environment: str = "SHOP_CURRENCY: EUR") -> dict[str, str]:
    return {
        "server.pl": _APP_IN_IMAGE,
        "Dockerfile": f'FROM {_IMAGE}\nCOPY server.pl /server.pl\nCMD ["perl", "/server.pl"]\n',
        "compose.yaml": _COMPOSE % (environment, port, _IMAGE),
    }


def curl(port: int, path: str = "/health", retries: int = 30) -> str:
    return (
        f"curl -fsS --retry {retries} --retry-delay 1 --retry-all-errors"
        f" http://localhost:{port}{path}"
    )


@dataclass
class World:
    remote: Path
    job: Job
    services: LocalServices
    #: In the command line of each app that a test starts without Docker.
    mark: str
    checks: list[StartCheckRow] = field(default_factory=list)

    def main(self, files: dict[str, str]) -> str:
        """The new `main`; its commit."""
        commit(self.remote, files)
        return git(self.remote, "rev-parse", "HEAD")

    def background(self, port: int, then: str) -> str:
        return f'("{sys.executable}" app.py {port} {self.mark} & {then})'

    async def start(self, command: str) -> StartResult:
        """One start check; nothing of it is left."""
        now = datetime.now(UTC)
        repo = RepoRow(
            uuid4(), "api", "git@github.com:acme/api.git", "main", None,
            start_command=command, start_confirmed_at=now,
        )  # fmt: skip
        check = StartCheckRow(
            id=uuid4(), tdd_id=uuid4(), repo_id=repo.id, state="running", sha=None, reason=None,
            output="", actor="meridian", skipped_by=None, created_at=now, started_at=now,
            ended_at=None,
        )  # fmt: skip
        self.checks.append(check)
        try:
            return await run_start(check, repo, self.job)
        finally:
            self.nothing_left(check)

    def nothing_left(self, check: StartCheckRow) -> None:
        assert left(check) == []  # type: ignore[arg-type]
        assert not has_image(f"{project_name(check.id)}-web")
        assert not self.job.workspaces.folder(check.id).root.exists()
        assert self.processes(str(check.id)) == []

    def processes(self, more: str) -> list[int]:
        """The processes with the mark of this test, or with `more`, in the command line."""
        lines = subprocess.check_output(["ps", "-axo", "pid,command"], text=True).splitlines()
        return [int(x.split()[0]) for x in lines if self.mark in x or more in x]

    def clean(self) -> None:
        """For a test that fails in the middle: only what its own checks started."""
        for check in self.checks:
            for pid in self.processes(str(check.id)):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            if left(check):  # type: ignore[arg-type]
                subprocess.run(
                    ["docker", "compose", "-p", project_name(check.id), "down", "--volumes",
                     "--remove-orphans", "--rmi", "local"],
                    cwd="/", check=True, capture_output=True,
                )  # fmt: skip


@pytest.fixture
def world(remotes: Path, tmp_path: Path) -> Iterator[World]:
    if not MACOS or not shutil.which("srt") or not shutil.which("docker"):
        pytest.skip("not macOS, or no srt or Docker")
    workspaces = Workspaces(tmp_path / "work")
    services = LocalServices(workspaces)
    services.on = True
    settings = DevelopmentSettings(work_dir=tmp_path / "work", coder={})
    job = Job(None, settings, workspaces, {}, services=services)  # type: ignore[arg-type]
    made = World(remotes / "api.git", job, services, f"shop_{uuid4().hex}")
    yield made
    made.clean()


@in_sandbox
async def test_without_docker_the_app_is_green_two_times(world: World) -> None:
    sha, port = world.main({"app.py": _APP}), free_port()
    command = world.background(port, curl(port))
    for _ in range(2):  # the second one needs the port that the first one used
        result = await world.start(command)
        assert (result.state, result.sha, result.reason) == ("passed", sha, None), result


@in_sandbox
async def test_an_app_that_answers_404_is_red(world: World) -> None:
    world.main({"app.py": _APP})
    port = free_port()
    result = await world.start(world.background(port, curl(port, "/nothing", 2)))
    assert (result.state, result.reason) == ("red", "exit 22"), result
    assert "404" in result.output


@in_sandbox
async def test_with_the_switch_off_the_app_gets_no_port(world: World) -> None:
    world.services.on = False
    world.main({"app.py": _APP})
    port = free_port()
    result = await world.start(world.background(port, curl(port, retries=2)))
    assert result.state == "red" and result.reason, result
    assert result.reason.endswith(SWITCH_OFF) and "not permitted" in result.output, result


@in_sandbox
async def test_with_compose_the_app_is_green_two_times(world: World) -> None:
    port = free_port()
    sha = world.main(compose_app(port))
    for _ in range(2):  # the second one needs the port that the first one used
        result = await world.start(f"docker compose up --build --wait && {curl(port)}")
        assert (result.state, result.sha, result.reason) == ("passed", sha, None), result


@in_sandbox
async def test_with_compose_a_red_check_shows_why_the_app_stopped(world: World) -> None:
    port = free_port()
    world.main(compose_app(port, environment="SHOP_CURRENCY: ''"))
    result = await world.start(f"docker compose up --build --wait && {curl(port, retries=2)}")
    assert result.state == "red" and (result.reason or "").startswith("exit "), result
    # `up` writes lines of the containers too: the last 40 of the command are not the proof
    logs = result.output.rpartition("exited (255)")[2].splitlines()
    # the container is stopped; the second line went to stderr, so its place is not fixed
    web = [x for x in logs if x.startswith("web-1")]
    assert sorted(web) == [
        "web-1 | shop reads its settings", "web-1 | shop: SHOP_CURRENCY is not set",
    ], result  # fmt: skip
    # the container that writes much does not hide it
    worker = [x for x in logs if x.startswith("worker-1")]
    assert worker == [f"worker-1 | job {i}" for i in range(21, 61)], result


@in_sandbox
@pytest.mark.parametrize("compose", [False, True])
async def test_with_the_port_in_use_the_check_is_red(world: World, compose: bool) -> None:
    """The other program answers well: without the look at the port the check would be green."""
    other = await asyncio.start_server(_answer, "127.0.0.1", 0)
    async with other:
        port = other.sockets[0].getsockname()[1]
        sha = world.main({"app.py": _APP} | compose_app(port))
        call = curl(port, retries=2)
        up = f"docker compose up --build --wait && {call}"
        result = await world.start(up if compose else world.background(port, call))
    reason = f"another program uses port {port}. Stop it, or start the app on another port"
    assert result == StartResult("red", sha, reason, "")


async def _answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    writer.close()


# -- the proposal of a real agent


def _readme(run: str, port: int) -> str:
    return (
        "# Shop\n\nA small web shop.\n\n## Run it\n\n"
        f"```\n{run}\n```\n\nThe shop then answers at http://localhost:{port}/health.\n"
    )


async def proposal(engine: TradewindEngine, world: World) -> dict[str, object]:
    repo = RepoRow(uuid4(), "shop", "git@github.com:acme/api.git", "main", None)
    found = await CheckProposer(engine)(repo, check_files(world.remote))
    print("== proposal\n" + json.dumps(found, indent=1), flush=True)
    return found


@with_agent
@pytest.mark.parametrize("compose", [True, False])
async def test_the_start_command_that_an_agent_proposes_is_green(
    world: World, engine: TradewindEngine, compose: bool
) -> None:
    port = free_port()
    if compose:
        world.main(compose_app(port) | {"README.md": _readme("docker compose up", port)})
    else:
        # the port of Meridian's portal: the line must use another one
        app = "import os\n" + _APP.replace("sys.argv[1]", 'os.environ.get("PORT", "3000")')
        more = "\nSet `PORT` to use another port.\n"
        name = f"{world.mark}.py"
        world.main({name: app, "README.md": _readme(f"python3 {name}", 3000) + more})
    command = (await proposal(engine, world))["start_command"]
    assert isinstance(command, str) and "curl " in command
    assert not re.search(r"\b3000\b", command)
    result = await world.start(command)
    print(f"== start check\n{result}", flush=True)
    assert result.state == "passed", result


@with_agent
async def test_an_agent_proposes_no_start_command_for_a_library(
    world: World, engine: TradewindEngine
) -> None:
    world.main({
        "README.md": (
            "# Money\n\nA library that adds prices.\n\n```\npip install money\n```\n\n"
            "```python\nfrom money import total\n\ntotal([1250, 750])\n```\n"
        ),
        "pyproject.toml": (
            '[project]\nname = "money"\nversion = "1.0.0"\n\n'
            '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        ),
        "money/__init__.py": "def total(cents):\n    return sum(cents)\n",
    })  # fmt: skip
    assert (await proposal(engine, world))["start_command"] == ""
