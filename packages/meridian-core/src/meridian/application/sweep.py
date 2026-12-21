"""The decision sweep: which items of a ratified document are decisions, and Binnacle.

What counts as a decision is read from the declaration: the `choice` section's chosen item
(with its rejected siblings as alternatives) and each settled item of a `settle` section.
`DecisionSweep` is the only code that talks to Binnacle for this (DEC-0004): every step is
idempotent, and no transaction spans Meridian and Binnacle.
"""

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID, uuid5

from binnacle_core import Actor, Binnacle, Decision, NewDecision, OptionConsidered, Ref

from meridian.application.docmodel import choice_section, settle_section
from meridian.application.identity import agent
from meridian.application.ingestion import DEFAULT_DOMAIN, decision_uuid
from meridian.application.ports import (
    DecisionDomains,
    DecisionProposalStore,
    DomainTarget,
    NewDomain,
    ScopeProposal,
)
from meridian.domain.docmodel import DocumentType

#: Fixed forever: changing it changes every decision id and orphans the stored records.
SWEEP_NAMESPACE: Final = UUID("6f1d3c52-8b8e-4f4e-9a57-2f4d1c0b7a10")
#: Not "meridian": that name is the ingested `docs/decisions` source, and a promoted swept
#: decision would then break the ingest count check (`verify-count`).
SOURCE: Final = "meridian-portal"
RUN_KIND: Final = "meridian-run"
DOCUMENT_KIND: Final = "meridian-document"
BLOCK_KIND: Final = "meridian-block"
_META_KEYS: Final = frozenset({"id", "block_id", "authored_by"})
_PAGE: Final = 50
SYSTEM_KIND: Final = "system"
MODULE_KIND: Final = "module"


class NoOpenRequest(Exception):
    """The decision has no open `promote` queue item."""


class DomainOpen(Exception):
    """The decision has an open domain proposal; `str(e)` is the proposed name."""


@dataclass(frozen=True)
class SweepItem:
    """One item to record. `alternatives` are `(item id, why_rejected)` of the rejected
    siblings of a chosen option; `()` for a settled item."""

    item_id: str
    block_id: str
    fields: Mapping[str, object]
    alternatives: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Draft:
    """The agent's prose for one item."""

    item: str
    scenario: str
    decision: str
    reasoning: str
    options_considered: tuple[tuple[str, str], ...]
    consequences: str
    domain: str = DEFAULT_DOMAIN
    new_domain: NewDomain | None = None
    proposal: ScopeProposal | None = None


@dataclass(frozen=True)
class SweptDecision:
    """One recorded decision as the document's list shows it.
    `status` is `waiting`, `promoted` or `declined`.
    `domain` is the domain its settled proposal gave, else its own domain in Binnacle."""

    decision_id: UUID
    item: str
    outcome: str
    scenario: str
    status: str
    domain: str
    proposed_domain: str | None
    domain_open: bool


def domain_view(own: str, target: DomainTarget | None) -> tuple[str, str | None, bool]:
    """(domain, proposed domain, proposal open): the domain a settled proposal gave, else the
    decision's own."""
    if target is None:
        return own, None, False
    return target.domain or own, target.proposed, target.open


def is_deciding(doc_type: DocumentType) -> bool:
    return choice_section(doc_type) is not None or settle_section(doc_type) is not None


def _item(raw: Mapping[str, object], alternatives: tuple[tuple[str, str], ...]) -> SweepItem:
    return SweepItem(
        item_id=str(raw["id"]),
        block_id=str(raw["block_id"]),
        fields={k: v for k, v in raw.items() if k not in _META_KEYS},
        alternatives=alternatives,
    )


def sweep_items(doc_type: DocumentType, structured: Mapping[str, object]) -> list[SweepItem]:
    """The chosen item first, then the settled items in document order."""
    found: list[SweepItem] = []
    choice = choice_section(doc_type)
    if choice is not None and choice.choice is not None:
        rule = choice.choice
        items: Sequence[Mapping[str, object]] = structured.get(choice.id) or ()  # type: ignore[assignment]
        chosen = next((i for i in items if i.get(rule.field) == rule.chosen), None)
        if chosen is not None:
            rejected = tuple(
                (str(i["id"]), str(i.get(rule.reason, "")))
                for i in items
                if i.get(rule.field) == rule.rejected
            )
            found.append(_item(chosen, rejected))
    settle = settle_section(doc_type)
    if settle is not None and settle.settle is not None:
        rule_s = settle.settle
        items = structured.get(settle.id) or ()  # type: ignore[assignment]
        found.extend(_item(i, ()) for i in items if i.get(rule_s.field) == rule_s.settled)
    return found


