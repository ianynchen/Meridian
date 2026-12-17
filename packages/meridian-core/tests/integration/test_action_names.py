"""The service refuses an unknown action before the run row; the database has no list of
names (migration 0047)."""

import asyncio
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, new_prd, runner
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants.actions.base import Action
from meridian.application.assistants.actions.table import ACTIONS
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def add_simplify(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ACTIONS, "simplify", Action(name="simplify", agent_type="editor"))


# "rate" is a session inside a run: it has no run row.
@pytest.mark.parametrize("name", ["simplfy", "rate"])
async def test_an_unknown_action_is_refused_before_the_row(
    service: AuthoringService, name: str
) -> None:
    doc_id = await new_prd(service)
    runner(service, FakeEngine([]))
    with pytest.raises(ValueError, match=f"unknown action '{name}'"):
        await service.start_run(doc_id, name, None)
    assert await service.runs_for(doc_id) == []


async def test_the_database_takes_a_name_that_no_migration_knows(
    service: AuthoringService, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = await new_prd(service)
    runner(service, FakeEngine([]))
    add_simplify(monkeypatch)  # after the wiring: the service sees the live table
    assert (await service.start_run(doc_id, "simplify", None)).verb == "simplify"


def _migrate(store: MeridianStore, action: str) -> None:
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0047-no-verb-list")
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


async def _checks(store: MeridianStore) -> list[tuple[str, bool]]:
    """The name and `convalidated` of each CHECK on `agent_run.verb`."""
    async with store._tx() as conn:
        cur = await conn.execute(
            store._q(
                "SELECT conname, convalidated FROM pg_constraint WHERE contype = 'c'"
                " AND conrelid = '{s}.agent_run'::regclass"
                " AND pg_get_constraintdef(oid) LIKE '%%verb = ANY%%'"
            ),
            (),
        )
        return [(row["conname"], row["convalidated"]) for row in await cur.fetchall()]


@pytest.mark.fresh_schema
async def test_migration_0047_rolls_back_with_an_unknown_name_and_applies_again(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id: UUID = await new_prd(service)
    runner(service, FakeEngine([]))
    add_simplify(monkeypatch)
    await service.start_run(doc_id, "simplify", None)
    assert await _checks(meridian_store) == []

    await asyncio.to_thread(_migrate, meridian_store, "rollback")  # the row stays: NOT VALID
    assert await _checks(meridian_store) == [("agent_run_verb_check", False)]

    await asyncio.to_thread(_migrate, meridian_store, "apply")
    assert await _checks(meridian_store) == []
