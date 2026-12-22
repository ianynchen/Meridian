"""The one-time pass over the not-pinned decisions (MERIDIAN-234): an agent proposes, in
batches, what each applies to and its domain. The pass stores proposals; it changes no decision."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import ScopeEntry, UnpinnedRow
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.ports import (
    DecisionDomains,
    DecisionProposalStore,
    NewDomain,
    ScopeProposal,
)

logger = logging.getLogger(__name__)

type Proposer = Callable[
    [Sequence[UnpinnedRow], Sequence[ScopeEntry], Sequence[tuple[str, str]]],
    Awaitable[dict[UUID, tuple[ScopeProposal, NewDomain | None]]],
]


@dataclass(frozen=True)
class PassState:
    state: Literal["idle", "running"]
    left: int  # decisions with no proposal yet
    error: str | None  # the last failed batch, in plain words


class PinPass:
    BATCH: Final = 20

    def __init__(
        self,
        unpinned: UnpinnedDecisions,
        propose: Proposer,
        proposals: DecisionProposalStore,
        domains: DecisionDomains,
        catalog: ScopeCatalog,
    ) -> None:
        self._unpinned = unpinned
        self._propose = propose
        self._proposals = proposals
        self._domains = domains
        self._catalog = catalog
        self._task: asyncio.Task[None] | None = None
        self._error: str | None = None

    def start(self) -> bool:
        """False: it runs already. Schedules one task; never raises."""
        if self._task is not None:
            return False
        self._error = None
        self._task = asyncio.create_task(self._run())
        return True

    async def state(self, rows: Sequence[UnpinnedRow] | None = None) -> PassState:
        """`rows`: the listing that the caller has read already; else it is read here."""
        found = await self._unpinned.listing() if rows is None else rows
        left = sum(1 for r in found if r.proposal is None)
        return PassState("idle" if self._task is None else "running", left, self._error)

    async def aclose(self) -> None:
        if (task := self._task) is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _run(self) -> None:
        try:
            rows = [r for r in await self._unpinned.listing() if r.proposal is None]
            entries = await self._catalog.all()
            domains = await self._domains.known()
            for i in range(0, len(rows), self.BATCH):
                try:
                    await self._batch(rows[i : i + self.BATCH], entries, domains)
                except Exception as e:  # noqa: BLE001 (the next batch goes on)
                    logger.warning("A batch of the pin pass failed: %s", e)
                    self._error = str(e) or type(e).__name__
        except Exception as e:
            logger.exception("The pin pass failed")
            self._error = str(e) or type(e).__name__
        finally:
            self._task = None

    async def _batch(
        self,
        batch: Sequence[UnpinnedRow],
        entries: Sequence[ScopeEntry],
        domains: Sequence[tuple[str, str]],
    ) -> None:
        for did, (proposal, new) in (await self._propose(batch, entries, domains)).items():
            await self._proposals.put_decision_proposal(did, proposal)
            if new is not None:
                await self._domains.propose(new, did)
