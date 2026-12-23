"""The text of a decision that a person writes, with what it applies to and its domain
(MERIDIAN-239)."""

from dataclasses import dataclass, replace
from typing import Literal

from binnacle_core import Decision, NewDecision

from meridian.application.decisions.applies import Applies
from meridian.application.decisions.model import BadPromotion
from meridian.application.sweep import SOURCE


@dataclass(frozen=True)
class Statement:
    outcome: str
    scenario: str
    reasoning: str
    applies: Applies
    domain: str

    def stripped(self) -> "Statement":
        return replace(
            self,
            outcome=self.outcome.strip(),
            scenario=self.scenario.strip(),
            reasoning=self.reasoning.strip(),
        )

    def require_complete(self) -> None:
        """BadPromotion: a text is missing."""
        if not (self.outcome and self.scenario and self.reasoning):
            raise BadPromotion("Write the decision, its context and its reasoning.")

    def said_by(self, d: Decision) -> bool:
        """`d` has these texts, what they apply to, the readers and the domain."""
        return (
            self
            == Statement(d.outcome, d.scenario, d.reasoning, Applies.of(d), d.domain).stripped()
        )

    def new(self) -> NewDecision:
        return NewDecision(
            domain=self.domain,
            scenario=self.scenario,
            outcome=self.outcome,
            reasoning=self.reasoning,
            source=SOURCE,
            refs=self.applies.refs(),
        )


@dataclass(frozen=True)
class Revision:
    """What a person writes about a promoted decision in force: a new decision, and its relation to
    that one."""

    statement: Statement
    relation: Literal["replaces", "partially_replaces", "supplements"]
    part: str | None
