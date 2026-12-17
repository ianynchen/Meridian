"""The service refuses an unknown action before the run row; the database has no list of
names (migration 0047)."""

import asyncio
import re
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


#: The names that the rollback permits: those of 0033 and `system-review`.
_OLD_NAMES = {
    "draft",
    "revise",
    "review",
    "extract",
    "detail",
    "describe",
    "options",
    "design",
    "design-details",
    "decisions",
    "low-level-design",
    "lookup",
    "builder",
    "consistency",
    "plan",
    "plan-fix",
    "research",
    "research-skip",
    "system-review",
}


async def _checks(store: MeridianStore) -> tuple[dict[str, tuple[bool, set[str]]], set[str]]:
    """The CHECKs of `agent_run`: `convalidated` and the names of each one on `verb`, and the
    definitions of the others."""
    async with store._tx() as conn:
        cur = await conn.execute(
            store._q(
                "SELECT conname, convalidated, pg_get_constraintdef(oid) AS definition"
                " FROM pg_constraint WHERE contype = 'c'"
                " AND conrelid = '{s}.agent_run'::regclass"
            ),
            (),
        )
        rows = await cur.fetchall()
    verb = [row for row in rows if "verb = ANY" in row["definition"]]
    return (
        {
            row["conname"]: (row["convalidated"], set(re.findall("'([^']+)'", row["definition"])))
            for row in verb
        },
        {row["definition"] for row in rows if row not in verb},
    )


@pytest.mark.fresh_schema
async def test_migration_0047_rolls_back_with_an_unknown_name_and_applies_again(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id: UUID = await new_prd(service)
    runner(service, FakeEngine([]))
    add_simplify(monkeypatch)
    await service.start_run(doc_id, "simplify", None)
    on_verb, others = await _checks(meridian_store)
    assert on_verb == {}
    assert len(others) == 3  # on the state, its reason and its end: 0047 leaves them

    await asyncio.to_thread(_migrate, meridian_store, "rollback")  # the row stays: NOT VALID
    assert await _checks(meridian_store) == (
        {"agent_run_verb_check": (False, _OLD_NAMES)},
        others,
    )

    await asyncio.to_thread(_migrate, meridian_store, "apply")
    assert await _checks(meridian_store) == ({}, others)
