"""What the check against the decisions needs of the store: the deferrals (MERIDIAN-223)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class NewDeferral:
    """One difference from a decision that a person permits: the place, the reason, and the work
    order whose run found it. The finding that it settles is the argument of `defer_finding`."""

    decision_id: UUID
    repo_id: UUID
    module_id: UUID | None
    path: str
    line: int
    quote: str
    difference: str
    reason: str
    run_id: UUID
    tdd_id: UUID
    work_order: str
    deferred_by: str


@dataclass(frozen=True)
class DeferralRow:
    """A stored deferral, with the title of its work order (`tdd_id` and `work_order` make the link)."""

    id: UUID
    decision_id: UUID
    repo_id: UUID
    module_id: UUID | None
    path: str
    line: int
    quote: str
    difference: str
    reason: str
    run_id: UUID
    finding_id: UUID
    tdd_id: UUID
    work_order: str
    title: str
    deferred_by: str
    deferred_at: datetime
    closed_at: datetime | None


class DeferralStore(Protocol):
    """A deferral is read while no person closed it and its run is not `closed`: the code of a
    closed PR never reached the main branch."""

    async def open_deferrals(self, repo_id: UUID) -> list[DeferralRow]:
        """The open deferrals of the repository, oldest first."""
        ...

    async def deferrals_of(self, decision_ids: Sequence[UUID]) -> list[DeferralRow]:
        """The open deferrals of these decisions, newest first."""
        ...

    async def close_deferral(self, deferral_id: UUID) -> None:
        """A person ends it (one already ended stays so). `LookupError` for an unknown one."""
        ...
