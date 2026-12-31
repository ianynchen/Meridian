"""`meridian serve`: prepare the app, then run it under uvicorn (journey slice 1, Task 7).

Everything runs on ONE event loop: `serve` calls `asyncio.run(_serve(...))`, which prepares
the dependencies and then awaits `uvicorn.Server.serve()`. The store's connection pool is
opened lazily on first use, so it is bound to that loop and no other. (`apply_migrations`
runs in a worker thread and never opens the pool.)
"""

import asyncio
import contextlib
import logging
import math
import os
import signal
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

import httpx
import psycopg
import uvicorn
from fastapi import FastAPI

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.cli.config import MeridianConfig
from meridian.adapters.cli.logs import set_up_logs, take_over_library_logs
from meridian.adapters.cli.portal_relay import PortalRelay, portal_relay
from meridian.adapters.cli.settings import SettingsFile
from meridian.adapters.cli.store import open_store
from meridian.adapters.cli.telemetry import start_telemetry
from meridian.adapters.integrations.embedding import SentenceTransformerEmbedder, load_model
from meridian.adapters.integrations.ticket_systems import code_hosts, tracker_factory
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.projects import ProjectTable
from meridian.adapters.store.prompt_versions import PromptVersionTable
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.actions.base import ComponentRepos
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.check_propose import CheckProposer
from meridian.application.assistants.coordinator import Close, RunCoordinator
from meridian.application.assistants.engine import ClosableEngine, EngineSettings
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.assistants.prompts import REVIEW_PARTS, part_texts, review_around
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.review_score import measured_reviews
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.system_part import ProjectSystemName
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring.queue import WorkQueueService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.authoring.service import AuthoringService
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.links import DecisionLinks
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.pin_pass import PinPass
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.record import DecisionRecorder
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.decisions.revise import DecisionReviser
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.decisions.unpinned import UnpinnedDecisions
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.development.service import DevelopmentService
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import operator
from meridian.application.improvement.cases import chosen_cases, control_cases
from meridian.application.improvement.improvements import (
    Improvements,
    ImprovementSettings,
    Order,
)
from meridian.application.improvement.improver import Limits as ImproverLimits
from meridian.application.improvement.improver import PromptImprover
from meridian.application.improvement.judge import ReviewJudge
from meridian.application.improvement.learner import Proposer
from meridian.application.improvement.proposer import PromptProposer
from meridian.application.improvement.real_documents import RealDocuments
from meridian.application.improvement.replay import ReviewReplay
from meridian.application.improvement.score import ReviewScorer, SessionsInMemory
from meridian.application.improvement.stored_first import StoredFirst
from meridian.application.improvement.telemetry import decided, traced
from meridian.application.improvement.to_its_end import to_its_end
from meridian.application.improvement.versions import PromptVersions
from meridian.application.ingestion import DEFAULT_DOMAIN
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import AgentSessionStore
from meridian.application.projects.service import ProjectsService
from meridian.application.projects.system import ProjectSystems
from meridian.application.review_quality import ReviewQuality
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService
from meridian.application.tickets.service import TicketService
from meridian.domain.docmodel.model import Declaration

logger = logging.getLogger(__name__)

RESTART_REASON = "Meridian restarted"
#: Seconds a shutdown waits for running drafts; the next start sweeps any left running.
SHUTDOWN_WAIT_SECONDS = 10.0


#: Turns on the spans of the queries of a connection of the pool (`system_spans.trace_connection`).
TraceConnection = Callable[[psycopg.AsyncConnection[Any]], Awaitable[None]]
#: Turns on the spans and the measurements of an HTTP client (`system_spans.trace_client`).
TraceClient = Callable[[httpx.AsyncClient], None]


def _system_spans() -> tuple[TraceConnection, TraceClient]:
    """The functions of the instrumentation packages: loaded only when the system address is set."""
    from meridian.adapters.cli.system_spans import trace_client, trace_connection

    return trace_connection, trace_client


