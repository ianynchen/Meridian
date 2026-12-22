"""The decisions with an open `promote` request."""

from uuid import UUID

from binnacle_core import Binnacle

_PAGE = 50


async def open_promotions(binnacle: Binnacle) -> list[UUID]:
    """The ids of the decisions with an open `promote` request, oldest request first."""
    out: list[UUID] = []
    cursor: str | None = None
    while True:
        page = await binnacle.queue(kinds=["promote"], limit=_PAGE, after=cursor)
        out.extend(v.item.decision_id for v in page.items)
        cursor = page.next_cursor
        if cursor is None:
            return out
