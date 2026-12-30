"""Docker and the local ports for the commands of a run (MERIDIAN-158): what a run gets with the
owner's switch, and the end of the containers that it leaves.

Meridian's own Docker commands use the owner's Docker configuration, never the folder in the run
folder: the agent can write there."""

import asyncio
import contextlib
import json
import logging
import os
import shutil
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from meridian.application.development.apprequest import folder_below
from meridian.application.development.sandbox import call, last_lines
from meridian.application.development.workspace import NO_ACCESS, Access, Workspaces

logger = logging.getLogger(__name__)
#: `srt` opens local ports and a Unix socket by its path only here.
MACOS = sys.platform == "darwin"
#: The seconds for the look at Docker, how long its result is good, and for a clean-up.
_LOOK = 5.0
_KEEP = 30.0
_CLEAN = 60.0
_CONFIG = ("cache", "docker")
_PLUGINS = "cli-plugins"
#: buildx: else Compose uses the old builder, whose images do not have the name of the project.
_LINKED = ("compose", "buildx")


def project_name(run_id: UUID) -> str:
    """The Compose project of a run: two runs of one repo share no container."""
    return f"meridian-run-{run_id}"


def services_reason(needs: Mapping[str, str], access: Access, *, pull_request: bool = False) -> str:
    """Why a run ended without the service that a scenario needs, or with `pull_request` why its next
    round waits, and what the owner does."""
    then = ". Meridian then goes on by itself." if pull_request else ", then press Start again."
    missing = f"{needs['scenario']} needs {needs['service']}"
    if access.local_ports:
        return f"{missing}, and Docker does not answer. Start Docker{then}"
    return f"{missing}. Switch on 'Docker and local services in runs' on the Settings page{then}"


async def no_access() -> Access:
    """The access of a command when nobody gives one."""
    return NO_ACCESS


async def nothing() -> None:
    """The clean-up of a gate when nobody gives one."""


class DockerFailed(Exception):
    """A Docker command did not do its work. The message is its last line."""


@dataclass(frozen=True)
class _Docker:
    socket: Path
    plugins: Mapping[str, Path]  # those of `_LINKED` that the owner has


def _until(seconds: float) -> float:
    return asyncio.get_running_loop().time() + seconds


async def _docker(*args: str, deadline: float, socket: Path | None = None) -> str:
    """The output of a Docker command, outside each sandbox. `socket`: the Docker to use; None for
    the one that the owner uses now."""
    program = shutil.which("docker")
    if program is None:
        raise DockerFailed("docker is not installed")
    # COMPOSE_FILE and the others of the owner name another project
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    if socket:
        env.pop("DOCKER_CONTEXT", None)  # it is stronger than DOCKER_HOST
        env["DOCKER_HOST"] = f"unix://{socket}"
    try:
        # in `/` Compose finds no file, so it takes the project from the labels
        code, out, err = await call([program, *args], cwd=Path("/"), env=env, deadline=deadline)
    except TimeoutError:
        raise DockerFailed(f"docker {args[0]} did not end in time") from None
    if code:
        raise DockerFailed((err.strip().splitlines() or [f"exit {code}"])[-1])
    return out


async def _look() -> _Docker | None:
    """The Docker of the owner; None when none answers on a Unix socket."""
    end = _until(_LOOK)
    try:
        host = await _docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", deadline=end
        )
        scheme, _, path = host.strip().partition("://")
        if scheme != "unix":
            raise DockerFailed("its host is not a Unix socket")
        info = json.loads(await _docker("info", "--format", "{{json .}}", deadline=end))
        if errors := info.get("ServerErrors"):  # an older program ends with 0
            raise DockerFailed(str(errors[0]))
        plugins = info["ClientInfo"].get("Plugins") or []
        # a sandbox compares the real path, and `~/.docker` is closed to it
        linked = {p["Name"]: Path(p["Path"]).resolve() for p in plugins if p["Name"] in _LINKED}
        return _Docker(Path(path).resolve(), linked)
    except (DockerFailed, OSError, ValueError, KeyError) as error:
        logger.info("The runs get no Docker: %s", error)
        return None


