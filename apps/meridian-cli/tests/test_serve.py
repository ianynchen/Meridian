"""`meridian serve`: the preparation before the server (no server is started)."""

from contextlib import AsyncExitStack
from pathlib import Path

from meridian.adapters.cli import build_parser
from meridian.adapters.cli.config import MeridianConfig
from meridian.adapters.cli.serve import prepare
from meridian.adapters.store import MeridianStore
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import load_declaration


def test_serve_arguments() -> None:
    args = build_parser().parse_args(["serve"])
    assert (args.host, args.port, args.config) == ("127.0.0.1", 8000, None)


async def test_prepare_migrates_and_fails_running_runs(
    test_dsn: str, scratch_schema: str, tmp_path: Path
) -> None:
    config = MeridianConfig(
        dsn=test_dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        models={"standard": "claude-sonnet-5-5"},
    )
    async with AsyncExitStack() as stack:
        deps = await prepare(config, stack, schema_name=scratch_schema)
        assert deps.operator.id == "tester"
        assert deps.portal_origin == "http://localhost:3000"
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
        deps = await prepare(config, stack, schema_name=scratch_schema)
        row = await deps.service.get_run(run.id)
        assert (row.state, row.reason) == ("failed", "Meridian restarted")
