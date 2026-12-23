"""A person writes a new decision that relates to no other (MERIDIAN-239)."""

import asyncio
from uuid import UUID

from binnacle_core import Actor, Binnacle

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.inforce import all_in_force
from meridian.application.decisions.model import AlreadyRecorded
from meridian.application.decisions.statement import Statement
from meridian.application.decisions.succession import record


class DecisionRecorder:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None:
        self._binnacle = binnacle
        self._catalog = catalog
        # The read of the decisions in force and the write of one act go together. One server
        # process writes.
        self._acts = asyncio.Lock()

    async def record(self, statement: Statement, actor: Actor) -> UUID:
        """The id of the new long-term decision. One `record_long_term` call. AlreadyRecorded,
        BadPromotion."""
        said = statement.stripped()
        said.require_complete()
        await self._catalog.require(said.applies)
        async with self._acts:
            for d in await all_in_force(self._binnacle):
                if said.said_by(d):
                    raise AlreadyRecorded(d.decision_id)
            return await record(self._binnacle, said.new(), actor)
