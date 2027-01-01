"""The ticket service (docs/superpowers/specs/2026-12-07-tickets-design.md, Part 2): where each
work order of a TDD's work queue goes, and the run that makes its tickets (a background task,
one run at a time for a TDD, as scans are).

The run (each work order on its own: one failure does not stop the others):
1. read the queue (wave entries only) and the plans; work out the targets;
2. a ticket for each work order with no `made` link at its target (`find` first, then
   `create`; the row is `pending` before the call, `failed` with one line after an error);
3. the blocked-by links: native in one tracker, else the text "Blocked by <url>";
4. moved: the old ticket of a work order whose target changed is closed or commented;
5. removed and changed: one comment each.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from meridian.application.authoring import QueueView, WorkQueueService
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.integration_repos import order_components
from meridian.application.docmodel.placement import Placement
from meridian.application.docmodel.queue import INTEGRATION, Entry
from meridian.application.docmodel.work_orders import TIER_FIELDS, refs, with_ids
from meridian.application.ports import RepoRow, RevisionRow, SystemRow, TicketLinkRow, TicketStore
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import (
    KEY_LINE,
    IssueTracker,
    TicketBody,
    TicketDocuments,
    TicketHandle,
    TicketStatus,
    TrackerError,
    WorkOrderRef,
)
from meridian.application.trackers import (
    IssuesTarget,
    TicketSystem,
    TrackerSettings,
    parse_issues_link,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.authoring.model import ITEM_META

logger = logging.getLogger(__name__)

OUT_OF_DATE = "The queue is out of date: rebuild it first"
RUNNING = "Tickets are being made"
NO_QUEUE = "No work queue yet"
NOTHING = "No work order can get a ticket"
REBUILD_IN_RUN = "Tickets are being made: rebuild after the run"
_NEW = "new"
#: The fields of a work order that its ticket shows.
_GOAL, _BUILDS, _PROOF = "goal", "builds", "proof"


class TicketsRefused(Exception):
    """ "Make tickets" is off; the message is its reason."""


@dataclass(frozen=True)
class WaveTicket:
    """A wave work order with a target, and its ticket there (`state` None: none yet). An old
    ticket that stayed open when the work order moved is at `old_url`."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    target: str  # "GitHub acme/orders", "Plane BILL"
    state: Literal["pending", "made", "failed", "moved"] | None
    number: str | None
    url: str | None
    error: str | None
    left_open: bool
    old_url: str | None
    ticket_name: str | None  # "acme/orders#41", "Plane BILL-7"; None with no number


@dataclass(frozen=True)
class SkippedOrder:
    plan_id: UUID
    component: str
    work_order: str
    title: str
    reason: str


@dataclass(frozen=True)
class TargetCount:
    """How many tickets a press would make at one target."""

    name: str
    count: int


@dataclass(frozen=True)
class TicketsView:
    tickets: tuple[WaveTicket, ...]
    skipped: tuple[SkippedOrder, ...]
    counts: tuple[TargetCount, ...]
    running: bool
    off_reason: str | None


def ticket_target(
    component: str,
    place: Placement,
    found: tuple[SystemRow, Sequence[RepoRow]] | None,
    trackers: Mapping[str, TrackerSettings],
) -> IssuesTarget | str:
    """Where the tickets of `component`'s work orders go, or why they get none: the repo's
    issues link, else the system's; an integration work order: the system's."""
    if component != INTEGRATION and (why := place.why_of(component)) is not None:
        return why
    if place.system is None:
        return "the TDD names no system"
    system, repos = found if found is not None else (None, ())
    system_url = system.issues_url if system is not None else None
    if component == INTEGRATION:
        return _link_target(system_url, place.system, trackers)
    name, repo, repo_op = place.repo_of(component)
    if repo is None:
        return f"{name} names no repo"
    row = next((r for r in repos if r.name == repo), None)
    if row is not None:
        return repo_target(row, system, trackers)
    if repo_op == _NEW:
        return f"the repo {repo} of {name} is new and not yet in Systems"
    return _link_target(system_url, repo, trackers)


