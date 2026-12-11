"""One coding session of a run (development stage spec, "The coding session"): the clone, the
files beside it, the turns up to the limits of the verb `code`, each new commit and refusal as
an event, and the code check of the agent's report. The service holds the state of the run;
this part only drives the session and gives its outcome."""

import asyncio
import contextlib
import logging
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from meridian.application.assistants.budget import Limits, limits_for, over_token_cap
from meridian.application.assistants.engine import AgentEngine, AgentSession, Workspace
from meridian.application.assistants.prompts import code_prompt, code_system
from meridian.application.assistants.sessions import add_usage, attempt_numbers
from meridian.application.authoring import AuthoringService
from meridian.application.development.brief import brief, record
from meridian.application.development.ports import DevelopmentStore, DevRunRow, NewEvent
from meridian.application.development.report import (
    SCHEMA,
    clean,
    gap_of,
    in_clone,
    report_problems,
    test_paths,
)
from meridian.application.development.settings import DevelopmentSettings
from meridian.application.development.workspace import CloneState, RunFolder, Workspaces
from meridian.application.docmodel.work_orders import refs, with_ids, work_order_section
from meridian.application.ports import RepoRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)

VERB = "code"
#: The credential files and folders under the owner's home that a session never reads.
HOME_DENY = (
    ".config", ".ssh", ".claude", ".codex", ".aws", ".docker", ".npmrc", ".pypirc", ".netrc",
    ".git-credentials", ".zsh_history", ".bash_history", ".kube", ".gnupg", ".pgpass",
)  # fmt: skip
_NO_ANSWER = "The low-level TDD has the answer."


class RunGone(Exception):
    """The run is not `coding` now: another `meridian serve` interrupted it."""


@dataclass(frozen=True)
class Job:
    """What a run reads once, at its start: a settings save never changes a run that goes."""

    engine: AgentEngine
    settings: DevelopmentSettings
    workspaces: Workspaces
    limits: Mapping[str, Limits]


@dataclass(frozen=True)
class Outcome:
    """`coded`, `stopped` (a design gap: `gap` holds its three texts) or `failed` (`reason`,
    one clean line). `report` is the agent's last report."""

    state: Literal["coded", "stopped", "failed"]
    reason: str | None
    report: dict[str, object] | None
    gap: dict[str, str] | None = None


def hide_of(folder: RunFolder) -> tuple[str, ...]:
    """The forms of the run folder that a text shows as `.`."""
    return (str(folder.root), os.path.realpath(folder.root))


def first_line(error: BaseException) -> str:
    lines = [x for x in str(error).splitlines() if x.strip()]
    return lines[0] if lines else type(error).__name__


def repair_prompt(problems: Sequence[str]) -> str:
    lines = "\n".join(f"- {p}" for p in problems)
    return (
        "Meridian checked your answer and the clone. Fix these problems, then give your"
        f" answer again:\n{lines}"
    )


def _duration(seconds: float | None) -> str:
    if seconds is not None and seconds >= 60 and seconds % 60 == 0:
        return f"{seconds / 60:g} minutes"
    return f"{seconds:g} seconds"


