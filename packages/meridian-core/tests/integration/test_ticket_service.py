"""The ticket run through the real service, store and Systems service, with fake trackers
(docs/superpowers/specs/2026-12-07-tickets-design.md, Part 2: "Where each ticket goes", "The
ticket", "The run", "The queue must be current")."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_frd import accept_all, latest
from test_integration_plan_checks import IWO, W1B, Integration, design, reviewed_all  # noqa: F401
from test_low_level_state import C1, C2, C3, edit, service  # noqa: F401
from test_tdd_ratify import ratify
from test_work_queue_service import W1, W2, W3, a_plan, three

from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.docmodel.placement import Component, Placement
from meridian.application.identity import agent, operator
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import RepoRow, SystemRow, TicketLinkRow
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.ports import (
    KEY_LINE,
    BackLinks,
    TicketBody,
    TicketHandle,
    TicketStatus,
    TrackerError,
    WorkOrderRef,
)
from meridian.application.tickets.service import (
    TargetCount,
    TicketService,
    TicketsRefused,
    TicketsView,
    ticket_markdown,
    ticket_target,
)
from meridian.application.trackers import IssuesTarget, TrackerSettings

ORIGIN = "https://meridian.test"
PROJECT = "0b6f3c2a-5d1e-4f7a-9c3b-2e8d1a4f6b90"
PLANE = f"https://app.plane.so/acme/projects/{PROJECT}/issues"
TRACKERS = {
    "github.com": TrackerSettings(
        "github.com", TICKET_SYSTEMS["github"], "https://api.github.com", "t"
    ),
    "app.plane.so": TrackerSettings(
        "app.plane.so", TICKET_SYSTEMS["plane"], "https://api.plane.so", "t"
    ),
}
OUT_OF_DATE = "The queue is out of date: rebuild it first"
RUNNING = "Tickets are being made"


class Hub:
    """The fake trackers (the tracker factory): the tickets made, the calls, and what fails."""

    def __init__(self) -> None:
        self.tickets: dict[str, tuple[TicketHandle, TicketBody]] = {}
        self.calls: list[tuple[str, str, str]] = []
        self.refuse: set[str] = set()  # hosts that refuse the token
        self.lose: set[str] = set()  # work orders whose create reply is lost once
        self.native: bool | TrackerError = True  # what `block` gives
        self.status: dict[str, TicketStatus] = {}  # by url; else not started
        self.gate: asyncio.Event | None = None  # `create` waits for it

    def __call__(self, target: IssuesTarget) -> "FakeTracker":
        return FakeTracker(self, target)

    def of(self, kind: str) -> list[tuple[str, str, str]]:
        return [call for call in self.calls if call[0] == kind]


class FakeTracker:
    def __init__(self, hub: Hub, target: IssuesTarget) -> None:
        self._hub, self._target = hub, target
        self._kind = TRACKERS[target.host].system.kind

    def _check(self) -> None:
        if self._target.host in self._hub.refuse:
            name = "GitHub" if self._kind == "github" else "Plane"
            raise TrackerError(f"{name} refused the token (401)")

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        self._check()
        if self._hub.gate is not None:
            await self._hub.gate.wait()
        n = len(self._hub.tickets) + 1
        target = self._target.target
        number = f"BILL-{n}" if self._kind == "plane" else f"#{n}"
        handle = TicketHandle(self._target.host, target, f"id-{n}", number, f"https://{target}/{n}")
        self._hub.tickets[dedupe_key] = (handle, body)
        self._hub.calls.append(("create", wo.work_order, target))
        if wo.work_order in self._hub.lose:
            self._hub.lose.discard(wo.work_order)
            raise TrackerError("GitHub did not answer in time")
        return handle

    async def find(self, dedupe_key: str) -> TicketHandle | None:
        self._check()
        found = self._hub.tickets.get(dedupe_key)
        return None if found is None else found[0]

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        self._check()
        self._hub.calls.append(("block", ticket.url, blocked_by.url))
        if isinstance(self._hub.native, TrackerError):
            raise self._hub.native
        return self._hub.native

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        raise NotImplementedError

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        self._check()
        return self._hub.status.get(handle.url, "not_started")

    async def comment(self, handle: TicketHandle, text: str) -> None:
        self._check()
        self._hub.calls.append(("comment", handle.url, text))

    async def start(self, handle: TicketHandle) -> None:
        self._check()
        self._hub.calls.append(("start", handle.url, ""))

    async def close(self, handle: TicketHandle, text: str) -> None:
        self._check()
        self._hub.calls.append(("close", handle.url, text))
        self._hub.status[handle.url] = "done"

    async def complete(self, handle: TicketHandle, text: str) -> None:
        self._check()
        self._hub.calls.append(("complete", handle.url, text))
        self._hub.status[handle.url] = "done"


@pytest.fixture
async def systems(meridian_store: MeridianStore, tmp_path: Path) -> AsyncIterator[SystemsService]:
    made = SystemsService(meridian_store, None, tmp_path / "scratch", 60, TRACKERS)
    yield made
    await made.aclose()


@pytest.fixture
def hub() -> Hub:
    return Hub()


@pytest.fixture
async def tickets(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    systems: SystemsService,
    hub: Hub,
) -> AsyncIterator[TicketService]:
    made = TicketService(meridian_store, service, queue, systems, TRACKERS, hub, ORIGIN)
    yield made
    await made.aclose()


@pytest.fixture
async def shop(systems: SystemsService) -> UUID:
    """Shop: its issues in Plane; api and web in GitHub; store has no issues link."""
    shop = await systems.create_system("Shop", PLANE)
    for name, issues in (("api", True), ("store", False), ("web", True)):
        await systems.add_repo(
            f"git@github.com:acme/{name}.git", "main",
            f"https://github.com/acme/{name}/issues" if issues else None,
        )  # fmt: skip
    return shop.id


@pytest.fixture
async def queued(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,  # noqa: F811
    shop: UUID,
    systems: SystemsService,
) -> Integration:
    """`design` with the integration plan ratified, the entries in Systems made (state B) and
    the queue built: W1, W1B and W3 in wave 1 (GitHub), W2 in wave 2 and IWO in wave 3 (Plane)."""
    await reviewed_all(service, design.plan)
    await ratify(service, meridian_store, design.plan)
    assert (await PlacementStep(service, systems).try_now(design.tdd)).state == "done"
    await queue.build(design.tdd, operator())
    return design


async def press(tickets: TicketService, tdd_id: UUID) -> TicketsView:
    await tickets.start(tdd_id)
    await tickets.wait_idle()
    view = await tickets.tickets_view(tdd_id)
    assert view is not None
    return view


def urls(view: TicketsView) -> dict[str, str | None]:
    return {t.work_order: t.url for t in view.tickets}


async def drop(service: AuthoringService, store: MeridianStore, plan_id: UUID, wo: str) -> None:  # noqa: F811
    """Delete work order `wo` from the plan and ratify the plan again."""
    item = next(
        i for i in (await latest(store, plan_id)).structured["work-orders"] if i["id"] == wo
    )
    base = await store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    change = {"section": "work-orders", "action": "delete", "block_id": item["block_id"]}
    await service.submit_suggestions(
        plan_id, [("Not needed.", [change])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan_id)
    await ratify(service, store, plan_id)


# -- where each ticket goes


def test_each_skip_reason() -> None:
    system = SystemRow(uuid4(), "Shop", None, datetime.now(UTC))
    repos = [
        RepoRow(uuid4(), "api", "git@github.com:acme/api.git", "main", None),
        RepoRow(uuid4(), "web", "git@x:web.git", "main", "https://gitlab.com/a/web"),
    ]

    def target(
        component: str = C1,
        system_name: str | None = "Shop",
        repo: str | None = "api",
        repo_op: str | None = None,
        issues: str | None = None,
    ) -> IssuesTarget | str:
        place = Placement(
            system_name, None, [Component(C1, "Api", None, None, repo, repo_op)], False
        )
        found = (SystemRow(system.id, "Shop", issues, system.created_at), repos)
        return ticket_target(component, place, found, TRACKERS)

    assert target(system_name=None) == "the TDD names no system"
    assert target(repo=None) == "Api names no repo"
    assert (
        target(repo="stock", repo_op="new") == "the repo stock of Api is new and not yet in Systems"
    )
    assert target() == "no issues link for api"
    assert target(component="integration") == "no issues link for Shop"
    assert target(repo="web") == "no tracker for gitlab.com in meridian.toml"
    plane = IssuesTarget("app.plane.so", f"acme/{PROJECT}")
    assert target(issues=PLANE) == plane  # the system's link when the repo has none
    assert target(component="integration", issues=PLANE) == plane
    # a new repo that is in the system now is used
    assert (
        target(repo="web", repo_op="new", issues=PLANE)
        == "no tracker for gitlab.com in meridian.toml"
    )


def test_a_changed_kind_gives_the_link_text_of_the_new_system() -> None:
    system = SystemRow(uuid4(), "Shop", "https://github.com/acme/api/issues", datetime.now(UTC))
    now = {"github.com": replace(TRACKERS["github.com"], system=TICKET_SYSTEMS["plane"])}
    place = Placement("Shop", None, [Component(C1, "Api", None, None, "api", None)], False)
    assert ticket_target("integration", place, (system, []), now) == (
        "A Plane issues link looks like https://github.com/<workspace>/projects/<id>/issues"
    )


async def test_a_ticket_whose_host_has_no_tracker_is_a_key_error(
    queue: WorkQueueService,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    systems: SystemsService,
    hub: Hub,
) -> None:
    tickets = TicketService(meridian_store, service, queue, systems, {}, hub, ORIGIN)
    row = TicketLinkRow(
        tdd_id=uuid4(), plan_id=uuid4(), work_order="WO-1", target="github.com/acme/api",
        dedupe_key="k", tracker_host="github.com", external_id="1", number="#1",
        url="https://github.com/acme/api/issues/1", state="made", error=None,
        plan_revision_id=None, made_at=datetime.now(UTC), removed_noted_at=None,
        blocked_by_done=[], left_open=False,
    )  # fmt: skip
    pr = "https://github.com/acme/api/pull/2"
    for call in (
        lambda: tickets.read_status(row),
        lambda: tickets.note_pr(row, pr),
        lambda: tickets.pr_merged(row, pr),
        lambda: tickets.pr_closed(row, pr, None),
    ):
        with pytest.raises(KeyError, match="github.com"):
            await call()
    assert hub.calls == []


async def test_the_problem_of_a_repo_goes_to_its_link_else_to_that_of_the_system(
    tickets: TicketService, queued: Integration, meridian_store: MeridianStore
) -> None:
    read = await tickets.read(queued.tdd)
    repos = {r.name: r for r in await meridian_store.repos()}
    plane = IssuesTarget("app.plane.so", f"acme/{PROJECT}")
    assert tickets.problem_target(read, repos["api"]) == IssuesTarget("github.com", "acme/api")
    assert tickets.problem_target(read, repos["store"]) == plane
    assert tickets.problem_target(None, repos["store"]) == "no issues link for store"


async def test_each_wave_work_order_has_its_target(
    tickets: TicketService, queued: Integration, systems: SystemsService, shop: UUID
) -> None:
    view = await tickets.tickets_view(queued.tdd)
    assert view is not None
    assert [(t.work_order, t.target, t.state) for t in view.tickets] == [
        (W1, "GitHub acme/api", None),
        (W1B, "GitHub acme/api", None),
        (W3, "GitHub acme/web", None),
        (W2, "Plane acme/0b6f3c2a", None),  # store has no issues link: the system's
        (IWO, "Plane acme/0b6f3c2a", None),  # integration: the system's
    ]
    assert view.counts == (
        TargetCount("GitHub acme/api", 2), TargetCount("GitHub acme/web", 1),
        TargetCount("Plane acme/0b6f3c2a", 2),
    )  # fmt: skip
    assert (view.skipped, view.running, view.off_reason) == ((), False, None)

    await systems.update_system(shop, "Shop", None)
    view = await tickets.tickets_view(queued.tdd)
    assert view is not None
    assert [(s.work_order, s.reason) for s in view.skipped] == [
        (W2, "no issues link for store"),
        (IWO, "no issues link for Shop"),
    ]
    assert [t.work_order for t in view.tickets] == [W1, W1B, W3]


# -- the run


def test_a_body_with_no_goal_starts_with_its_ids() -> None:
    item = {"id": "WO-1", "builds": ["FLOW-1"], "proof": []}
    lines = ticket_markdown(item, [], "https://m/documents/p#WO-1", "k").splitlines()
    assert lines == [
        "Builds: FLOW-1",
        "In Meridian: https://m/documents/p#WO-1",
        "",
        "meridian-key: k",
    ]
    assert lines[-1] == KEY_LINE + "k"  # the line the GitHub adapter's `find` matches


async def test_a_press_makes_one_ticket_for_each_wave_work_order(
    queue: WorkQueueService,
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    view = await press(tickets, queued.tdd)
    assert [(c[1], c[2]) for c in hub.of("create")] == [
        (W1, "github.com/acme/api"), (W1B, "github.com/acme/api"), (W3, "github.com/acme/web"),
        (W2, f"app.plane.so/acme/{PROJECT}"), (IWO, f"app.plane.so/acme/{PROJECT}"),
    ]  # fmt: skip
    assert all(t.state == "made" and t.number for t in view.tickets)
    # a made row names the Plane project by its identifier
    assert {t.target for t in view.tickets if t.work_order in (W2, IWO)} == {"Plane BILL"}
    url = urls(view)

    [w2] = [t for t in view.tickets if t.work_order == W2]
    item = (await latest(meridian_store, w2.plan_id)).structured["work-orders"][0]
    stored = await queue.view(queued.tdd)
    assert stored is not None
    [needs] = [e.needs for e in stored.entries if e.ref == (C2, W2)]
    key = f"{queued.tdd}/{w2.plan_id}/{W2}@app.plane.so/acme/{PROJECT}"
    handle, body = hub.tickets[key]
    assert (handle.url, body.title) == (w2.url, "Serve")
    assert body.markdown.splitlines() == [
        "It serves.",
        "",
        f"Builds: {', '.join(item['builds'])}",
        f"Proof: {', '.join(item['proof'])}",
        f"Depends on: {', '.join(f'{wo} ({url[wo]})' for _, wo in needs)}",
        f"In Meridian: {ORIGIN}/documents/{w2.plan_id}#{W2}",
        "",
        f"meridian-key: {key}",
    ]
    assert {wo for _, wo in needs} == {W1, W1B}

    # IWO needs W2 in the same tracker (native), W1 and W1B in GitHub (text)
    assert hub.of("block") == [("block", url[IWO], url[W2])]
    assert set(hub.of("comment")) == {
        ("comment", url[ticket], f"Blocked by {url[blocker]}")
        for ticket in (W2, IWO)
        for blocker in (W1, W1B)
    }

    hub.calls.clear()
    assert await press(tickets, queued.tdd) == view
    assert hub.calls == []  # nothing new, no link twice


async def test_a_ticket_has_its_name_once_it_has_a_number(
    tickets: TicketService, queued: Integration
) -> None:
    before = await tickets.tickets_view(queued.tdd)
    assert before is not None
    assert {t.ticket_name for t in before.tickets} == {None}
    by = {t.work_order: t for t in (await press(tickets, queued.tdd)).tickets}
    assert by[W1].ticket_name == f"acme/api{by[W1].number}"
    assert by[W2].ticket_name == f"Plane {by[W2].number}"


async def test_a_refused_token_fails_only_that_tracker_s_tickets(
    tickets: TicketService, queued: Integration, hub: Hub
) -> None:
    """Review Focus 3 and 4."""
    hub.refuse.add("github.com")
    view = await press(tickets, queued.tdd)
    refused = ("failed", "GitHub refused the token (401)")
    assert {t.work_order: (t.state, t.error) for t in view.tickets} == {
        W1: refused, W1B: refused, W3: refused, W2: ("made", None), IWO: ("made", None),
    }  # fmt: skip
    url = urls(view)
    # the blockers in GitHub have no ticket: no text link yet
    assert [c for c in hub.calls if c[0] != "create"] == [("block", url[IWO], url[W2])]

    hub.refuse.clear()
    hub.calls.clear()
    view = await press(tickets, queued.tdd)
    url = urls(view)
    assert all(t.state == "made" and t.error is None for t in view.tickets)
    assert [c[1] for c in hub.of("create")] == [W1, W1B, W3]
    assert hub.of("block") == []
    assert set(hub.of("comment")) == {
        ("comment", url[ticket], f"Blocked by {url[blocker]}")
        for ticket in (W2, IWO)
        for blocker in (W1, W1B)
    }


@pytest.mark.parametrize("native", [False, TrackerError("GitHub refused the link (403)")])
async def test_a_link_the_tracker_does_not_make_is_a_text_link(
    tickets: TicketService, queued: Integration, hub: Hub, native: bool | TrackerError
) -> None:
    hub.native = native
    view = await press(tickets, queued.tdd)
    url = urls(view)
    assert ("comment", url[IWO], f"Blocked by {url[W2]}") in hub.calls
    assert all(t.state == "made" for t in view.tickets)
    hub.calls.clear()
    await press(tickets, queued.tdd)
    assert hub.calls == []


async def test_a_lost_reply_is_found_on_the_next_press(
    tickets: TicketService, queued: Integration, hub: Hub
) -> None:
    hub.lose.add(W3)
    view = await press(tickets, queued.tdd)
    [w3] = [t for t in view.tickets if t.work_order == W3]
    assert (w3.state, w3.error) == ("failed", "GitHub did not answer in time")
    view = await press(tickets, queued.tdd)
    [w3] = [t for t in view.tickets if t.work_order == W3]
    assert w3.state == "made" and w3.url == "https://github.com/acme/web/3"
    assert [c[1] for c in hub.of("create")].count(W3) == 1


async def test_a_removed_work_order_comments_once(
    queue: WorkQueueService,
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    url = urls(await press(tickets, queued.tdd))
    await drop(service, meridian_store, queued.api_plan, W1B)
    await queue.build(queued.tdd, operator())
    hub.calls.clear()
    await press(tickets, queued.tdd)
    today = datetime.now().date().isoformat()
    # W1's plan changed, but not W1 itself (ruling R4): no comment, the new revision is kept
    assert hub.calls == [
        ("comment", url[W1B], f"This work order left the plan on {today}. See Meridian.")
    ]
    latest_api = await meridian_store.latest_revision(queued.api_plan)
    [w1] = [r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W1]
    assert latest_api is not None and w1.plan_revision_id == latest_api.id
    hub.calls.clear()
    await press(tickets, queued.tdd)
    assert hub.calls == []


async def test_a_changed_work_order_comments_once(
    queue: WorkQueueService,
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    url = urls(await press(tickets, queued.tdd))
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, goal="It serves all.")
    await ratify(service, meridian_store, queued.api_plan)
    await queue.build(queued.tdd, operator())
    hub.calls.clear()
    await press(tickets, queued.tdd)
    seq = (await meridian_store.latest_revision(queued.api_plan)).seq  # type: ignore[union-attr]
    # W1B is in the same plan and did not change: no comment on it
    assert hub.calls == [
        ("comment", url[W1], f"The work order changed (plan revision {seq}). See Meridian.")
    ]
    hub.calls.clear()
    await press(tickets, queued.tdd)
    assert hub.calls == []


async def test_a_change_of_only_the_tier_makes_no_comment(
    queue: WorkQueueService,
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    """The ticket does not show the tier."""
    await press(tickets, queued.tdd)
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0,
               tier="complex", tier_reason="Two writers.")  # fmt: skip
    await ratify(service, meridian_store, queued.api_plan)
    await queue.build(queued.tdd, operator())
    hub.calls.clear()
    await press(tickets, queued.tdd)
    assert hub.calls == []
    latest_api = await meridian_store.latest_revision(queued.api_plan)
    [w1] = [r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W1]
    assert latest_api is not None and w1.plan_revision_id == latest_api.id


async def test_a_plan_back_in_draft_is_not_a_removal(
    queue: WorkQueueService,
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    """Review Focus 5; then the plan ratified again is a change."""
    view = await press(tickets, queued.tdd)
    [w3] = [t for t in view.tickets if t.work_order == W3]
    await edit(service, meridian_store, w3.plan_id, "work-orders", 0, title="Serve the web")
    await queue.build(queued.tdd, operator())
    hub.calls.clear()
    view = await press(tickets, queued.tdd)
    assert hub.calls == []
    assert W3 not in urls(view)
    [row] = [r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W3]
    assert (row.state, row.removed_noted_at, row.url) == ("made", None, w3.url)

    await ratify(service, meridian_store, w3.plan_id)
    await queue.build(queued.tdd, operator())
    await press(tickets, queued.tdd)
    seq = (await meridian_store.latest_revision(w3.plan_id)).seq  # type: ignore[union-attr]
    assert hub.calls == [
        ("comment", w3.url, f"The work order changed (plan revision {seq}). See Meridian.")
    ]


MOVED = "This work order moved to {}."
STARTED = MOVED + " Work has started here, so this ticket stays open: close it when the work moves."


@pytest.mark.parametrize(
    ("status", "call", "text", "left_open"),
    [
        ("not_started", "close", MOVED, False),
        ("started", "comment", STARTED, True),
        ("done", "comment", MOVED, False),
    ],
)
async def test_a_moved_work_order(
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    systems: SystemsService,
    shop: UUID,
    meridian_store: MeridianStore,
    status: TicketStatus,
    call: str,
    text: str,
    left_open: bool,
) -> None:
    old = urls(await press(tickets, queued.tdd))[W3]
    assert old is not None
    hub.status[old] = status
    web = next(r for r in await meridian_store.repos() if r.name == "web")
    await systems.update_repo(
        web.id, web.url, web.branch, "https://github.com/acme/shop-web/issues"
    )
    hub.calls.clear()
    view = await press(tickets, queued.tdd)
    [w3] = [t for t in view.tickets if t.work_order == W3]
    assert (w3.target, w3.state) == ("GitHub acme/shop-web", "made")
    assert hub.calls == [
        ("create", W3, "github.com/acme/shop-web"),
        (call, old, text.format(w3.url)),
    ]
    assert (w3.left_open, w3.old_url) == (left_open, old if left_open else None)
    rows = [r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W3]
    assert {(r.url, r.state) for r in rows} == {(old, "moved"), (w3.url, "made")}
    hub.calls.clear()
    await press(tickets, queued.tdd)
    assert hub.calls == []


async def test_a_work_order_moved_back_gets_a_new_ticket(
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    systems: SystemsService,
    shop: UUID,
    meridian_store: MeridianStore,
) -> None:
    """A to B to A: the old ticket at A was closed, so A gets a new one; B's ticket moves."""
    first = urls(await press(tickets, queued.tdd))[W3]
    web = next(r for r in await meridian_store.repos() if r.name == "web")
    for issues in ("https://github.com/acme/shop-web/issues", web.issues_url):
        await systems.update_repo(web.id, web.url, web.branch, issues)
        hub.calls.clear()
        view = await press(tickets, queued.tdd)
    [w3] = [t for t in view.tickets if t.work_order == W3]
    rows = {
        r.target: r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W3
    }
    moved = rows["github.com/acme/shop-web"].url
    assert (w3.target, w3.state) == ("GitHub acme/web", "made") and w3.url not in (first, moved)
    assert hub.calls == [
        ("create", W3, "github.com/acme/web"),
        ("close", moved, MOVED.format(w3.url)),
    ]
    assert (rows["github.com/acme/web"].url, rows["github.com/acme/shop-web"].state) == (
        w3.url,
        "moved",
    )


