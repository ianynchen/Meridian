"""The RunCoordinator: it holds the current runner and owns the run chains (run-coordinator
spec). A swap makes every later step use the new runner; a run that works finishes on the
runner it started on, and that runner's engine closes only after its runs end."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Coroutine, Mapping, Sequence
from uuid import UUID

from binnacle_core import Actor

from meridian.application.assistants.consistency import Stale
from meridian.application.assistants.fix_loop import PENDING, FixLoop
from meridian.application.assistants.runner import DraftRunner, ResearchPlan
from meridian.application.assistants.sessions import _log_escaped, _Sources
from meridian.application.ports import RunRow

logger = logging.getLogger(__name__)

Close = Callable[[], Awaitable[None]]


class RunCoordinator:
    """Holds the current `DraftRunner` and each engine's close, and the chain work."""

    def __init__(self, runner: DraftRunner, close: Close | None = None) -> None:
        self._runner = runner
        self._tasks: set[asyncio.Task[object]] = set()
        #: The closes of the engines not yet closed (the current one and each retiring one).
        self._unclosed: list[Close] = [] if close is None else [close]
        self._close = close
        # The loop's two steps, and the service's decisions check, call the current runner.
        self._fix_loop = FixLoop(
            runner.service,
            fix=lambda document_id, findings: self.runner.run_fix_step(document_id, findings),
            review=lambda document_id: self.runner.run_next_review(document_id),
        )
        runner.service.on_decisions_pending(
            lambda document_id: self.runner.decisions_left(document_id)
        )

    @property
    def runner(self) -> DraftRunner:
        """The current runner: read it at each step, so a swap reaches the next step."""
        return self._runner

    def swap(self, runner: DraftRunner, close: Close | None = None) -> None:
        """Make `runner` current; the old runner's engine closes when its runs end."""
        old, old_close = self._runner, self._close
        self._runner, self._close = runner, close
        if close is not None:
            self._unclosed.append(close)
        chains = set(self._tasks)  # a chain's step that works may run on the old runner
        self._hold(asyncio.create_task(self._retire(old, old_close, chains)))

    def schedule(self, work: Coroutine[object, object, RunRow]) -> None:
        """Run chain `work` in the background, holding its task until it ends."""
        task = asyncio.create_task(work)
        self._hold(task)
        task.add_done_callback(_log_escaped)

    async def wait_idle(self) -> None:
        """Wait until the chain work, the retiring runners and the current runner are idle."""
        while True:
            await self._runner.wait_idle()
            if not self._tasks:
                return
            await asyncio.gather(*self._tasks, return_exceptions=True)
            # a finished task leaves the set only when the loop gets a turn
            await asyncio.sleep(0)

    async def aclose(self) -> None:
        """Close every engine not yet closed, each once. It does not wait for runs: the
        caller waits first (`wait_idle`, bounded as it chooses), as a shutdown does."""
        closes, self._unclosed = self._unclosed, []
        for close in closes:
            await close()

    def _hold(self, task: "asyncio.Task[object]") -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def start_prd(self, document_id: UUID, sources: Sequence[str]) -> RunRow:
        """The start of a new PRD (research.md §4.7): its research run, with the chosen
        `sources`, then its first draft, which starts by itself when the research has ended
        and nothing holds it (`research_waits`: a blocking research question waits for the
        owner, who then starts the draft). This sequence joins the two steps; neither knows
        the other. In the `rule` and `assisted` modes the research-skip check starts instead
        (research-skip spec), with the `rule` chain (`_then_rule`). Raises as
        `DraftRunner.prepare_research`."""
        if self.runner.research_skip == "ask":
            return await self.start_research(document_id, sources, draft_after=True)
        run, work = await self.runner.prepare_research_check(document_id, sources)
        self.schedule(self._then_rule(work))
        return run

    async def start_research_step(self, document_id: UUID) -> RunRow | None:
        """The research step of a new TDD in the `rule` and `assisted` modes: the check run
        (`DraftRunner.prepare_research_step`), then the `rule` chain (`_then_rule`). None when
        no check starts (the `ask` mode, a type that takes no research, a check that cannot
        start)."""
        prepared = await self.runner.prepare_research_step(document_id)
        if prepared is None:
            return None
        run, work = prepared
        self.schedule(self._then_rule(work))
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
        plan = await self.runner.chosen_research(document_id, subjects, sources, reason, actor)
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
        prepared = await self.runner.prepare_research(
            document_id, sources, subjects, skipped=skipped, by_owner=by_owner
        )
        if prepared.work is not None:
            if draft_after:
                self.schedule(self._then_draft(prepared.work))
            elif prepared.describe:
                self.schedule(self._then_describe(prepared.work, prepared.sources))
            else:
                self.schedule(prepared.work)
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
        return await self.runner.start_prd_draft(document_id) if plan.new_prd else None

    async def _then_rule(self, check: Coroutine[object, object, RunRow]) -> RunRow:
        """The check run `check` to its end, then, when the current runner is in the `rule`
        mode (read now, so a swap reaches it), its research step (`DraftRunner.rule_research`)
        and the run that follows (`_follow`); in `assisted` or `ask`, nothing (the dialog or the
        actions wait). A failed check starts nothing: the `ask` actions are the way on. Returns
        the run that followed, else the check."""
        done = await check
        if done.state != "succeeded" or self.runner.research_skip != "rule":
            return done
        try:
            plan = await self.runner.rule_research(done)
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
            started = await self.runner.start_prd_draft(done.document_id)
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
            started = await self.runner.start_describe(done.document_id, sources)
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
        review alone. Returns the first run. Raises as `prepare_review`; nothing is started
        then."""
        runner = self.runner
        prepared = await runner.prepare_review(document_id)
        run, sources = prepared.run, prepared.sources
        if prepared.kind == "builder":
            self.schedule(self._build_then_review(runner.run_builder(run, sources)))
        elif prepared.kind == "consistency":
            self.schedule(self._consistency_then(run, runner.run_consistency(run), sources))
        elif prepared.kind == "executor":
            self.schedule(self._execute_then_review(runner.run_executor(run)))
        elif prepared.kind == "review-fix":
            self.schedule(self._review_then_fix(runner.run_review(run, sources, follows=PENDING)))
        else:
            self.schedule(runner.run_review(run, sources, prepared.built))
        return run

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
            r.verb == "review" and r.started_at > fix.started_at for r in runs
        ):
            return None
        return await self.start_review(document_id)

    async def _build_then_review(self, builder: Coroutine[object, object, RunRow]) -> RunRow:
        """The builder run `builder` to its end (failed too), then, on the current runner, the
        review run that sorts its questions (design-review-loop §5). Returns the review run;
        the builder run when the review cannot start (a run started in the gap: the request
        stays open)."""
        built = await builder
        reviewed = await self.runner.run_next_review(built.document_id, built, follows=None)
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
                return await self.runner.start_fix(run.document_id, stale, run, sources)
            except Exception:
                logger.exception("run %s: the fix of the stale blocks did not start", run.id)
                return await self.runner.service.get_run(run.id)
        reviewed = await self.runner.run_next_review(run.document_id, follows=None)
        return await self.runner.service.get_run(run.id) if reviewed is None else reviewed

    async def _execute_then_review(self, executor: Coroutine[object, object, RunRow]) -> RunRow:
        """The executor pass `executor` to its end (failed too), then, on the current runner,
        the review that sorts its questions, then the review-fix loop, as `_build_then_review`
        and `_review_then_fix`. Returns the last run."""
        built = await executor
        reviewed = await self.runner.run_next_review(built.document_id, built, follows=PENDING)
        return built if reviewed is None else await self._fix_loop.run(reviewed)

    async def _review_then_fix(self, review: Coroutine[object, object, RunRow]) -> RunRow:
        """Review `review` to its end, then the review-fix loop on its blocking findings (plan
        §5.5), each of its steps on the runner current at that step. Returns the last run of
        the loop."""
        return await self._fix_loop.run(await review)

    async def _retire(
        self, old: DraftRunner, close: Close | None, chains: set["asyncio.Task[object]"]
    ) -> None:
        await asyncio.gather(*chains, return_exceptions=True)
        await old.wait_idle()
        if close is not None and close in self._unclosed:  # not closed by `aclose`
            self._unclosed.remove(close)
            await close()