def _embedder() -> SentenceTransformerEmbedder:
    # Slice 4 never embeds; a `load` argument skips the library check, so no extra is needed.
    return SentenceTransformerEmbedder(partial(load_model, after_import=take_over_library_logs))


#: Builds the engine from its settings; `TradewindEngine` by default (a test passes a fake).
MakeEngine = Callable[[EngineSettings], ClosableEngine]


def _engine_settings(config: MeridianConfig) -> EngineSettings:
    """The settings of an engine from `config`, and its scratch folder."""
    config.scratch_dir.mkdir(parents=True, exist_ok=True)
    return EngineSettings(
        scratch_dir=config.scratch_dir,
        profiles=config.profiles,
        verbs=config.verbs,
        delete_transcripts=config.delete_transcripts,
        limits=config.limits,
    )


def _engine(
    config: MeridianConfig,
    make_engine: MakeEngine,
    store: AgentSessionStore,
    declaration: Declaration,
) -> ClosableEngine:
    """One engine from the settings of `config`, which writes the session history, with the
    version of `declaration`, to `store`; the runner and development each have one, with the
    same limits."""
    settings = _engine_settings(config)
    return RecordedEngine(make_engine(settings), settings, store, declaration.version)


def _runner_settings(config: MeridianConfig) -> RunnerSettings:
    return RunnerSettings(
        web_lookups=config.web_lookups,
        consistency_pass=config.consistency_pass,
        rating_pass=config.rating_pass,
        explain_pass=config.explain_pass,
        completeness_pass=config.completeness_pass,
        examples_pass=config.examples_pass,
        owner_brief_pass=config.owner_brief_pass,
        appraisal=config.appraisal,
        research_skip=config.research_skip,
        source_refs=config.source_refs,
        prompt_chars=config.prompt_chars,
        read_chars=config.read_chars,
        limits=config.limits,
    )


def _component_repos(service: AuthoringService, systems: SystemsService) -> ComponentRepos:
    async def read(tdd_id: UUID) -> Mapping[str, str]:
        return await systems.component_repos(await service.ratified_design(tdd_id))

    return read


def build_runner(
    config: MeridianConfig,
    service: AuthoringService,
    declaration: Declaration,
    sweep: DecisionSweep,
    store: MeridianStore,
    make_engine: MakeEngine = TradewindEngine,
    systems: SystemsService | None = None,
    scopes: DocumentScopes | None = None,
    awaiting: AwaitingDesign | None = None,
    pin_pass: PinPass | None = None,
    decisions: RunDecisions | None = None,
    project_system: ProjectSystemName | None = None,
) -> tuple[DraftRunner, Close]:
    """The engine and the runner for `config`, and the engine's close. The start and each
    settings save use this one code, so a saved value takes effect as a start would. The
    runs on a TDD get the Systems list of `systems`, and those on an integration plan the repo
    of each component; `project_system` gives the system name of a project."""
    engine = _engine(config, make_engine, store, declaration)
    if systems is not None:
        systems.set_proposer(CheckProposer(engine))
    if pin_pass is not None:
        pin_pass.set_proposer(PinProposer(engine))
    runner = DraftRunner(
        service,
        declaration,
        engine,
        config.sources,
        sweep=sweep,
        settings=_runner_settings(config),
        systems_text=systems.systems_text if systems else None,
        scopes=scopes,
        awaiting=awaiting,
        decisions=decisions,
        appraisals=store,
        on_judged=measured_reviews(store),
        project_system=project_system,
        component_repos=_component_repos(service, systems) if systems else None,
    )
    return runner, engine.aclose


