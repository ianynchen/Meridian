"""The RunCoordinator: it holds the current runner and owns the run chains (run-coordinator
spec). A swap makes every later step use the new runner; a run that works finishes on the
runner it started on, and that runner's engine closes only after its runs end."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Coroutine, Mapping, Sequence
from uuid import UUID

from binnacle_core import Actor

from meridian.application.assistants.runner import DraftRunner, ResearchPlan
from meridian.application.assistants.sessions import _log_escaped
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

    async def _retire(
        self, old: DraftRunner, close: Close | None, chains: set["asyncio.Task[object]"]
    ) -> None:
        await asyncio.gather(*chains, return_exceptions=True)
        await old.wait_idle()
        if close is not None and close in self._unclosed:  # not closed by `aclose`
            self._unclosed.remove(close)
            await close()
