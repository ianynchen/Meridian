"""Which unsettled decision findings of a run have a decision that changed since their check
(MERIDIAN-223). It starts no agent and writes nothing."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from meridian.application.development.coding import Job
from meridian.application.development.decisionfindings import unsettled
from meridian.application.development.decisionstep import linked_decisions
from meridian.application.development.ports import DevRunRow, FindingRow


@dataclass(frozen=True)
class Changed:
    """`gone`: the findings to close with no session, as their decision is out of force or does
    not apply to the work order now. `ask`: the findings to check again, each with the state of
    its decision now."""

    gone: list[UUID] = field(default_factory=list)
    ask: dict[UUID, list[str]] = field(default_factory=dict)


class DecisionChanges:
    def __init__(self, job: Job) -> None:
        self._job = job

    async def of(self, run: DevRunRow, findings: Sequence[FindingRow]) -> Changed:
        """With no Binnacle, or with no unsettled decision finding, nothing changed. A state that
        was tried is not asked again."""
        changed = Changed()
        rows = [f for f in findings if unsettled(f)]
        if not rows or self._job.links is None:
            return changed
        linked = {d.decision.decision_id: d for d in await linked_decisions(self._job, run)}
        for f in rows:
            now = await self._job.links.current_of(UUID(str(f.detail["decision_id"])))
            if now is None or now not in linked:
                changed.gone.append(f.id)
            elif (seen := linked[now].seen()) not in (f.detail["seen"], f.detail.get("tried")):
                changed.ask[f.id] = seen
        return changed