# -- when a press is refused


async def test_an_out_of_date_queue_is_refused(
    tickets: TicketService,
    queued: Integration,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, title="Serve all")
    view = await tickets.tickets_view(queued.tdd)
    assert view is not None and view.off_reason == OUT_OF_DATE
    with pytest.raises(TicketsRefused, match=f"^{OUT_OF_DATE}$"):
        await tickets.start(queued.tdd)


async def test_one_run_at_a_time(
    tickets: TicketService, queued: Integration, hub: Hub, meridian_store: MeridianStore
) -> None:
    """Review Focus 2."""
    hub.gate = asyncio.Event()
    results = await asyncio.gather(
        tickets.start(queued.tdd), tickets.start(queued.tdd), return_exceptions=True
    )
    assert [type(r).__name__ for r in results].count("TicketsRefused") == 1
    assert sorted(str(r) for r in results) == ["None", RUNNING]
    view = await tickets.tickets_view(queued.tdd)
    assert view is not None and (view.running, view.off_reason) == (True, RUNNING)
    with pytest.raises(TicketsRefused, match=f"^{RUNNING}$"):
        await tickets.start(queued.tdd)
    hub.gate.set()
    await tickets.wait_idle()
    view = await tickets.tickets_view(queued.tdd)
    assert view is not None and (view.running, view.off_reason) == (False, None)
    assert len(hub.of("create")) == 5
    assert await meridian_store.start_ticket_run(queued.tdd)  # the run let go of the guard


