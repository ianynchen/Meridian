"""What the PR steps on a waiting head share (`PrReview`, `PrDecisions`, `PrBrief`): one
contract for their ends. Each end, also a failure, puts the run back in `pr_open`; `RunGone`
(another serve changed the run) writes nothing."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import ClassVar

from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, size_for
from meridian.application.development.appserve import app_tests_open
from meridian.application.development.coding import Job, RunGone, first_line
from meridian.application.development.ports import (
    DevelopmentDocuments,
    DevelopmentStore,
    DevRunRow,
    NewEvent,
    RunState,
)
from meridian.application.development.report import clean
from meridian.application.development.workspace import hide_of
from meridian.application.ports import RepoRow
from meridian.application.systems.git import GitError
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)


class Stop(Exception):
    """The step fails with this line."""


class PrStep:
    """A subclass sets `STATE` (the run state its taker gave), `KEY` (the detail key that marks
    its `failed` event, which the taker does not take again), `NOUN` (the reason text) and `LOG`
    (the log text), and writes `_run_step`."""

    STATE: ClassVar[RunState]
    KEY: ClassVar[str]
    NOUN: ClassVar[str]
    LOG: ClassVar[str]

    def __init__(
        self,
        store: DevelopmentStore,
        documents: DevelopmentDocuments,
        declaration: Declaration,
        run: DevRunRow,
        repo: Callable[[], Awaitable[RepoRow]],
        job: Job,
    ) -> None:
        """`run` is as `take_waiting` gave it; `repo` reads the run's repo."""
        assert run.head_sha is not None and run.pr_number is not None  # a run with a PR
        self._store, self._documents, self._declaration = store, documents, declaration
        self._run, self._read_repo, self._job = run, repo, job
        self._head, self._number = run.head_sha, run.pr_number
        self._ws = job.workspaces
        #: What the `failed` event of the step also says.
        self._more: dict[str, object] = {}
        self._hide = hide_of(self._ws.folder(run.id))
        self._prompt_chars = (
            size_for(job.limits, "code-review", "prompt_chars", DEFAULT_PROMPT_CHARS)
            or DEFAULT_PROMPT_CHARS
        )

    async def drive(self) -> bool:
        """The step, back to `pr_open`; False when it failed. Raises `RunGone` when another
        serve changed the run (no write); a cancel goes through."""
        try:
            await self._run_step()
            return True
        except RunGone:
            raise
        except Stop as stop:
            reason = str(stop)
        except (GitError, TimeoutError) as error:
            reason = first_line(error)
        except Exception as error:
            logger.exception("the %s of run %s stopped on an error", self.LOG, self._run.id)
            reason = f"The {self.NOUN} stopped on an error: {first_line(error)}"
        await self._failed(reason)
        return False

    async def _run_step(self) -> None:
        raise NotImplementedError

    def _app_tests(self) -> AbstractAsyncContextManager[None]:
        """Around all sessions of the step that can run a command."""
        return app_tests_open(self._job.app_tests, self._ws, self._store, self._run)

    async def _failed(self, reason: str) -> None:
        """No result; a `failed` event on the head, which the taker does not take again."""
        detail = {self.KEY: True, "reason": clean(reason, self._hide), **self._more}
        try:
            await self._end(NewEvent("meridian", "failed", self._head, detail))
        except Exception:
            logger.exception("the %s of run %s: the end cannot be written", self.LOG, self._run.id)

    async def _end(self, event: NewEvent | None, **fields: object) -> None:
        if not await self._store.change_run(self._run.id, self.STATE, "pr_open", event, **fields):
            logger.warning(
                "the %s of run %s: the run is not %s at its end", self.LOG, self._run.id, self.STATE
            )

    def _clean(self, text: str) -> str:
        return clean(text, self._hide, limit=None, prose=True)
