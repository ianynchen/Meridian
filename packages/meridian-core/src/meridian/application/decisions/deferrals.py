"""The deferrals of decisions: a difference that a person permits (MERIDIAN-223)."""

from collections.abc import Collection
from dataclasses import replace
from uuid import UUID

from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.ports import DeferralRow, DeferralStore

Deferral = DeferralRow


class Deferrals:
    def __init__(self, store: DeferralStore, links: DecisionLinks) -> None:
        self._store = store
        self._links = links

    async def of_repo(self, repo_id: UUID, decisions: Collection[UUID]) -> list[Deferral]:
        """Open ones whose decision is now one of `decisions`; `Deferral.decision_id` is that one."""
        rows = await self._store.open_deferrals(repo_id)
        now = {i: await self._links.current_of(i) for i in {r.decision_id for r in rows}}
        found = []
        for r in rows:
            if (c := now[r.decision_id]) is not None and c in decisions:
                found.append(replace(r, decision_id=c))
        return found

    async def of_decision(self, decision_id: UUID) -> list[DeferralRow]:
        """The open deferrals of the decision, with those of the decisions that it replaced."""
        return await self._store.deferrals_of(await self._links.with_predecessors(decision_id))

    async def close(self, deferral_id: UUID) -> None:
        await self._store.close_deferral(deferral_id)


def deferral_line(d: Deferral) -> str:
    return f"- {d.path}:{d.line}, decision {d.decision_id}: {d.difference} (reason: {d.reason})"
