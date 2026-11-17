"""The agent runner for the PRD draft, revise and review verbs: one agent run, the repair loop and
its outcome (journey §2, §3).

A run takes the document's run lock (`start_run`) and ends in exactly one of two ways:
its result is stored and the run `succeeded` in one transaction (`submit_draft`,
`submit_suggestions` or `apply_review` with the run id), or the run `failed` with a reason and nothing is
stored (`fail_run`). Either way releases the lock.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.prompts import (
    PRD_DRAFT_SYSTEM,
    REVIEW_SYSTEM,
    REVISE_SYSTEM,
    answer_note,
    prd_draft_prompt,
    repair_prompt,
    retry_prompt,
    review_prompt,
    review_repair_prompt,
    review_retry_prompt,
    revise_prompt,
    revise_repair_prompt,
    revise_retry_prompt,
)
from meridian.application.authoring import AuthoringService, ChecksFailed, render_markdown
from meridian.application.docmodel import (
    format_instructions,
    output_schema,
    review_schema,
    revise_schema,
)
from meridian.application.identity import agent
from meridian.application.ports import RunRow, ThreadMessageRow, ThreadRow
from meridian.domain.authoring import IllegalOp, StoredContent, UnknownBlock
from meridian.domain.docmodel import Declaration, DocFinding, ReviewItem

logger = logging.getLogger(__name__)

#: FR-1.15's cap on attempts per run, the first included (journey §2).
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class _Verb:
    """What a verb's session and repair turns need."""

    name: str
    system: str
    schema: dict[str, object]
    retry: Callable[[str], str]
    repair: Callable[[list[DocFinding]], str]


#: Takes the turn's structured output, the attempt and the usage so far; stores the result
#: and marks the run succeeded, or raises what goes back to the agent.
type _Submit = Callable[[Mapping[str, object], int, dict[str, object]], Awaitable[object]]


