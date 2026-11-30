"""`meridian serve`: the preparation before the server (no server is started)."""

import asyncio
import os
import signal
from contextlib import AsyncExitStack
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.adapters.cli import build_parser
from meridian.adapters.cli.config import MeridianConfig
from meridian.adapters.cli.serve import _serve, allowed_hosts, prepare
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import AgentProfile
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.sweep import Draft, SweepItem


def test_serve_arguments() -> None:
    args = build_parser().parse_args(["serve"])
    assert (args.host, args.port, args.config) == ("127.0.0.1", 8000, None)


async def test_prepare_migrates_and_fails_running_runs(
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
        await store.aclose()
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

    monkeypatch.setattr(DraftRunner, "wait_idle", recorder("runs"))
    monkeypatch.setattr(TradewindEngine, "aclose", recorder("engine"))
    monkeypatch.setattr(MeridianStore, "aclose", recorder("store"))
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
    assert calls == ["runs", "engine", "store"]


def test_a_loopback_bind_answers_only_the_loopback_names() -> None:
    for host in ("127.0.0.1", "localhost", "::1", "[::1]"):
        assert allowed_hosts(host) == ["127.0.0.1", "localhost", "[::1]"], host
    assert allowed_hosts("0.0.0.0") == ["*"]