async def prepare(
    config: MeridianConfig,
    stack: AsyncExitStack,
    *,
    schema_name: str = "meridian",
    binnacle_schema: str = "binnacle",
    config_path: Path | None = None,
    make_engine: MakeEngine = TradewindEngine,
    system: bool = False,
    portal: PortalRelay | None = None,
) -> AppDeps:
    """Everything before the server: migrate and build deps.
    Only `_serve` ends what a restart interrupted, because another serve can be at work.

    The store, the coordinator's runs and its engines are registered on `stack`, so closing
    the stack waits for running drafts and then closes the engines and the store.
    `schema_name` and `binnacle_schema` are for tests. With `system` the queries and the calls to
    GitHub and Plane are on the trace and measured. With a `portal` the API passes the portal's
    telemetry on through it.
    """
    # First, so a bad path fails before any database write.
    config.scratch_dir.mkdir(parents=True, exist_ok=True)
    trace_connection, trace_client = _system_spans() if system else (None, None)
    if portal:
        stack.push_async_callback(portal.aclose)
    store = MeridianStore(config.dsn, schema_name, configure=trace_connection)
    stack.push_async_callback(store.aclose)
    await store.apply_migrations()
    # yoyo needs its own connection, so only the migrate client takes a DSN (DEC-0004 rule 5).
    migrator = open_store(config.dsn, schema_name=binnacle_schema, embedder=_embedder())
    try:
        await migrator.migrate()
    finally:
        await migrator.aclose()
    await store.pool.open()  # idempotent; Binnacle uses a pool as given
    binnacle = open_store(pool=store.pool, schema_name=binnacle_schema, embedder=_embedder())
    stack.push_async_callback(binnacle.aclose)  # LIFO: before the store closes
    if DEFAULT_DOMAIN not in {d.name for d in await binnacle.domains()}:
        await binnacle.add_domain(DEFAULT_DOMAIN, "Design decisions", operator(config.operator))
    versions = PromptVersions(PromptVersionTable(store), decided)
    await versions.load()  # before any review
    declaration = load_declaration()
    service = AuthoringService(store, declaration)
    domains = DomainsService(store, binnacle)
    sweep = DecisionSweep(binnacle, domains, store)
    systems = SystemsService(
        store, config.sextant, config.scratch_dir, _scan_cap(config), config.trackers
    )
    await systems.refresh_version()
    stack.push_async_callback(systems.aclose)  # LIFO: before the store closes
    service.use_systems(systems.registered)
    placement = PlacementStep(service, systems)
    service.on_ratified(placement.ratified)
    stack.push_async_callback(placement.aclose)  # LIFO: before Systems closes
    scopes = DocumentScopes(DocumentReads(store), systems)
    catalog = ScopeCatalog(systems)
    awaiting = AwaitingDesign(DocumentReads(store), binnacle, store)
    queue = WorkQueueService(DocumentReads(store), store, declaration)
    tickets = _tickets(config, store, service, queue, systems, stack, trace_client)
    decisions = RunDecisions(DocumentReads(store), scopes, awaiting, systems, sweep)
    links = DecisionLinks(binnacle)
    unpinned = UnpinnedDecisions(binnacle, store, domains, catalog)
    pin_pass = PinPass(unpinned, None, store, domains, catalog)
    project_table, reads = ProjectTable(store), DocumentReads(store)
    project_systems = ProjectSystems(project_table, reads, store)
    runner, close = build_runner(
        config,
        service,
        declaration,
        sweep,
        store,
        make_engine,
        systems,
        scopes,
        awaiting,
        pin_pass,
        decisions,
        project_systems.name_for_document,
    )
    coordinator = RunCoordinator(runner, close)
    # LIFO: runs finish first, then the engines close, then the store.
    stack.push_async_callback(coordinator.aclose)

    async def wait_for_runs() -> None:
        await coordinator.stop_appraisals()  # a later one takes their items
        try:
            await asyncio.wait_for(coordinator.wait_idle(), SHUTDOWN_WAIT_SECONDS)
        except TimeoutError:
            logger.warning(
                "Runs still working after %.0f s; they are marked failed at the next start",
                SHUTDOWN_WAIT_SECONDS,
            )

    stack.push_async_callback(wait_for_runs)
    # LIFO: the pin pass is cancelled first; its batch uses the engine that closes after the runs.
    stack.push_async_callback(pin_pass.aclose)

    deferrals = Deferrals(store, links)
    promoted = PromotedDecisions(binnacle, catalog)
    development, use_development = _development(
        config, store, service, tickets, declaration, make_engine, stack, decisions,
        links, deferrals, promoted, trace_client, config_path,
    )  # fmt: skip
    improvements, use_improvements = _improvements(
        config, store, versions, declaration, make_engine, stack,
        RealDocuments(ImprovementTable(store), service),
    )  # fmt: skip

    async def apply(new: MeridianConfig) -> None:
        coordinator.swap(
            *build_runner(
                new,
                service,
                declaration,
                sweep,
                store,
                make_engine,
                systems,
                scopes,
                awaiting,
                pin_pass,
                decisions,
                project_systems.name_for_document,
            )
        )
        use_development(new)
        use_improvements(new)
        systems.set_time_cap(_scan_cap(new))
        systems.set_sextant(new.sextant)
        await systems.refresh_version()

    projects = ProjectsService(project_table, reads, store, project_systems, development)
    development.use_hold(projects.hold)
    return AppDeps(
        projects=projects,
        service=service,
        coordinator=coordinator,
        declaration=declaration,
        operator=operator(config.operator),
        portal_origin=config.portal_origin,
        queue=queue,
        sweep=sweep,
        settings=SettingsFile(config_path, apply, lambda new: development.refusal(new.development))
        if config_path
        else None,
        systems=systems,
        placement=placement,
        tickets=tickets,
        development=development,
        domains=domains,
        waiting=WaitingDecisions(binnacle, sweep, store, domains, scopes, catalog, awaiting),
        promoter=Promoter(binnacle, domains, catalog, awaiting),
        catalog=catalog,
        promoted=promoted,
        pages=DecisionPages(binnacle, catalog),
        rescope=ScopeChanger(binnacle, catalog),
        reviser=DecisionReviser(binnacle, catalog),
        recorder=DecisionRecorder(binnacle, catalog),
        discarder=Discarder(binnacle),
        pin_pass=pin_pass,
        deferrals=deferrals,
        portal_telemetry=portal,
        review_quality=ReviewQuality(store, store),
        improvements=improvements,
        prompt_versions=versions,
    )


