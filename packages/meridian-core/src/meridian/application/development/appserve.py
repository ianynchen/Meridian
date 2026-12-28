"""The app tests of one step of a run (MERIDIAN-280): `AppTests` is open for the commands of the
step, and each start outside the sandbox is an event of the run."""

import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import asdict

from meridian.application.development.apptests import AppTests, Started
from meridian.application.development.ports import DevelopmentStore, DevRunRow, NewEvent
from meridian.application.development.workspace import Workspaces

logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def app_tests_open(
    apps: AppTests | None, workspaces: Workspaces, store: DevelopmentStore, run: DevRunRow
) -> AsyncIterator[None]:
    """For one step of `run`, around all its sessions and commands; never one in another. Also with
    the switch off, so that a command gets the reason. Nothing is open for a run whose base commit
    has no Xcode project: there the command says that Meridian does not answer, with this
    probable reason."""
    if apps is None or not await workspaces.xcode_project(run):
        yield
        return

    async def record(started: Started) -> None:
        try:
            event = NewEvent("meridian", "app_tests", detail=asdict(started))
            await store.add_event(run.id, event)
        except Exception:  # the command still gets its answer
            logger.exception("run %s: a start of app tests is not recorded: %s", run.id, started)

    async with apps.serve(workspaces.folder(run.id), project=True, record=record):
        yield
