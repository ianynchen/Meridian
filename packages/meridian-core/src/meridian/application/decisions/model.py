"""What the review of waiting decisions shows and takes (MERIDIAN-231)."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from meridian.application.ports import RelationKind


@dataclass(frozen=True)
class ScopeEntry:
    id: UUID
    kind: Literal["system", "module"]
    name: str
    confirmed: bool = True  # False: a module that an agent proposed, not confirmed in Systems


@dataclass(frozen=True)
class RelationTarget:
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str
    applies: tuple[ScopeEntry, ...]


@dataclass(frozen=True)
class ProposalView:
    applies: tuple[ScopeEntry, ...]
    relation: RelationKind
    target: RelationTarget | None
    part: str | None


@dataclass(frozen=True)
class WaitingDecision:
    decision_id: UUID
    item: str
    outcome: str
    scenario: str
    document_id: UUID
    document: str  # its title
    domain: str  # as `SweptDecision.domain`
    proposed_domain: str | None
    domain_open: bool
    proposal: ProposalView | None


@dataclass(frozen=True)
class Promotion:
    systems: tuple[UUID, ...]
    modules: tuple[UUID, ...]
    domain: str
    relation: RelationKind = "new"
    target: UUID | None = None
    part: str | None = None


class BadPromotion(ValueError):
    """The person's choice cannot be promoted; `str(e)` says why."""
