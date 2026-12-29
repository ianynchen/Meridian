"""The acts and the system of a project (MERIDIAN-277)."""

from uuid import UUID, uuid4

import pytest
from test_tdd_ratify import chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.projects import ProjectTable
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.development.service import DevelopmentRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import NameTaken, NewDocument
from meridian.application.projects.service import ProjectRefused, ProjectsService
from meridian.application.projects.system import ProjectSystem, ProjectSystems

ME = operator()


class Development:
    """The development of the projects: each halt, with the marks that were stored then."""

    def __init__(self, store: MeridianStore) -> None:
        self._store = store
        self.halts: list[tuple[UUID, list[str | None]]] = []
        self.busy = False

    async def halt(self, tdd_id: UUID) -> None:
        if self.busy:
            raise DevelopmentRefused("busy")
        marks = [r.mark for r in await ProjectTable(self._store).projects()]
        self.halts.append((tdd_id, marks))


@pytest.fixture
def development(meridian_store: MeridianStore) -> Development:
    return Development(meridian_store)


@pytest.fixture
def authoring(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


@pytest.fixture
def systems(meridian_store: MeridianStore) -> ProjectSystems:
    return ProjectSystems(
        ProjectTable(meridian_store), DocumentReads(meridian_store), meridian_store
    )


@pytest.fixture
def projects(
    meridian_store: MeridianStore, systems: ProjectSystems, development: Development
) -> ProjectsService:
    return ProjectsService(
        ProjectTable(meridian_store),
        DocumentReads(meridian_store),
        meridian_store,
        systems,
        development,
    )


async def prd(store: MeridianStore, title: str = "t") -> UUID:
    row = NewDocument(
        uuid4(), "prd", "requirements", "ACME", title, "human:t", brief_problem="p",
        brief_proposal="q",
    )  # fmt: skip
    return (await store.create_document(row)).id


async def ratified_project(
    authoring: AuthoringService, store: MeridianStore, system: str
) -> tuple[UUID, UUID]:
    """(prd_id, tdd_id): the TDD is ratified and names `system`."""
    prd_id, _, tdd_id = await chain(authoring, store)
    await complete_tdd(authoring, store, tdd_id, system=system, system_op="new")
    await ratify(authoring, store, tdd_id)
    return prd_id, tdd_id


async def test_the_ratified_tdd_wins_over_the_chosen_system(
    authoring: AuthoringService,
    meridian_store: MeridianStore,
    projects: ProjectsService,
    systems: ProjectSystems,
) -> None:
    prd_id, tdd_id = await ratified_project(authoring, meridian_store, "Shop")
    chosen = await meridian_store.create_system("Orders", None)
    assert await systems.of(prd_id) == ProjectSystem(None, None, "none", "Shop")
    # "Shop" is not in Systems yet: the chosen system counts
    await projects.choose_system(prd_id, chosen.id, ME)
    assert await systems.of(prd_id) == ProjectSystem(chosen.id, "Orders", "chosen", "Shop")
    shop = await meridian_store.create_system("Shop", None)
    assert await systems.of(prd_id) == ProjectSystem(shop.id, "Shop", "tdd")
    assert await systems.name_for_document(tdd_id) == "Shop"
    assert await systems.name_for_document(prd_id) == "Shop"
    with pytest.raises(ProjectRefused, match="^The TDD names the system. Change it there.$"):
        await projects.choose_system(prd_id, chosen.id, ME)


async def test_a_project_with_no_system(
    meridian_store: MeridianStore, projects: ProjectsService, systems: ProjectSystems
) -> None:
    a = await prd(meridian_store)
    assert await systems.of(a) == ProjectSystem(None, None, "none")
    assert await systems.name_for_document(a) is None
    orders = await meridian_store.create_system("Orders", None)
    await projects.choose_system(a, orders.id, ME)
    await projects.choose_system(a, None, ME)
    assert await systems.of(a) == ProjectSystem(None, None, "none")
    with pytest.raises(LookupError):
        await projects.choose_system(uuid4(), orders.id, ME)


async def test_a_creation_strips_the_new_name_and_refuses_a_blank_one(
    meridian_store: MeridianStore, projects: ProjectsService, authoring: AuthoringService
) -> None:
    async def create(**system: object) -> None:
        await authoring.create_document(
            doc_type="prd", title="t", prefix="ACME", brief_problem="p", brief_proposal="q",
            actor=ME, write=projects.creation(**system),  # type: ignore[arg-type]
        )  # fmt: skip

    with pytest.raises(ValueError, match="A system needs a name"):
        await create(system_id=None, new_system="  ")
    with pytest.raises(ValueError, match="one system"):
        await create(system_id=uuid4(), new_system="Orders")
    await create(system_id=None, new_system=" Orders ")
    assert [s.name for s in await meridian_store.systems()] == ["Orders"]
    with pytest.raises(NameTaken, match="A system named Orders exists"):
        await create(system_id=None, new_system="Orders")
    assert len(await meridian_store.list_documents()) == 1


async def test_a_circle_is_refused_with_the_titles(
    meridian_store: MeridianStore, projects: ProjectsService
) -> None:
    refund = await prd(meridian_store, "Refund page")
    payment = await prd(meridian_store, "Payment API")
    await projects.depend(refund, payment, ME)
    with pytest.raises(ProjectRefused) as refusal:
        await projects.depend(payment, refund, ME)
    assert str(refusal.value) == "Payment API → Refund page → Payment API"
    await projects.release(refund, payment, ME)
    await projects.depend(payment, refund, ME)


async def test_a_mark_waits_for_the_agent_of_any_document(
    authoring: AuthoringService,
    meridian_store: MeridianStore,
    projects: ProjectsService,
    development: Development,
) -> None:
    prd_id, _, tdd_id = await chain(authoring, meridian_store)
    run = await meridian_store.start_run(tdd_id, "draft", None)
    with pytest.raises(ProjectRefused, match="^An agent works on this project$"):
        await projects.mark(prd_id, "done", ME)
    assert development.halts == []  # a refused mark pauses nothing
    await meridian_store.fail_run(run.id, "stopped", 1, None)
    development.busy = True
    with pytest.raises(ProjectRefused, match="^An agent works on this project$"):
        await projects.mark(prd_id, "done", ME)
    [row] = await ProjectTable(meridian_store).projects()
    assert row.mark is None
    development.busy = False
    await projects.mark(prd_id, "done", ME)
    assert development.halts == [(tdd_id, [None])]  # before the mark is written
    [row] = await ProjectTable(meridian_store).projects()
    assert (row.mark, row.marked_by) == ("done", ME.as_str())
    assert await projects.hold(tdd_id) == "Open the project again first."
    await projects.reopen(prd_id, ME)
    [row] = await ProjectTable(meridian_store).projects()
    assert row.mark is None and await projects.hold(tdd_id) is None


async def test_only_a_person_acts(meridian_store: MeridianStore, projects: ProjectsService) -> None:
    a, b = await prd(meridian_store), await prd(meridian_store)
    bot = agent()
    for act in (
        projects.choose_system(a, None, bot),
        projects.depend(a, b, bot),
        projects.release(a, b, bot),
        projects.mark(a, "done", bot),
        projects.reopen(a, bot),
    ):
        with pytest.raises(ValueError, match="only a human"):
            await act


async def test_the_name_of_a_document_of_a_project(
    authoring: AuthoringService, meridian_store: MeridianStore, systems: ProjectSystems
) -> None:
    _, tdd_id = await ratified_project(authoring, meridian_store, "Shop")
    await meridian_store.create_system("Shop", None)
    assert await systems.name_for_document(tdd_id) == "Shop"


async def test_an_unreadable_tdd_gives_the_chosen_system(
    authoring: AuthoringService,
    meridian_store: MeridianStore,
    systems: ProjectSystems,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    prd_id, tdd_id = await ratified_project(authoring, meridian_store, "Shop")
    await meridian_store.create_system("Shop", None)
    chosen = await meridian_store.create_system("Depot", None)
    await ProjectTable(meridian_store).set_system(prd_id, chosen.id)

    async def broken(self: DocumentReads, document_id: UUID) -> None:
        raise ValueError("this content does not parse")

    monkeypatch.setattr(DocumentReads, "ratified_design", broken)
    assert await systems.name_for_document(tdd_id) == "Depot"
    assert str(tdd_id) in caplog.text


async def test_a_document_in_no_project_has_no_system_name(
    meridian_store: MeridianStore, systems: ProjectSystems, caplog: pytest.LogCaptureFixture
) -> None:
    row = NewDocument(uuid4(), "tdd", "design", "ACME", "alone", "human:t")
    doc = await meridian_store.create_document(row)
    assert await systems.name_for_document(doc.id) is None
    assert str(doc.id) in caplog.text
