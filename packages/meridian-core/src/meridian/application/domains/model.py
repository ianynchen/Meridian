"""What the domains service shows and refuses."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from meridian.application.ports import DomainProposalRow

NAME: Final = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


def registered_as(name: str, registered: Iterable[str]) -> str | None:
    """The registered name that equals `name` with letter case ignored."""
    return next((r for r in registered if r.lower() == name.lower()), None)


def name_problem(name: str, registered: Iterable[str]) -> Literal["bad", "taken"] | None:
    """Why `name` cannot be a new domain: it does not match NAME, or it is registered."""
    if NAME.fullmatch(name) is None:
        return "bad"
    return "taken" if registered_as(name, registered) else None


@dataclass(frozen=True)
class ProposedFor:
    decision_id: UUID
    outcome: str
    document: str  # metadata["document"]


@dataclass(frozen=True)
class ProposalView:
    row: DomainProposalRow
    decisions: tuple[ProposedFor, ...]


class NotOpen(ValueError):
    def __init__(self) -> None:
        super().__init__("Only an open proposal can be settled")


class BadName(ValueError):
    def __init__(self) -> None:
        super().__init__(
            "A domain name has lowercase letters, digits and hyphens, and starts with a letter"
        )


class UnknownDomainName(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"No active domain named {name}")
