"""What the placement step knows of authoring and of Systems: two ports."""

from typing import Protocol
from uuid import UUID

from meridian.application.docmodel.placement import Placement, Ratified


class RatifiedDesigns(Protocol):
    """Authoring implements it."""

    async def ratified_design(self, document_id: UUID) -> Ratified | None:
        """The document at its latest ratification; None: not ratified, or a type with no
        placement."""
        ...

    async def ratified_designs(self) -> list[Ratified]:
        """Each document of a type with a placement that has a ratification."""
        ...


class Planner(Protocol):
    """Systems implements it."""

    async def plan(self, ratification_id: UUID, document_id: UUID, place: Placement) -> int: ...

    async def planned(self, ratification_id: UUID) -> int | None: ...
