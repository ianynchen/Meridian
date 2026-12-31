"""`meridian serve`: the preparation before the server (no server is started)."""

import asyncio
import dataclasses
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.api.settings import SettingsIn, SettingsRefused
from meridian.adapters.cli import EXIT_USAGE, build_parser, main
from meridian.adapters.cli import serve as serve_module
from meridian.adapters.cli.config import MeridianConfig, load_config
from meridian.adapters.cli.serve import _serve, allowed_hosts, build_runner, prepare
from meridian.adapters.integrations.github import GitHubTracker
from meridian.adapters.integrations.plane import PlaneTracker
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS
from meridian.adapters.store import MeridianStore
from meridian.adapters.store.improvements import ImprovementTable
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.check_propose import CheckProposer
from meridian.application.assistants.engine import AgentProfile, EngineSettings
from meridian.application.assistants.pin_propose import PinProposer
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    part_texts,
    review_files,
    review_prompt_version,
    use_version,
)
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring.service import AuthoringService
from meridian.application.development import services
from meridian.application.development.ports import NewRun
from meridian.application.development.service import (
    LOCKED,
    DevelopmentLocked,
    DevelopmentService,
)
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.improvement.cases import ReviewCase, control_cases
from meridian.application.improvement.improvements import Improvements, NotReady, Order
from meridian.application.improvement.improver import PromptImprover
from meridian.application.improvement.ports import Improvement
from meridian.application.improvement.proposer import PromptProposer, Proposal
from meridian.application.improvement.replay import ReviewReplay
from meridian.application.improvement.report import first_report
from meridian.application.improvement.score import SessionsInMemory
from meridian.application.improvement.stored_first import StoredFirst
from meridian.application.placement.step import PlacementStep
from meridian.application.ports import AppraisalRow
from meridian.application.projects.system import ProjectSystems
from meridian.application.sweep import Draft, SweepItem
from meridian.application.systems.model import SextantSettings
from meridian.application.tickets.service import TicketService
from meridian.application.trackers import IssuesTarget, TrackerSettings

#: The core tests' stand-in for `sextant` (run by its path, not imported): `--version` → 9.9.9.
FAKE_SEXTANT = (
    Path(__file__).parents[3] / "packages/meridian-core/tests/integration/fake_sextant.py"
)


def test_serve_arguments() -> None:
    args = build_parser().parse_args(["serve"])
    assert (args.host, args.port, args.config) == ("127.0.0.1", 8000, None)