def repo_target(
    repo: RepoRow, system: SystemRow | None, trackers: Mapping[str, TrackerSettings]
) -> IssuesTarget | str:
    """Where the tickets of `repo` go, or why they go nowhere: its issues link, else that of
    `system`."""
    url = repo.issues_url or (system.issues_url if system is not None else None)
    return _link_target(url, repo.name, trackers)


def _link_target(
    url: str | None, where: str, trackers: Mapping[str, TrackerSettings]
) -> IssuesTarget | str:
    """The target of the issues link `url`, or why `where` has none."""
    if url is None:
        return f"no issues link for {where}"
    try:
        target = parse_issues_link(url, trackers)
    except ValueError as error:  # the tracker's kind changed after the link was saved
        return str(error)
    return target or f"no tracker for {urlsplit(url).hostname} in meridian.toml"


def ticket_markdown(item: Mapping[str, object], needs: Sequence[str], link: str, key: str) -> str:
    """The ticket's body: the goal; Builds, Proof and Depends on (each when it has ids); the
    work order in Meridian; the last line `KEY_LINE` and the key."""
    goal = item.get(_GOAL)
    lines = [f"{goal}", ""] if isinstance(goal, str) and goal.strip() else []
    lines += [
        f"{label}: {', '.join(ids)}"
        for label, ids in (
            ("Builds", refs(item, _BUILDS)),
            ("Proof", refs(item, _PROOF)),
            ("Depends on", needs),
        )
        if ids
    ]
    return "\n".join([*lines, f"In Meridian: {link}", "", KEY_LINE + key])


def _item(content: StoredContent, wo: str) -> Mapping[str, object]:
    """The item with id `wo` in `content` (ids are unique in a document), or {}."""
    return next((with_ids(items)[wo] for items in content.structured.values()
                 if wo in with_ids(items)), {})  # fmt: skip


def _bare(item: Mapping[str, object]) -> dict[str, object]:
    """The item without the fields that a save sets (not the owner's text) and the tier, which
    its ticket does not show."""
    return {k: v for k, v in item.items() if k not in TIER_FIELDS.union(ITEM_META)}


def _differs(before: Mapping[str, object], after: Mapping[str, object]) -> bool:
    """Whether the ticket of a work order shows a change between two of its items."""
    return _bare(before) != _bare(after)


def _name(target: IssuesTarget, links: Sequence[TicketLinkRow], system: TicketSystem) -> str:
    """The target's name, with the number of a ticket made there (None: none yet)."""
    number = next(
        (r.number for r in links if r.target == target.target and r.state == "made" and r.number),
        None,
    )
    return system.place_name(target.place, number)


def _handle(row: TicketLinkRow) -> TicketHandle:
    assert row.external_id and row.number and row.url  # a made row has them
    return TicketHandle(row.tracker_host, row.target, row.external_id, row.number, row.url)


def _one_line(error: Exception) -> str:
    text = str(error) if isinstance(error, TrackerError) else f"{type(error).__name__}: {error}"
    return (text.splitlines() or [""])[0][:200]


#: The tracker of a stored row (one adapter for each target in a run).
type _Trackers = Callable[[TicketLinkRow], IssueTracker]


@dataclass(frozen=True)
class QueueOrder:
    entry: Entry
    plan_id: UUID
    target: IssuesTarget | str  # or the skip reason


@dataclass(frozen=True)
class QueueRead:
    """The queue, its wave entries with their ticket targets, the ticket links, and where the
    design is built: the TDD's placement and its system with all repos (None: no such system).
    `components`: each integration work order -> the components of its scenarios, from the
    ratified integration plan."""

    queue: QueueView
    orders: list[QueueOrder]  # the wave entries, in queue order
    links: list[TicketLinkRow]
    place: Placement
    found: tuple[SystemRow, Sequence[RepoRow]] | None
    components: Mapping[str, Sequence[str]] = field(default_factory=dict)


