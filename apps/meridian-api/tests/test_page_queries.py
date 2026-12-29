"""No page sends the same query twice, and its queries grow by a fixed number (MERIDIAN-128).

The tests count queries, never time: time changes with the machine. They count only the queries to
Meridian's tables. The growth is tested with no plan and with a draft plan: with ratified plans or an
integration plan it is above the limit of 10 (MERIDIAN-211)."""

from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from binnacle_core import Binnacle
from conftest import FakeEngine
from fastapi.routing import APIRoute, iter_route_contexts
from test_component_dependencies_api import C1, C2, C3, a_low_level, a_plan, a_tdd
from test_decisions import binnacle  # noqa: F401
from test_development_api import dev_deps, open_pr, remotes  # noqa: F401
from test_request_cache_api import new_document
from test_settings_api import FakePort
from test_slice2 import detail
from test_systems_api import bare_repo, new_system, systems  # noqa: F401
from test_tickets_api import deps, gate  # noqa: F401
from test_work_queue_api import two_plans

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.application import request_cache
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.pin_pass import PinPass
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.development.decisionview import DecisionSection
from meridian.application.development.ports import NewEvent, NewFinding
from meridian.application.domains.service import DomainsService
from meridian.application.improvement.improvements import Improvements, ImprovementSettings
from meridian.application.improvement.versions import PromptVersions
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import NewDocument
from meridian.application.review_quality import ReviewQuality
from meridian.application.sweep import DecisionSweep, Draft, SweepItem, decision_id
from meridian.application.systems.service import SystemsService

C4 = "COMP-ACME-04"
MORE = (("C2", "Store"), ("C3", "Web"), ("C4", "Mobile"))

#: These pages read nothing from Meridian's schema.
NO_QUERY = {"/health", "/settings", "/telemetry"}

#: The route of each page -> its URLs on the project of `a_project`.
PAGES = {
    "/health": ["/health"],
    "/settings": ["/settings"],
    "/telemetry": ["/telemetry"],
    "/documents": ["/documents"],
    "/documents/{document_id}": [
        "/documents/{prd}",
        "/documents/{frd}",
        "/documents/{tdd}",
        "/documents/{low1}",
        "/documents/{low2}",
        "/documents/{plan1}",
        "/documents/{plan2}",
    ],
    "/documents/{document_id}/components": ["/documents/{tdd}/components"],
    "/documents/{document_id}/placement": ["/documents/{tdd}/placement"],
    "/documents/{document_id}/queue": ["/documents/{tdd}/queue"],
    "/documents/{document_id}/queue/preview": ["/documents/{tdd}/queue/preview"],
    "/documents/{document_id}/decisions": ["/documents/{tdd}/decisions"],
    "/documents/{document_id}/tickets": ["/documents/{tdd}/tickets"],
    "/documents/{document_id}/development": ["/documents/{tdd}/development"],
    "/documents/{document_id}/development/work/{work_order}": [
        "/documents/{tdd}/development/work/{work_order}"
    ],
    "/projects": ["/projects"],
    "/projects/{project_id}": ["/projects/{prd}"],
    "/systems": ["/systems"],
    "/systems/{system_id}": ["/systems/{system}"],
    "/repos": ["/repos"],
    "/repos/{repo_id}/documents/{doc_id}": ["/repos/{repo}/documents/{scanned}"],
    "/modules": ["/modules"],
    "/domains": ["/domains"],
    "/prompts/review": ["/prompts/review"],
    "/prompts/review/readiness": ["/prompts/review/readiness"],
    "/review-quality": ["/review-quality?doc_type=prd"],
    "/decisions/waiting": ["/decisions/waiting"],
    "/decisions/scopes": ["/decisions/scopes"],
    "/decisions/all": ["/decisions/all"],
    "/decisions/unpinned": ["/decisions/unpinned"],
    "/decisions/{decision_id}": ["/decisions/{decision}"],
    "/decisions/{decision_id}/targets": ["/decisions/{decision}/targets"],
    "/decisions/{decision_id}/deferrals": ["/decisions/{decision}/deferrals"],
}

type Query = tuple[str, str]


