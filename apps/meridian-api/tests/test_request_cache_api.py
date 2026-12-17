"""Each page request has its own cache, and the document list reads the runs in one query
(MERIDIAN-128)."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import FakeEngine
from psycopg import sql
from test_documents import NEW
from test_slice2 import BLOCK, detail, ready

from meridian.adapters.api import AppDeps
from meridian.adapters.store import MeridianStore
from meridian.application import request_cache
from meridian.application.request_cache import MISSING, RequestCache


@pytest.fixture
def caches(
    meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> list[RequestCache | None]:
    """The open cache at each `get_document` of the store."""
    seen: list[RequestCache | None] = []
    get_document = meridian_store.get_document

    async def spy(document_id: UUID) -> Any:
        seen.append(request_cache._open.get())
        return await get_document(document_id)

    monkeypatch.setattr(meridian_store, "get_document", spy)
    return seen


def is_closed(cache: RequestCache | None) -> bool:
    """A closed cache keeps nothing."""
    assert cache is not None
    cache.put("a key", "a value")
    return cache.get("a key") is MISSING


async def new_document(deps: AppDeps, title: str) -> UUID:
    doc = await deps.service.create_document(
        doc_type="prd", actor=deps.operator, **{**NEW, "title": title}
    )
    return doc.id


async def test_only_a_get_has_a_cache(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    deps: AppDeps,
    caches: list[RequestCache | None],
) -> None:
    doc_id = await ready(client, engine, deps)

    caches.clear()
    await detail(client, doc_id)
    assert caches and None not in caches
    assert len({id(c) for c in caches}) == 1

    caches.clear()
    put = await client.put(
        f"/documents/{doc_id}/blocks/{BLOCK[0]}", json={"markdown": "Edited.", "base_seq": 1}
    )
    assert put.status_code == 200, put.text
    assert caches and set(caches) == {None}

    caches.clear()
    post = await client.post(f"/documents/{doc_id}/revise", json={"note": "tighten"})
    assert post.status_code == 202, post.text
    assert caches and set(caches) == {None}


async def test_a_page_after_a_save_shows_the_new_text(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    assert (await detail(client, doc_id))["revision"]["seq"] == 1
    saved = await client.put(
        f"/documents/{doc_id}/blocks/{BLOCK[0]}", json={"markdown": "Edited.", "base_seq": 1}
    )
    assert saved.status_code == 200, saved.text
    shown = await detail(client, doc_id)
    assert shown["revision"]["seq"] == 2
    assert shown["sections"][0]["blocks"][0]["markdown"] == "Edited."


async def test_the_cache_is_closed_after_a_404(
    client: httpx.AsyncClient, caches: list[RequestCache | None]
) -> None:
    assert (await client.get(f"/documents/{uuid4()}")).status_code == 404
    assert is_closed(caches[-1])


async def test_the_cache_is_closed_after_an_error(
    client: httpx.AsyncClient, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[RequestCache | None] = []

    async def broken(_: UUID) -> None:
        seen.append(request_cache._open.get())
        raise RuntimeError("the database is gone")

    monkeypatch.setattr(meridian_store, "get_document", broken)
    assert (await client.get(f"/documents/{uuid4()}")).status_code == 500
    assert is_closed(seen[-1])


async def test_the_list_shows_the_newest_run_of_a_document_when_it_works(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    works, idle, ended = [await new_document(deps, t) for t in ("Works", "Idle", "Ended")]
    run = await deps.service.start_run(works, "draft", None)
    await deps.service.start_run(ended, "draft", None)
    async with meridian_store.pool.connection() as conn:
        for doc_id, state, age in ((works, "succeeded", "-1 hour"), (ended, "failed", "1 hour")):
            await conn.execute(
                sql.SQL(
                    "INSERT INTO {}.agent_run (id, document_id, verb, state, reason, attempts,"
                    " started_at, ended_at) VALUES (%s, %s, 'draft', %s, %s, 1,"
                    " now() + %s::interval, now() + %s::interval)"
                ).format(sql.Identifier(meridian_store.schema_name)),
                (uuid4(), doc_id, state, "It failed" if state == "failed" else None, age, age),
            )

    rows = {r["id"]: r["running_run"] for r in (await client.get("/documents")).json()}
    assert rows[str(works)]["id"] == str(run.id)
    assert rows[str(idle)] is None
    assert rows[str(ended)] is None
    assert [r.id for r in await deps.service.running_runs()] == [run.id]


@pytest.mark.parametrize("next_id", [-1, 1])
async def test_the_list_and_the_runs_agree_on_two_runs_of_equal_age(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore, next_id: int
) -> None:
    """A failed run that started with the working one: the smaller id is the newest run."""
    doc_id = await new_document(deps, "Order Tracker")
    run = await deps.service.start_run(doc_id, "draft", None)
    async with meridian_store.pool.connection() as conn:
        await conn.execute(
            sql.SQL(
                "INSERT INTO {s}.agent_run (id, document_id, verb, state, reason, attempts,"
                " started_at, ended_at) SELECT %s, document_id, verb, 'failed', 'It failed', 1,"
                " started_at, started_at FROM {s}.agent_run WHERE id = %s"
            ).format(s=sql.Identifier(meridian_store.schema_name)),
            (UUID(int=run.id.int + next_id), run.id),
        )

    newest = (await deps.service.runs_for(doc_id))[0]
    assert newest.state == ("failed" if next_id < 0 else "running")
    (row,) = (await client.get("/documents")).json()
    shown = row["running_run"]
    assert (shown and shown["id"]) == (str(newest.id) if newest.state == "running" else None)


async def test_a_changed_cached_result_is_noted(
    meridian_store: MeridianStore, deps: AppDeps, changed_reads: list[str]
) -> None:
    doc_id = await new_document(deps, "Order Tracker")
    await deps.service.start_run(doc_id, "draft", None, sources={"read": ["a"]})
    with request_cache.request_cache():
        (run,) = await meridian_store.runs_for(doc_id)
        await meridian_store.get_document(doc_id)
        assert run.sources is not None
        run.sources["read"] = []
    assert changed_reads == ["runs_for"]
    changed_reads.clear()  # this change was on purpose
