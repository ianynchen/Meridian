"""What the review of waiting decisions shows and takes (MERIDIAN-231)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from binnacle_core import Decision

from meridian.application.decisions.applies import Applies
from meridian.application.ports import RelationKind
from meridian.application.subjects import Work


@dataclass(frozen=True)
class ScopeEntry:
    id: UUID
    kind: Literal["system", "module", "everything"]
    name: str
    confirmed: bool = True  # False: a module that an agent proposed, not confirmed in Systems


@dataclass(frozen=True)
class RelationTarget:
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str
    applies: tuple[ScopeEntry, ...]
    readers: tuple[Work, ...]


@dataclass(frozen=True)
class ProposalView:
    applies: tuple[ScopeEntry, ...]
    relation: RelationKind
    target: RelationTarget | None
    part: str | None


@dataclass(frozen=True)
class PinProposalView:
    applies: tuple[ScopeEntry, ...]  # () = the agent found nothing that this is about
    domain: str  # as `domain_view`: the settled domain, else the proposed one, else its own
    proposed_domain: str | None
    domain_open: bool
    reason: str


@dataclass(frozen=True)
class UnpinnedRow:
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str  # the decision's own domain today
    source: str  # what a person knows it by, e.g. "meridian:DEC-0016"; "" when it has none
    hints: tuple[str, ...]  # its subject references that a person does not declare
    proposal: PinProposalView | None  # None = the pass did not reach it yet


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
    waits_for_design: bool = False  # a PRD or FRD decision; its project has no ratified TDD


@dataclass(frozen=True)
class Promotion:
    applies: Applies
    domain: str
    relation: RelationKind = "new"
    target: UUID | None = None
    part: str | None = None


class BadPromotion(ValueError):
    """The person's choice cannot be promoted; `str(e)` says why."""


class NotInForce(Exception):
    """The decision is not a promoted decision in force."""


class AlreadyRecorded(Exception):
    """The same decision, with the same relation, is in force already."""


RelationName = Literal[
    "replaces",
    "replaced_by",
    "replaces_in_part",
    "replaced_in_part_by",
    "supplements",
    "supplemented_by",
]


def state_of(d: Decision) -> str:
    """The word a person sees for the status of a decision."""
    if d.tier == "long_term":
        return {"current": "promoted", "superseded": "replaced", "retired": "discarded"}.get(
            d.status, d.status
        )
    return {"current": "waiting", "promoted": "promoted", "not_promoted": "declined"}.get(
        d.status, d.status
    )


@dataclass(frozen=True)
class PromotedRow:
    decision_id: UUID
    outcome: str
    domain: str
    applies: tuple[ScopeEntry, ...]
    readers: tuple[Work, ...]
    recorded_at: datetime


@dataclass(frozen=True)
class Relation:
    name: RelationName
    decision_id: UUID
    outcome: str
    applies: tuple[ScopeEntry, ...]
    readers: tuple[Work, ...]
    state: str
    part: str | None


@dataclass(frozen=True)
class Discarded:
    at: datetime
    reason: str


@dataclass(frozen=True)
class DecisionPage:
    decision_id: UUID
    outcome: str
    scenario: str
    reasoning: str
    options: tuple[tuple[str, str], ...]  # (option, why not)
    consequences: str | None
    domain: str
    state: str
    in_force: bool  # long-term and current
    recorded_at: datetime
    applies: tuple[ScopeEntry, ...]
    readers: tuple[Work, ...]
    document_id: UUID | None
    document: str  # its title, "" when none
    item: str  # "" when none
    relations: tuple[Relation, ...]
    discarded: Discarded | None = None
