"""The RunCoordinator: it holds the current runner and owns the run chains (run-coordinator
spec). A swap makes every later step use the new runner; a run that works finishes on the
runner it started on, and that runner's engine closes only after its runs end."""

import asyncio
import logging
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Coroutine,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager
from contextvars import Context
from uuid import UUID
from weakref import WeakValueDictionary

from binnacle_core import Actor

from meridian.application.assistants.consistency import Stale
from meridian.application.assistants.fix_loop import PENDING, FixLoop
from meridian.application.assistants.runner import DraftRunner, ResearchPlan
from meridian.application.assistants.sessions import _log_escaped, _Sources
from meridian.application.ports import RunRow, ThreadRow

logger = logging.getLogger(__name__)

Close = Callable[[], Awaitable[None]]


class RunCoordinator:
    """Holds the current `DraftRunner` and each engine's close, and the chain work.

    A runner is in use while a block of `use()` holds it (a start prepares and schedules its
    run, a chain's step works), or while a chain's first step works on it (the runner of the
    entry that scheduled the chain). A retired runner's engine closes only when nothing uses
    it and its runs have ended."""

    def __init__(self, runner: DraftRunner, close: Close | None = None) -> None:
        self._runner = runner
        self._tasks: set[asyncio.Task[object]] = set()
        #: The appraisals, apart from the chain work: a stop cancels them.
        self._appraisals: set[asyncio.Task[None]] = set()
        #: The lock of each document in appraisal; one that nobody holds or waits for goes away.
        self._appraising: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()
        #: The closes of the engines not yet closed (the current one and each retiring one).
        self._unclosed: list[Close] = [] if close is None else [close]
        self._close = close
        #: The count of `use()` blocks open on each runner.
        self._pins: dict[DraftRunner, int] = {}
        #: The runner of each chain task's first step, until the chain's next step or its end.
        self._owners: dict[asyncio.Task[object], DraftRunner] = {}
        #: Set (and replaced) when a pin or an owner goes: a retiring runner looks again.
        self._changed = asyncio.Event()
        # The loop's two steps, and the service's decisions check, call the current runner.
        self._fix_loop = FixLoop(runner.service, fix=self._fix_step, review=self._review_step)
        runner.service.on_decisions_pending(
            lambda document_id: self.runner.decisions_left(document_id)
        )

    @property
    def runner(self) -> DraftRunner:
        """The current runner: read it at each step, so a swap reaches the next step. To start
        a run, use `use()`, so a swap does not close the runner's engine under the start."""
        return self._runner

    @asynccontextmanager
    async def use(self) -> AsyncIterator[DraftRunner]:
        """The current runner, held in use for the block: a swap in the block closes its
        engine only after the block and the runs it scheduled end. In a chain task, the
        block is the chain's next step: the runner of the chain's first step is free."""
        runner = self._runner
        self._pins[runner] = self._pins.get(runner, 0) + 1
        task = asyncio.current_task()
        if task is not None and self._owners.pop(task, None) is not None:
            self._wake()
        try:
            yield runner
        finally:
            self._pins[runner] -= 1
            if not self._pins[runner]:
                del self._pins[runner]
            self._wake()

    def swap(self, runner: DraftRunner, close: Close) -> None:
        """Make `runner` current; the old runner's engine closes when nothing uses it and
        its runs end. `runner` has the service of the current runner (the fix loop and the
        decisions check are bound to it)."""
        assert runner.service is self._runner.service, "a swap keeps the service"
        old, old_close = self._runner, self._close
        self._runner, self._close = runner, close
        self._unclosed.append(close)
        self._hold(asyncio.create_task(self._retire(old, old_close)))

    def schedule(self, work: Coroutine[object, object, RunRow], owner: DraftRunner) -> None:
        """Run chain `work` in the background, holding its task until it ends. `owner`: the
        runner of the entry (the `use()` block that calls this); its first step works on it."""
        task = asyncio.create_task(work)
        self._hold(task)
        self._owners[task] = owner

    def appraise(self, document_id: UUID) -> None:
        """Appraise the document in the background, on the runner current when it begins. It
        holds up nothing, and it never raises."""
        self._beside(self._appraise(document_id))

    def appraise_left(self) -> None:
        """At a start of Meridian: appraise the ratified documents that have items left, one
        after the other in the background, each on the runner current at its turn."""
        self._beside(self._appraise_left())

    def _beside(self, work: Coroutine[object, object, None]) -> None:
        """Hold a task of `work` in a context of its own: a copy of the caller's one would make
        its sessions count as sessions of the caller's run, and read from a request's cache."""
        task = asyncio.create_task(work, context=Context())
        self._appraisals.add(task)
        task.add_done_callback(self._appraisals.discard)
        task.add_done_callback(_log_escaped)

    async def stop_appraisals(self) -> None:
        """Cancel the appraisals and wait until their sessions are closed: a stop of Meridian
        does not wait for their work. What they did not save, a later appraisal takes."""
        for task in self._appraisals:
            task.cancel()
        await asyncio.gather(*self._appraisals, return_exceptions=True)

    async def _appraise(self, document_id: UUID) -> None:
        """One at a time for a document, so the next one finds only what is left. The lock comes
        before the runner: one that waits holds no engine."""
        lock = self._appraising.setdefault(document_id, asyncio.Lock())
        async with lock, self.use() as runner:
            await runner.appraise(document_id)

    async def _appraise_left(self) -> None:
        async with self.use() as runner:
            documents = await runner.ratified_documents()
        for document_id in documents:
            await self._appraise(document_id)

    async def wait_idle(self) -> None:
        """Wait until the chain work, the appraisals, the retiring runners and the current
        runner are idle. One `gather` for all, so a cancel (a shutdown's timeout) reaches each
        of them."""
        while True:
            work = [*self._tasks, *self._appraisals]
            await asyncio.gather(self._runner.wait_idle(), *work, return_exceptions=True)
            # a finished task leaves the set only when the loop gets a turn
            await asyncio.sleep(0)
            # a chain's last step may have started a run after the runner's wait: wait again
            if not work and not self._tasks and not self._appraisals:
                return

    async def aclose(self) -> None:
        """Close every engine not yet closed, each once; a failed close does not stop the
        others. It does not wait for runs: the caller waits first (`wait_idle`, bounded as it
        chooses), as a shutdown does."""
        closes, self._unclosed = self._unclosed, []
        for close in closes:
            try:
                await close()
            except Exception:
                logger.exception("an engine did not close")

    def _hold(self, task: "asyncio.Task[object]") -> None:
        self._tasks.add(task)
        task.add_done_callback(self._ended)
        task.add_done_callback(_log_escaped)

    def _ended(self, task: "asyncio.Task[object]") -> None:
        self._tasks.discard(task)
        if self._owners.pop(task, None) is not None:
            self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def _in_use(self, runner: DraftRunner) -> bool:
        return runner in self._pins or runner in self._owners.values()

    async def _fix_step(self, document_id: UUID, findings: Sequence[ThreadRow]) -> RunRow | None:
        """The fix step of the loop, on the runner current at the step."""
        async with self.use() as runner:
            return await runner.run_fix_step(document_id, findings)

    async def _review_step(self, document_id: UUID) -> RunRow | None:
        """The review step of the loop, on the runner current at the step. The appraisal of the
        round before begins with it, not after it: the items of this review have no answer yet."""
        async with self.use() as runner:
            return await runner.run_next_review(
                document_id,
                after="the fix",
                follows=PENDING,
                started=lambda: self.appraise(document_id),
            )

    async def start_prd(self, document_id: UUID, sources: Sequence[str]) -> RunRow:
        """The start of a new PRD (research.md §4.7): its research run, with the chosen
        `sources`, then its first draft, which starts by itself when the research has ended
        and nothing holds it (`research_waits`: a blocking research question waits for the
        owner, who then starts the draft). This sequence joins the two steps; neither knows
        the other. In the `rule` and `assisted` modes the research-skip check starts instead
        (research-skip spec), with the `rule` chain (`_then_rule`). Raises as
        `DraftRunner.prepare_research` in the `ask` mode, as
        `DraftRunner.prepare_research_check` in the `rule` and `assisted` modes."""
        async with self.use() as runner:
            if runner.research_skip == "ask":
                return await self.start_research(document_id, sources, draft_after=True)
            run, work = await runner.prepare_research_check(document_id, sources)
            self.schedule(self._then_rule(work), runner)
            return run

    async def start_research_step(self, document_id: UUID) -> RunRow | None:
        """The research step of a new TDD in the `rule` and `assisted` modes: the check run
        (`DraftRunner.prepare_research_step`), then the `rule` chain (`_then_rule`). None when
        no check starts (the `ask` mode, a type that takes no research, a check that cannot
        start)."""
        async with self.use() as runner:
            prepared = await runner.prepare_research_step(document_id)
            if prepared is None:
                return None
            run, work = prepared
            self.schedule(self._then_rule(work), runner)
            return run

    async def choose_research(
        self,
        document_id: UUID,
        subjects: Sequence[str],
        sources: Sequence[str],
        reason: str | None,
        actor: Actor,
    ) -> RunRow | None:
        """The owner's choice after the check in the `assisted` mode: its research step
        (`DraftRunner.chosen_research`), then the run that follows (`_follow`). Returns the
        research run, the draft run, or None (a skip). Raises as `chosen_research`, else as
        `start_research`."""
        async with self.use() as runner:
            plan = await runner.chosen_research(document_id, subjects, sources, reason, actor)
        return await self._follow(document_id, plan)

    async def start_research(
        self,
        document_id: UUID,
        sources: Sequence[str],
        subjects: Sequence[str] | None = None,
        *,
        draft_after: bool = False,
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> RunRow:
        """Start a research run (`DraftRunner.prepare_research`) and return its `running` row.
        This sequence joins the steps: the first draft follows when `draft_after`, else the
        Describe run of the same sources when the subject `existing` of a type with a Current
        Architecture section is asked. `skipped` and `by_owner` go to `prepare_research`.
        Raises as `prepare_research`; nothing is started then."""
        async with self.use() as runner:
            prepared = await runner.prepare_research(
                document_id, sources, subjects, skipped=skipped, by_owner=by_owner
            )
            if prepared.work is not None:
                if draft_after:
                    self.schedule(self._then_draft(prepared.work), runner)
                elif prepared.describe:
                    self.schedule(self._then_describe(prepared.work, prepared.sources), runner)
                else:
                    self.schedule(prepared.work, runner)
            return prepared.run

    async def _follow(self, document_id: UUID, plan: ResearchPlan) -> RunRow | None:
        """The run after a research step `plan`: its research run (the first draft follows on a
        new PRD), else, the skip being recorded, the first draft of a new PRD; else None."""
        if plan.subjects:
            return await self.start_research(
                document_id,
                plan.sources,
                plan.subjects,
                draft_after=plan.new_prd,
                skipped=plan.skipped,
                by_owner=plan.by_owner,
            )
        if not plan.new_prd:
            return None
        async with self.use() as runner:
            return await runner.start_prd_draft(document_id)

    async def _then_rule(self, check: Coroutine[object, object, RunRow]) -> RunRow:
        """The check run `check` to its end, then, when the current runner is in the `rule`
        mode (read now, so a swap reaches it), its research step (`DraftRunner.rule_research`)
        and the run that follows (`_follow`); in `assisted` or `ask`, nothing (the dialog or the
        actions wait). A failed check starts nothing: the `ask` actions are the way on. Returns
        the run that followed, else the check."""
        done = await check
        if done.state != "succeeded":
            return done
        try:
            async with self.use() as runner:
                if runner.research_skip != "rule":
                    return done
                plan = await runner.rule_research(done)
            return await self._follow(done.document_id, plan) or done
        except Exception:
            logger.exception("run %s: the research step after the check did not start", done.id)
            return done

    async def _then_draft(self, research: Coroutine[object, object, RunRow]) -> RunRow:
        """The research run `research` to its end (failed too), then the first draft on the
        current runner, when the gate lets it start. Returns the draft run; the research run
        when the draft waits (the owner starts it after the answers) or cannot start."""
        done = await research
        try:
            async with self.use() as runner:
                started = await runner.start_prd_draft(done.document_id)
        except ValueError as exc:  # the gate: the owner answers first, or skips
            logger.info("run %s: the draft waits: %s", done.id, exc)
            return done
        except Exception:
            logger.exception("run %s: the draft after the research did not start", done.id)
            return done
        return started

    async def _then_describe(
        self, research: Coroutine[object, object, RunRow], sources: Sequence[str]
    ) -> RunRow:
        """The research run `research` to its end (failed too), then the Describe run of the
        same sources on the current runner. Returns the Describe run; the research run when
        Describe cannot start (a run started in the gap: the owner starts Describe by hand)."""
        done = await research
        try:
            async with self.use() as runner:
                started = await runner.start_describe(done.document_id, sources)
        except Exception:
            logger.exception("run %s: Describe after the research did not start", done.id)
            return done
        return started

    async def start_review(self, document_id: UUID) -> RunRow:
        """The owner's Review (journey §3): its first run (`DraftRunner.prepare_review`), on the
        runner current now, then the chain of its kind: the builder pass then the review
        (`_build_then_review`), the consistency pass then the review or the fix of its stale
        blocks (`_consistency_then`), the executor pass then the review and the review-fix loop
        (`_execute_then_review`), a plan's review then the loop (`_review_then_fix`), or a
        review alone. An appraisal of the rounds before starts beside it. Returns the first run.
        Raises as `prepare_review`; nothing is started then."""
        async with self.use() as runner:
            prepared = await runner.prepare_review(document_id)
            run, sources = prepared.run, prepared.sources
            if prepared.kind == "builder":
                work = self._build_then_review(runner.run_builder(run, sources))
            elif prepared.kind == "consistency":
                work = self._consistency_then(run, runner.run_consistency(run), sources)
            elif prepared.kind == "executor":
                work = self._execute_then_review(runner.run_executor(run))
            elif prepared.kind == "review-fix":
                work = self._review_then_fix(runner.run_review(run, sources, follows=PENDING))
            else:
                work = runner.run_review(run, sources, prepared.built)
            self.schedule(work, runner)
            self.appraise(document_id)
            return run

    async def start_system_review(self, tdd_id: UUID) -> RunRow:
        """The owner's "Review all plans" (MERIDIAN-132): the run on the runner current now
        (`DraftRunner.start_system_review`). Raises as it does; nothing is started then."""
        async with self.use() as runner:
            return await runner.start_system_review(tdd_id)

    async def review_after_fix(self, suggestion_id: UUID) -> RunRow | None:
        """After the owner accepts suggestion `suggestion_id` (consistency-pass §4.4): start
        the review when its run is a consistency fix, a review request is open and no review
        run started after that fix run started (the real guard: an accept opens a save request,
        so a request is always open); else None. Raises `LookupError` for an
        unknown suggestion, and as `start_review` does."""
        service = self.runner.service
        suggestion = await service.get_suggestion(suggestion_id)
        fix = await service.get_run(suggestion.run_id)
        if "consistency_fix" not in (fix.usage or {}):
            return None
        document_id = suggestion.document_id
        requests = await service.review_requests(document_id)
        runs = await service.runs_for(document_id)
        if all(r.completed_at is not None for r in requests) or any(
            r.is_a("review") and r.started_at > fix.started_at for r in runs
        ):
            return None
        return await self.start_review(document_id)

    async def _build_then_review(self, builder: Coroutine[object, object, RunRow]) -> RunRow:
        """The builder run `builder` to its end (failed too), then, on the current runner, the
        review run that sorts its questions (design-review-loop §5). Returns the review run;
        the builder run when the review cannot start (a run started in the gap: the request
        stays open)."""
        built = await builder
        async with self.use() as runner:
            reviewed = await runner.run_next_review(
                built.document_id, built, after="the builder pass", follows=None
            )
        return built if reviewed is None else reviewed

    async def _consistency_then(
        self,
        run: RunRow,
        consistency: Coroutine[object, object, list[Stale] | None],
        sources: _Sources | None,
    ) -> RunRow:
        """The work `consistency` of consistency run `run` to its end (failed too: §4.4), then,
        on the current runner, the review run, as `_build_then_review`. Returns the review run;
        the consistency run when the review cannot start (a run started in the gap: the request
        stays open). With stale blocks it starts the fix run instead (`start_fix`, with
        `sources`) and returns it; the review then waits for the owner's Accept
        (`review_after_fix`). The review reads its own sources."""
        if stale := await consistency:
            try:
                async with self.use() as runner:
                    return await runner.start_fix(run.document_id, stale, run, sources)
            except Exception:
                logger.exception("run %s: the fix of the stale blocks did not start", run.id)
                return await self.runner.service.get_run(run.id)
        async with self.use() as runner:
            reviewed = await runner.run_next_review(
                run.document_id, after="the consistency pass", follows=None
            )
        return await self.runner.service.get_run(run.id) if reviewed is None else reviewed

    async def _execute_then_review(self, executor: Coroutine[object, object, RunRow]) -> RunRow:
        """The executor pass `executor` to its end (failed too), then, on the current runner,
        the review that sorts its questions, then the review-fix loop, as `_build_then_review`
        and `_review_then_fix`. Returns the last run."""
        built = await executor
        async with self.use() as runner:
            reviewed = await runner.run_next_review(
                built.document_id, built, after="the executor pass", follows=PENDING
            )
        return built if reviewed is None else await self._fix_loop.run(reviewed)

    async def _review_then_fix(self, review: Coroutine[object, object, RunRow]) -> RunRow:
        """Review `review` to its end, then the review-fix loop on its blocking findings (plan
        §5.5), each of its steps on the runner current at that step. Returns the last run of
        the loop."""
        return await self._fix_loop.run(await review)

    async def _retire(self, old: DraftRunner, close: Close | None) -> None:
        """Wait until nothing uses runner `old` and its runs have ended, then close its
        engine (when `aclose` has not closed it)."""
        while True:
            changed = self._changed
            if self._in_use(old):
                await changed.wait()
                continue
            await old.wait_idle()
            if not self._in_use(old):
                break
        if close is not None and close in self._unclosed:  # not closed by `aclose`
            self._unclosed.remove(close)
            await close()
