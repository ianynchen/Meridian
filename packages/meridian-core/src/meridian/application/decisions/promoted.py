"""The promoted decisions in force (MERIDIAN-232), and the rows of named ones."""

from collections.abc import Collection
from uuid import UUID

from binnacle_core import Binnacle, Decision

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.inforce import all_in_force
from meridian.application.decisions.model import PromotedRow, ScopeEntry
from meridian.application.decisions.refs import applies_of, readers_view


class PromotedDecisions:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog

    async def listing(self) -> list[PromotedRow]:
        """Long-term decisions with status `current`, newest first (all pages)."""
        entries = {e.id: e for e in await self._catalog.all()}
        return [_row(d, entries) for d in await all_in_force(self._binnacle)]

    async def named(self, ids: Collection[UUID]) -> dict[UUID, PromotedRow]:
        """The row of each of these decisions, also of one that is out of force now."""
        entries = {e.id: e for e in await self._catalog.all()}
        return {d.decision_id: _row(d, entries) for d in await self._binnacle.get_many(list(ids))}


def _row(d: Decision, entries: dict[UUID, ScopeEntry]) -> PromotedRow:
    return PromotedRow(
        d.decision_id, d.outcome, d.domain, applies_of(d, entries), readers_view(d), d.recorded_at
    )
