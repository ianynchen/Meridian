"""The work orders of a whole queue with their state (pure)."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from test_development_readiness import API, run

from meridian.application.authoring import QueueView
from meridian.application.development.ports import DevRunRow
from meridian.application.development.standing import OrderStanding, order_standing, queue_orders
from meridian.application.docmodel.placement import Component, Placement
from meridian.application.docmodel.queue import INTEGRATION, Entry, Waiting
from meridian.application.ports import SystemRow, TicketLinkRow
from meridian.application.systems.service import Tag
from meridian.application.tickets.service import QueueOrder, QueueRead
from meridian.application.trackers import IssuesTarget

NOW = datetime.now(UTC)
C1, C2 = "COMP-1", "COMP-2"
PLANS = {C1: uuid4(), C2: uuid4(), INTEGRATION: uuid4()}
TARGET = IssuesTarget("github.com", "acme/api")


def entry(component: str, wo: str, wave: int | None) -> Entry:
    return Entry(
        ref=(component, wo), title=wo, wave=wave, rank=0, order=0, moved=False,
        waiting=None if wave else Waiting("no-plan", C2), needs=(), modules=(), tier=None,
    )  # fmt: skip


def link(plan_id: UUID, wo: str, target: str = TARGET.target, **fields: object) -> TicketLinkRow:
    row = TicketLinkRow(
        tdd_id=uuid4(), plan_id=plan_id, work_order=wo, target=target, dedupe_key=wo,
        tracker_host="github.com", external_id="1", number="#1", url=f"https://{target}/{wo}",
        state="made", error=None, plan_revision_id=None, made_at=NOW, removed_noted_at=None,
        blocked_by_done=[], left_open=False,
    )  # fmt: skip
    return replace(row, **fields)  # type: ignore[arg-type]


def read(*entries: Entry, links: tuple[TicketLinkRow, ...] = ()) -> QueueRead:
    queue = QueueView(uuid4(), NOW, "human:t", entries, PLANS, {}, {}, None, (), ())
    place = Placement("Shop", None, [Component(C1, "Api", None, None, "api", None)], False)
    return QueueRead(
        queue,
        [QueueOrder(e, PLANS[e.ref[0]], TARGET) for e in entries if e.wave is not None],
        list(links), place, (SystemRow(uuid4(), "Shop", None, NOW), [API]),
    )  # fmt: skip


def of(run: DevRunRow, component: str, wo: str) -> DevRunRow:
    return replace(run, plan_id=PLANS[component], component=component, work_order=wo)


def test_each_entry_of_the_queue_is_there() -> None:
    merged = of(run("merged"), C1, "WO-1")
    orders = queue_orders(
        read(
            entry(C1, "WO-1", 1), entry(C1, "WO-2", 2), entry(INTEGRATION, "IWO-1", 3),
            entry(C1, "WO-3", None),
            links=(
                link(PLANS[C1], "WO-2"),
                link(PLANS[C1], "WO-1", "github.com/acme/old"),
                link(PLANS[C1], "WO-3", "github.com/acme/old"),
            ),
        ),
        [merged],
        lambda ticket: ticket is not None and ticket.work_order == "WO-3",
    )  # fmt: skip
    assert [(o.work_order, o.wave, o.needs_ticket, o.done) for o in orders] == [
        ("WO-1", 1, True, False),  # its ticket is at another target
        ("WO-2", 2, False, False),
        ("IWO-1", 3, True, False),
        ("WO-3", None, False, True),  # a queue built again keeps what is done
    ]
    assert [o.run for o in orders] == [merged, None, None, None]
    assert [o.repo for o in orders] == [API] * 4


@pytest.mark.parametrize(
    ("waiting", "words"),
    [
        (
            Waiting("wait-not-queued", "WO-9", C1),
            (
                "it waits for WO-9 of the Api, which is not in the queue"
                " (the plan has no such work order now)"
            ),
        ),
        (Waiting("gap", "no flow builds CON-1.refund", C1), "no flow builds CON-1.refund in Api"),
        (
            Waiting("wait-not-queued", "WO-9", "COMP-8"),
            (
                "it waits for WO-9 of the COMP-8, which is not in the queue"
                " (the TDD has no such component now)"
            ),
        ),
        (None, None),
    ],
)
def test_the_cause_of_an_order_in_no_wave(waiting: Waiting | None, words: str | None) -> None:
    given = read(replace(entry(INTEGRATION, "IWO-1", None), waiting=waiting))
    queue = replace(given.queue, names={C1: "Api"}, status={C1: "queued"})
    [order] = queue_orders(replace(given, queue=queue), [], lambda _: False)
    assert order_standing(order, Tag("none", "x")).waits == words


def test_an_order_that_needs_a_waiting_one_has_the_cause_of_that_one() -> None:
    """Also when that one was merged before its plan got the gap (MERIDIAN-297)."""

    def waits(component: str, wo: str, waiting: Waiting) -> Entry:
        return replace(entry(component, wo, None), waiting=waiting)

    given = read(
        waits(C1, "WO-1", Waiting("gap", "no flow builds CON-1.refund", C1)),
        waits(C1, "WO-2", Waiting("waits-on", f"{C1}/WO-1")),
        waits(INTEGRATION, "IWO-1", Waiting("waits-on", f"{C1}/WO-2")),
    )
    queue = replace(given.queue, names={C1: "Api"}, status={C1: "queued"})
    merged = of(run("merged"), C1, "WO-1")
    orders = queue_orders(replace(given, queue=queue), [merged], lambda _: False)
    cause = "no flow builds CON-1.refund in Api"
    assert [o.waits for o in orders] == [cause, *[f"it needs WO-1, which waits: {cause}"] * 2]


@pytest.mark.parametrize("members", [True, False])
def test_an_integration_order_of_two_repos_has_no_repo(members: bool) -> None:
    """The second repo comes from a module of the system, or from a component of the TDD."""
    web = replace(API, id=uuid4(), name="web")
    given = read(entry(INTEGRATION, "IWO-1", 1))
    system = SystemRow(uuid4(), "Shop", None, NOW)
    given = replace(given, found=(system, [API, web]))
    if members:
        given = replace(given, system_repos=[web])
    else:
        other = Component(C2, "Web", None, None, "web", None)
        given = replace(
            given, place=replace(given.place, components=[*given.place.components, other])
        )
    [order] = queue_orders(given, [], lambda _: False)
    assert order.repo == "the system has more than one repo"


def test_a_repo_of_another_system_does_not_count() -> None:
    web = replace(API, id=uuid4(), name="web")
    given = read(entry(INTEGRATION, "IWO-1", 1))
    given = replace(given, found=(SystemRow(uuid4(), "Shop", None, NOW), [API, web]))
    [order] = queue_orders(replace(given, system_repos=[API]), [], lambda _: False)
    assert order.repo == API


def test_the_standing_of_an_order() -> None:
    [order] = queue_orders(read(entry(C1, "WO-1", 1)), [], lambda _: False)
    work = Tag("work", "review")
    assert order_standing(order, work) == OrderStanding(
        PLANS[C1], C1, "WO-1", "WO-1", 1, "api", work, complete=False, active=False, unstarted=True
    )
    in_review = order_standing(replace(order, run=run("review")), work)
    assert (in_review.complete, in_review.active) == (False, True)
    waits = order_standing(replace(order, run=run("pr_open")), work)
    assert (waits.complete, waits.active) == (False, False)
    assert order_standing(replace(order, run=run("merged")), work).complete
    assert order_standing(replace(order, done=True), work).complete
    assert order_standing(replace(order, repo="Api names no repo"), work).repo is None


@pytest.mark.parametrize(
    ("state", "kind", "moving"),
    [
        (None, "none", False),
        ("waiting", "none", True),
        ("coded", "work", True),
        ("pr_open", "work", True),  # CI runs
        ("pr_open", "you", False),
        ("closed", "none", False),
    ],
)
def test_an_order_that_goes_on_without_the_owner(
    state: str | None, kind: str, moving: bool
) -> None:
    [order] = queue_orders(read(entry(C1, "WO-1", 1)), [], lambda _: False)
    given = replace(order, run=None if state is None else run(state))
    got = order_standing(given, Tag(kind, "x"))  # type: ignore[arg-type]
    assert (got.moving, got.unstarted, got.closed) == (moving, state is None, state == "closed")
