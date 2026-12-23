"""The links between promoted decisions, and where a decision is now (MERIDIAN-223)."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from binnacle_core import Binnacle, Decision

from meridian.application.decisions.for_run import decision_line


@dataclass(frozen=True)
class LinkedDecision:
    decision: Decision
    supplemented_by: tuple[UUID, ...]  # ids of the same list
    replaced_in_part_by: tuple[tuple[UUID, str], ...]  # (id of the same list, the part)

    def seen(self) -> list[str]:
        """Its id, then the sorted ids of its links: a new link changes it."""
        links = {str(i) for i in self.supplemented_by} | {
            str(i) for i, _ in self.replaced_in_part_by
        }
        return [str(self.decision.decision_id), *sorted(links)]

    def text(self) -> str:
        return "\n".join(
            [
                decision_line(self.decision),
                *(f"  - supplemented by {i}" for i in self.supplemented_by),
                *(f"  - replaced in part by {i}: {part}" for i, part in self.replaced_in_part_by),
            ]
        )


class DecisionLinks:
    def __init__(self, binnacle: Binnacle) -> None:
        self._binnacle = binnacle

    async def current_of(self, decision_id: UUID) -> UUID | None:
        """The decision in force that this one is now: itself, or the end of "replaced by"."""
        h = await self._binnacle.history(decision_id)
        for d in (h.decision, *h.successors):
            if (d.tier, d.status) == ("long_term", "current"):
                return d.decision_id
        return None

    async def with_predecessors(self, decision_id: UUID) -> list[UUID]:
        """The id, then the ids of the decisions that it replaced."""
        h = await self._binnacle.history(decision_id)
        return [decision_id, *(p.decision_id for p in h.predecessors)]

    async def among(self, decisions: Sequence[Decision]) -> list[LinkedDecision]:
        """Links between decisions of the list only; a link of a replaced decision holds for its
        replacement, on both ends."""
        histories = {d.decision_id: await self._binnacle.history(d.decision_id) for d in decisions}
        # Each id of the list, and each decision that it replaced, stands for the listed one.
        stands_for = {
            i: d.decision_id
            for d in decisions
            for i in (
                d.decision_id,
                *(p.decision_id for p in histories[d.decision_id].predecessors),
            )
        }
        result = []
        for d in decisions:
            me = d.decision_id
            supplemented: dict[UUID, None] = {}
            in_part: dict[UUID, str] = {}
            for i in (me, *(p.decision_id for p in histories[me].predecessors)):
                h = histories[me] if i == me else await self._binnacle.history(i)
                for s in h.supplements:
                    if (t := stands_for.get(s.decision_id)) and t != me:
                        supplemented[t] = None
                for r in h.partial_replacers:
                    if (t := stands_for.get(r.decision.decision_id)) and t != me:
                        in_part.setdefault(t, r.part)
            result.append(LinkedDecision(d, tuple(supplemented), tuple(in_part.items())))
        return result
