"""The work queue of a TDD (work-queue spec): build it, read it, and change it by hand. It
reads documents through `DocumentReads` and does not know `AuthoringService` (MERIDIAN-197)."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from uuid import UUID

from binnacle_core import Actor

from meridian.application.authoring.content import component_names
from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel import work_order_section
from meridian.application.docmodel.queue import (
    INTEGRATION,
    TIERS,
    Direction,
    Entry,
    MoveRefused,
    Waiting,
    build_queue,
    move,
    tier_of,
)
from meridian.application.docmodel.work_orders import with_ids
from meridian.application.identity import require_human
from meridian.application.ports import DocumentStore, QueueEntryRow, QueueRebuilt, QueueRow
from meridian.domain.docmodel import Declaration


@dataclass(frozen=True)
class QueueView:
    """The work queue of a TDD (work-queue spec): its entries in queue order, the plan of each
    queued component (and of the integration plan, under `integration`, when it is queued),
    each component's status and name at the build, why the integration plan was not in the
    queue at the build (`integration`: "no integration plan", "the integration plan is not
    ratified", or None), the out-of-date notices of this read and the notes of the rebuild that
    made it (`()` on a read)."""

    tdd_id: UUID
    built_at: datetime
    built_by: str
    entries: tuple[Entry, ...]
    plan_ids: Mapping[str, UUID]
    status: Mapping[str, str]
    names: Mapping[str, str]
    integration: str | None
    notices: tuple[str, ...]
    notes: tuple[str, ...]


class WorkQueueService:
    """The work queue of a TDD: build it, read it, and change it by hand."""

    def __init__(
        self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
    ) -> None:
        self._reads = reads
        self._store = store
        self._declaration = declaration

    async def build(self, tdd_id: UUID, actor: Actor) -> QueueView:
        """Build the TDD's work queue from each component's plan at its latest ratified
        revision, and store it whole; a work order moved by hand in the stored queue keeps
        its wave when the move rules still allow it (the result's `notes` say which did not).
        Human-only. Raises `ValueError` ("not a TDD"), `QueueCycle` (nothing is stored)."""
        require_human(actor, "build the work queue")
        await self._reads.tdd(tdd_id)
        sources = await self._reads.queue_sources(tdd_id)
        tdd = await self._reads.ratified_content(sources.tdd)
        structured = {} if tdd is None else tdd.structured
        parts = await self._reads.sourced_parts(sources)
        stored = await self._store.queue(tdd_id)
        plans = dict(sources.plans)
        integration = None
        if sources.integration is not None:
            plans[INTEGRATION] = sources.integration
            integration = (await self._reads.stored_revision(sources.integration[1])).structured
        entries, notes = build_queue(
            self._declaration,
            structured,
            parts,
            sources.status,
            component_names(structured),
            [_queue_entry(r) for r in stored.entries] if stored else [],
            integration,
            {
                d.prefix: d.component
                for d in await self._reads.component_children(tdd_id)
                if d.component
            },
        )
        row = await self._store.replace_queue(
            tdd_id,
            actor.as_str(),
            sources.json(),
            [_queue_entry_row(e, *plans[e.ref[0]]) for e in entries],
        )
        return await self._queue_view(row, tuple(notes))

    async def view(self, tdd_id: UUID) -> QueueView | None:
        """The TDD's stored work queue with the out-of-date notices, or None before a build.
        Raises `ValueError` ("not a TDD")."""
        await self._reads.tdd(tdd_id)
        row = await self._store.queue(tdd_id)
        return None if row is None else await self._queue_view(row)

    async def move(self, tdd_id: UUID, plan_id: UUID, work_order: str, direction: str) -> QueueView:
        """Move a work order of the TDD's queue one wave "earlier" or "later" and store it.
        Raises `MoveRefused` (the rule it breaks, or "<WO> is not in the queue")."""
        if direction not in ("earlier", "later"):
            raise ValueError(f"direction must be earlier or later, not {direction!r}")
        way: Direction = "later" if direction == "later" else "earlier"
        row, entry = await self._stored_entry(tdd_id, plan_id, work_order)
        ref = (entry.component, entry.work_order)
        moved = move([_queue_entry(r) for r in row.entries], ref, way)
        rows = {(r.component, r.work_order): r for r in row.entries}
        return await self._save_entries(
            row,
            [_queue_entry_row(e, rows[e.ref].plan_id, rows[e.ref].plan_revision_id) for e in moved],
        )

    async def set_tier(self, tdd_id: UUID, plan_id: UUID, work_order: str, tier: str) -> QueueView:
        """Give a work order of the TDD's queue the owner's `tier` and store it; the tier that the
        entry's plan revision gives puts the plan's reason back. Raises `MoveRefused` ("<WO> is
        not in the queue", "An integration work order has no tier")."""
        owner = next((t for t in TIERS if t == tier), None)
        if owner is None:
            raise ValueError(f"tier must be small, standard or complex, not {tier!r}")
        row, entry = await self._stored_entry(tdd_id, plan_id, work_order)
        if entry.component == INTEGRATION:
            raise MoveRefused("An integration work order has no tier")
        section = work_order_section(self._declaration.document_type("plan"))
        assert section is not None
        plan = await self._reads.stored_revision(entry.plan_revision_id)
        item = with_ids(plan.structured.get(section.id, ()))[work_order]
        now, reason, by_owner = tier_of(item, owner)
        changed = replace(entry, tier=now, tier_reason=reason, tier_set=by_owner)
        return await self._save_entries(row, [changed if r is entry else r for r in row.entries])

    async def _stored_entry(
        self, tdd_id: UUID, plan_id: UUID, work_order: str
    ) -> tuple[QueueRow, QueueEntryRow]:
        """The TDD's stored queue and its entry of the work order. Raises `MoveRefused`."""
        await self._reads.tdd(tdd_id)
        row = await self._store.queue(tdd_id)
        key = (plan_id, work_order)
        found = (r for r in (row.entries if row else ()) if (r.plan_id, r.work_order) == key)
        entry = next(found, None)
        if row is None or entry is None:
            raise MoveRefused(f"{work_order} is not in the queue")
        return row, entry

    async def _save_entries(self, row: QueueRow, entries: Sequence[QueueEntryRow]) -> QueueView:
        """Store `entries` in the queue `row` was read from. Raises `MoveRefused` when the queue
        was rebuilt since."""
        try:
            saved = await self._store.save_queue_entries(row.tdd_id, entries, row.built_at)
        except QueueRebuilt:
            raise MoveRefused("The queue was rebuilt. Reload the page.") from None
        return await self._queue_view(saved)

    async def _queue_view(self, row: QueueRow, notes: tuple[str, ...] = ()) -> QueueView:
        """`row` as a view, with a notice for each document that changed after the build."""
        built, now = row.sources, await self._reads.queue_sources(row.tdd_id)
        current = now.json()
        tdd = (
            None if built["tdd"] is None else await self._reads.stored_revision(UUID(built["tdd"]))
        )
        names = component_names({} if tdd is None else tdd.structured)
        plans = {e.component: (e.plan_id, e.plan_revision_id) for e in row.entries}
        notices = [] if current["tdd"] == built["tdd"] else ["The TDD changed after this build."]
        for c in dict.fromkeys([*names, *built["low_level"], *plans, *now.plans]):
            if c == INTEGRATION:
                continue  # its notices come from its own source below
            name = names.get(c) or c
            if c in built["low_level"] and current["low_level"].get(c) != built["low_level"][c]:
                notices.append(f"The {name} low-level TDD changed after this build.")
            if c in plans and now.plans.get(c) != plans[c]:
                notices.append(f"The {name} plan changed after this build.")
            if c in now.plans and c not in plans:
                notices.append(f"{name} has a ratified plan now.")
        # a queue stored before the integration plan has no such key: there was none
        was, is_ = built.get("integration_plan"), current["integration_plan"]
        integration = None
        if was is None or was["revision"] is None:
            integration = (
                "no integration plan" if was is None else "the integration plan is not ratified"
            )
            if is_ is not None and is_["revision"] is not None:
                notices.append("The integration plan was ratified after this build.")
        elif is_ != was:
            notices.append("The integration plan changed after this build.")
        return QueueView(
            tdd_id=row.tdd_id,
            built_at=row.built_at,
            built_by=row.built_by,
            entries=tuple(_queue_entry(r) for r in row.entries),
            plan_ids={c: plans[c][0] for c in dict.fromkeys([*names, *plans]) if c in plans},
            status=built["status"],
            names=names,
            integration=integration,
            notices=tuple(notices),
            notes=notes,
        )


def _queue_entry(row: QueueEntryRow) -> Entry:
    return Entry(
        ref=(row.component, row.work_order),
        title=row.title,
        wave=row.wave,
        rank=row.rank,
        order=row.order,
        moved=row.moved,
        waiting=None if row.waiting is None else Waiting(**row.waiting),
        needs=tuple((c, wo) for c, wo in row.needs),
        modules=tuple(row.modules),
        tier=row.tier,
        tier_reason=row.tier_reason,
        tier_set=row.tier_set,
    )


def _queue_entry_row(entry: Entry, plan_id: UUID, plan_revision_id: UUID) -> QueueEntryRow:
    return QueueEntryRow(
        plan_id=plan_id,
        plan_revision_id=plan_revision_id,
        component=entry.ref[0],
        work_order=entry.ref[1],
        title=entry.title,
        wave=entry.wave,
        rank=entry.rank,
        order=entry.order,
        moved=entry.moved,
        waiting=None if entry.waiting is None else asdict(entry.waiting),
        needs=[list(n) for n in entry.needs],
        modules=list(entry.modules),
        tier=entry.tier,
        tier_reason=entry.tier_reason,
        tier_set=entry.tier_set,
    )
