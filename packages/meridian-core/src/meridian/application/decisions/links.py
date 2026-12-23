"""The links between promoted decisions, and where a decision is now (MERIDIAN-223)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from binnacle_core import Binnacle, Decision, HistoryRecord

from meridian.application.decisions.for_run import decision_line


@dataclass(frozen=True)
class LinkedDecision:
    decision: Decision
    supplemented_by: tuple[UUID, ...]  # ids of the same list
    replaced_in_part_by: tuple[tuple[UUID, str], ...]  # (id of the same list, the part)

    def links(self) -> set[UUID]:
        """The ids of the decisions that supplement it or replace a part of it."""
        return {*self.supplemented_by, *(i for i, _ in self.replaced_in_part_by)}

    def seen(self) -> list[str]:
        """Its id, then the sorted ids of its links: a new link changes it."""
        return [str(self.decision.decision_id), *sorted(str(i) for i in self.links())]

    def text(self, known: Sequence["LinkedDecision"] = ()) -> str:
        """Its line, then one line for each link: the full line of a decision of `known`, else its
        id (the reader has the list)."""
        lines = {d.decision.decision_id: decision_line(d.decision)[2:] for d in known}
        return "\n".join(
            [
                decision_line(self.decision),
                *(f"  - supplemented by {lines.get(i, i)}" for i in self.supplemented_by),
                *(
                    f"  - replaced in part by {lines.get(i, i)}; the part: {part}"
                    for i, part in self.replaced_in_part_by
                ),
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
        return _with_predecessors(await self._binnacle.history(decision_id))

    async def among(self, decisions: Sequence[Decision]) -> list[LinkedDecision]:
        """Links between decisions of the list only; a link of a replaced decision holds for its
        replacement, on both ends."""
        histories = {d.decision_id: await self._binnacle.history(d.decision_id) for d in decisions}
        # Each id of the list, and each decision that it replaced, stands for the listed one.
        stands_for = {
            i: d.decision_id
            for d in decisions
            for i in _with_predecessors(histories[d.decision_id])
        }
        result = []
        for d in decisions:
            me = d.decision_id
            supplemented: dict[UUID, None] = {}
            in_part: dict[tuple[UUID, str], None] = {}
            for i in _with_predecessors(histories[me]):
                h = histories[me] if i == me else await self._binnacle.history(i)
                for s in h.supplements:
                    if (t := stands_for.get(s.decision_id)) and t != me:
                        supplemented[t] = None
                for r in h.partial_replacers:
                    if (t := stands_for.get(r.decision.decision_id)) and t != me:
                        in_part[(t, r.part)] = None
            result.append(LinkedDecision(d, tuple(supplemented), tuple(in_part)))
        return result


def joined_to(ids: Collection[UUID], linked: Sequence[LinkedDecision]) -> list[LinkedDecision]:
    """The decisions of `linked` with an id of `ids`, and each one that links join to them, in both
    directions: a supplement says only what is new, so neither end is read alone."""
    joined, size = set(ids), -1
    while size < len(joined):
        size = len(joined)
        for d in linked:
            group = {d.decision.decision_id, *d.links()}
            if group & joined:
                joined |= group
    return [d for d in linked if d.decision.decision_id in joined]


def _with_predecessors(h: HistoryRecord) -> list[UUID]:
    return [h.decision.decision_id, *(p.decision_id for p in h.predecessors)]