async def test_a_restart_migrates_and_fails_running_runs(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        assert deps.operator.id == "tester"
        assert deps.portal_origin == "http://localhost:3000"
        assert deps.review_quality is not None
        assert (await deps.review_quality.report("prd")).rows == ()
        transport = httpx.ASGITransport(app=make_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            reply = await client.get("/prompts/review")
        assert reply.status_code == 200, reply.text
        # Binnacle serves on the store's pool: one record and its listing prove it
        assert deps.sweep is not None
        doc_id, item = uuid4(), SweepItem("OPT-1", "b1", {"name": "x"}, ())
        draft = Draft("OPT-1", "ctx", "out", "why", (), "cons")
        await deps.sweep.record(
            document_id=doc_id, title="T", run_id=uuid4(), items=[item], drafts=[draft]
        )
        assert [(d.item, d.status) for d in await deps.sweep.listing(doc_id)] == [
            ("OPT-1", "waiting")
        ]
        # a seeded running run, then a second preparation (a restart)
        store = MeridianStore(test_dsn, scratch_schema)
        service = AuthoringService(store, load_declaration())
        doc = await service.create_document(
            doc_type="prd",
            title="T",
            prefix="TST",
            brief_problem="p",
            brief_proposal="q",
            actor=deps.operator,
        )
        run = await service.start_run(doc.id, "draft", None)
        await store.start_ticket_run(doc.id)  # a ticket run that a restart interrupted
        await store.aclose()
    await restart(config, scratch_schema, binnacle_schema)
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        row = await deps.service.get_run(run.id)
        assert (row.state, row.reason) == ("failed", "Meridian restarted")
        # the second prepare on the same schemas found the domain and the record
        assert deps.sweep is not None
        assert [d.item for d in await deps.sweep.listing(doc_id)] == ["OPT-1"]
        assert "architecture" in {d.name for d in await deps.sweep._binnacle.domains()}
        store = MeridianStore(test_dsn, scratch_schema)
        cleared = await store.start_ticket_run(doc.id)  # the start cleared the old run's guard
        await store.aclose()  # before the assert: an open pool would hold the schema's drop
        assert cleared


async def test_a_restart_builds_systems_and_fails_interrupted_scans(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
        sextant=SextantSettings((sys.executable, str(FAKE_SEXTANT)), None, None),
    )
    async with AsyncExitStack() as stack:
        await prepare(config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema)
        store = MeridianStore(test_dsn, scratch_schema)
        repo = await store.add_repo((tmp_path / "none.git").as_uri(), "main", None, "none")
        await store.queue_scans([repo.id])
        await store.aclose()
    await restart(config, scratch_schema, binnacle_schema)
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        assert deps.systems is not None
        # the Ratify gate checks a TDD's system and repos against the Systems list
        assert deps.service._registry == deps.systems.registered
        # a ratified TDD is told to the placement step, which plans in Systems
        assert deps.placement is not None
        assert deps.service._ratified_tell == deps.placement.ratified
        assert deps.placement._designs is deps.service and deps.placement._planner is deps.systems
        # each revise run on a TDD gets the Systems list
        assert deps.coordinator.runner._revise_runs._systems_text == deps.systems.systems_text
        _keeps_project_system(deps.coordinator.runner)
        await _gives_component_repos(deps, deps.coordinator.runner)
        detail = await deps.systems.repos_view()
        assert detail.sextant_version == "9.9.9"
        last = detail.repos[0].last
        assert last is not None and (last.state, last.error) == ("failed", "Meridian restarted")


@pytest.fixture(autouse=True)
def dropped(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The databases that `serve` cleaned. The real drop takes the schemas of other tests at work."""
    dropped: list[str] = []

    async def drop_left(self: ScratchSchemas) -> int:
        dropped.append(self._dsn)
        return 0

    monkeypatch.setattr(ScratchSchemas, "drop_left", drop_left)
    return dropped


async def restart(config: MeridianConfig, schema_name: str, binnacle_schema: str) -> None:
    """One whole `serve`, which stops as soon as it serves."""
    server = StubServer(asyncio.Event())
    server.should_exit = True
    await _serve(
        config, "127.0.0.1", 0, schema_name=schema_name, binnacle_schema=binnacle_schema,
        server=server,
    )  # fmt: skip


def running_improvement() -> Improvement:
    return Improvement(
        id=uuid4(), prompt="review", state="running", rounds=3, started_by="human:tester",
        started_at=datetime.now(UTC), ended_at=None, start_texts={"a.md": "A"},
        base_texts={"a.md": "A"}, best_texts=None, report=first_report({"a.md": "A"}, 3), outcome=None, error=None,
    )  # fmt: skip


async def test_only_serve_stops_the_improvement_that_a_crash_left(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    dropped: list[str],
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    names: dict[str, Any] = {"schema_name": scratch_schema, "binnacle_schema": binnacle_schema}
    store = MeridianStore(test_dsn, scratch_schema)
    try:
        async with AsyncExitStack() as stack:
            deps = await prepare(config, stack, **names)
            await ImprovementTable(store).add(running_improvement())
        async with AsyncExitStack() as stack:
            deps = await prepare(config, stack, **names)
            assert deps.improvements is not None
            assert [row.state for row in await deps.improvements.list()] == ["running"]
        assert dropped == []
        server = StubServer(asyncio.Event())
        server.should_exit = True
        await _serve(config, "127.0.0.1", 0, server=server, **names)
        assert dropped == [test_dsn]
        [row] = await ImprovementTable(store).all()
        assert (row.state, row.error) == ("stopped", "Meridian restarted")
    finally:
        await store.aclose()


@pytest.fixture
def files_in_use() -> Iterator[None]:
    yield
    use_version(None)


async def test_the_approved_text_is_in_use_after_a_restart(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path, files_in_use: None,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    names: dict[str, Any] = {"schema_name": scratch_schema, "binnacle_schema": binnacle_schema}
    store = MeridianStore(test_dsn, scratch_schema)
    texts = part_texts(REVIEW_PARTS)
    row = dataclasses.replace(
        running_improvement(), state="ended", outcome="clearly-better",
        ended_at=datetime.now(UTC), start_texts=texts, base_texts=review_files(),
        best_texts=texts | {"review-find.md": "New."},
    )  # fmt: skip
    try:
        async with AsyncExitStack() as stack:
            deps = await prepare(config, stack, **names)
            await ImprovementTable(store).add(row)
            assert deps.prompt_versions is not None
            with caplog.at_level("INFO", "meridian"):
                version = await deps.prompt_versions.approve(row.id, operator())
            assert f"approved the new text of the review prompt: version {version} " in caplog.text
        use_version(None)  # a new process
        async with AsyncExitStack() as stack:
            await prepare(config, stack, **names)
            assert review_prompt_version() == version
    finally:
        await store.aclose()


class StubServer:
    """Stands in for uvicorn.Server: serves until `should_exit` is set."""

    def __init__(self, started: asyncio.Event) -> None:
        self.should_exit = False
        self._started = started

    async def serve(self) -> None:
        self._started.set()
        while not self.should_exit:
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
async def test_signal_stops_the_server_and_the_unwind_completes(
    sig: signal.Signals,
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def recorder(name: str):  # type: ignore[no-untyped-def]
        async def record(*_args: object) -> None:
            await asyncio.sleep(0.01)  # a real await: a cancelled unwind would stop here
            await asyncio.sleep(0.01)
            calls.append(name)

        return record

    from meridian.application.assistants.runner import DraftRunner
    from meridian.application.assistants.tradewind_engine import TradewindEngine
    from meridian.application.decisions.pin_pass import PinPass

    monkeypatch.setattr(DraftRunner, "wait_idle", recorder("runs"))
    monkeypatch.setattr(TradewindEngine, "aclose", recorder("engine"))
    monkeypatch.setattr(MeridianStore, "aclose", recorder("store"))
    monkeypatch.setattr(TicketService, "aclose", recorder("tickets"))
    monkeypatch.setattr(DevelopmentService, "aclose", recorder("development"))
    monkeypatch.setattr(PlacementStep, "aclose", recorder("placement"))
    monkeypatch.setattr(PinPass, "aclose", recorder("pin-pass"))
    monkeypatch.setattr(PlacementStep, "start", recorder("placement-start"))
    monkeypatch.setattr(ScratchSchemas, "drop_left", recorder("drop-left"))
    monkeypatch.setattr(Improvements, "stop_left", recorder("stop-left"))
    monkeypatch.setattr(Improvements, "watch", lambda _: calls.append("watch"))
    monkeypatch.setattr(Improvements, "aclose", recorder("improvements"))
    monkeypatch.setattr(httpx.AsyncClient, "aclose", recorder("client"))
    started = asyncio.Event()
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    task = asyncio.create_task(
        _serve(
            config,
            "127.0.0.1",
            0,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            server=StubServer(started),
        )
    )
    await asyncio.wait_for(started.wait(), 20)
    os.kill(os.getpid(), sig)
    await asyncio.wait_for(task, 20)
    # what a crash of an improvement left goes before a request can start a new one
    # and only then one can start by itself
    # an improvement stops first: it works beside all others
    # the coding runs stop next, then their engine and the pull requests' client close; the
    # ticket runs end before the trackers' client closes, and both before the store
    # the placement step starts first of the serve, and closes before Systems and the store
    # the pin pass is cancelled before the runs' engine closes: its batch uses that engine
    assert calls == [
        "placement-start", "drop-left", "stop-left", "watch", "improvements", "development", "engine", "client", "pin-pass", "runs", "engine",
        "tickets", "client", "placement", "store",
    ]  # fmt: skip


def test_a_loopback_bind_answers_only_the_loopback_names() -> None:
    for host in ("127.0.0.1", "localhost", "::1", "[::1]"):
        assert allowed_hosts(host) == ["127.0.0.1", "localhost", "[::1]"], host
    assert allowed_hosts("0.0.0.0") == ["*"]


class RecordingEngine:
    """Stands in for `TradewindEngine`: the runner's constructor and `aclose` touch only this."""

    def __init__(self, settings: EngineSettings, made: "list[RecordingEngine]") -> None:
        self.settings = settings
        self.closed = 0
        made.append(self)

    async def aclose(self) -> None:
        self.closed += 1


def _recorded(engine: object) -> object:
    """The engine of `make_engine` inside the one that writes the session history."""
    assert isinstance(engine, RecordedEngine) and isinstance(engine._store, MeridianStore)
    assert engine._declaration == load_declaration().version
    return engine._inner


def _config_text(dsn: str, tmp_path: Path) -> str:
    return f"""dsn = "{dsn}"
operator = "human:tester"
scratch_dir = "{tmp_path / "scratch"}"

[agents.profiles.sonnet]
backend = "claude"
model = "claude-sonnet-5-5"

[agents.profiles.opus]
backend = "claude"
model = "claude-opus-5-5"

[agents]
research_skip = "ask"

[agents.verbs]
default = "sonnet"
"""


async def _save_through_the_api(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    stack: AsyncExitStack,
    added_after_start: str = "",
    at_start: str = "",
) -> tuple[Any, "list[RecordingEngine]"]:
    path = tmp_path / "meridian.toml"
    path.write_text(_config_text(test_dsn, tmp_path) + at_start, encoding="utf-8")
    made: list[RecordingEngine] = []
    deps = await prepare(
        load_config(path),
        stack,
        schema_name=scratch_schema,
        binnacle_schema=binnacle_schema,
        config_path=path,
        make_engine=lambda settings: RecordingEngine(settings, made),  # type: ignore[arg-type,return-value]
    )
    with path.open("a", encoding="utf-8") as file:  # a hand edit while Meridian runs
        file.write(added_after_start)
    transport = httpx.ASGITransport(app=make_app(deps))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        body = (await client.get("/settings")).json()
        for key in (
            "operator",
            "portal_origin",
            "in_effect",
            "verb_types",
        ):  # read-only: not sent back
            del body[key]
        body["agents"]["research_skip"] = "rule"
        body["shared_limits"]["time_cap_seconds"] = 900
        body["verbs"]["draft"]["profile"] = "opus"
        reply = await client.put("/settings", json=body)
    assert reply.status_code == 200, reply.text
    return deps, made


def _keeps_project_system(runner: DraftRunner) -> None:
    """Each run that gets the project's system has the function (MERIDIAN-277)."""
    for part in (
        runner._revise_runs,
        runner._short_runs,
        runner._research_runs,
        runner._research_checks,
    ):
        assert part._project_system is not None
        assert part._project_system.__func__ is ProjectSystems.name_for_document  # type: ignore[attr-defined]


async def _gives_component_repos(deps: AppDeps, runner: DraftRunner) -> None:
    """The runs get the repos of the components from the ratified design and Systems (MERIDIAN-299)."""
    read, design = runner._component_repos, object()
    assert read is not None and runner._revise_runs._component_repos is read
    tdd = uuid4()
    with (
        patch.object(deps.service, "ratified_design", AsyncMock(return_value=design)) as designs,
        patch.object(
            deps.systems, "component_repos", AsyncMock(return_value={"C1": "shop"})
        ) as repos,
    ):
        assert await read(tdd) == {"C1": "shop"}
    designs.assert_awaited_once_with(tdd)
    repos.assert_awaited_once_with(design)


async def test_a_settings_save_swaps_in_a_runner_with_the_new_values(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
        async with deps.coordinator.use() as runner:
            assert runner.research_skip == "rule"
            assert _recorded(runner._engine) is made[2]
            assert deps.systems is not None  # the new runner keeps the Systems list
            assert runner._revise_runs._systems_text == deps.systems.systems_text
            _keeps_project_system(runner)
            await _gives_component_repos(deps, runner)
        assert len(made) == 4  # the runner's engine and development's, at the start and the save
        assert made[2].settings.verbs["draft"] == "opus"
        assert made[0].settings.verbs.get("draft") is None
        assert [made[0].closed, made[2].closed] == [1, 0]  # nothing used the old runner


async def test_shutdown_after_a_swap_closes_both_engines(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        _, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
    assert [e.closed for e in made] == [1, 1, 1, 1]


async def test_an_improvement_has_the_engine_of_the_settings_of_now_and_closes_it(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
        assert deps.improvements is not None
        before = len(made)  # a save makes no engine for an improvement
        async with deps.improvements._make_improver(Order(5, ["Too long."], None)) as improver:
            [engine] = made[before:]
            assert engine.settings.limits["improve"].time_cap_seconds == 900
            assert improver._limits.rounds == 5
            assert improver._proposer._refusals == ["Too long."]
            judges = improver._judge._score.__self__._engine_for(SessionsInMemory())
            assert judges._inner is engine
            # the same models and limits as the real reviews of now
            assert engine.settings == made[2].settings
            assert improver._judge._replay.__self__._settings.limits == engine.settings.limits
        assert engine.closed == 1
        first = {"review-find.md": "Old."}
        async with deps.improvements._make_improver(Order(5, [], first)) as improver:
            assert isinstance(improver._proposer, StoredFirst)


async def test_saved_settings_are_for_the_next_improvement_and_not_for_the_one_that_runs(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def works(*_: object) -> None:
        await asyncio.Event().wait()

    async def enough(_: object) -> tuple[int, list[tuple[dict[str, str], int]]]:
        return 5, [({"need": "nothing"}, 1)]

    monkeypatch.setattr(PromptImprover, "improve", works)
    monkeypatch.setattr(ImprovementTable, "new_reviews", enough)
    path = tmp_path / "meridian.toml"
    text = _config_text(test_dsn, tmp_path)
    path.write_text(text.replace("[agents]\n", "[agents]\nimprove_after = 5\n"))
    async with AsyncExitStack() as stack:
        deps = await prepare(
            load_config(path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            config_path=path,
            make_engine=lambda settings: RecordingEngine(settings, []),  # type: ignore[arg-type,return-value]
        )
        assert deps.improvements is not None and deps.settings is not None
        first = await deps.improvements.start(operator("human:tester"))
        out = await deps.settings.read()
        body = SettingsIn(**out.model_dump(include=set(SettingsIn.model_fields)))
        body.agents.improve_after, body.agents.improve_rounds = 6, 3
        await deps.settings.save(body)

        now = await deps.improvements.readiness()
        assert now.running is not None and not now.automatic
        assert (now.running.rounds, now.rounds, now.needed) == (12, 3, 6)
        await deps.improvements.stop(first)
        with pytest.raises(NotReady, match="5 of 6"):
            await deps.improvements.start(operator("human:tester"))
        body = SettingsIn(**{**body.model_dump(), "version": (await deps.settings.read()).version})
        body.agents.improve_after, body.agents.improve_start = 5, "automatic"
        await deps.settings.save(body)
        assert (await deps.improvements.readiness()).automatic
        await deps.improvements.start(operator("human:tester"))
        assert [row.rounds for row in await deps.improvements.list()] == [3, 12]


async def test_a_saved_swift_switch_is_for_the_next_run_and_the_app_tests_change_at_once(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    path = tmp_path / "meridian.toml"
    path.write_text(
        _config_text(test_dsn, tmp_path) + f'\n[development]\nwork_dir = "{tmp_path / "work"}"\n'
        '[development.coder]\nsmall = "sonnet"\nstandard = "sonnet"\ncomplex = "opus"\n',
        encoding="utf-8",
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(
            load_config(path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            config_path=path,
            make_engine=lambda settings: RecordingEngine(settings, []),  # type: ignore[arg-type,return-value]
        )
        assert deps.development is not None and deps.settings is not None
        going = deps.development._job  # what a run that started before the save holds
        out = await deps.settings.read()
        body = SettingsIn(**out.model_dump(include=set(SettingsIn.model_fields)))
        assert body.development is not None and body.development.swift_temp_folder
        body.development.swift_temp_folder = False
        await deps.settings.save(body)
        after = deps.development._job  # what the next run takes
        assert going is not None and after is not None
        assert going.settings.swift_temp_folder and not after.settings.swift_temp_folder
        # the app tests differ: a save is for a run that goes too (MERIDIAN-280)
        assert going.app_tests is not None and not going.app_tests.on
        body.version = (await deps.settings.read()).version
        body.development.app_tests_outside_sandbox = True
        before = path.read_bytes()
        deps.development._working = 1  # a run works: its agent could be the one that asks
        with pytest.raises(SettingsRefused, match="only when no run works"):
            await deps.settings.save(body)
        assert path.read_bytes() == before and not going.app_tests.on
        deps.development._working = 0
        await deps.settings.save(body)
        assert going.app_tests.on
        # The owner puts "false" in the file by hand, sees "off" on the page and presses Save:
        # the save changes no byte, and the live switch must follow the file.
        text = path.read_text(encoding="utf-8")
        off = text.replace("app_tests_outside_sandbox = true", "app_tests_outside_sandbox = false")
        path.write_text(off, encoding="utf-8")
        out = await deps.settings.read()
        await deps.settings.save(SettingsIn(**out.model_dump(include=set(SettingsIn.model_fields))))
        assert path.read_text(encoding="utf-8") == off
        assert not going.app_tests.on
        # The other way: "true" by hand, and then a save with no edit while a run works
        path.write_text(text, encoding="utf-8")
        out = await deps.settings.read()
        deps.development._working = 1
        with pytest.raises(SettingsRefused, match="only when no run works"):
            await deps.settings.save(
                SettingsIn(**out.model_dump(include=set(SettingsIn.model_fields)))
            )
        assert not going.app_tests.on


# The page shows the refusal of the save: an agent with local ports must not open its own sandbox.
async def test_a_saved_services_switch_goes_on_only_when_no_run_works(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(services, "MACOS", True)
    path = tmp_path / "meridian.toml"
    path.write_text(
        _config_text(test_dsn, tmp_path) + f'\n[development]\nwork_dir = "{tmp_path / "work"}"\n'
        '[development.coder]\nsmall = "sonnet"\nstandard = "sonnet"\ncomplex = "opus"\n',
        encoding="utf-8",
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(
            load_config(path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            config_path=path,
            make_engine=lambda settings: RecordingEngine(settings, []),  # type: ignore[arg-type,return-value]
        )
        assert deps.development is not None and deps.settings is not None
        going = deps.development._job
        assert going is not None and going.services is not None and not going.services.on
        out = await deps.settings.read()
        body = SettingsIn(**out.model_dump(include=set(SettingsIn.model_fields)))
        assert body.development is not None
        body.development.local_services = True
        before = path.read_bytes()
        deps.development._working = 1
        with pytest.raises(SettingsRefused, match="^Docker and local services can go on only"):
            await deps.settings.save(body)
        assert path.read_bytes() == before and not going.services.on
        deps.development._working = 0
        await deps.settings.save(body)
        assert going.services.on


async def test_a_settings_save_gives_systems_the_new_sextant(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    sextant = f'\n[sextant]\ncommand = ["{sys.executable}", "{FAKE_SEXTANT}"]\n'
    async with AsyncExitStack() as stack:
        deps, _ = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack, sextant
        )
        assert deps.systems is not None
        detail = await deps.systems.repos_view()
        assert detail.sextant_version == "9.9.9"
        assert deps.systems._time_cap == 900  # the next scan's cap, with no restart


async def test_a_settings_save_gives_systems_a_proposer_on_the_new_engine(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
        assert deps.systems is not None
        proposer = deps.systems._proposer
        assert isinstance(proposer, CheckProposer)
        assert _recorded(proposer._engine) is made[2]


async def test_the_runner_of_the_start_and_of_a_save_measures_the_real_reviews(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    made_of: list[object] = []

    def measured(store: object) -> object:
        made_of.append(store)
        return measured

    monkeypatch.setattr(serve_module, "measured_reviews", measured)
    async with AsyncExitStack() as stack:
        deps, _ = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
        assert [type(store) for store in made_of] == [MeridianStore] * 2
        appraiser = deps.coordinator._runner._appraiser
        assert appraiser._on_judged is measured


async def test_a_settings_save_gives_the_pin_pass_a_proposer_on_the_new_engine(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
        )
        assert deps.pin_pass is not None
        proposer = deps.pin_pass._propose
        assert isinstance(proposer, PinProposer)
        assert _recorded(proposer._engine) is made[2]


GITHUB = IssuesTarget("github.com", "acme/api")
PLANE = IssuesTarget("app.plane.so", "acme/p1")


async def test_prepare_builds_the_tickets_with_the_trackers_and_closes_their_client(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
        trackers={
            "github.com": TrackerSettings(
                "github.com", TICKET_SYSTEMS["github"], "https://api.github.com", "g"
            ),
            "app.plane.so": TrackerSettings(
                "app.plane.so", TICKET_SYSTEMS["plane"], "https://api.plane.so", "p"
            ),
        },
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        assert deps.tickets is not None
        github, plane = deps.tickets._tracker_for(GITHUB), deps.tickets._tracker_for(PLANE)
        assert isinstance(github, GitHubTracker) and isinstance(plane, PlaneTracker)
        assert (github._token, plane._token) == ("g", "p")
        assert github._client is plane._client  # one client for every tracker
        assert not github._client.is_closed
    assert github._client.is_closed


async def test_a_settings_save_keeps_the_start_token(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    command = f'["{sys.executable}", "-c", "print(\'start-token\')"]'
    tracker = f'\n[[trackers]]\nhost = "github.com"\nkind = "github"\ntoken_command = {command}\n'
    async with AsyncExitStack() as stack:
        deps, _ = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack, at_start=tracker
        )
        # the save parses without running token_command (its token is empty); the trackers
        # stay those of the start
        assert deps.tickets is not None
        github = deps.tickets._tracker_for(GITHUB)
        assert isinstance(github, GitHubTracker) and github._token == "start-token"


DEVELOPMENT = """
[development]
work_dir = "{work}"

[development.coder]
small = "sonnet"
standard = "sonnet"
complex = "opus"
"""


async def test_a_settings_save_gives_development_a_new_engine_and_the_new_settings(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    work = DEVELOPMENT.format(work=tmp_path / "work")
    async with AsyncExitStack() as stack:
        deps, made = await _save_through_the_api(
            test_dsn, scratch_schema, binnacle_schema, tmp_path, stack, work
        )
        dev = deps.development
        assert dev is not None and dev._job is not None  # set up by the save
        assert (
            _recorded(dev._job.engine) is made[3]
            and dev._job.settings.work_dir == tmp_path / "work"
        )
        assert tmp_path / "meridian.toml" in dev._job.workspaces.deny_read(uuid4())
        await dev.wait_idle()
        await asyncio.sleep(0.05)  # the old engine closes when no run goes
        # [runner, development] at the start, then the same pair again; the old pair closes
        assert [e.closed for e in made] == [1, 1, 0, 0]
    assert [e.closed for e in made] == [1, 1, 1, 1]


async def test_development_refuses_the_configuration_and_its_token_files(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    token = tmp_path / "github.token"
    token.write_text("t\n", encoding="utf-8")
    at_start = DEVELOPMENT.format(work=tmp_path / "work")
    at_start += f'[[trackers]]\nhost = "github.com"\nkind = "github"\ntoken_file = "{token}"\n'
    config = tmp_path / "meridian.toml"
    config.write_text(_config_text(test_dsn, tmp_path) + at_start, encoding="utf-8")
    async with AsyncExitStack() as stack:
        deps = await prepare(
            load_config(config), stack, schema_name=scratch_schema,
            binnacle_schema=binnacle_schema, config_path=config,
        )  # fmt: skip
        assert deps.development is not None and deps.development._job is not None
        assert {config, token} <= set(deps.development._job.workspaces.deny_read(uuid4()))


async def test_prepare_builds_development_that_is_not_set_up_and_does_not_start_it(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        assert deps.development is not None and deps.development._job is None
        assert deps.development._poll is None  # only `serve` starts it
        # the work order page reads the texts of its decisions
        assert deps.development._section._promoted is deps.promoted is not None
        assert deps.deferrals is not None and deps.deferrals is deps.development._deferrals
        # a marked project starts nothing, and a mark pauses its development (MERIDIAN-276)
        assert deps.projects is not None and deps.projects._development is deps.development
        assert deps.development._hold == deps.projects.hold


async def test_a_stop_during_a_run_ends_at_once_and_leaves_the_run_interrupted(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    started = asyncio.Event()
    task = asyncio.create_task(
        _serve(
            config, "127.0.0.1", 0, schema_name=scratch_schema, binnacle_schema=binnacle_schema,
            server=StubServer(started),
        )
    )  # fmt: skip
    await asyncio.wait_for(started.wait(), 20)
    store = MeridianStore(test_dsn, scratch_schema)
    try:
        doc = await AuthoringService(store, load_declaration()).create_document(
            doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
            brief_proposal="q", actor=operator(),
        )  # fmt: skip
        run = NewRun(
            plan_id=uuid4(), plan_revision_id=uuid4(), component="orders", work_order="WO-1",
            title="T", repo_id=uuid4(), branch="meridian/wo-1", base_ref="main", tier="standard",
        )  # fmt: skip
        await store.start_development(doc.id, 1, [run])
        taken = await store.take_waiting(1)  # a run that goes: `coding`, with no task behind it
        assert taken is not None and taken.state == "coding"
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(task, 20)
        after = await store.dev_run(taken.id)
        assert after is not None and after.state == "interrupted"
        assert after.stop_reason == "Meridian stopped"
    finally:
        await store.aclose()


async def _ratified_with_an_item(test_dsn: str, scratch_schema: str) -> None:
    """A ratified PRD with one item that no appraisal has judged."""
    store = MeridianStore(test_dsn, scratch_schema)
    try:
        await store.apply_migrations()
        service = AuthoringService(store, load_declaration())
        doc = await service.create_document(
            doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
            brief_proposal="q", actor=operator(),
        )  # fmt: skip
        item = {"kind": "question", "rating": "advisory", "section": "goals", "item": None,
                "note": "Who?", "session": "s-draft"}  # fmt: skip
        content = {
            "narrative": {"business-problem": ["Orders get lost."], "product-description": ["T."]},
            "structured": {
                "personas": [{"name": "Clerk", "description": "Packs orders."}],
                "goals": [{"label": "G1", "outcome": "No lost orders", "success_metric": "0"}],
            },
            "review_items": [item],
        }
        draft = await service.submit_draft(doc.id, content, agent())
        await service.save(doc.id, base_seq=None, proposal_id=draft.id, actor=operator())
        latest = (await service.document_view(doc.id)).latest_revision
        assert latest is not None
        run = await service.start_run(doc.id, "review", latest.id)
        nothing = {"new_items": [], "replies": [], "answered": [], "judgements": []}
        await service.apply_review(
            doc.id, nothing, agent(), run_id=run.id, attempts=1, usage={}, started_at=run.started_at
        )
        await service.ratify(doc.id, revision_seq=latest.seq, actor=operator())
    finally:
        await store.aclose()


class AppraisingEngine:
    """Its one session, of the appraisal, never answers. `calls`: what it was asked."""

    def __init__(self, calls: list[str], turning: asyncio.Event) -> None:
        self._calls, self._turning = calls, turning

    async def open_session(self, *, verb: str, **_: object) -> "AppraisingEngine":
        self._calls.append(verb)
        return self

    async def turn(self, _prompt: str) -> None:
        self._turning.set()
        await asyncio.Event().wait()

    async def close(self) -> None:
        self._calls.append("session closed")

    async def aclose(self) -> None:
        self._calls.append("engine closed")


async def test_a_start_appraises_what_is_left_and_a_stop_does_not_wait_for_it(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(serve_module, "SHUTDOWN_WAIT_SECONDS", 1.0)
    await _ratified_with_an_item(test_dsn, scratch_schema)
    calls: list[str] = []
    turning = asyncio.Event()
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    server = StubServer(asyncio.Event())
    task = asyncio.create_task(
        _serve(
            config, "127.0.0.1", 0, schema_name=scratch_schema, binnacle_schema=binnacle_schema,
            server=server,
            make_engine=lambda _: AppraisingEngine(calls, turning),  # type: ignore[arg-type,return-value]
        )
    )  # fmt: skip
    try:
        await asyncio.wait_for(turning.wait(), 20)
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 20)
    # development's engine closes first; the session closes before its own engine
    assert calls == ["appraise", "engine closed", "session closed", "engine closed"]
    assert "Runs still working" not in caplog.text
    assert [r for r in caplog.records if r.levelname == "ERROR"] == []


async def test_a_second_serve_on_the_same_database_stops_and_changes_no_run(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path, dropped: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    watched: list[Improvements] = []
    monkeypatch.setattr(Improvements, "watch", lambda one: watched.append(one))
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )
    started = asyncio.Event()
    first = asyncio.create_task(
        _serve(
            config, "127.0.0.1", 0, schema_name=scratch_schema, binnacle_schema=binnacle_schema,
            server=StubServer(started),
        )
    )  # fmt: skip
    await asyncio.wait_for(started.wait(), 20)
    store = MeridianStore(test_dsn, scratch_schema)
    try:
        doc = await AuthoringService(store, load_declaration()).create_document(
            doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
            brief_proposal="q", actor=operator(),
        )  # fmt: skip
        run = NewRun(
            plan_id=uuid4(), plan_revision_id=uuid4(), component="orders", work_order="WO-1",
            title="T", repo_id=uuid4(), branch="meridian/wo-1", base_ref="main", tier="standard",
        )  # fmt: skip
        await store.start_development(doc.id, 1, [run])
        taken = await store.take_waiting(1)  # a run of the first serve
        assert taken is not None
        await ImprovementTable(store).add(running_improvement())  # also of the first one
        review = await store.start_run(doc.id, "draft", None, None)
        await store.start_ticket_run(doc.id)
        repo = await store.add_repo((tmp_path / "none.git").as_uri(), "main", None, "none")
        [scan] = await store.queue_scans([repo.id])
        dropped.clear()
        second = asyncio.Event()
        with pytest.raises(DevelopmentLocked, match=LOCKED):
            await asyncio.wait_for(
                _serve(
                    config, "127.0.0.1", 0, schema_name=scratch_schema,
                    binnacle_schema=binnacle_schema, server=StubServer(second),
                ),
                20,
            )  # fmt: skip
        assert not second.is_set()  # it never serves
        assert len(watched) == 1  # only the first one starts an improvement by itself
        after = await store.dev_run(taken.id)
        assert after is not None and after.state == "coding"
        assert dropped == []  # the reviews of the improvement are at work in their schemas
        assert [row.state for row in await ImprovementTable(store).all()] == ["running"]
        assert (await store.get_run(review.id)).state == "running"
        assert not await store.start_ticket_run(doc.id)  # its guard is still there
        [(_, last)] = (await store.last_scans([repo.id])).values()
        assert last is not None and (last.id, last.state) == (scan.id, "queued")
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(first, 20)
    finally:
        await store.aclose()


def test_the_cli_names_the_other_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "meridian.toml"
    path.write_text(
        f'dsn = "postgresql://x/y_test"\noperator = "human:t"\nscratch_dir = "{tmp_path}/s"\n'
        '[agents.profiles.default]\nbackend = "claude"\nmodel = "m"\n'
    )

    def locked(*_args: object) -> None:
        raise DevelopmentLocked(LOCKED)

    monkeypatch.setattr("meridian.adapters.cli.serve.serve", locked)
    assert main(["serve", "--config", str(path)]) == EXIT_USAGE
    assert capsys.readouterr().err == f"meridian: {LOCKED}\n"


def test_build_runner_gives_each_configuration_value_to_the_settings(tmp_path: Path) -> None:
    """Each value is not the default of `RunnerSettings`, so a missing line shows."""
    limits = {"default": Limits(time_cap_seconds=5.0)}
    config = MeridianConfig(
        dsn="unused",
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
        web_lookups=True,
        source_refs={"app": "develop"},
        prompt_chars=11,
        read_chars=12,
        limits=limits,
        consistency_pass=False,
        rating_pass=True,
        explain_pass=True,
        completeness_pass=True,
        examples_pass=True,
        owner_brief_pass=True,
        appraisal=False,
        research_skip="rule",
    )
    runner, _ = build_runner(
        config, MagicMock(), load_declaration(), MagicMock(), MagicMock(), lambda _: MagicMock()
    )
    assert runner.settings == RunnerSettings(
        web_lookups=True,
        source_refs={"app": "develop"},
        prompt_chars=11,
        read_chars=12,
        limits=limits,
        consistency_pass=False,
        rating_pass=True,
        explain_pass=True,
        completeness_pass=True,
        examples_pass=True,
        owner_brief_pass=True,
        appraisal=False,
        research_skip="rule",
    )
    assert RunnerSettings() != runner.settings and not any(
        getattr(RunnerSettings(), f.name) == getattr(runner.settings, f.name)
        for f in dataclasses.fields(RunnerSettings)
    )


@pytest.fixture
def no_telemetry_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`serve` removes variables, so the whole environment is put back. The providers and the
    propagator are global, so they stay out of the other tests of this process."""
    monkeypatch.setattr("opentelemetry.metrics.set_meter_provider", lambda _provider: None)
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", lambda _provider: None)
    monkeypatch.setattr("opentelemetry.propagate.set_global_textmap", lambda _propagator: None)
    before = dict(os.environ)
    for name in before:
        if name.startswith(("OTEL_", "LANGFUSE_", "MERIDIAN_OTEL_", "MERIDIAN_LANGFUSE_")):
            del os.environ[name]
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.mark.parametrize(
    ("env", "given"),
    [
        ({}, ("meridian", False, False)),
        ({"OTEL_SERVICE_NAME": ""}, ("meridian", False, False)),
        ({"OTEL_SERVICE_NAME": "mine", "MERIDIAN_OTEL_TEXT": "1"}, ("mine", True, False)),
        ({"MERIDIAN_LANGFUSE_TEXT": "1"}, ("meridian", False, True)),
        ({"MERIDIAN_OTEL_TEXT": "", "MERIDIAN_LANGFUSE_TEXT": "0"}, ("meridian", False, False)),
        (
            {"MERIDIAN_OTEL_TEXT": "true", "MERIDIAN_LANGFUSE_TEXT": "yes"},
            ("meridian", False, False),
        ),
    ],
)
@pytest.mark.parametrize("text", [False, True])
def test_serve_has_telemetry_from_its_start_to_its_end(
    no_telemetry_settings: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    given: tuple[str, bool, bool],
    text: bool,
) -> None:
    calls: list[object] = []

    def setup(*, service_name: str, otel_text: bool, langfuse_text: bool) -> SimpleNamespace:
        calls.append((service_name, otel_text, langfuse_text))
        return SimpleNamespace(text=text, close=lambda: calls.append("closed"))

    async def run(*_args: object, make_engine: Any, **_options: object) -> None:
        engine_settings = EngineSettings(tmp_path, {"default": AgentProfile("claude", "m")})
        calls.append(make_engine(engine_settings))
        raise RuntimeError("the server ended")

    monkeypatch.setattr(serve_module, "set_up_logs", lambda _env: calls.append("logs"))
    monkeypatch.setattr("meridian.adapters.cli.telemetry.setup_telemetry", setup)
    monkeypatch.setattr(serve_module, "TradewindEngine", lambda settings: settings.trace_text)
    monkeypatch.setattr(serve_module, "_serve", run)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match="the server ended"):
        serve_module.serve(MagicMock(), "127.0.0.1", 0)
    assert calls == ["logs", given, text, "closed"]


@pytest.mark.parametrize(
    ("wrong", "warnings"),
    [
        ("OTEL_EXPORTER_OTLP_ENDPOINT", []),  # the SDK looks at the address when it sends
        (
            "LANGFUSE_SAMPLE_RATE",
            ["telemetry: the setup failed (ValueError), the program runs without it"],
        ),
    ],
)
def test_serve_runs_with_a_wrong_telemetry_setting(
    no_telemetry_settings: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    wrong: str,
    warnings: list[str],
) -> None:
    ran = []

    async def run(*_args: object, **_options: object) -> None:
        ran.append(True)

    monkeypatch.setattr(serve_module, "_serve", run)
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "k3y")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "k3y")
    monkeypatch.setenv(wrong, "s3cret")
    serve_module.serve(MagicMock(), "127.0.0.1", 0)
    assert ran == [True]
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == warnings
    assert "s3cret" not in caplog.text and "k3y" not in caplog.text


@pytest.mark.parametrize("base_url", ["http://127.0.0.1:9", "a wrong address"])
def test_the_engine_of_a_document_session_gets_no_telemetry_variable(
    no_telemetry_settings: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base_url: str
) -> None:
    engines: list[dict[str, str]] = []

    def popen(*_args: object, env: dict[str, str], **_options: object) -> None:
        engines.append(env)
        raise OSError("no engine in a test")

    async def run(*_args: object, make_engine: Any, **_options: object) -> None:
        profiles = {"default": AgentProfile("codex", "m")}
        engine = make_engine(EngineSettings(tmp_path / "scratch", profiles))
        session = await engine.open_session(
            session_id=str(uuid4()), system_prompt="s", output_schema={"type": "object"}
        )
        with monkeypatch.context() as patch:
            patch.setattr(engine._tw._config.defaults.retry, "max_attempts", 0)  # else 14 s
            patch.setattr(subprocess, "Popen", popen)
            await session.turn("p")
        await session.close()
        await engine.aclose()

    monkeypatch.setattr(serve_module, "_serve", run)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LANGFUSE_BASE_URL", base_url)
    for name in (
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
        "OTEL_EXPORTER_OTLP_CLIENT_KEY",
    ):
        monkeypatch.setenv(name, "k3y")
    serve_module.serve(MagicMock(), "127.0.0.1", 0)
    assert engines
    for env in engines:
        assert "PATH" in env
        assert [n for n in env if n.startswith(("OTEL_EXPORTER_OTLP_", "LANGFUSE_"))] == []


async def judged_frd(store: MeridianStore, case: ReviewCase) -> None:
    """The documents of `case` as the owner's, with a judged full review of the FRD."""
    declaration = load_declaration()
    service = AuthoringService(store, declaration)
    replay = ReviewReplay(MagicMock(), MagicMock(), declaration, RunnerSettings())
    frd = await replay._copy(service, store, case.documents)  # as a replay stores them
    run = await service.start_run(frd.document_id, "review", frd.id)
    await service.succeed_run(run.id, frd.document_id, 1, {"review_scope": "full"})
    await store.add_appraisals(
        [
            AppraisalRow(
                id=uuid4(),
                document_id=frd.document_id,
                view="round",
                run_id=run.id,
                thread_id=None,
                session_id="appraiser-1",
                topic="",
                reason="",
                quote="",
                need=None,
                document=None,
                form=None,
                missed=None,
                threads=(),
                sure=True,
                created_at=datetime.now(UTC),
            )
        ]
    )


async def test_an_improvement_reads_the_real_documents_of_now(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    [control] = [c for c in control_cases() if c.name == "shift-swap-frd"]
    prd, frd = control.documents
    mine = dataclasses.replace(
        control,
        documents=(
            dataclasses.replace(
                prd, title="Payroll of Initech"
            ),  # not the family of a control case
            dataclasses.replace(frd, title="Payroll export of Initech"),
        ),
    )
    store = MeridianStore(test_dsn, scratch_schema)
    texts = part_texts(REVIEW_PARTS)
    first = texts | {"review-find.md": "As in Payroll export of Initech."}
    written = Proposal(texts, "Written by the agent.")

    async def write(*_: object) -> Proposal:
        return written

    monkeypatch.setattr(PromptProposer, "propose", write)
    try:
        async with AsyncExitStack() as stack:
            deps, _ = await _save_through_the_api(
                test_dsn, scratch_schema, binnacle_schema, tmp_path, stack
            )
            assert deps.improvements is not None
            async with deps.improvements._make_improver(Order(5, [], first)) as improver:
                assert improver._cases == control_cases()
                tried = await improver._proposer.propose(texts, {})
                assert tried.texts == first  # no document in use has the title
            await judged_frd(store, mine)
            async with deps.improvements._make_improver(Order(5, [], first)) as improver:
                names = [c.name for c in improver._cases]
                assert "real-frd" in names and "shift-swap-frd" not in names
                stored = improver._proposer
                assert isinstance(stored, StoredFirst)
                proposer = stored._proposer
                assert isinstance(proposer, PromptProposer)
                assert stored._cases == improver._cases == proposer._cases
                # the text with the title is refused: it is not tried
                assert await stored.propose(texts, {}) is written
    finally:
        await store.aclose()
