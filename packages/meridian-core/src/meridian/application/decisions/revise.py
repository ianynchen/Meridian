"""The change of a promoted decision in force: a person writes a new decision, which replaces it,
replaces a part of it, or supplements it (MERIDIAN-223)."""

import asyncio
from dataclasses import replace
from uuid import UUID

from binnacle_core import Actor, Binnacle, Decision, NewDecision

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.declared import relation_links, require_part, subject_refs
from meridian.application.decisions.model import AlreadyRecorded, BadPromotion, Revision
from meridian.application.decisions.succession import in_force, succeed
from meridian.application.subjects import is_subject
from meridian.application.sweep import SOURCE


class DecisionReviser:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog
        # A supplement leaves the old decision in force, so Binnacle takes a second one: the read
        # and the write of one act go together. One server process writes.
        self._acts = asyncio.Lock()

    async def revise(self, decision_id: UUID, revision: Revision, actor: Actor) -> UUID:
        """The id of the new long-term decision. One `record_long_term` call. LookupError,
        NotInForce, AlreadyRecorded, BadPromotion."""
        r = _stripped(revision)
        async with self._acts:
            old = await in_force(self._binnacle, decision_id)
            if not (r.outcome and r.scenario and r.reasoning):
                raise BadPromotion("Write the decision, its context and its reasoning.")
            require_part(r.relation, r.part)
            await self._catalog.require(r.systems, r.modules)
            if r.relation == "replaces" and _says(old, r):
                raise BadPromotion("The text is the same as now.")
            if await self._is_there(decision_id, r):
                raise AlreadyRecorded(decision_id)
            new = NewDecision(
                domain=r.domain,
                scenario=r.scenario,
                outcome=r.outcome,
                reasoning=r.reasoning,
                source=SOURCE,
                refs=subject_refs(r.systems, r.modules),
            ).model_copy(update=relation_links(r.relation, decision_id, r.part))
            return await succeed(self._binnacle, decision_id, new, actor)

    async def _is_there(self, decision_id: UUID, r: Revision) -> bool:
        """A decision in force has this relation to it already, and says the same."""
        h = await self._binnacle.history(decision_id)
        linked = {
            "replaces": [],
            "supplements": h.supplements,
            "partially_replaces": [p.decision for p in h.partial_replacers if p.part == r.part],
        }[r.relation]
        return any(d.status == "current" and _says(d, r) for d in linked)


def _stripped(r: Revision) -> Revision:
    return replace(
        r,
        outcome=r.outcome.strip(),
        scenario=r.scenario.strip(),
        reasoning=r.reasoning.strip(),
        part=None if r.part is None else r.part.strip(),
    )


def _says(d: Decision, r: Revision) -> bool:
    """`d` has the texts, the scope and the domain of `r`."""
    return (d.outcome.strip(), d.scenario.strip(), d.reasoning.strip(), d.domain) == (
        r.outcome,
        r.scenario,
        r.reasoning,
        r.domain,
    ) and {(x.kind, x.identifier) for x in d.refs if is_subject(x)} == {
        (x.kind, x.identifier) for x in subject_refs(r.systems, r.modules)
    }
