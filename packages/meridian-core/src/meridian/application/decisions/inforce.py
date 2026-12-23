"""Every long-term decision in force."""

from binnacle_core import Binnacle, Decision

_PAGE = 50


async def all_in_force(binnacle: Binnacle) -> list[Decision]:
    """Long-term decisions with status `current`, newest first (all pages)."""
    out: list[Decision] = []
    cursor: str | None = None
    while True:
        page = await binnacle.relevant(
            tier="long_term", status=("current",), projection="full", limit=_PAGE, after=cursor
        )
        out.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            return out
