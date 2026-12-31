"""The work orders of a TDD's whole queue with their state, for a reader outside development
(docs/superpowers/specs/2026-12-28-projects-dashboard-design.md, section 4). Pure: the service
reads the rows and gives the tags."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from meridian.application.authoring.queue import QueueView
from meridian.application.development.ports import ACTIVE, DevRunRow, StartState
from meridian.application.development.readiness import (
    Order,
    complete,
    component_repo,
    integration_repo,
)
from meridian.application.development.startcheck import RepoStart
from meridian.application.docmodel.queue import INTEGRATION, Entry, waiting_text
from meridian.application.ports import RepoRow, TicketLinkRow
from meridian.application.systems.service import Tag
from meridian.application.tickets.service import QueueRead


@dataclass(frozen=True)
class StartButton:
    """ "Start wave N": `wave` is the lowest wave that holds (None: no wave does)."""

    wave: int | None
    on: bool
    why: str | None


@dataclass(frozen=True)
class OrderStanding:
    """`wave` None: it waits, and is in no wave; `active`: an agent works on it now. `moving`:
    its run goes on without the owner (an agent, CI, or a wait for a free slot); `unstarted`:
    it has no run; `closed`: its PR was closed without a merge; `waits`: that of `Order`."""

    plan_id: UUID
    component: str
    work_order: str
    title: str
    wave: int | None
    repo: str | None
    tag: Tag
    complete: bool
    active: bool
    moving: bool = False
    unstarted: bool = False
    closed: bool = False
    waits: str | None = None


@dataclass(frozen=True)
class StartView:
    """The last start check of a repo. `due`: Meridian makes a new one, and `check_id`, `output` and
    `ended_at` are empty. `text`: the line of the Plans page."""

    repo_id: UUID
    repo: str
    state: Literal["due"] | StartState
    text: str
    check_id: UUID | None
    output: str
    ended_at: datetime | None
    branch: str


@dataclass(frozen=True)
class Standing:
    orders: tuple[OrderStanding, ...]  # every entry of the queue
    out_of_date: bool
    paused: bool
    start: StartButton
    #: Empty in the middle of a wave: there a check changes nothing for the project.
    starts: tuple[StartView, ...] = ()


def start_view(start: RepoStart) -> StartView:
    repo, check = start.repo, start.check
    going = check is not None and check.state in ("waiting", "running")
    if check is None or (start.due and not going):
        text = f"Meridian starts {repo.name} on {repo.branch}"
        return StartView(repo.id, repo.name, "due", text, None, "", None, repo.branch)
    place = repo.branch + (f" ({check.sha[:7]})" if check.sha else "")
    if check.state == "passed":
        text = f"{repo.name} starts on {place}"
    elif check.state == "red":
        text = f"{repo.name} does not start on {place}: {check.reason}"
    elif check.state == "skipped":
        text = f"{repo.name}: continued without the start check"
    else:  # also `interrupted` in the middle of a wave: it runs again after the wave
        text = f"Meridian starts {repo.name} on {repo.branch}"
    return StartView(
        repo.id, repo.name, check.state, text, check.id, check.output, check.ended_at, repo.branch
    )


def order_standing(order: Order, tag: Tag) -> OrderStanding:
    return OrderStanding(
        plan_id=order.plan_id,
        component=order.component,
        work_order=order.work_order,
        title=order.title,
        wave=order.wave,
        repo=order.repo.name if isinstance(order.repo, RepoRow) else None,
        tag=tag,
        complete=complete(order),
        active=order.run is not None and order.run.state in ACTIVE,
        moving=order.run is not None and (order.run.state == "waiting" or tag.kind == "work"),
        unstarted=order.run is None,
        closed=order.run is not None and order.run.state == "closed",
        waits=order.waits,
    )


def queue_orders(
    read: QueueRead, runs: Sequence[DevRunRow], done: Callable[[TicketLinkRow | None], bool]
) -> list[Order]:
    """Each entry of the queue, also one in no wave, with its newest run. `runs`: oldest first;
    `done`: whether a ticket is known as done."""
    newest = {(r.plan_id, r.work_order): r for r in runs}
    targets = {(o.plan_id, o.entry.ref[1]): o.target for o in read.orders}
    repos = read.found[1] if read.found else ()
    orders = []
    for entry in read.queue.entries:
        component, wo = entry.ref
        key = (read.queue.plan_ids[component], wo)
        link = made_ticket(read, *key)
        orders.append(
            Order(
                plan_id=key[0], component=component, work_order=wo, title=entry.title,
                wave=entry.wave, tier=entry.tier,
                repo=integration_repo(read.components.get(wo, ()), read.place, repos)
                if component == INTEGRATION
                else component_repo(component, read.place, repos),
                needs_ticket=link is None and not isinstance(targets.get(key, ""), str),
                done=done(link), run=newest.get(key),
                waits=_cause(entry, read.queue),
            )
        )  # fmt: skip
    return orders


def _cause(entry: Entry, queue: QueueView) -> str | None:
    """Why `entry` is in no wave: its own reason, or that of the waiting work order that it needs,
    through others too."""
    by_ref = {"/".join(e.ref): e for e in queue.entries}
    root = entry
    while root.waiting is not None and root.waiting.kind == "waits-on":
        root = by_ref[root.waiting.subject]
    if root.waiting is None:
        return None
    text = waiting_text(root.waiting, queue.names, queue.status)
    return text if root is entry else f"it needs {root.ref[1]}, which waits: {text}"


def made_ticket(read: QueueRead, plan_id: UUID, work_order: str) -> TicketLinkRow | None:
    """The made ticket of the work order at its present target, or None (no ticket target);
    the newest made one when the work order is in no wave of the queue now."""
    key = (plan_id, work_order)
    made = [r for r in read.links if (r.plan_id, r.work_order, r.state) == (*key, "made")]
    for item in read.orders:
        if (item.plan_id, item.entry.ref[1]) == key:
            target = None if isinstance(item.target, str) else item.target.target
            return next((r for r in made if r.target == target), None)
    return max(made, key=lambda r: r.made_at.timestamp() if r.made_at else 0.0, default=None)