async def test_waiting_work_orders_get_no_ticket(
    queue: WorkQueueService,
    tickets: TicketService,
    hub: Hub,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    shop: UUID,
    systems: SystemsService,
) -> None:
    parts = await three(service, meridian_store)
    await PlacementStep(service, systems).try_now(parts.tdd)  # state B
    assert await tickets.tickets_view(parts.tdd) is None
    with pytest.raises(TicketsRefused, match="^No work queue yet$"):
        await tickets.start(parts.tdd)
    for component in (C2, C3):  # Api has no plan: W2 waits
        await a_plan(service, meridian_store, parts.low[component])
    await queue.build(parts.tdd, operator())
    view = await press(tickets, parts.tdd)
    assert [t.work_order for t in view.tickets] == [W3] and view.skipped == ()
    assert [c[1] for c in hub.of("create")] == [W3]


async def test_note_pr_comments_the_url_then_starts_the_ticket(
    tickets: TicketService, queued: Integration, hub: Hub, meridian_store: MeridianStore
) -> None:
    await press(tickets, queued.tdd)
    row = next(r for r in await meridian_store.ticket_links(queued.tdd) if r.work_order == W1)
    hub.calls.clear()

    await tickets.note_pr(row, "https://github.com/o/r/pull/7")

    assert row.url is not None
    assert hub.calls == [
        ("comment", row.url, "PR: https://github.com/o/r/pull/7"),
        ("start", row.url, ""),
    ]