@contextmanager
def recorded(schema: str) -> Iterator[list[Query]]:
    """The text and the values of each query of a request on `schema`, in order. What a request
    starts in the background has no request cache, and is not a query of its page."""
    sent: list[Query] = []
    execute = psycopg.AsyncCursor.execute

    async def spy(self: Any, query: Any, params: Any = None, **options: Any) -> Any:
        text = query if isinstance(query, str) else query.as_string(None)
        if schema in text and request_cache._open.get() is not None:
            sent.append((text, repr(params)))
        return await execute(self, query, params, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(psycopg.AsyncCursor, "execute", spy)
        yield sent


async def no_proposal(batch: Any, entries: Any, domains: Any, systems_of: Any) -> dict[Any, Any]:
    return {}


@pytest.fixture
def app_deps(
    dev_deps: AppDeps,  # noqa: F811
    systems: SystemsService,  # noqa: F811
    binnacle: Binnacle,  # noqa: F811
    meridian_store: MeridianStore,
) -> AppDeps:
    """Every service of the API, so each page shows its data."""
    domains = DomainsService(meridian_store, binnacle)
    sweep = DecisionSweep(binnacle, domains, meridian_store)
    scopes = DocumentScopes(DocumentReads(meridian_store), systems)
    catalog = ScopeCatalog(systems)
    awaiting = AwaitingDesign(DocumentReads(meridian_store), binnacle, meridian_store)
    links, promoted = DecisionLinks(binnacle), PromotedDecisions(binnacle, catalog)
    versions = PromptVersions(PromptVersionTable(meridian_store))
    assert dev_deps.development is not None  # as `serve` builds it
    dev_deps.development._section = DecisionSection(links, promoted)
    return replace(
        dev_deps,
        systems=systems,
        settings=FakePort(),
        sweep=sweep,
        domains=domains,
        waiting=WaitingDecisions(
            binnacle, sweep, meridian_store, domains, scopes, catalog, awaiting
        ),
        promoter=Promoter(binnacle, domains, catalog, awaiting),
        catalog=catalog,
        promoted=promoted,
        deferrals=Deferrals(meridian_store, links),
        pages=DecisionPages(binnacle, catalog),
        pin_pass=PinPass(
            UnpinnedDecisions(binnacle, meridian_store, domains, catalog),
            no_proposal,
            meridian_store,
            domains,
            catalog,
        ),
        placement=PlacementStep(dev_deps.service, systems),
        review_quality=ReviewQuality(meridian_store, meridian_store),
        improvements=Improvements(
            ImprovementTable(meridian_store),
            versions,
            None,  # type: ignore[arg-type]  # no page starts one
            ImprovementSettings,
        ),
        prompt_versions=versions,
    )


@pytest.fixture
async def client(app_deps: AppDeps) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=make_app(app_deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def queries(client: httpx.AsyncClient, store: MeridianStore, url: str) -> list[Query]:
    with recorded(store.schema_name) as sent:
        shown = await client.get(url)
    assert shown.status_code == 200, f"{url}: {shown.text}"
    return sent


async def a_project(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    app: AppDeps,
    store: MeridianStore,
    scans: SystemsService,
    folder: Path,
) -> dict[str, str]:
    """The ids of a project with data on every page: two low-level TDDs with ratified plans, a
    queue, tickets, a development run with a finding, and a scanned repo."""
    _, run = await open_pr(client, engine, app)
    await app.development._store.add_findings(  # type: ignore[union-attr]
        run.id, [NewFinding("reviewer", "nit", "meh", path="a.py")], round=1, sha=None,
        actor="agent:x", stage="pr",
    )  # fmt: skip
    system = await new_system(client)
    repo = await store.add_repo(bare_repo(folder), "main", None, "r")
    assert (await client.post("/repos/scan")).status_code == 202
    await scans.wait_idle()
    shown = next(r for r in (await client.get("/repos")).json()["repos"] if r["id"] == str(repo.id))
    tdd = str(run.tdd_id)
    item = SweepItem("OPT-1", "blk-1", {"name": "OPT-1"}, ())
    assert app.sweep is not None  # one decision that waits, in the TDD
    await app.sweep.record(
        document_id=run.tdd_id,
        title="T",
        run_id=run.id,
        items=[item],
        drafts=[Draft("OPT-1", "s", "o", "r", (), "c", "architecture")],
    )
    decision = str(decision_id(run.tdd_id, item))
    checked = {"decision_id": decision, "result": "obeyed", "path": None, "line": None, "note": "n"}
    await store.add_event(
        run.id,
        NewEvent(
            "agent:x",
            "decision_check",
            None,
            {"full": True, "results": [checked], "unanswered": {}},
        ),
    )
    frd = (await detail(client, tdd))["parent_id"]
    parts = (await client.get(f"/documents/{tdd}/components")).json()["components"]
    return {
        "prd": (await detail(client, frd))["parent_id"],
        "frd": frd,
        "tdd": tdd,
        "low1": parts[0]["low_level_id"],
        "low2": parts[1]["low_level_id"],
        "plan1": parts[0]["plan_id"],
        "plan2": parts[1]["plan_id"],
        "work_order": run.work_order,
        "decision": decision,
        "system": system,
        "repo": str(repo.id),
        "scanned": shown["documents"][0]["id"],
    }


def test_each_page_has_a_case(app_deps: AppDeps) -> None:
    pages = {
        r.path
        for r in iter_route_contexts(make_app(app_deps).routes)
        if isinstance(r.original_route, APIRoute) and "GET" in (r.methods or ())
    }
    assert pages - set(PAGES) == set(), "add a case to PAGES"
    assert set(PAGES) - pages == set(), "no such page"


async def test_no_page_sends_a_query_twice(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    app_deps: AppDeps,
    meridian_store: MeridianStore,
    systems: SystemsService,  # noqa: F811
    tmp_path: Path,
) -> None:
    ids = await a_project(client, engine, app_deps, meridian_store, systems, tmp_path / "scanned")
    twice: dict[str, list[Query]] = {}
    for path, urls in PAGES.items():
        for url in urls:
            sent = await queries(client, meridian_store, url.format(**ids))
            assert bool(sent) == (path not in NO_QUERY), url
            if again := [query for query, n in Counter(sent).items() if n > 1]:
                twice[url] = again
    assert twice == {}


@pytest.mark.parametrize("with_plan", [False, True])
async def test_each_component_adds_the_same_small_number_of_queries(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    app_deps: AppDeps,
    meridian_store: MeridianStore,
    with_plan: bool,
) -> None:
    tdd = await a_tdd(client, engine, app_deps, more=MORE, parties=(C1, C2, C3, C4))
    pages: list[str] = []
    counts: dict[str, list[int]] = {}
    for component in (C1, C2, C3, C4):
        low = await a_low_level(client, app_deps, tdd, component, ratify=with_plan)
        plan = await a_plan(app_deps, low) if with_plan else None
        assert (await client.post(f"/documents/{tdd}/queue")).status_code == 200
        if component == C1:
            tdd_page = f"/documents/{tdd}"
            pages = [tdd_page, f"/documents/{low}", f"{tdd_page}/components", f"{tdd_page}/queue"]
            if plan is not None:
                pages.append(f"/documents/{plan}")
            continue
        for url in pages:
            counts.setdefault(url, []).append(len(await queries(client, meridian_store, url)))
    for url, (two, three, four) in counts.items():
        assert three - two == four - three <= 10, f"{url}: {two}, {three}, {four}"


async def test_a_document_adds_no_query_to_the_list(
    client: httpx.AsyncClient, app_deps: AppDeps, meridian_store: MeridianStore
) -> None:
    counts = []
    for number in range(1, 6):
        await new_document(app_deps, f"Document {number}")
        counts.append(len(await queries(client, meridian_store, "/documents")))
    assert counts[1] == counts[4], counts


async def test_a_project_adds_no_query_to_the_projects(
    client: httpx.AsyncClient, app_deps: AppDeps, meridian_store: MeridianStore
) -> None:
    """Each project has a system, a needed project, an FRD and a TDD, and no work queue."""
    assert app_deps.projects is not None
    shop = (await meridian_store.systems())[0].id
    counts, made = {}, []
    for number in range(1, 51):
        prd = await new_document(app_deps, f"Project {number}")
        await app_deps.projects.choose_system(prd, shop, app_deps.operator)
        if made:
            await app_deps.projects.depend(prd, made[-1], app_deps.operator)
        made.append(prd)
        parent = prd
        for doc_type in ("frd", "tdd"):
            row = NewDocument(
                uuid4(), doc_type, "design", "ACME", "t", "human:t", parent_id=parent
            )  # fmt: skip
            parent = (await meridian_store.create_document(row)).id
        if number in (5, 50):
            counts[number] = len(await queries(client, meridian_store, "/projects"))
    assert counts[5] == counts[50] <= 7, counts


async def test_a_work_queue_adds_a_fixed_number_of_queries_to_the_projects(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    app_deps: AppDeps,
    meridian_store: MeridianStore,
) -> None:
    counts = []
    for _ in range(4):
        counts.append(len(await queries(client, meridian_store, "/projects")))
        tdd, _ids = await two_plans(client, engine, app_deps)
        assert (await client.post(f"/documents/{tdd}/queue")).status_code == 200
    # The parts that two queues share are read one time or, when they are read at once, two times.
    none, one, *_ = counts
    assert one - none <= 25, counts
    assert all(n <= none + queues * (one - none) for queues, n in enumerate(counts)), counts