def _write_config(root: Path, plugins: Mapping[str, Path]) -> None:
    """The Docker configuration of a run, without the owner's sign-in data. An OSError when the
    agent put a link in its place: no write follows one."""
    parts = (*_CONFIG, _PLUGINS)
    for n, name in enumerate(parts):
        with folder_below(root, parts[:n]) as folder, contextlib.suppress(FileExistsError):
            os.mkdir(name, dir_fd=folder)
    with folder_below(root, _CONFIG) as folder, contextlib.suppress(FileExistsError):
        file = os.open("config.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
        with open(file, "w") as config:
            config.write("{}")
    with folder_below(root, parts) as folder:
        for name, program in plugins.items():
            with contextlib.suppress(FileNotFoundError):
                os.unlink(f"docker-{name}", dir_fd=folder)
            os.symlink(program, f"docker-{name}", dir_fd=folder)


class LocalServices:
    """The runs of one work folder. `clean` and `access` of one run must not go at the same time."""

    def __init__(self, workspaces: Workspaces) -> None:
        self.on = False  # the owner's switch, read for each session and each command
        self._workspaces = workspaces
        self._found: tuple[float, _Docker | None] | None = None  # and when
        #: The runs that can have containers, each with the socket of the Docker that has them.
        self._given: set[tuple[UUID, Path]] = set()
        #: One look at a time, and no run gets Docker while `clean_left` removes its containers.
        self._busy = asyncio.Lock()

    async def access(self, run_id: UUID) -> Access:
        """What the next session or command of the run gets now. Its run folder is there. With the
        switch on it always has the local ports; Docker only when it answers in 5 seconds."""
        if not self.on:
            return NO_ACCESS
        async with self._busy:
            docker = await self._docker()
            if not self.on:
                return NO_ACCESS
            if docker is None:
                return Access(local_ports=True)
            self._given.add((run_id, docker.socket))
            root = self._workspaces.folder(run_id).root
            try:
                _write_config(root, docker.plugins)
            except OSError as error:
                logger.warning("The run %s has no Docker configuration: %s", run_id, error)
        env = {
            "DOCKER_HOST": f"unix://{docker.socket}",
            "DOCKER_CONFIG": str(root.joinpath(*_CONFIG)),
            "COMPOSE_PROJECT_NAME": project_name(run_id),
        }
        return Access(local_ports=True, docker=docker.socket, env=env)

    async def _docker(self) -> _Docker | None:
        now = asyncio.get_running_loop().time
        if self._found is None or now() - self._found[0] >= _KEEP:
            docker = await _look()
            self._found = (now(), docker)
        return self._found[1]

    async def clean(self, run_id: UUID) -> None:
        """Remove the containers, networks, volumes and built images of the run's Compose project,
        also with the switch off; a pulled image stays. Nothing to do for a run that never got
        Docker. Never raises: after a failure the next call, or `clean_left`, tries again."""
        for given in [x for x in self._given if x[0] == run_id]:
            if await self._down(*given):
                self._given.discard(given)

    async def logs(self, run_id: UUID) -> str:
        """The last 40 lines of the containers of the run, as they are; "" for a run that never got
        Docker. Never raises."""
        name = project_name(run_id)
        found = []
        for socket in [s for r, s in self._given if r == run_id]:
            try:
                found.append(await _docker(
                    "compose", "-p", name, "logs", "--no-color", "--tail", "40",
                    deadline=_until(_CLEAN), socket=socket,
                ))  # fmt: skip
            except Exception as error:  # noqa: BLE001 - the check is red without them too
                logger.info("The logs of the project %s are not read: %s", name, error)
        return last_lines("".join(found), 40)

    async def clean_left(self, run_ids: Collection[UUID]) -> None:
        """For the start of Meridian: `clean` for the given runs that a hard stop left. A project of
        another name stays. Never raises."""
        if not run_ids or shutil.which("docker") is None:
            return
        try:
            out = await _docker("compose", "ls", "-a", "--format", "json", deadline=_until(_CLEAN))
            names = {project["Name"] for project in json.loads(out)}
        except Exception as error:  # noqa: BLE001 - Docker is not started, or its answer is strange
            logger.info("Meridian did not look for containers of earlier runs: %s", error)
            return
        for run_id in run_ids:
            if project_name(run_id) in names:
                async with self._busy:
                    # a run that works again is cleaned at its own end
                    if all(run_id != x for x, _ in self._given):
                        await self._down(run_id)

    async def _down(self, run_id: UUID, socket: Path | None = None) -> bool:
        name = project_name(run_id)
        try:
            await _docker(
                "compose", "-p", name, "down", "--volumes", "--remove-orphans", "--rmi", "local",
                deadline=_until(_CLEAN), socket=socket,
            )  # fmt: skip
        except Exception:
            logger.exception("The containers of the project %s are not removed", name)
            return False
        return True