async def _made(tickets: TicketService, queued: Integration, store: MeridianStore) -> TicketLinkRow:
    await press(tickets, queued.tdd)
    return next(r for r in await store.ticket_links(queued.tdd) if r.work_order == W1)


async def test_pr_merged_completes_a_started_ticket(
    tickets: TicketService, queued: Integration, hub: Hub, meridian_store: MeridianStore
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.url is not None
    hub.status[row.url] = "started"
    hub.calls.clear()

    await tickets.pr_merged(row, "https://github.com/o/r/pull/7")

    assert hub.calls == [("complete", row.url, "Merged in https://github.com/o/r/pull/7")]


async def test_pr_merged_leaves_a_done_ticket_alone(
    tickets: TicketService, queued: Integration, hub: Hub, meridian_store: MeridianStore
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.url is not None
    hub.status[row.url] = "done"
    hub.calls.clear()

    await tickets.pr_merged(row, "https://github.com/o/r/pull/7")

    assert hub.calls == []


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        (
            None,
            "The PR was closed without a merge: U. Close this ticket when the work is merged in another PR.",
        ),
        (
            "Wrong approach.",
            "The PR was closed without a merge: U. Reason: Wrong approach. Close this ticket when the work is merged in another PR.",
        ),
        (
            "Wrong approach",
            "The PR was closed without a merge: U. Reason: Wrong approach. Close this ticket when the work is merged in another PR.",
        ),
    ],
)
async def test_pr_closed_comments_and_keeps_the_state(
    tickets: TicketService,
    queued: Integration,
    hub: Hub,
    meridian_store: MeridianStore,
    reason: str | None,
    text: str,
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.url is not None
    hub.calls.clear()

    await tickets.pr_closed(row, "U", reason)

    assert hub.calls == [("comment", row.url, text)]


async def test_changed_since(
    tickets: TicketService,
    queued: Integration,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.plan_revision_id is not None
    same = await tickets.changed_since(row.plan_id, W1, row.plan_revision_id)
    assert same is None  # the latest is the same revision
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0,
               tier="complex", tier_reason="Two writers.")  # fmt: skip
    await ratify(service, meridian_store, queued.api_plan)
    assert await tickets.changed_since(row.plan_id, W1, row.plan_revision_id) is None  # tier only
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, goal="It serves all.")
    await ratify(service, meridian_store, queued.api_plan)
    seq = (await meridian_store.latest_revision(queued.api_plan)).seq  # type: ignore[union-attr]
    assert await tickets.changed_since(row.plan_id, W1, row.plan_revision_id) == seq


async def test_changed_since_ignores_an_unratified_draft(
    tickets: TicketService,
    queued: Integration,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.plan_revision_id is not None
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, goal="A draft goal.")
    assert await tickets.changed_since(row.plan_id, W1, row.plan_revision_id) is None


async def test_changed_since_reads_the_ratified_revision_under_a_draft(
    tickets: TicketService,
    queued: Integration,
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
) -> None:
    row = await _made(tickets, queued, meridian_store)
    assert row.plan_revision_id is not None
    old = (await latest(meridian_store, queued.api_plan)).structured["work-orders"][0]["goal"]
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, goal="It serves all.")
    await ratify(service, meridian_store, queued.api_plan)
    seq = (await meridian_store.latest_revision(queued.api_plan)).seq  # type: ignore[union-attr]
    await edit(service, meridian_store, queued.api_plan, "work-orders", 0, goal=old)  # a draft
    assert await tickets.changed_since(row.plan_id, W1, row.plan_revision_id) == seq
