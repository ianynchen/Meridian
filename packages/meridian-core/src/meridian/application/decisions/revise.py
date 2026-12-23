"""The change of a promoted decision in force: a person writes a new decision, which replaces it,
replaces a part of it, or supplements it (MERIDIAN-223)."""

import asyncio
from dataclasses import replace
from uuid import UUID

from binnacle_core import Actor, Binnacle

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.declared import relation_links, require_part
from meridian.application.decisions.model import AlreadyRecorded, BadPromotion
from meridian.application.decisions.statement import Revision
from meridian.application.decisions.succession import in_force, succeed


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
        said = revision.statement.stripped()
        part = None if revision.part is None else revision.part.strip()
        r = replace(revision, statement=said, part=part)
        async with self._acts:
            old = await in_force(self._binnacle, decision_id)
            said.require_complete()
            require_part(r.relation, r.part)
            await self._catalog.require(said.applies)
            if r.relation == "replaces" and said.said_by(old):
                raise BadPromotion("The text is the same as now.")
            if await self._is_there(decision_id, r):
                raise AlreadyRecorded(decision_id)
            new = said.new().model_copy(update=relation_links(r.relation, decision_id, r.part))
            return await succeed(self._binnacle, decision_id, new, actor)

    async def _is_there(self, decision_id: UUID, r: Revision) -> bool:
        """A decision in force has this relation to it already, and says the same."""
        h = await self._binnacle.history(decision_id)
        linked = {
            "replaces": [],
            "supplements": h.supplements,
            "partially_replaces": [p.decision for p in h.partial_replacers if p.part == r.part],
        }[r.relation]
        return any(d.status == "current" and r.statement.said_by(d) for d in linked)
