"""Migration 0048 (MERIDIAN-219): a repo leaves its system, each scanned document becomes a
proposed module that notes the old system, and no system gets a member."""

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.errors import UniqueViolation
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri

pytestmark = pytest.mark.fresh_schema


@dataclass(frozen=True)
class Before:
    system_a: UUID
    system_b: UUID
    repo_a: UUID
    repo_b: UUID
    scans: int
    documents: int


def _run(store: MeridianStore, action: str, *ids: str) -> None:
    """0048 and the migrations after it that use its tables, or the migrations named."""
    backend = get_backend(_yoyo_uri(store._dsn, store.schema_name))
    wanted = ids or ("0048-modules", "0049-planned", "0053-decision-check")
    last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id in wanted)
    with backend.lock():
        if action == "rollback":
            backend.rollback_migrations(backend.to_rollback(last))
        else:
            backend.apply_migrations(backend.to_apply(last))


async def _rows(store: MeridianStore, query: str, *params: object) -> list[dict[str, Any]]:
    async with store._tx() as conn:
        cur = await conn.execute(store._q(query), params)
        return list(await cur.fetchall())


async def _count(store: MeridianStore, table: str) -> int:
    return (await _rows(store, f"SELECT count(*) AS n FROM {{s}}.{table}"))[0]["n"]


async def _system(store: MeridianStore, name: str) -> SimpleNamespace:
    """A system by SQL: `create_system` reads columns that 0049 adds."""
    system = uuid4()
    async with store._tx() as conn:
        await conn.execute(
            store._q("INSERT INTO {s}.system (id, name) VALUES (%s, %s)"), (system, name)
        )
    return SimpleNamespace(id=system)


@pytest.fixture
async def before(meridian_store: MeridianStore) -> Before:
    """System A with repo "api" (2 documents from a succeeded scan), system B with repo "api"
    and no scan, in the schema of 0047; then 0048 runs."""
    store = meridian_store
    await asyncio.to_thread(_run, store, "rollback")
    a = await _system(store, "A")
    b = await _system(store, "B")
    repo_a, repo_b, scan = uuid4(), uuid4(), uuid4()
    async with store._tx() as conn:
        for repo, system, url in (
            (repo_a, a.id, "git@h:a/api.git"),
            (repo_b, b.id, "git@h:b/api.git"),
        ):
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.system_repo (id, system_id, url, name, position)"
                    " VALUES (%s, %s, %s, 'api', 0)"
                ),
                (repo, system, url),
            )
        await conn.execute(
            store._q(
                "INSERT INTO {s}.repo_scan (id, repo_id, state, commit, sextant_version,"
                " modules) VALUES (%s, %s, 'succeeded', 'c1', '0.1', 2)"
            ),
            (scan, repo_a),
        )
        for position, name in enumerate(("api", "apps/web")):
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.repo_document (id, repo_id, scan_id, name, markdown,"
                    " position) VALUES (%s, %s, %s, %s, '# m', %s)"
                ),
                (uuid4(), repo_a, scan, name, position),
            )
    scans, documents = await _count(store, "repo_scan"), await _count(store, "repo_document")
    await asyncio.to_thread(_run, store, "apply")
    return Before(a.id, b.id, repo_a, repo_b, scans, documents)


async def _modules(store: MeridianStore, repo_id: UUID) -> list[dict[str, Any]]:
    return await _rows(store, "SELECT * FROM {s}.module WHERE repo_id = %s ORDER BY name", repo_id)


async def test_repos_lose_their_system_and_keep_their_rows(
    meridian_store: MeridianStore, before: Before
) -> None:
    rows = await _rows(meridian_store, "SELECT id, name FROM {s}.repo ORDER BY name")
    # A's first: by system.created_at
    assert [(r["id"], r["name"]) for r in rows] == [
        (before.repo_a, "api"),
        (before.repo_b, "api-2"),
    ]
    assert await _count(meridian_store, "repo_scan") == before.scans == 1
    assert await _count(meridian_store, "repo_document") == before.documents == 2
    columns = await _rows(
        meridian_store,
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_schema = %s AND table_name = 'repo'",
        meridian_store.schema_name,
    )
    assert {"system_id", "position"}.isdisjoint(c["column_name"] for c in columns)


async def test_each_scanned_document_becomes_a_proposed_module(
    meridian_store: MeridianStore, before: Before
) -> None:
    rows = await _modules(meridian_store, before.repo_a)
    assert {
        (m["name"], m["key"], m["path"], m["state"], m["proposed_system_id"]) for m in rows
    } == {
        ("api", ".", "", "proposed", before.system_a),
        ("apps/web", "apps/web", "apps/web", "proposed", before.system_a),
    }
    assert all(m["kind"] is None for m in rows)
    documents = await _rows(
        meridian_store, "SELECT module_id FROM {s}.repo_document WHERE repo_id = %s", before.repo_a
    )
    assert {d["module_id"] for d in documents} == {m["id"] for m in rows}


async def test_a_repo_with_no_scan_gets_one_proposed_module(
    meridian_store: MeridianStore, before: Before
) -> None:
    assert [
        (m["name"], m["key"], m["path"], m["state"], m["proposed_system_id"])
        for m in await _modules(meridian_store, before.repo_b)
    ] == [("api-2", None, "", "proposed", before.system_b)]


