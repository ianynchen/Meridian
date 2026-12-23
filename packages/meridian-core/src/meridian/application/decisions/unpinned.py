"""The long-term decisions in force that are not pinned: a person must still choose what they apply
to (MERIDIAN-234)."""

from uuid import UUID

from binnacle_core import Binnacle, Decision, Ref

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import PinProposalView, ScopeEntry, UnpinnedRow
from meridian.application.ports import (
    DecisionDomains,
    DecisionProposalRow,
    DecisionProposalStore,
    DomainTarget,
)
from meridian.application.subjects import is_declared, is_pinned
from meridian.application.sweep import domain_view

_PAGE = 50


class UnpinnedDecisions:
    def __init__(
        self,
        binnacle: Binnacle,
        proposals: DecisionProposalStore,
        domains: DecisionDomains,
        catalog: ScopeCatalog,
    ) -> None:
        self._binnacle = binnacle
        self._proposals = proposals
        self._domains = domains
        self._catalog = catalog

    async def listing(self) -> list[UnpinnedRow]:
        """Long-term decisions with status `current` that are not pinned, newest first (all
        pages), each with its stored proposal."""
        found: list[Decision] = []
        cursor: str | None = None
        while True:
            page = await self._binnacle.relevant(
                tier="long_term",
                status=("current",),
                projection="full",
                limit=_PAGE,
                after=cursor,
            )
            found.extend(d for d in page.items if not is_pinned(d))
            cursor = page.next_cursor
            if cursor is None:
                break
        ids = [d.decision_id for d in found]
        rows = await self._proposals.decision_proposals_of(ids)
        targets = await self._domains.targets(ids)
        entries = {e.id: e for e in await self._catalog.with_unconfirmed()}
        return [
            UnpinnedRow(
                decision_id=d.decision_id,
                outcome=d.outcome,
                scenario=d.scenario,
                domain=d.domain,
                source=str(d.metadata.get("global_id", "")),
                hints=tuple(f"{r.kind}:{r.identifier}" for r in d.refs if _hint(r)),
                proposal=None
                if (row := rows.get(d.decision_id)) is None
                else _view(row, d, targets.get(d.decision_id), entries),
            )
            for d in found
        ]


def _hint(r: Ref) -> bool:
    return r.role == "subject" and not is_declared(r)


def _view(
    row: DecisionProposalRow,
    d: Decision,
    target: DomainTarget | None,
    entries: dict[UUID, ScopeEntry],
) -> PinProposalView:
    p = row.proposal
    domain, proposed, is_open = domain_view(p.domain or d.domain, target)
    return PinProposalView(
        applies=tuple(entries[i] for i in (*p.systems, *p.modules) if i in entries),
        domain=domain,
        proposed_domain=proposed,
        domain_open=is_open,
        reason=p.reason or "",
    )