def copy_in(source: Decision, domain: str) -> NewDecision:
    """The content of `source` as a new decision in `domain` (as Binnacle's own copy at
    promotion: no id, no links)."""
    return NewDecision(
        domain=domain,
        scenario=source.scenario,
        outcome=source.outcome,
        reasoning=source.reasoning,
        source=source.source,
        options_considered=source.options_considered,
        consequences=source.consequences,
        confidence=source.confidence,
        decided_at=source.decided_at,
        valid_from=source.valid_from,
        valid_until=source.valid_until,
        refs=source.refs,
        metadata=source.metadata,
    )


def decision_id(document_id: UUID, item: SweepItem) -> UUID:
    """Stable for the same item content; a changed item gets a new id."""
    digest = hashlib.sha256(
        json.dumps(dict(item.fields), sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return uuid5(SWEEP_NAMESPACE, f"{document_id}:{item.item_id}:{digest}")


class DecisionSweep:
    """Records a ratified document's decisions in Binnacle, and lists and settles them."""

    def __init__(
        self, binnacle: Binnacle, domains: DecisionDomains, proposals: DecisionProposalStore
    ) -> None:
        self._binnacle = binnacle
        self._domains = domains
        self._proposals = proposals

    async def known_domains(self) -> list[tuple[str, str]]:
        """(name, definition) of each active domain."""
        return await self._domains.known()

    async def pending(self, document_id: UUID, items: Sequence[SweepItem]) -> list[SweepItem]:
        """The items whose decision id is not yet in Binnacle."""
        ids = [decision_id(document_id, i) for i in items]
        have = {d.decision_id for d in await self._binnacle.get_many(ids)}
        return [i for i, did in zip(items, ids, strict=True) if did not in have]

    async def exists(self, record_id: str) -> bool:
        """Whether Binnacle holds record `record_id` (an evidence cite's): its global id
        (`meridian:DEC-0016`), or its store id."""
        return await self.record_text(record_id) is not None

    async def record_text(self, record_id: str) -> str | None:
        """The text of record `record_id` (as `exists`) as Binnacle stores it, for a review
        to read: its id, its decision as the title, then its context, reasoning and
        consequences; None when Binnacle does not hold it."""
        try:
            did = UUID(record_id)
        except ValueError:
            did = decision_uuid(record_id)
        found = await self._binnacle.get_many([did])
        if not found:
            return None
        d = found[0]
        parts = [f"{record_id}: {d.outcome}", f"Context: {d.scenario}", f"Reasoning: {d.reasoning}"]
        return "\n".join(parts + ([f"Consequences: {d.consequences}"] if d.consequences else []))

    async def record(
        self,
        *,
        document_id: UUID,
        title: str,
        run_id: UUID,
        items: Sequence[SweepItem],
        drafts: Sequence[Draft],
    ) -> None:
        """Record and recommend each draft whose item is not yet in Binnacle."""
        by_item = {i.item_id: i for i in items}
        for item in await self.pending(document_id, [by_item[d.item] for d in drafts]):
            draft = next(d for d in drafts if d.item == item.item_id)
            did = decision_id(document_id, item)
            # Before Binnacle: a stop in between loses nothing, and the next run adds it again.
            if draft.new_domain is not None:
                await self._domains.propose(draft.new_domain, did)
            if draft.proposal is not None:  # a rerun after a stop replaces the first
                await self._proposals.put_decision_proposal(did, draft.proposal)
            await self._binnacle.record(
                NewDecision(
                    decision_id=did,
                    domain=draft.domain,
                    source=SOURCE,
                    scenario=draft.scenario,
                    outcome=draft.decision,
                    reasoning=draft.reasoning,
                    consequences=draft.consequences,
                    options_considered=[
                        OptionConsidered(option=o, why_rejected=w)
                        for o, w in draft.options_considered
                    ],
                    metadata={"item": item.item_id, "document": title},
                    refs=[
                        Ref(role="evidence", kind=RUN_KIND, identifier=str(run_id)),
                        Ref(role="evidence", kind=DOCUMENT_KIND, identifier=str(document_id)),
                        Ref(
                            role="evidence",
                            kind=BLOCK_KIND,
                            identifier=f"{document_id}#{item.block_id}",
                            note=item.item_id,
                        ),
                    ],
                ),
                agent(),
            )
            # None: an identical request is already open. Not an error.
            await self._binnacle.recommend(did, agent(), reason=f"Ratified in {title}")

    async def listing(self, document_id: UUID) -> list[SweptDecision]:
        """The document's recorded decisions, newest first."""
        shown = {"current": "waiting", "promoted": "promoted", "not_promoted": "declined"}
        out: list[SweptDecision] = []
        cursor: str | None = None
        while True:
            page = await self._binnacle.relevant(
                evidence=(DOCUMENT_KIND, str(document_id)),
                tier="short_term",
                status=tuple(shown),
                projection="full",
                limit=_PAGE,
                after=cursor,
            )
            targets = await self._domains.targets([d.decision_id for d in page.items])
            for d in page.items:
                domain, proposed, is_open = domain_view(d.domain, targets.get(d.decision_id))
                out.append(
                    SweptDecision(
                        decision_id=d.decision_id,
                        item=str(d.metadata.get("item", "")),
                        outcome=d.outcome,
                        scenario=d.scenario,
                        status=shown[d.status],
                        domain=domain,
                        proposed_domain=proposed,
                        domain_open=is_open,
                    )
                )
            cursor = page.next_cursor
            if cursor is None:
                return out

    async def _open_request(self, decision_id: UUID) -> int:
        cursor: str | None = None
        while True:
            page = await self._binnacle.queue(kinds=["promote"], limit=_PAGE, after=cursor)
            for view in page.items:
                if view.item.decision_id == decision_id:
                    return view.item.item_id
            cursor = page.next_cursor
            if cursor is None:
                raise NoOpenRequest(str(decision_id))

    async def _request(self, decision_id: UUID) -> int:
        """The open request, filed now for a waiting decision that has none: `record` can
        stop between `record` and `recommend` (a shutdown, a time cap, a database error)."""
        try:
            return await self._open_request(decision_id)
        except NoOpenRequest:
            found = await self._binnacle.get_many([decision_id])
            if not found or found[0].status != "current":
                raise
            title = found[0].metadata.get("document", "")
            item = await self._binnacle.recommend(decision_id, agent(), f"Ratified in {title}")
            if item is None:
                raise
            return item

    async def _settled_domain(self, decision_id: UUID) -> str | None:
        """The domain a settled proposal gives the decision; DomainOpen while one is open."""
        target = (await self._domains.targets([decision_id])).get(decision_id)
        if target is None:
            return None
        if target.open:
            raise DomainOpen(target.proposed)
        return target.domain

    async def promote(self, decision_id: UUID, actor: Actor) -> None:
        """Binnacle refuses a non-human `actor` (`AuthorityViolation`). A decision whose
        proposal settled on another domain is promoted into that domain."""
        domain = await self._settled_domain(decision_id)
        item_id = await self._request(decision_id)
        found = await self._binnacle.get_many([decision_id])
        if domain is None or not found or found[0].domain == domain:
            await self._binnacle.promote(item_id, actor)
        else:
            await self._binnacle.promote_refined([decision_id], copy_in(found[0], domain), actor)

    async def decline(self, decision_id: UUID, actor: Actor, reason: str) -> None:
        await self._settled_domain(decision_id)
        await self._binnacle.decline(await self._request(decision_id), actor, reason=reason)

    async def promoted_for(self, scope_ids: Collection[UUID]) -> list[Decision]:
        """The promoted decisions a relation can name: those with a system or module subject
        in `scope_ids`, and those with no system or module subject. All pages, newest first."""
        wanted = {str(i) for i in scope_ids}
        out: list[Decision] = []
        cursor: str | None = None
        while True:
            page = await self._binnacle.relevant(
                tier="long_term", status=("current",), projection="full", limit=_PAGE, after=cursor
            )
            for d in page.items:
                subjects = [
                    r.identifier
                    for r in d.refs
                    if r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)
                ]
                if not subjects or wanted.intersection(subjects):
                    out.append(d)
            cursor = page.next_cursor
            if cursor is None:
                return out

    async def context(self) -> tuple[list[Decision], list[Decision]]:
        """The promoted and the provisional decisions of all domains, newest 50 each."""
        promoted = await self._binnacle.relevant(tier="long_term", projection="full", limit=_PAGE)
        provisional = await self._binnacle.relevant(
            tier="short_term", projection="full", limit=_PAGE
        )
        return promoted.items, provisional.items
