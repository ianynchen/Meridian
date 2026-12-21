"""The promoted decisions in force (MERIDIAN-232)."""

from binnacle_core import Binnacle

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import PromotedRow
from meridian.application.decisions.refs import applies_of

_PAGE = 50


class PromotedDecisions:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog

    async def listing(self) -> list[PromotedRow]:
        """Long-term decisions with status `current`, newest first (all pages)."""
        entries = {e.id: e for e in await self._catalog.all()}
        out: list[PromotedRow] = []
        cursor: str | None = None
        while True:
            page = await self._binnacle.relevant(
                tier="long_term",
                status=("current",),
                projection="full",
                limit=_PAGE,
                after=cursor,
            )
            out.extend(
                PromotedRow(
                    d.decision_id, d.outcome, d.domain, applies_of(d, entries), d.recorded_at
                )
                for d in page.items
            )
            cursor = page.next_cursor
            if cursor is None:
                return out
