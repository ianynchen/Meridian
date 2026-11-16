"""`meridian serve`: prepare the app, then run it under uvicorn (journey slice 1, Task 7).

Everything runs on ONE event loop: `serve` calls `asyncio.run(_serve(...))`, which prepares
the dependencies and then awaits `uvicorn.Server.serve()`. The store's connection pool is
opened lazily on first use, so it is bound to that loop and no other. (`apply_migrations`
runs in a worker thread and never opens the pool.)
"""

import asyncio
import logging
from contextlib import AsyncExitStack

import uvicorn

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.cli.config import MeridianConfig
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineSettings
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

logger = logging.getLogger(__name__)

RESTART_REASON = "Meridian restarted"


async def prepare(
    config: MeridianConfig, stack: AsyncExitStack, *, schema_name: str = "meridian"
) -> AppDeps:
    """Everything before the server: migrate, fail runs a restart interrupted, build deps.

    The store, the runner's tasks and the engine are registered on `stack`, so closing the
    stack waits for running drafts and then closes the engine and the store.
    `schema_name` is for tests.
    """
    store = MeridianStore(config.dsn, schema_name)
    stack.push_async_callback(store.aclose)
    await store.apply_migrations()
    declaration = load_declaration()
    service = AuthoringService(store, declaration)
    failed = await service.fail_running_runs(RESTART_REASON)
    logger.info("Marked %d interrupted run(s) failed: %s", failed, RESTART_REASON)
    config.scratch_dir.mkdir(parents=True, exist_ok=True)
    engine = TradewindEngine(EngineSettings(scratch_dir=config.scratch_dir, models=config.models))
    stack.push_async_callback(engine.aclose)
    runner = DraftRunner(service, declaration, engine)
    # LIFO: runs finish first, then the engine closes, then the store.
    stack.push_async_callback(runner.wait_idle)
    return AppDeps(
        service=service,
        runner=runner,
        declaration=declaration,
        operator=operator(config.operator),
        portal_origin=config.portal_origin,
    )


async def _serve(config: MeridianConfig, host: str, port: int) -> None:
    async with AsyncExitStack() as stack:
        deps = await prepare(config, stack)
        app = make_app(deps)
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, workers=1, reload=False))
        await server.serve()


def serve(config: MeridianConfig, host: str, port: int) -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_serve(config, host, port))