def _development(
    config: MeridianConfig,
    store: MeridianStore,
    service: AuthoringService,
    tickets: TicketService,
    declaration: Declaration,
    make_engine: MakeEngine,
    stack: AsyncExitStack,
    decisions: RunDecisions,
    links: DecisionLinks,
    deferrals: Deferrals,
    promoted: PromotedDecisions,
    trace_client: TraceClient | None,
    config_path: Path | None,
) -> tuple[DevelopmentService, Callable[[MeridianConfig], None]]:
    """The development service with its own engine, and the settings save for it. A save makes
    a new engine; the old one closes when no run goes (a run keeps the engine it started with).
    Only `serve` starts the service."""

    def secret_files(used: MeridianConfig) -> list[Path]:
        own = [config_path.expanduser().absolute()] if config_path else []  # it holds the DSN
        return [*own, *used.secret_files]

    current = _engine(config, make_engine, store, declaration)
    open_engines = [current]
    retiring: set[asyncio.Task[None]] = set()
    client = httpx.AsyncClient(timeout=30)  # the pull requests of every repo host
    if trace_client:
        trace_client(client)
    stack.push_async_callback(client.aclose)  # LIFO: after the runs end
    development = DevelopmentService(
        store, service, tickets, declaration, current, config.development,
        config.limits, hosts=code_hosts(config.trackers, client), portal_origin=config.portal_origin,
        decisions=decisions, links=links, deferrals=deferrals, promoted=promoted,
        secret_files=secret_files(config),
    )  # fmt: skip

    async def close(engine: ClosableEngine) -> None:
        if engine in open_engines:
            open_engines.remove(engine)
            await engine.aclose()

    async def retire(engine: ClosableEngine) -> None:
        await development.wait_idle()
        await close(engine)

    def use(new: MeridianConfig) -> None:
        nonlocal current
        old, current = current, _engine(new, make_engine, store, declaration)
        open_engines.append(current)
        development.use_engine(current, new.development, new.limits, secret_files=secret_files(new))
        task = asyncio.create_task(retire(old))
        retiring.add(task)
        task.add_done_callback(retiring.discard)

    async def close_all() -> None:
        await asyncio.gather(*retiring, return_exceptions=True)
        for engine in tuple(open_engines):  # `close` removes each
            await close(engine)

    # LIFO: the runs end at once (each is `interrupted`), then the engines close.
    stack.push_async_callback(close_all)
    stack.push_async_callback(development.aclose)
    return development, use