async def test_a_new_name_skips_a_name_that_a_repo_has(meridian_store: MeridianStore) -> None:
    """0035 named a clash in one system `orders-2`: a clash across systems takes the next free
    number."""
    store = meridian_store
    await asyncio.to_thread(_run, store, "rollback")
    a = await _system(store, "A")
    b = await _system(store, "B")
    rows = [(a.id, "orders", 0), (a.id, "orders-2", 1), (b.id, "orders", 0), (b.id, "orders-2", 1)]
    async with store._tx() as conn:
        for system, name, position in rows:
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.system_repo (id, system_id, url, name, position)"
                    " VALUES (%s, %s, %s, %s, %s)"
                ),
                (uuid4(), system, f"git@h:{system}/{name}.git", name, position),
            )
    await asyncio.to_thread(_run, store, "apply")
    names = await _rows(store, "SELECT name FROM {s}.repo ORDER BY name")
    assert [r["name"] for r in names] == ["orders", "orders-2", "orders-2-2", "orders-3"]


async def test_no_system_has_a_member_and_old_scans_hold_no_facts(
    meridian_store: MeridianStore, before: Before
) -> None:
    assert await _count(meridian_store, "system_module") == 0
    facts = await _rows(meridian_store, "SELECT DISTINCT facts FROM {s}.repo_scan")
    assert {r["facts"] for r in facts} == {False}


async def _old_repo(
    store: MeridianStore, system: UUID, url: str, name: str, documents: tuple[str, ...]
) -> UUID:
    """A repo in the schema of 0047 with one succeeded scan and its documents."""
    repo, scan = uuid4(), uuid4()
    async with store._tx() as conn:
        await conn.execute(
            store._q(
                "INSERT INTO {s}.system_repo (id, system_id, url, name, position)"
                " VALUES (%s, %s, %s, %s, 0)"
            ),
            (repo, system, url, name),
        )
        await conn.execute(
            store._q(
                "INSERT INTO {s}.repo_scan (id, repo_id, state, commit, sextant_version,"
                " modules) VALUES (%s, %s, 'succeeded', 'c1', '0.1', %s)"
            ),
            (scan, repo, len(documents)),
        )
        for position, document in enumerate(documents):
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.repo_document (id, repo_id, scan_id, name, markdown,"
                    " position) VALUES (%s, %s, %s, %s, '# m', %s)"
                ),
                (uuid4(), repo, scan, document, position),
            )
    return repo


async def test_the_root_document_is_the_one_named_like_the_clone_folder(
    meridian_store: MeridianStore,
) -> None:
    """The old scan named the root document by the last part of the URL (the clone folder); a
    document named like the repo is the root only when no document is named like the URL."""
    store = meridian_store
    await asyncio.to_thread(_run, store, "rollback")
    shop = (await _system(store, "shop")).id
    meridian = await _old_repo(
        store, shop, "git@h:o/Meridian.git", "meridian", ("Meridian", "apps/web")
    )
    foo = await _old_repo(store, shop, "https://h/o/foo-svc.git/", "foo", ("foo-svc", "foo"))
    await asyncio.to_thread(_run, store, "apply")
    rows = await _modules(store, meridian)
    assert {(m["name"], m["key"], m["path"]) for m in rows} == {
        ("meridian", ".", ""),
        ("apps/web", "apps/web", "apps/web"),
    }
    documents = await _rows(
        store,
        "SELECT d.name AS document, m.key FROM {s}.repo_document d"
        " JOIN {s}.module m ON m.id = d.module_id WHERE d.repo_id = %s",
        foo,
    )
    assert {(d["document"], d["key"]) for d in documents} == {("foo-svc", "."), ("foo", "foo")}
    assert {(m["name"], m["key"]) for m in await _modules(store, foo)} == {
        ("foo", "."),
        ("foo", "foo"),
    }


async def test_0049_and_its_rollback(meridian_store: MeridianStore) -> None:
    """0049 (MERIDIAN-229): planned systems, modules with no repo, `plan_record`; the rollback
    deletes the modules with no repo and turns `planned` into `confirmed`."""
    store = meridian_store
    repo = (await store.add_repo("git@h:o/a.git", "main", None, "a")).id
    system, plan, held, rat = uuid4(), uuid4(), uuid4(), uuid4()
    async with store._tx() as conn:
        await conn.execute(
            store._q("INSERT INTO {s}.system (id, name, state) VALUES (%s, 'Shop', 'planned')"),
            (system,),
        )
        for module, repo_id, name, state in (
            (plan, None, "Plan", "proposed"), (held, repo, "Held", "planned"),
        ):  # fmt: skip
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.module (id, repo_id, name, path, state, planned_by,"
                    " planned_repo) VALUES (%s, %s, %s, '', %s, %s, 'r')"
                ),
                (module, repo_id, name, state, rat),
            )
        await conn.execute(
            store._q(
                "INSERT INTO {s}.plan_record (ratification_id, document_id, entries)"
                " VALUES (%s, %s, 2)"
            ),
            (rat, rat),
        )
    async with store._tx() as conn:  # a planned name is unique like a confirmed one
        with pytest.raises(UniqueViolation):
            await conn.execute(
                store._q(
                    "INSERT INTO {s}.module (id, repo_id, name, path, state)"
                    " VALUES (%s, %s, 'Held', '', 'confirmed')"
                ),
                (uuid4(), repo),
            )
    await asyncio.to_thread(_run, store, "rollback", "0049-planned")
    rows = await _rows(store, "SELECT id, state FROM {s}.module")
    assert [(r["id"], r["state"]) for r in rows] == [(held, "confirmed")]
    columns = await _rows(
        store,
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = %s AND table_name IN ('system', 'module', 'plan_record')",
        store.schema_name,
    )
    names = {(c["table_name"], c["column_name"]) for c in columns}
    assert {("system", "state"), ("module", "planned_by"), ("module", "planned_repo")}.isdisjoint(
        names
    ) and not any(t == "plan_record" for t, _ in names)
    await asyncio.to_thread(_run, store, "apply", "0049-planned")
    assert await _count(store, "plan_record") == 0
    assert [r["state"] for r in await _rows(store, "SELECT state FROM {s}.system")] == ["confirmed"]