class CodingRun:
    def __init__(
        self,
        store: DevelopmentStore,
        authoring: AuthoringService,
        declaration: Declaration,
        run: DevRunRow,
        repo: RepoRow,
        job: Job,
    ) -> None:
        self._store = store
        self._authoring = authoring
        self._declaration = declaration
        self._run = run
        self._repo = repo
        self._job = job
        self._folder = job.workspaces.folder(run.id)
        self._hide = hide_of(self._folder)
        self._profile = job.settings.coder[run.tier_now]
        self._actor = f"agent:{self._profile}"
        self._session: AgentSession | None = None
        self._shas: set[str] = set()  # the commits that have an event
        self._refused = 0  # the refusals of the session that have an event
        self.report: dict[str, object] | None = None
        self.usage: dict[str, object] = {}

    async def drive(self) -> Outcome:
        """The session from the clone to its outcome. Raises on an error that is not the
        agent's (git, the engine, the store); the session is closed in each case."""
        base = await self._job.workspaces.prepare(self._run, self._repo)
        self._run = replace(self._run, base_sha=base)
        proof, first = await self._files()
        events = await self._store.dev_events(self._run.id)
        self._shas = {e.sha for e in events if e.kind == "commit" and e.sha}
        limits = limits_for(self._job.limits, VERB)
        # one cap for the whole session, all turns, as the other runs of Meridian have it
        cap = asyncio.timeout(limits.time_cap_seconds)
        try:
            async with cap:
                return await self._turns(first, proof, limits)
        except RunGone:
            raise  # the run is not this session's now: no write
        except Exception as error:
            await self._record_left()
            if isinstance(error, TimeoutError) and cap.expired():
                return self._failed(
                    f"The session reached its time limit of {_duration(limits.time_cap_seconds)}."
                )
            raise
        finally:
            if self._session is not None:
                await self._session.close()
            logger.info("coding run %s: usage %s", self._run.id, self.usage)

    async def _turns(self, first: str, proof: Sequence[str], limits: Limits) -> Outcome:
        prompt, reason = first, "The session gave no report."
        for _ in attempt_numbers(limits.max_attempts):
            if self._session is None:
                await self._open()
            session = self._session
            assert session is not None
            turn = await session.turn(prompt)
            add_usage(self.usage, turn.usage)
            state = await self._record()
            if turn.structured_output is not None:
                self.report = dict(turn.structured_output)
            if session.tool_limit_reached:
                return self._failed(
                    f"The session reached its limit of {limits.tool_calls} tool calls."
                )
            if not turn.ok or turn.structured_output is None:
                why = turn.reason or "no structured output"
                reason = f"The session gave no report: {why}"
                if turn.session_lost:  # an API refusal: the next turn needs a new session
                    self._session = None
                    await session.close()
                prompt = (
                    f"Your last turn gave no answer ({why}). Continue the work, then give your"
                    f" answer.\n\n{first}"
                )
            else:
                assert self.report is not None
                problems = await self._problems(self.report, state, proof)
                if not problems:
                    gap = gap_of(self.report) if self.report.get("status") == "design_gap" else None
                    return Outcome("stopped" if gap else "coded", None, self.report, gap)
                reason = f"The agent's report has a problem: {problems[0]}"
                prompt = repair_prompt(problems)
            if (over := over_token_cap(self.usage, limits)) is not None:
                reason = f"The session reached its token limit: {over}."
                break
        return self._failed(reason)

    def _failed(self, reason: str) -> Outcome:
        return Outcome("failed", clean(reason, self._hide), self.report)

    async def _open(self) -> None:
        run, folder, ws = self._run, self._folder, self._job.workspaces
        session_id = str(uuid4())
        started = NewEvent(
            "meridian", "started", sha=run.base_sha,
            detail={"session": session_id, "tier": run.tier_now, "profile": self._profile},
        )  # fmt: skip
        if not await self._store.change_run(
            run.id, "coding", "coding", started, base_sha=run.base_sha, session_id=session_id
        ):
            raise RunGone
        home = Path.home()
        workspace = Workspace(
            cwd=folder.repo,
            profile=self._profile,
            writable=(folder.root,),
            deny_read=tuple(dict.fromkeys([*ws.deny_read(run.id), *(home / n for n in HOME_DENY)])),
            allowed_domains=self._job.settings.allowed_domains,
            env=folder.env,
            base_branch=run.base_ref,
            local_binding=await ws.uses_gradle(run),
        )
        self._session = await self._job.engine.open_session(
            session_id=session_id,
            system_prompt=code_system(),
            output_schema=SCHEMA,
            verb=VERB,
            workspace=workspace,
        )
        self._refused = 0

    async def _problems(
        self, report: Mapping[str, object], state: CloneState, proof: Sequence[str]
    ) -> list[str]:
        ws, repo = self._job.workspaces, self._folder.repo
        clone = (str(repo), os.path.realpath(repo))
        found = set()
        for path in test_paths(report):
            rel = in_clone(path, clone)
            if rel is not None and "\0" not in rel and await ws.has_file(self._run, rel):
                found.add(path)
        return report_problems(report, state, self._run.branch, proof, found, clone)

    async def _record(self) -> CloneState:
        """An event for each new commit (`head_sha` follows) and each new refusal."""
        run = self._run
        state = await self._job.workspaces.state(run)
        for sha, subject in state.commits:
            if sha in self._shas:
                continue
            event = NewEvent(
                self._actor, "commit", sha=sha,
                detail={"subject": clean(subject, self._hide, prose=True)},
            )  # fmt: skip
            await self._store.change_run(run.id, "coding", "coding", event, head_sha=sha)
            self._shas.add(sha)
        if self._session is not None:
            lines = await self._session.refusals()
            for line in lines[self._refused :]:
                detail = {"command": clean(line, self._hide)}
                await self._store.add_event(run.id, NewEvent(self._actor, "refused", detail=detail))
            self._refused = len(lines)
        return state

    async def _record_left(self) -> None:
        """The commits and refusals of a session that ended on an error or the time cap,
        when the clone can be read."""
        try:
            await self._record()
        except Exception as error:  # noqa: BLE001 - the outcome stands; the commits stay
            logger.warning("coding run %s: cannot read the clone: %s", self._run.id, error)

    async def _files(self) -> tuple[list[str], str]:
        """`brief.md` and `record/` (again at each start) and an empty `report.md` (only when
        there is none); the proof ids and the first prompt."""
        run, repo, folder = self._run, self._repo, self._folder
        plan = await self._authoring.stored_revision(run.plan_revision_id)
        section = work_order_section(self._declaration.document_type(plan.document_type))
        assert section is not None  # a queued plan has work orders
        order = with_ids(plan.structured.get(section.id, ())).get(run.work_order)
        if order is None:
            raise LookupError(f"The plan revision has no work order {run.work_order}")
        ancestors = await self._authoring.ancestors(run.plan_id)
        titles: dict[str, str] = {}
        doc = (await self._authoring.document_view(run.plan_id)).document
        for doc_type in ancestors:  # parent first
            assert doc.parent_id is not None
            doc = (await self._authoring.document_view(doc.parent_id)).document
            titles[doc_type] = doc.title
        text = brief(
            self._declaration, order, plan, ancestors,
            base_branch=run.base_ref, check_command=repo.check_command,
            answers=await self._answers(),
        )  # fmt: skip
        files = record(self._declaration, titles, ancestors)
        await asyncio.to_thread(_write, folder, text, files)
        prompt = code_prompt(
            repo.name, run.branch, run.base_ref, str(folder.brief), str(folder.report)
        )
        return refs(order, "proof"), prompt

    async def _answers(self) -> list[tuple[str, str]]:
        """The question and the owner's answer of each design gap of the run whose item is
        closed, from its `stopped` events."""
        found = []
        for event in await self._store.dev_events(self._run.id):
            thread_id = event.detail.get("thread_id")
            if event.kind != "stopped" or not isinstance(thread_id, str):
                continue
            try:
                thread = await self._authoring.thread(UUID(thread_id))
            except LookupError:
                continue
            if thread.state == "open":
                continue
            messages = [
                m
                for m in await self._authoring.thread_messages(thread.document_id)
                if m.thread_id == thread.id
            ]
            owner = [m.body for m in messages[1:] if m.author.startswith("human:")]
            if thread.state_reason and thread.state in ("rejected", "deferred", "overruled"):
                owner.append(thread.state_reason)
            question = str(event.detail.get("question", ""))
            found.append((question, "\n".join(owner) or _NO_ANSWER))
        return found


def _clear(path: Path) -> None:
    # the agent can write the run folder: a link is removed, never followed
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _write(folder: RunFolder, text: str, files: Mapping[str, str]) -> None:
    _clear(folder.brief)
    with folder.brief.open("x") as out:
        out.write(text)
    _clear(folder.record)
    folder.record.mkdir()
    for name, body in files.items():
        with (folder.record / name).open("x") as out:
            out.write(body)
    with contextlib.suppress(FileExistsError):
        folder.report.open("x").close()


def work_orders(declaration: Declaration, content: StoredContent) -> set[str]:
    """The ids of the work orders of a plan's content."""
    section = work_order_section(declaration.document_type(content.document_type))
    return set() if section is None else set(with_ids(content.structured.get(section.id, ())))