class DraftRunner:
    """Runs the PRD draft, revise and review verbs through an `AgentEngine`.

    Concurrency: one instance serves the whole process. The store's run lock, not this
    class, keeps one run per document; `start_prd_draft` schedules the work on the running
    event loop and holds each task until it ends.
    """

    def __init__(
        self, service: AuthoringService, declaration: Declaration, engine: AgentEngine
    ) -> None:
        self._service = service
        self._engine = engine
        self._declaration = declaration
        instructions = format_instructions(declaration, "prd") + "\n"
        self._draft = _Verb(
            "draft",
            instructions + PRD_DRAFT_SYSTEM,
            output_schema(declaration, "prd"),
            retry_prompt,
            repair_prompt,
        )
        self._revise = _Verb(
            "revise",
            instructions + REVISE_SYSTEM,
            revise_schema(declaration, "prd"),
            revise_retry_prompt,
            revise_repair_prompt,
        )
        self._review = _Verb(
            "review",
            instructions + REVIEW_SYSTEM,
            review_schema(declaration, "prd"),
            review_retry_prompt,
            review_repair_prompt,
        )
        self._tasks: set[asyncio.Task[RunRow]] = set()

    async def start_prd_draft(self, document_id: UUID) -> RunRow:
        """Start a first-draft run in the background and return its `running` row.

        Raises `ValueError` when the document already has a revision or a suggestion
        waits (a draft is only ever the first content), `RunInProgress` when another run
        works on the document, and `DocumentNotFound`. Nothing is started when it raises.
        """
        view = await self._service.document_view(document_id)
        if view.latest_revision is not None:
            raise ValueError("the document has a revision; a first draft is not possible")
        if view.live_proposal is not None:
            raise ValueError("a suggestion waits for a decision; decide it first")
        run = await self._service.start_run(document_id, "draft", None)
        self._schedule(self.run_prd_draft(run))
        return run

    async def start_revise(self, document_id: UUID, note: str) -> RunRow:
        """Start a revise run in the background and return its `running` row; the agent
        reads the latest revision. Raises `ValueError` when the document has no revision
        or the note is blank, `RunInProgress` and `DocumentNotFound`. Nothing is started
        when it raises."""
        if not note.strip():
            raise ValueError("a revise needs a note")
        latest = (await self._service.document_view(document_id)).latest_revision
        if latest is None:
            raise ValueError("the document has no revision; draft it first")
        run = await self._service.start_run(document_id, "revise", latest.id)
        self._schedule(self.run_revise(run, note))
        return run

    async def start_answer(self, item_id: UUID) -> RunRow:
        """Start a revise run that turns the owner's answer in item `item_id`'s replies
        into a suggestion, as `start_revise` does. Raises as `start_revise` does, and
        `ThreadNotFound`."""
        thread = await self._service.thread(item_id)
        return await self.start_revise(thread.document_id, answer_note(str(item_id)))

    async def start_review(self, document_id: UUID) -> RunRow:
        """Start a review run of the latest revision in the background and return its
        `running` row (journey §3: the operator's Review writes a request first). Raises
        `ValueError` when no review request is open, `RunInProgress` and
        `DocumentNotFound`. Nothing is started when it raises."""
        if all(
            r.completed_at is not None for r in await self._service.review_requests(document_id)
        ):
            raise ValueError("no review request is open; request a review first")
        latest = (await self._service.document_view(document_id)).latest_revision
        assert latest is not None  # a review request names a revision
        run = await self._service.start_run(document_id, "review", latest.id)
        self._schedule(self.run_review(run))
        return run

    async def run_prd_draft(self, run: RunRow) -> RunRow:
        """Do the work of `run` and return its final row.

        Attempt 1 sends the title and brief. A turn with no structured output, or output
        that fails the checks, is an attempt; the reason or the findings go back in the
        same session, up to `MAX_ATTEMPTS`. Any other error fails the run with
        `"<type>: <message>"`. The session is always closed. Does not raise for a failed
        run; a run already ended elsewhere (failed at restart) is logged and left as is.
        """

        async def first_prompt() -> str:
            doc = (await self._service.document_view(run.document_id)).document
            return prd_draft_prompt(doc.title, doc.brief_problem or "", doc.brief_proposal or "")

        async def submit(
            output: Mapping[str, object], attempt: int, usage: dict[str, object]
        ) -> object:
            return await self._service.submit_draft(
                run.document_id, output, agent(), run_id=run.id, attempts=attempt, usage=usage
            )

        return await self._attempts(run, self._draft, first_prompt, submit)

    async def run_revise(self, run: RunRow, note: str) -> RunRow:
        """Do the work of revise run `run` with the owner's `note`, as `run_prd_draft`
        does. Attempt 1 sends the full saved document with its block markers, every item
        with its state, reason and replies, the waiting suggestions and the note (journey
        §3, full context); a suggestion naming an unknown block or making an illegal
        change goes back as a finding, as failed checks do."""

        async def first_prompt() -> str:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_revise` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            waiting = [
                {"reason": s.row.reason}
                for s in await self._service.suggestions(run.document_id)
                if s.row.state == "waiting"
            ]
            return revise_prompt(
                render_markdown(self._declaration, view.document.title, stored),
                _json(
                    _items(
                        await self._service.threads(run.document_id),
                        await self._service.thread_messages(run.document_id),
                        await self._service.changed_blocks(run.document_id),
                    )
                ),
                _json(waiting),
                note,
            )

        async def submit(
            output: Mapping[str, object], attempt: int, usage: dict[str, object]
        ) -> object:
            suggestions = output["suggestions"]
            items = output["review_items"]
            assert isinstance(suggestions, list) and isinstance(items, list)  # the schema's shape
            return await self._service.submit_suggestions(
                run.document_id,
                [(s["reason"], s["changes"]) for s in suggestions],
                [ReviewItem.model_validate(i) for i in items],
                agent(),
                run_id=run.id,
                attempts=attempt,
                usage=usage,
            )

        return await self._attempts(run, self._revise, first_prompt, submit)

    async def run_review(self, run: RunRow) -> RunRow:
        """Do the work of review run `run`, as `run_prd_draft` does. Attempt 1 sends the
        latest revision with its block markers, every item with its state, reason,
        replies and reopen, and the open review requests (journey §3, full context); an
        illegal target or a quote not in the text goes back as a finding, as failed
        checks do."""

        async def first_prompt() -> str:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            requests = [
                {"reason": r.reason, "item": None if r.thread_id is None else str(r.thread_id)}
                for r in await self._service.review_requests(run.document_id)
                if r.completed_at is None
            ]
            return review_prompt(
                render_markdown(self._declaration, view.document.title, stored),
                _json(
                    _items(
                        await self._service.threads(run.document_id),
                        await self._service.thread_messages(run.document_id),
                        await self._service.changed_blocks(run.document_id),
                    )
                ),
                _json(requests),
            )

        async def submit(
            output: Mapping[str, object], attempt: int, usage: dict[str, object]
        ) -> None:
            await self._service.apply_review(
                run.document_id,
                output,
                agent(),
                run_id=run.id,
                attempts=attempt,
                usage=usage,
                started_at=run.started_at,
            )

        return await self._attempts(run, self._review, first_prompt, submit)

    async def _attempts(
        self,
        run: RunRow,
        verb: _Verb,
        first_prompt: Callable[[], Awaitable[str]],
        submit: _Submit,
    ) -> RunRow:
        """The repair loop of every verb (journey §2): up to `MAX_ATTEMPTS` turns in one
        session, the reason or the findings of a failed turn sent back; see
        `run_prd_draft`."""
        usage: dict[str, object] = {}
        attempt = 0
        reason = ""
        try:
            prompt = await first_prompt()
            session = await self._engine.open_session(
                session_id=str(run.id), system_prompt=verb.system, output_schema=verb.schema
            )
            try:
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    turn = await session.turn(prompt)
                    _add_usage(usage, turn.usage)
                    if not turn.ok or turn.structured_output is None:
                        reason = turn.reason or "no structured output"
                        prompt = verb.retry(reason)
                        continue
                    try:
                        await submit(turn.structured_output, attempt, usage)
                    except (ChecksFailed, UnknownBlock, IllegalOp) as exc:
                        findings = _findings(exc)
                        reason = (
                            f"The {verb.name} failed after {MAX_ATTEMPTS} attempts. Last problem: "
                            + ("; ".join(f.message for f in findings[:3]))
                        )
                        prompt = verb.repair(findings)
                        continue
                    done = await self._service.get_run(run.id)
                    _log_outcome(done)
                    return done
            finally:
                await session.close()
        except Exception as exc:  # noqa: BLE001 - any error fails the run; _fail logs it
            return await self._fail(run, f"{type(exc).__name__}: {exc}", attempt, usage, exc)
        return await self._fail(run, reason, attempt, usage)

    def _schedule(self, work: Coroutine[object, object, RunRow]) -> None:
        """Run `work` in the background, holding its task until it ends."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_log_escaped)

    async def wait_idle(self) -> None:
        """Wait until every run this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # `gather` of finished tasks does not yield; without this a task that ended
            # but has not left the set yet would spin here, as its discard callback runs
            # only when the loop gets a turn.
            await asyncio.sleep(0)

    async def _fail(
        self,
        run: RunRow,
        reason: str,
        attempts: int,
        usage: dict[str, object],
        error: Exception | None = None,
    ) -> RunRow:
        """Record the failure. `error` is the unexpected exception, if any; it is logged
        only when this run was still running, because a run that already ended elsewhere
        (failed at restart) makes the submit raise as expected."""
        try:
            done = await self._service.fail_run(run.id, reason, attempts, usage)
        except ValueError:
            # Already ended elsewhere (failed at restart): that record stands.
            logger.warning(
                "%s run %s of document %s already ended", run.verb, run.id, run.document_id
            )
            return await self._service.get_run(run.id)
        if error is not None:
            logger.error(
                "%s run %s of document %s error", run.verb, run.id, run.document_id, exc_info=error
            )
        _log_outcome(done)
        return done


def _add_usage(total: dict[str, object], usage: dict[str, object]) -> None:
    """Add each numeric value of `usage` to `total`, key by key."""
    for key, value in usage.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            current = total.get(key, 0)
            assert isinstance(current, int | float)
            total[key] = current + value


def _findings(exc: ChecksFailed | UnknownBlock | IllegalOp) -> list[DocFinding]:
    """What goes back to the agent: the checks' findings, or the change that has no place
    as one finding."""
    if isinstance(exc, ChecksFailed):
        return exc.findings
    code = "change-unknown-block" if isinstance(exc, UnknownBlock) else "change-illegal"
    return [DocFinding(code=code, section=None, item=None, field=None, message=str(exc))]


def _items(
    threads: Sequence[ThreadRow], messages: Sequence[ThreadMessageRow], changed: set[UUID]
) -> list[dict[str, object]]:
    """Every item as data for the revise and review prompts (`revise.md` and `review.md`
    explain the fields)."""
    return [
        {
            "id": str(t.id),
            "kind": t.kind,
            "rating": t.severity,
            "class": t.class_,
            "block": t.block_id,
            "state": t.state,
            "state_reason": t.state_reason,
            "reopened_at": None if t.reopened_at is None else t.reopened_at.isoformat(),
            "reopened_reason": t.reopened_reason,
            "block_changed": t.id in changed,
            "messages": [
                {"author": m.author, "body": m.body} for m in messages if m.thread_id == t.id
            ],
        }
        for t in threads
    ]


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _log_outcome(run: RunRow) -> None:
    logger.info(
        "%s run %s of document %s ended: state=%s attempts=%s usage=%s reason=%s",
        run.verb,
        run.id,
        run.document_id,
        run.state,
        run.attempts,
        run.usage,
        run.reason,
    )


def _log_escaped(task: "asyncio.Task[RunRow]") -> None:
    """Log what a run could not record itself (the store failed while it
    recorded the failure), so no task error is lost."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("agent run task error", exc_info=exc)