def _improvements(
    config: MeridianConfig,
    store: MeridianStore,
    versions: PromptVersions,
    declaration: Declaration,
    make_engine: MakeEngine,
    stack: AsyncExitStack,
    real: RealDocuments,
) -> tuple[Improvements, Callable[[MeridianConfig], None]]:
    """The improvements of the review prompt, and the settings save for them. Each improvement has
    an engine of its own from the settings at its start, so a save does not wait for it. Only
    `serve` cleans up what a crash left."""
    current = config

    @asynccontextmanager
    async def make_improver(order: Order) -> AsyncIterator[PromptImprover]:
        used, limits = current, ImproverLimits(rounds=order.rounds)
        # read at each start: the owner's documents of now
        cases = chosen_cases(control_cases(), await real.cases())
        originals = part_texts(REVIEW_PARTS)
        engine_settings, settings = _engine_settings(used), _runner_settings(used)
        engine = make_engine(engine_settings)

        def engine_for(sessions: AgentSessionStore) -> RecordedEngine:
            return RecordedEngine(engine, engine_settings, sessions, declaration.version)

        replay = ReviewReplay(ScratchSchemas(used.dsn), engine_for, declaration, settings)
        scorer = ReviewScorer(declaration, settings, engine_for)
        judge = ReviewJudge(replay.run, scorer.score, limits.at_once, traced)
        proposer: Proposer = PromptProposer(
            engine_for(SessionsInMemory()),
            originals,
            cases,
            review_around(),
            used.limits,
            order.refusals,
        )
        if order.first is not None:
            proposer = StoredFirst(order.first, proposer, originals, cases)
        try:
            yield PromptImprover(judge, proposer, cases, limits)
        finally:
            await to_its_end(_close(engine))

    def use(new: MeridianConfig) -> None:
        nonlocal current
        current = new

    improvements = Improvements(
        ImprovementTable(store),
        versions,
        make_improver,
        lambda: ImprovementSettings(
            current.improve_after, current.improve_rounds, current.improve_start == "automatic"
        ),
    )
    stack.push_async_callback(improvements.aclose)  # LIFO: before the store closes
    return improvements, use


async def _close(engine: ClosableEngine) -> None:
    await engine.aclose()


def _tickets(
    config: MeridianConfig,
    store: MeridianStore,
    service: AuthoringService,
    queue: WorkQueueService,
    systems: SystemsService,
    stack: AsyncExitStack,
    trace_client: TraceClient | None,
) -> TicketService:
    """The ticket service, its trackers on one HTTP client. The trackers and their tokens are
    those of the start: a settings save parses without running `token_command`."""
    trackers = config.trackers
    client = httpx.AsyncClient(timeout=30)  # httpx's 5 s default fails a slow create: a failed row
    if trace_client:
        trace_client(client)
    stack.push_async_callback(client.aclose)  # LIFO: after the runs end, before the store

    tickets = TicketService(
        store,
        service,
        queue,
        systems,
        trackers,
        tracker_factory(trackers, client),
        config.portal_origin,
    )
    stack.push_async_callback(tickets.aclose)
    return tickets


def _scan_cap(config: MeridianConfig) -> float:
    """The time cap of one repo's scan: the default limit's; its "none" is no limit."""
    cap = config.limits.get("default", Limits()).time_cap_seconds
    return math.inf if cap is None else cap