class TicketService:
    def __init__(
        self,
        store: TicketStore,
        documents: TicketDocuments,
        queue: WorkQueueService,
        systems: SystemsService,
        trackers: Mapping[str, TrackerSettings],
        tracker_for: Callable[[IssuesTarget], IssueTracker],
        portal_origin: str,
    ) -> None:
        self._store = store
        self._documents = documents
        self._queue = queue
        self._systems = systems
        self._trackers = trackers
        self._tracker_for = tracker_for
        self._origin = portal_origin.rstrip("/")
        self._running: set[UUID] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def tickets_view(self, tdd_id: UUID) -> TicketsView | None:
        """The ticket of each wave work order, the skipped ones, and whether a press is on;
        None before the queue is built. Raises `ValueError` ("not a TDD")."""
        read = await self.read(tdd_id)
        if read is None:
            return None
        rows = {(r.plan_id, r.work_order, r.target): r for r in read.links}
        tickets, skipped = [], []
        for order in read.orders:
            wo, entry = order.entry.ref[1], order.entry
            if isinstance(order.target, str):
                skipped.append(
                    SkippedOrder(order.plan_id, entry.ref[0], wo, entry.title, order.target)
                )
                continue
            row = rows.get((order.plan_id, wo, order.target.target))
            old = next(
                (
                    r.url
                    for r in read.links
                    if (r.plan_id, r.work_order) == (order.plan_id, wo) and r.left_open
                ),
                None,
            )
            system = self._trackers[order.target.host].system
            number = row.number if row else None
            tickets.append(
                WaveTicket(
                    plan_id=order.plan_id,
                    component=entry.ref[0],
                    work_order=wo,
                    title=entry.title,
                    target=_name(order.target, read.links, system),
                    state=row.state if row else None,
                    number=number,
                    url=row.url if row else None,
                    error=row.error if row else None,
                    left_open=old is not None,
                    old_url=old,
                    ticket_name=system.ticket_name(order.target.place, number) if number else None,
                )
            )
        counts: dict[str, int] = {}
        for ticket in tickets:
            if ticket.state != "made":
                counts[ticket.target] = counts.get(ticket.target, 0) + 1
        running = tdd_id in self._running
        reasons = ((read.queue.notices, OUT_OF_DATE), (running, RUNNING), (not tickets, NOTHING))
        off = next((text for when, text in reasons if when), None)
        return TicketsView(
            tuple(tickets),
            tuple(skipped),
            tuple(TargetCount(name, n) for name, n in counts.items()),
            running,
            off,
        )

    def check_rebuild(self, tdd_id: UUID) -> None:
        """`TicketsRefused` while a run of `tdd_id` goes: a rebuild waits for it."""
        if tdd_id in self._running:
            raise TicketsRefused(REBUILD_IN_RUN)

    async def start(self, tdd_id: UUID) -> None:
        """Start a run in the background. `TicketsRefused` with the reason when it is off;
        `ValueError` when no work order can get a ticket (nothing to make: a 400)."""
        view = await self.tickets_view(tdd_id)
        if view is None:
            raise TicketsRefused(NO_QUEUE)
        if view.off_reason == NOTHING:
            raise ValueError(NOTHING)
        if view.off_reason is not None:
            raise TicketsRefused(view.off_reason)
        if not await self._store.start_ticket_run(tdd_id):
            raise TicketsRefused(RUNNING)
        self._running.add(tdd_id)
        task = asyncio.create_task(self._run(tdd_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def read_status(self, row: TicketLinkRow) -> TicketStatus:
        """The status of the made ticket `row` in its tracker; "done" is stored. Raises what the
        tracker raises, and `KeyError` when no tracker has its host now."""
        status = await self._tracker_for(self._target_of(row.target)).read_status(_handle(row))
        if status == "done":
            await self._store.ticket_done(row.dedupe_key)
        return status

    async def note_pr(self, row: TicketLinkRow, url: str) -> None:
        """Comment the PR on the made ticket `row`, then start it. Raises what the tracker
        raises, and `KeyError` when no tracker has its host now."""
        tracker, handle = self._tracker_for(self._target_of(row.target)), _handle(row)
        await tracker.comment(handle, f"PR: {url}")
        await tracker.start(handle)

    async def pr_merged(self, row: TicketLinkRow, url: str) -> None:
        """Complete the made ticket `row` with `Merged in <url>`; a ticket that is done already
        is left alone. Raises what the tracker raises, and `KeyError` as `note_pr` does."""
        tracker, handle = self._tracker_for(self._target_of(row.target)), _handle(row)
        if await tracker.read_status(handle) != "done":
            await tracker.complete(handle, f"Merged in {url}")

    async def pr_closed(self, row: TicketLinkRow, url: str, reason: str | None) -> None:
        """Comment on the made ticket `row` that the PR closed with no merge; the state stays."""
        why = f" Reason: {reason.rstrip('.')}." if reason else ""
        text = (
            f"The PR was closed without a merge: {url}.{why}"
            " Close this ticket when the work is merged in another PR."
        )
        await self._tracker_for(self._target_of(row.target)).comment(_handle(row), text)

    def problem_target(self, read: QueueRead | None, repo: RepoRow) -> IssuesTarget | str:
        """Where the ticket of a problem in `repo` goes, or why it can get none. `read`: the queue of
        the TDD, for its system."""
        system = read.found[0] if read is not None and read.found is not None else None
        return repo_target(repo, system, self._trackers)

    async def ticket_for(
        self, target: IssuesTarget, key: str, ref: WorkOrderRef, body: TicketBody
    ) -> TicketHandle:
        """The ticket with `key` at `target`, made when there is none: also after a lost reply there
        is only one. The caller stored the key before. Raises `TrackerError` for each error."""
        try:
            to = self._tracker_for(target)
            return await to.find(key) or await to.create(ref, body, dedupe_key=key)
        except Exception as error:
            raise TrackerError(_one_line(error)) from error

    async def changed_since(self, plan_id: UUID, work_order: str, revision_id: UUID) -> int | None:
        """The `seq` of the plan's latest ratified revision when the work order's own item
        differs from its item in `revision_id`; None when it does not, when the item is gone,
        or when no ratified revision is newer."""
        latest = await self._documents.ratified_revision(plan_id)
        if latest is None or latest.id == revision_id:
            return None
        before = _item(await self._documents.stored_revision(revision_id), work_order)
        after = _item(StoredContent.model_validate(latest.content), work_order)
        return latest.seq if after and _differs(before, after) else None

    async def wait_idle(self) -> None:
        """Wait until every run this instance started has ended (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await asyncio.sleep(0)  # let the discard callbacks run

    async def clear_left(self) -> None:
        """Remove the guards of the ticket runs that the last process left. For the start of
        Meridian only."""
        await self._store.clear_ticket_runs()

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
        await self.wait_idle()

    # -- inside

    async def read(self, tdd_id: UUID) -> QueueRead | None:
        """The queue with the target of each wave work order, the ticket links and the
        placement; None before the queue is built (the development service reads it too)."""
        queue = await self._queue.view(tdd_id)
        if queue is None:
            return None
        design = await self._documents.ratified_design(tdd_id)
        place = (
            Placement(None, None, [], False)
            if design is None
            else await self._systems.with_repos(design.place, design.ratification_id)
        )
        found = await self._systems.system_named(place.system) if place.system else None
        orders = [
            QueueOrder(
                entry,
                queue.plan_ids[entry.ref[0]],
                ticket_target(entry.ref[0], place, found, self._trackers),
            )
            for entry in queue.entries
            if entry.wave is not None
        ]
        links = await self._store.ticket_links(tdd_id)
        components = await self._order_components(queue.plan_ids.get(INTEGRATION))
        return QueueRead(queue, orders, links, place, found, components)

    async def _order_components(self, plan_id: UUID | None) -> dict[str, tuple[str, ...]]:
        ratified = None if plan_id is None else await self._documents.ratified_revision(plan_id)
        if ratified is None:
            return {}
        content = StoredContent.model_validate(ratified.content)
        declaration = load_declaration(ratified.declaration_version)
        return order_components(declaration, content.structured)

    async def _run(self, tdd_id: UUID) -> None:
        try:
            await self._make(tdd_id)
        except Exception:  # a store error: the run ends, the next press goes on
            logger.exception("the ticket run of %s failed", tdd_id)
        finally:
            self._running.discard(tdd_id)
            await self._store.end_ticket_run(tdd_id)

    async def _make(self, tdd_id: UUID) -> None:
        read = await self.read(tdd_id)
        if read is None or read.queue.notices:
            return  # rebuilt or changed since the press
        queue = read.queue
        # a queued plan's latest revision: the one the queue was built from
        plans: dict[UUID, RevisionRow] = {}
        for plan_id in dict.fromkeys(queue.plan_ids.values()):
            latest = (await self._documents.document_view(plan_id)).latest_revision
            assert latest is not None  # a queued plan is ratified
            plans[plan_id] = latest
        trackers: dict[str, IssueTracker] = {}

        def tracker(row: TicketLinkRow) -> IssueTracker:
            if row.target not in trackers:
                trackers[row.target] = self._tracker_for(self._target_of(row.target))
            return trackers[row.target]

        # 2. the tickets
        made: dict[tuple[UUID, str], TicketLinkRow] = {}
        for order in read.orders:
            if isinstance(order.target, str):
                continue
            wo, revision = order.entry.ref[1], plans[order.plan_id]
            row = await self._store.begin_ticket(
                tdd_id, order.plan_id, wo, order.target.target, order.target.host
            )
            if row.state != "made":
                try:
                    to = tracker(row)
                    body = self._body(order, revision, row.dedupe_key, made, queue)
                    ref = WorkOrderRef(str(tdd_id), str(order.plan_id), wo)
                    handle = await to.find(row.dedupe_key)
                    # a done ticket is the old one of a work order that moved back: a new one
                    if handle is not None and await to.read_status(handle) == "done":
                        handle = None
                    handle = handle or await to.create(ref, body, dedupe_key=row.dedupe_key)
                except Exception as error:  # noqa: BLE001 - this work order only
                    await self._store.ticket_failed(row.dedupe_key, _one_line(error))
                    continue
                await self._store.ticket_made(
                    row.dedupe_key, handle.external_id, handle.number, handle.url, revision.id
                )
                row = replace(
                    row, state="made", external_id=handle.external_id, number=handle.number,
                    url=handle.url, plan_revision_id=revision.id,
                )  # fmt: skip
            made[(order.plan_id, wo)] = row

        # 3. blocked by
        for order in read.orders:
            ticket = made.get((order.plan_id, order.entry.ref[1]))
            if ticket is None:
                continue
            for component, need in order.entry.needs:  # a wave entry's needs are queued
                blocker = made.get((queue.plan_ids[component], need))
                if blocker is None or blocker.dedupe_key in ticket.blocked_by_done:
                    continue  # no ticket yet: linked on a later press
                await self._guard(ticket, self._block(tracker, ticket, blocker))

        # 4. moved
        for old in read.links:
            new = made.get((old.plan_id, old.work_order))
            if old.state == "made" and new is not None and new.target != old.target:
                await self._guard(old, self._move(tracker, old, new))

        # 5. removed and changed: a plan that is not queued now (back in draft) is neither
        in_queue = {(queue.plan_ids[e.ref[0]], e.ref[1]) for e in queue.entries}
        for link in await self._store.ticket_links(tdd_id):
            now = plans.get(link.plan_id)
            if link.state != "made" or now is None:
                continue
            if (link.plan_id, link.work_order) not in in_queue:
                if link.removed_noted_at is None:
                    await self._guard(link, self._removed(tracker, link))
            elif link.plan_revision_id != now.id:
                await self._guard(link, self._changed(tracker, link, now))

    async def _guard(self, row: TicketLinkRow, step: Awaitable[None]) -> None:
        """Run one step of one ticket; an error is logged and the next press tries again."""
        try:
            await step
        except Exception:
            logger.warning("ticket %s: a step failed", row.dedupe_key, exc_info=True)

    async def _block(self, tracker: _Trackers, row: TicketLinkRow, blocker: TicketLinkRow) -> None:
        to, linked = tracker(row), False
        if blocker.tracker_host == row.tracker_host:
            try:
                linked = await to.block(_handle(row), _handle(blocker))
            except TrackerError:  # e.g. GitHub refuses a link across repos: the text link
                linked = False
        if not linked:
            await to.comment(_handle(row), f"Blocked by {blocker.url}")
        await self._store.ticket_blocked(row.dedupe_key, blocker.dedupe_key)

    async def _move(self, tracker: _Trackers, old: TicketLinkRow, new: TicketLinkRow) -> None:
        to, handle, text = tracker(old), _handle(old), f"This work order moved to {new.url}."
        status = await to.read_status(handle)
        if status == "not_started":
            await to.close(handle, text)
        elif status == "started":
            await to.comment(
                handle,
                f"{text} Work has started here, so this ticket stays open: close it when the"
                " work moves.",
            )
        else:
            await to.comment(handle, text)
        await self._store.ticket_moved(old.dedupe_key, status == "started")

    async def _removed(self, tracker: _Trackers, row: TicketLinkRow) -> None:
        today = date.today().isoformat()
        await tracker(row).comment(
            _handle(row), f"This work order left the plan on {today}. See Meridian."
        )
        await self._store.ticket_removed_noted(row.dedupe_key)

    async def _changed(self, tracker: _Trackers, row: TicketLinkRow, now: RevisionRow) -> None:
        """A comment only when the work order's own item changed (ruling R4); the new revision
        is stored either way, so a later press does not compare again."""
        assert row.plan_revision_id is not None  # a made row has it
        before = _item(await self._documents.stored_revision(row.plan_revision_id), row.work_order)
        after = _item(StoredContent.model_validate(now.content), row.work_order)
        if _differs(before, after):
            await tracker(row).comment(
                _handle(row), f"The work order changed (plan revision {now.seq}). See Meridian."
            )
        await self._store.ticket_revision(row.dedupe_key, now.id)

    def _body(
        self,
        order: QueueOrder,
        revision: RevisionRow,
        key: str,
        made: Mapping[tuple[UUID, str], TicketLinkRow],
        queue: QueueView,
    ) -> TicketBody:
        wo = order.entry.ref[1]
        item = _item(StoredContent.model_validate(revision.content), wo)
        needs = []
        for component, need in order.entry.needs:
            blocker = made.get((queue.plan_ids[component], need))
            needs.append(f"{need} ({blocker.url})" if blocker else need)
        link = f"{self._origin}/documents/{order.plan_id}#{wo}"
        return TicketBody(order.entry.title, ticket_markdown(item, needs, link, key))

    def _target_of(self, target: str) -> IssuesTarget:
        """The target of a stored row (`<host>/<place>`). `KeyError` when no tracker has the
        host now."""
        host, place = target.split("/", 1)
        if host not in self._trackers:
            raise KeyError(host)
        return IssuesTarget(host, place)
