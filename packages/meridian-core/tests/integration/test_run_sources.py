"""Migration 0033: the `system-review` verb and `agent_run.sources`."""

import asyncio
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

SOURCES = {"documents": {str(uuid4()): str(uuid4())}, "dependencies": 2, "scenarios": 3}


@pytest.fixture
async def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def doc(service: AuthoringService) -> UUID:
    d = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="p",
        brief_proposal="q", actor=operator(),
    )  # fmt: skip
    return d.id


async def test_a_system_review_run_stores_and_returns_its_sources(
    service: AuthoringService,
) -> None:
    doc_id = await doc(service)
    run = await service.start_run(doc_id, "system-review", None, sources=SOURCES)
    assert run.verb == "system-review" and run.sources == SOURCES
    (read,) = await service.runs_for(doc_id)
    assert read.sources == SOURCES


async def test_a_run_without_sources_has_none(service: AuthoringService) -> None:
    run = await service.start_run(await doc(service), "draft", None)
    assert run.sources is None


@pytest.mark.fresh_schema
async def test_migration_0033_rolls_back_with_a_not_valid_check(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await doc(service)
    await service.start_run(doc_id, "system-review", None, sources=SOURCES)

    def rollback() -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0033-system-review")
        with backend.lock():
            backend.rollback_migrations(backend.to_rollback(last))

    await asyncio.to_thread(rollback)  # the row of the dropped verb stays: NOT VALID
    with pytest.raises(CheckViolation):
        async with meridian_store._tx() as conn:
            await conn.execute(
                meridian_store._q(
                    "INSERT INTO {s}.agent_run (id, document_id, verb, state)"
                    " VALUES (%s, %s, 'system-review', 'running')"
                ),
                (uuid4(), doc_id),
            )