class _Stoppable(Protocol):
    should_exit: bool

    async def serve(self) -> None: ...


def allowed_hosts(host: str) -> list[str]:
    """The loopback names only on a loopback bind (DNS rebinding); another `--host` is the
    operator's choice."""
    loopback = ("127.0.0.1", "localhost", "::1", "[::1]")
    # the Host header keeps an IPv6 address's brackets, so the pattern needs them
    return ["127.0.0.1", "localhost", "[::1]"] if host in loopback else ["*"]


def _uvicorn_server(app: FastAPI, host: str, port: int) -> uvicorn.Server:
    # log_config=None: its lines go to the handler of `set_up_logs`
    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, workers=1, reload=False, log_config=None)
    )
    # uvicorn would re-raise the captured signal after serve() returns, and asyncio.run
    # would then cancel the unwind below. Our own handlers (in `_serve`) replace it.
    server.capture_signals = contextlib.nullcontext  # type: ignore[method-assign,assignment]
    return server


async def _end_interrupted(deps: AppDeps, dsn: str) -> None:
    """End what the last process left at work. Only after the lock of `development`: until then
    it can be the work of another serve."""
    failed = await deps.service.fail_running_runs(RESTART_REASON)
    logger.info("Marked %d interrupted run(s) failed: %s", failed, RESTART_REASON)
    if deps.systems is not None:
        failed = await deps.systems.fail_left(RESTART_REASON)
        logger.info("Marked %d interrupted scan(s) failed: %s", failed, RESTART_REASON)
    if deps.tickets is not None:
        await deps.tickets.clear_left()
    if deps.improvements is not None:
        left = await ScratchSchemas(dsn).drop_left()
        stopped = await deps.improvements.stop_left(RESTART_REASON)
        logger.info("Dropped %s left scratch schema(s), stopped %s improvement(s)", left, stopped)


async def _serve(
    config: MeridianConfig,
    host: str,
    port: int,
    *,
    schema_name: str = "meridian",
    binnacle_schema: str = "binnacle",
    server: _Stoppable | None = None,
    config_path: Path | None = None,
    make_engine: MakeEngine = TradewindEngine,
    system: bool = False,
    portal: PortalRelay | None = None,
) -> None:
    """Prepare, serve until SIGINT or SIGTERM, then run the whole unwind.

    `server` is for tests; by default it is a uvicorn server around the app.
    """
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config,
            stack,
            schema_name=schema_name,
            binnacle_schema=binnacle_schema,
            config_path=config_path,
            make_engine=make_engine,
            system=system,
            portal=portal,
        )
        if server is None:
            server = _uvicorn_server(make_app(deps, allowed_hosts=allowed_hosts(host)), host, port)
        stopper = server
        if deps.placement is not None:
            await deps.placement.start()  # each ratified TDD in state A gets a try
        if deps.development is not None:
            await deps.development.start()  # only serve starts the runs
        await _end_interrupted(deps, config.dsn)
        if deps.improvements is not None:
            deps.improvements.watch()
        deps.coordinator.appraise_left()  # what a failure after a Ratify left

        def stop() -> None:
            stopper.should_exit = True

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop)
        try:
            await server.serve()
        finally:
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.remove_signal_handler(sig)


def serve(config: MeridianConfig, host: str, port: int, config_path: Path | None = None) -> None:
    set_up_logs(os.environ)
    portal = portal_relay(os.environ)  # before the setup, which removes the address and the key
    telemetry = start_telemetry(os.environ)

    def make_engine(engine: EngineSettings) -> ClosableEngine:
        return TradewindEngine(replace(engine, trace_text=telemetry.text))

    try:
        asyncio.run(
            _serve(
                config,
                host,
                port,
                config_path=config_path,
                make_engine=make_engine,
                system=portal is not None,
                portal=portal,
            )
        )
    finally:
        telemetry.close()
