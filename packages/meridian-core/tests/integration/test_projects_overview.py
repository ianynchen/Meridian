"""All projects in one answer (projects dashboard design, sections 4 to 6), on the real store."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb
from test_development_service import (  # noqa: F401
    Host,
    Make,
    engine,
    gate_tools,
    host,
    make,
    ready,
    remotes,
    reviewed_prs,
    tickets_done,
    tools,
)
from test_frd import accept_all, extract, prd
from test_integration_plan_checks import IWO, W1B, Integration, design  # noqa: F401
from test_integration_plan_queue import without_w1b
from test_low_level_state import service  # noqa: F401
from test_projects_service import ratified_project
from test_tdd_ratify import chain
from test_ticket_service import Hub, hub, press, queued, shop, systems, tickets  # noqa: F401
from test_work_queue_service import W1, W2, W3

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application.authoring import AuthoringService, WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.development.standing import (
    OrderStanding,
    Standing,
    StartButton,
    StartView,
)
from meridian.application.identity import agent, operator
from meridian.application.ports import NewDocument, NewThread, NewThreadMessage, TicketLinkRow
from meridian.application.projects.facts import Place
from meridian.application.projects.overview import ProjectView, Warned, counts
from meridian.application.projects.ports import Mark
from meridian.application.projects.service import ProjectsService
from meridian.application.projects.system import ProjectSystems
from meridian.application.systems.service import Tag
from meridian.application.tickets.service import TicketService

ME = operator()


class Queues:
    """The development of the projects: the standing of each TDD, as the test gives it."""

    def __init__(self) -> None:
        self.standings: dict[UUID, Standing | Exception] = {}
        self.asked: list[UUID] = []
        self.refreshed: list[tuple[UUID, ...]] = []
        self.now = self.most = 0

    async def halt(self, tdd_id: UUID) -> None:
        return None

    async def standing(self, tdd_id: UUID) -> Standing | None:
        self.asked.append(tdd_id)
        self.now += 1
        self.most = max(self.most, self.now)
        await asyncio.sleep(0.01)
        self.now -= 1
        found = self.standings.get(tdd_id)
        if isinstance(found, Exception):
            raise found
        return found

    def refresh_tickets_soon(self, tdd_ids: Sequence[UUID]) -> None:
        self.refreshed.append(tuple(tdd_ids))


@pytest.fixture
def queues() -> Queues:
    return Queues()


def service_of(store: MeridianStore, development: object) -> ProjectsService:
    table, reads = ProjectTable(store), DocumentReads(store)
    return ProjectsService(
        table, reads, store, ProjectSystems(table, reads, store), development  # type: ignore[arg-type]
    )  # fmt: skip


@pytest.fixture
def projects(meridian_store: MeridianStore, queues: Queues) -> ProjectsService:
    return service_of(meridian_store, queues)


def standing(done: int, orders: int) -> Standing:
    return Standing(
        tuple(
            OrderStanding(
                uuid4(), "COMP-1", f"WO-{n}", "t", 1, "api",
                Tag("ok", "merged") if n <= done else Tag("none", "not started"),
                complete=n <= done, active=False, unstarted=n > done,
            )
            for n in range(1, orders + 1)
        ),
        False, False, StartButton(1, True, None),
    )  # fmt: skip


async def new(
    store: MeridianStore, title: str, doc_type: str = "prd", parent: UUID | None = None
) -> UUID:
    brief = "x" if doc_type == "prd" else None
    row = NewDocument(
        uuid4(), doc_type, "requirements", "ACME", title, "human:t", parent_id=parent,
        brief_problem=brief, brief_proposal=brief,
    )  # fmt: skip
    return (await store.create_document(row)).id


async def with_queue(store: MeridianStore, title: str) -> tuple[UUID, UUID]:
    """(project, tdd): a TDD with no text and a work queue."""
    root = await new(store, title)
    tdd = await new(store, title, "tdd", await new(store, title, "frd", root))
    async with store.transaction() as conn:
        await conn.execute(
            store.query(
                "INSERT INTO {s}.work_queue (tdd_id, built_at, built_by, sources)"
                " VALUES (%s, now(), 'human:t', %s)"
            ),
            (tdd, Jsonb({})),
        )
    return root, tdd


async def ask(store: MeridianStore, doc_id: UUID, severity: str, kind: str = "finding") -> None:
    thread = NewThread(
        id=uuid4(), document_id=doc_id, block_id="blk", kind=kind, severity=severity, class_=None
    )  # fmt: skip
    message = NewThreadMessage(id=uuid4(), thread_id=thread.id, body="?", author="agent:x")
    await store.insert_threads([thread], [message])


async def view_of(projects: ProjectsService, project_id: UUID) -> ProjectView:
    return await projects.overview.one(project_id)


def titles(views: Sequence[ProjectView]) -> list[str]:
    return [v.title for v in views]


# -- the groups, the order and the counts


async def test_the_groups_the_order_and_the_counts(
    meridian_store: MeridianStore, projects: ProjectsService
) -> None:
    zoo = await meridian_store.create_system("zoo", None)
    alpha = await meridian_store.create_system("Alpha", None)
    marks: dict[str, Mark] = {"Stopped": "stopped", "Done": "done"}
    for name in ("Stopped", "Done", "Empty", "Runs", "Asks"):  # the reverse of the page
        project = await new(meridian_store, name)
        await projects.choose_system(project, zoo.id, ME)
        if name in marks:
            await projects.mark(project, marks[name], ME)
        if name == "Runs":
            await meridian_store.start_run(project, "research", None)
        if name == "Asks":
            await ask(meridian_store, project, "blocking")
    await new(meridian_store, "Loose")
    await projects.choose_system(await new(meridian_store, "First"), alpha.id, ME)
    views = await projects.overview.all()
    assert [(v.system.name, v.title) for v in views] == [
        ("Alpha", "First"), ("zoo", "Asks"), ("zoo", "Empty"), ("zoo", "Runs"), ("zoo", "Done"),
        ("zoo", "Stopped"), (None, "Loose"),
    ]  # fmt: skip
    assert counts(views) == {
        "done": 1, "in_progress": 1, "not_started": 4, "stopped": 1, "waits": 1, "ready": 3,
    }  # fmt: skip
    assert titles(await projects.overview.of_system(alpha.id)) == ["First"]


async def test_a_mark_says_who_and_when(
    meridian_store: MeridianStore, projects: ProjectsService
) -> None:
    project = await new(meridian_store, "Gift cards")
    assert (await view_of(projects, project)).mark is None
    await projects.mark(project, "stopped", ME)
    mark = (await view_of(projects, project)).mark
    assert mark is not None and (mark.kind, mark.by) == ("stopped", ME.as_str())
    assert isinstance(mark.at, datetime)


async def test_only_a_root_prd_is_a_project(
    meridian_store: MeridianStore, projects: ProjectsService
) -> None:
    root = await new(meridian_store, "A")
    frd = await new(meridian_store, "A", "frd", root)
    for other in (frd, uuid4()):
        with pytest.raises(LookupError):
            await view_of(projects, other)


async def test_a_system_of_the_tdd_that_is_not_in_systems(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    projects: ProjectsService,
) -> None:
    project, _ = await ratified_project(service, meridian_store, "Shop")
    system = (await view_of(projects, project)).system
    assert (system.name, system.source, system.missing) == (None, "none", "Shop")
    depot = await meridian_store.create_system("Depot", None)
    await projects.choose_system(project, depot.id, ME)
    system = (await view_of(projects, project)).system
    assert (system.name, system.source, system.missing) == ("Depot", "chosen", "Shop")
    await meridian_store.create_system("Shop", None)
    system = (await view_of(projects, project)).system
    assert (system.name, system.source, system.missing) == ("Shop", "tdd", None)


# -- the dependencies


async def test_the_needs_and_their_warnings(
    meridian_store: MeridianStore, projects: ProjectsService, queues: Queues
) -> None:
    page, page_tdd = await with_queue(meridian_store, "Refund page")
    payment, payment_tdd = await with_queue(meridian_store, "Payment API")
    queues.standings[payment_tdd] = standing(4, 7)
    assert await projects.overview.warnings(page_tdd) == []
    await projects.depend(page, payment, ME)
    [need] = (await view_of(projects, page)).needs
    assert (need.id, need.title, need.state, need.not_complete) == (
        payment, "Payment API", "not_started", "4 of 7 work orders are done",
    )  # fmt: skip
    assert [(p.id, p.title) for p in (await view_of(projects, payment)).needed_by] == [
        (page, "Refund page")
    ]
    assert await projects.overview.warnings(page_tdd) == [
        Warned(payment, "Payment API", "is not complete: 4 of 7 work orders are done.")
    ]
    await projects.mark(payment, "stopped", ME)
    assert await projects.overview.warnings(page_tdd) == [
        Warned(payment, "Payment API", "was stopped at 4 of 7 work orders.")
    ]
    await projects.mark(payment, "done", ME)
    assert await projects.overview.warnings(page_tdd) == []
    alone = await new(meridian_store, "alone", "tdd")
    assert await projects.overview.warnings(alone) == []  # in no project


# -- one part that cannot be read


@pytest.mark.parametrize("broken", ["content", "version", "standing"])
async def test_a_project_that_cannot_be_read_hides_no_other(
    service: AuthoringService, meridian_store: MeridianStore, projects: ProjectsService,  # noqa: F811
    queues: Queues, caplog: pytest.LogCaptureFixture, broken: str,
) -> None:  # fmt: skip
    if broken == "standing":
        bad, tdd = await with_queue(meridian_store, "Bad")
        queues.standings[tdd] = ValueError("no such plan")
    else:
        bad, tdd = await ratified_project(service, meridian_store, "Shop")
        change = "content = %s" if broken == "content" else "declaration_version = 999 + %s"
        value = Jsonb({"nothing": 1}) if broken == "content" else 0
        async with meridian_store.transaction() as conn:
            await conn.execute(
                meridian_store.query(f"UPDATE {{s}}.revision SET {change} WHERE document_id = %s"),
                (value, tdd),
            )
    chosen = await meridian_store.create_system("Depot", None)
    await projects.choose_system(bad, chosen.id, ME)
    good = await new(meridian_store, "Good")
    await projects.depend(good, bad, ME)
    views = {v.id: v for v in await projects.overview.all()}
    assert (views[bad].error, views[bad].progress.state) == ("progress not read", "in_progress")
    assert views[bad].system.name == "Depot"
    assert (views[good].error, views[good].progress.state) == (None, "not_started")
    assert views[good].needs[0].not_complete == "its progress was not read"
    assert str(bad) in caplog.text


# -- the text and the open items of a document


async def test_a_started_child_has_no_text(
    service: AuthoringService, meridian_store: MeridianStore, projects: ProjectsService  # noqa: F811
) -> None:  # fmt: skip
    async def step(project: UUID) -> str:
        found = (await view_of(projects, project)).progress.ready
        assert found is not None
        return found.text

    root = await prd(service, ratify=False)
    assert await step(root) == "Ratify the PRD"
    await service.ratify(root, revision_seq=1, actor=ME)
    frd = await extract(service, meridian_store, root)
    assert await step(root) == "Ratify the FRD"  # its suggestions wait for the owner
    await accept_all(service, frd.id)
    assert await step(root) == "Ratify the FRD"
    other, tdd = await ratified_project(service, meridian_store, "Shop")
    assert await step(other) == "Start the low-level TDD of Api"
    await service.start_child(tdd, ME, "COMP-ACME-01")
    assert await step(other) == "Draft the low-level TDD of Api"


async def test_a_new_tdd_has_no_text(
    service: AuthoringService, meridian_store: MeridianStore, projects: ProjectsService  # noqa: F811
) -> None:  # fmt: skip
    root, _, _ = await chain(service, meridian_store)
    found = (await view_of(projects, root)).progress.ready
    assert found is not None and found.text == "Draft the TDD"


async def test_a_first_draft_that_waits_for_the_owner_is_text(
    service: AuthoringService, meridian_store: MeridianStore, projects: ProjectsService  # noqa: F811
) -> None:  # fmt: skip
    project = await new(meridian_store, "Orders")
    assert (await view_of(projects, project)).progress.state == "not_started"
    payload = {
        "narrative": {"business-problem": ["Orders get lost."], "product-description": ["A."]},
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0"}],
        },
        "review_items": [],
    }
    await service.submit_draft(project, payload, agent())
    found = (await view_of(projects, project)).progress
    assert (found.state, found.ready and found.ready.text) == ("in_progress", "Ratify the PRD")


# -- the reads of the work orders


async def test_four_standings_at_the_same_time_and_only_with_a_queue(
    meridian_store: MeridianStore, projects: ProjectsService, queues: Queues
) -> None:
    made = [await with_queue(meridian_store, f"P{n}") for n in range(7)]
    root = await new(meridian_store, "No queue")
    await new(meridian_store, "No queue", "tdd", await new(meridian_store, "x", "frd", root))
    await projects.mark(made[0][0], "stopped", ME)
    queues.standings = {tdd: standing(1, 2) for _, tdd in made}
    views = await projects.overview.all()
    assert sorted(queues.asked) == sorted(tdd for _, tdd in made)
    assert queues.most == 4
    # no act of the owner waits for the tickets of a marked project
    assert [sorted(ids) for ids in queues.refreshed] == [sorted(tdd for _, tdd in made[1:])]
    queues.asked.clear()
    await view_of(projects, made[1][0])
    assert queues.asked == [made[1][1]]
    assert len(views) == 8


async def test_the_page_of_one_project_reads_its_tickets_and_those_of_its_needs(
    meridian_store: MeridianStore, projects: ProjectsService, queues: Queues
) -> None:
    page, page_tdd = await with_queue(meridian_store, "Refund page")
    payment, payment_tdd = await with_queue(meridian_store, "Payment API")
    tax, _ = await with_queue(meridian_store, "Tax")
    await with_queue(meridian_store, "Not needed")
    for needed in (payment, tax):
        await projects.depend(page, needed, ME)
    await projects.mark(tax, "stopped", ME)
    await projects.overview.one(page)
    assert [sorted(ids) for ids in queues.refreshed] == [sorted([page_tdd, payment_tdd])]


async def test_the_warning_of_start_wave_reads_the_tickets_of_the_needs(
    meridian_store: MeridianStore, projects: ProjectsService, queues: Queues
) -> None:
    page, page_tdd = await with_queue(meridian_store, "Refund page")
    payment, payment_tdd = await with_queue(meridian_store, "Payment API")
    tax, _ = await with_queue(meridian_store, "Tax")
    for needed in (payment, tax):
        await projects.depend(page, needed, ME)
    await projects.mark(tax, "stopped", ME)
    await projects.overview.warnings(page_tdd)
    assert queues.refreshed == [(payment_tdd,)]


async def test_a_real_queue_and_a_tracker_that_does_not_answer(
    make: Make, ready: Integration, meridian_store: MeridianStore,  # noqa: F811
    tickets: TicketService, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:  # fmt: skip
    asked: set[str] = set()

    async def never(link: TicketLinkRow) -> None:
        asked.add(link.work_order)
        await asyncio.Event().wait()

    monkeypatch.setattr(tickets, "read_status", never)
    dev = make()
    [view] = await asyncio.wait_for(service_of(meridian_store, dev).overview.all(), 10)
    assert view.error is None
    assert (view.system.name, view.system.source) == ("Shop", "tdd")
    assert (view.progress.orders_done, view.progress.orders) == (0, 5)
    assert view.progress.ready is not None and view.progress.ready.text == "Start wave 1"
    async with asyncio.timeout(10):  # the refresh goes on in the background
        while not {W1, W1B} <= asked:
            await asyncio.sleep(0.01)
    await dev.aclose()


async def test_an_order_whose_wait_left_its_plan_says_so_when_the_rest_is_done(
    make: Make, ready: Integration, meridian_store: MeridianStore,  # noqa: F811
    service: AuthoringService, queue: WorkQueueService, tickets: TicketService, hub: Hub,  # noqa: F811
) -> None:  # fmt: skip
    """MERIDIAN-297: the project named no next step, and the owner did not see why it stood."""
    dev = make()
    await press(tickets, ready.tdd)
    await without_w1b(service, meridian_store, ready.api_plan)
    await queue.build(ready.tdd, operator())
    await tickets_done(tickets, hub, ready.tdd, W1, W2, W3)
    await dev.view(ready.tdd)  # it reads the tickets
    [view] = await service_of(meridian_store, dev).overview.all()
    assert (view.progress.orders_done, view.progress.orders) == (3, 4)
    assert view.progress.ready == Place(
        f"{IWO} waits: it waits for {W1B} of the Api, which is not in the queue"
        " (the plan has no such work order now)",
        tdd_id=ready.tdd, work_order=IWO, kind="reason",
    )  # fmt: skip
    await dev.aclose()


async def test_a_project_that_needs_an_app_that_does_not_start_gets_the_reason(
    ready: Integration, meridian_store: MeridianStore, projects: ProjectsService,  # noqa: F811
    queues: Queues,
) -> None:  # fmt: skip
    [shop_view] = await projects.overview.all()
    page, page_tdd = await with_queue(meridian_store, "Refund page")
    red = StartView(uuid4(), "shop", "red", "", None, "", None, "main")
    queues.standings[ready.tdd] = replace(standing(5, 5), starts=(red,))
    await projects.depend(page, shop_view.id, ME)
    [need] = (await view_of(projects, page)).needs
    assert need.not_complete == "shop does not start on main"
    assert await projects.overview.warnings(page_tdd) == [
        Warned(shop_view.id, shop_view.title, "is not complete: shop does not start on main.")
    ]
