"""The score of one replayed review (MERIDIAN-259): what the appraiser and the match say of its
findings, as counts, one value and the faults that the next text must avoid."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.appraisal import Appraiser
from meridian.application.assistants.appraisal_groups import Group
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.defects import VERB, DefectMatcher
from meridian.application.improvement.findings import PlacedFinding, placed
from meridian.application.improvement.replay import Replayed, failure_of
from meridian.application.ports import (
    AgentSessionRow,
    AgentSessionStore,
    AppraisalRow,
    RunRow,
)
from meridian.application.review_quality import count_items, fault_of
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fault:
    """One bad result. `fault`: a form of the appraisal that is not `good`, or `nothing` (nothing
    was needed), with the finding and its place as `note`; `not-asked`, with the question; `defect-not-found`,
    with the defect; `refused`, with the failed checks. `reason` is the appraiser's, or empty."""

    note: str
    fault: str
    reason: str


@dataclass(frozen=True)
class ReviewScore:
    """`value` is from 0 to 1. `items` is `useful` and `bad`; `not_decided` is in no other count.
    `cost_usd`: the review and its judges; None when no cost is known."""

    value: float
    items: int
    useful: int
    bad: int
    not_asked: int
    not_decided: int
    defects_found: frozenset[str]
    faults: tuple[Fault, ...]
    cost_usd: float | None


def score_of(
    rows: Sequence[AppraisalRow],
    notes: Mapping[UUID, str],
    defects: Mapping[str, str],
    found: frozenset[str],
    cost_usd: float | None,
) -> ReviewScore:
    """The score of a review from the appraiser's `rows`, the `note` of the fault that each
    item can be (`notes`, by the id of its thread) and which of the known `defects` it `found`."""
    raised = [row for row in rows if row.view == "raised"]
    counts = count_items(raised)
    bad = counts.items - counts.useful
    faults = [
        Fault(notes[row.thread_id], fault, row.reason)
        for row in raised
        if row.thread_id is not None and (fault := fault_of(row)) is not None
    ]
    not_asked = [Fault(r.topic, "not-asked", r.reason) for r in rows if r.view == "not-asked"]
    not_found = [Fault(t, "defect-not-found", "") for d, t in defects.items() if d not in found]
    whole = 2 * counts.useful + bad + len(not_asked) + len(not_found)
    return ReviewScore(
        value=2 * counts.useful / whole if whole else 1.0,
        items=counts.items,
        useful=counts.useful,
        bad=bad,
        not_asked=len(not_asked),
        not_decided=counts.not_decided,
        defects_found=found,
        faults=(*faults, *not_asked, *not_found),
        cost_usd=cost_usd,
    )


class _JudgeSessions:
    """The sessions of the judges of one score, in memory: the store of the replay is soon gone,
    and a session that failed has no other place that names it."""

    def __init__(self) -> None:
        self.rows: list[AgentSessionRow] = []

    async def add_agent_session(self, row: AgentSessionRow) -> None:
        self.rows.append(row)

    async def agent_sessions(self, run_id: UUID) -> list[AgentSessionRow]:
        return [row for row in self.rows if row.run_id == run_id]


class ReviewScorer:
    """Scores a replayed review. The judges are not told which text the review had.

    `engine_for` gives the engine that writes its sessions to a store; the caller closes it.
    Concurrency: scores can run at the same time."""

    def __init__(
        self,
        declaration: Declaration,
        settings: RunnerSettings,
        engine_for: Callable[[AgentSessionStore], AgentEngine],
    ) -> None:
        self._declaration = declaration
        self._settings = settings
        self._engine_for = engine_for

    async def score(self, case: ReviewCase, replayed: Replayed) -> ReviewScore:
        """Call it inside the block of the replay. Raises `ReplayFailed` when a judge fails two
        times."""
        sessions = await replayed.store.agent_sessions(replayed.run.id)
        if replayed.refused:
            fault = Fault(_failed_checks(replayed.run), "refused", "")
            return ReviewScore(0.0, 0, 0, 0, 0, 0, frozenset(), (fault,), _cost(sessions))
        judges = _JudgeSessions()
        engine = self._engine_for(judges)
        appraiser = Appraiser(
            replayed.service, replayed.store, engine, self._declaration, self._settings
        )
        groups = await _two_times(lambda: appraiser.groups(replayed.document_id))
        # with no group nothing is judged, and the score would be 1.0
        assert len(groups) == 1 and groups[0].as_a_whole, (
            f"a replay has one full review, and the appraiser got {len(groups)} groups"
        )
        [group] = groups
        rows = await _two_times(lambda: appraiser.judge(group))
        findings = await self._findings(replayed, group)
        found = await _two_times(lambda: self._found(engine, case.defects, [*findings.values()]))
        notes = {thread_id: finding.described() for thread_id, finding in findings.items()}
        cost = _cost([*sessions, *judges.rows])
        return score_of(rows, notes, case.defects, found, cost)

    async def _findings(self, replayed: Replayed, group: Group) -> dict[UUID, PlacedFinding]:
        """The items of the round by thread id, with their place, those on a parent too. A replay
        has one revision of each document, so the latest one is what the review read."""
        contents: dict[UUID, StoredContent] = {}
        for document_id in {item.thread.document_id for item in group.items}:
            revision = await replayed.store.latest_revision(document_id)
            assert revision is not None  # an item is on a saved revision
            contents[document_id] = StoredContent.model_validate(revision.content)
        return {
            thread.id: placed(
                self._declaration, contents[thread.document_id], thread.block_id, said.body
            )
            for thread, said in ((item.thread, item.messages[0]) for item in group.items)
        }

    async def _found(
        self,
        engine: AgentEngine,
        defects: Mapping[str, str],
        findings: Sequence[PlacedFinding],
    ) -> frozenset[str]:
        """The match, with the time limit of its verb."""
        seconds = limits_for(self._settings.limits, VERB).time_cap_seconds
        cap = asyncio.timeout(seconds)
        try:
            async with cap:
                return await DefectMatcher(engine).found(defects, findings)
        except TimeoutError as error:
            if not cap.expired():  # the engine's own timeout
                raise
            raise ValueError(f"the match took longer than {seconds:g} s") from error


async def _two_times[T](work: Callable[[], Awaitable[T]]) -> T:
    """`work`, repeated one time after a failure. Raises `ReplayFailed` with the second reason."""
    try:
        return await work()
    except Exception as error:  # noqa: BLE001 - any failure is repeated one time
        logger.warning("a judge of a replay failed, and is repeated: %s", failure_of(error))
    try:
        return await work()
    except Exception as error:  # noqa: BLE001 - no failure of a judge is a score
        raise failure_of(error) from None


def _failed_checks(run: RunRow) -> str:
    """The messages of the last attempt of a refused run."""
    log = (run.usage or {})["attempt_log"]
    assert isinstance(log, list)
    return "; ".join(finding["message"] for finding in log[-1]["findings"])


def _cost(sessions: Sequence[AgentSessionRow]) -> float | None:
    known = [s.cost_usd for s in sessions if s.cost_usd is not None]
    return sum(known) if known else None
