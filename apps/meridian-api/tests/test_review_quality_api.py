"""The review quality over HTTP (MERIDIAN-256): the report, the corrections and their refusals."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import payload
from test_page_queries import queries
from test_request_cache_api import new_document

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.store import MeridianStore
from meridian.application.identity import agent
from meridian.application.ports import AgentSessionRow, AppraisalRow
from meridian.application.review_quality import ReviewQuality
from meridian.domain.docmodel import ReviewItem

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
URL = "/review-quality?doc_type=prd"


@pytest.fixture
async def client(deps: AppDeps, meridian_store: MeridianStore) -> AsyncIterator[httpx.AsyncClient]:
    quality = ReviewQuality(meridian_store, meridian_store)
    app = make_app(replace(deps, review_quality=quality))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def judged(deps: AppDeps, store: MeridianStore) -> tuple[UUID, dict[str, AppraisalRow]]:
    """A new PRD with one judged review: a result of each view."""
    doc_id = await new_document(deps, "Acme")
    await deps.service.submit_draft(doc_id, payload(), agent())
    run = await store.start_run(doc_id, "review", None)
    await store.succeed_run(run.id, doc_id, 1, None)
    [item] = await deps.service.raise_items(
        doc_id,
        [ReviewItem.model_validate({
            "kind": "question", "rating": "advisory", "section": "goals", "note": "Who?",
            "session": f"s-{doc_id}",
        })],
        agent(),
    )  # fmt: skip
    await store.add_agent_session(
        AgentSessionRow(
            id=uuid4(), session_id=f"s-{doc_id}", run_kind="document", run_id=run.id,
            verb="review", step=None, backend="claude", model="sonnet", effort=None,
            prompts=[{"title": "review-system", "version": 10, "hash": "ab12"}], turns=1,
            outcome="answered", reason=None, usage={}, cost_usd=None, started_at=T0, ended_at=T0,
            trace_id=None, declaration=31,
        )
    )  # fmt: skip
    base = AppraisalRow(
        id=uuid4(), document_id=doc_id, view="round", run_id=run.id, thread_id=None,
        session_id="appraiser-1", topic="", reason="", quote="", need=None, document=None,
        form=None, missed=None, threads=(), sure=True, created_at=T0,
    )  # fmt: skip
    views: list[dict[str, Any]] = [
        {"view": "raised", "thread_id": item.id, "topic": "The user", "reason": "It is a fix.",
         "quote": "A user", "need": "correction", "document": "prd",
         "form": "question-for-a-correction", "sure": False},
        {"view": "missed", "thread_id": item.id, "reason": "R.", "missed": "missed"},
        {"view": "round"},
        {"view": "not-asked", "topic": "Must the mark stay?", "reason": "W.",
         "threads": (item.id,)},
        {"view": "later-text", "reason": "W.", "quote": "A library", "document": "tdd"},
    ]  # fmt: skip
    rows = [
        replace(base, id=uuid4(), created_at=T0 + timedelta(seconds=n), **view)
        for n, view in enumerate(views)
    ]
    await store.add_appraisals(rows)
    return doc_id, {r.view: r for r in rows}


async def test_the_report(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    doc_id, rows = await judged(deps, meridian_store)
    done = await client.get(URL)
    assert done.status_code == 200, done.text
    counts = {"items": 1, "useful": 0, "wrong_document": 0, "bad_question": 1, "nothing": 0,
              "not_decided": 0}  # fmt: skip
    thread = str(rows["raised"].thread_id)

    def result(view: str, **over: object) -> dict[str, object]:
        row = rows[view]
        return {
            "id": str(row.id), "view": view, "document_id": str(doc_id), "title": "Acme",
            "thread_id": None, "thread_document_id": None, "note": None, "topic": row.topic,
            "reason": row.reason, "quote": row.quote, "need": row.need, "document": row.document,
            "form": row.form, "missed": row.missed, "threads": [], "sure": row.sure,
            "corrected": None, **over,
        }  # fmt: skip

    item = {"thread_id": thread, "thread_document_id": str(doc_id), "note": "Who?"}
    assert done.json() == {
        "rows": [{"name": "Review 1", **counts, "missed": 1}],
        "prompts": [
            {"verb": "review", "prompt": "review-system", "version": 10, "hash": "ab12",
             "declaration": 31, "model": "sonnet", **counts, "useful_percent": None}
        ],
        "most_frequent": {"form": "question-for-a-correction", "count": 1},
        "not_asked": [result("not-asked", threads=[thread])],
        "later_text": [result("later-text")],
        "results": [result("missed", **item), result("raised", **item)],
        "agreement": {"corrections": 0, "same": 0},
        "verified": False,
    }  # fmt: skip


async def test_a_correction(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    _, rows = await judged(deps, meridian_store)
    good = {"need": "decision", "document": "prd", "form": "good"}
    for view, body in (
        ("raised", good), ("missed", {"missed": "nothing"}), ("not-asked", {"need": "nothing"}),
        ("later-text", {"right": True}),
    ):  # fmt: skip
        done = await client.put(f"/review-quality/{rows[view].id}/correction", json=body)
        assert done.status_code == 204, done.text
    shown = (await client.get(URL)).json()
    assert (shown["rows"][0]["useful"], shown["rows"][0]["missed"]) == (1, 0)
    assert [r["corrected"] for r in shown["results"]] == [{"missed": "nothing"}, good]
    assert (shown["not_asked"], len(shown["later_text"])) == ([], 1)
    assert shown["agreement"] == {"corrections": 2, "same": 0}


async def test_an_unknown_result_is_404(client: httpx.AsyncClient) -> None:
    done = await client.put(f"/review-quality/{uuid4()}/correction", json={"right": True})
    assert done.status_code == 404, done.text


@pytest.mark.parametrize(
    ("view", "body"),
    [
        ("raised", {}),
        ("raised", {"right": False}),
        ("raised", {"need": "maybe", "document": "prd", "form": "good"}),
        ("raised", {"missed": "missed"}),
        ("raised", {"right": True, "severity": "high"}),
        ("missed", {"need": "decision", "document": "prd", "form": "good"}),
        ("later-text", {"need": "decision"}),
        ("round", {"right": True}),
    ],
)
async def test_a_bad_body_is_422(
    client: httpx.AsyncClient,
    deps: AppDeps,
    meridian_store: MeridianStore,
    view: str,
    body: dict[str, object],
) -> None:
    doc_id, rows = await judged(deps, meridian_store)
    done = await client.put(f"/review-quality/{rows[view].id}/correction", json=body)
    assert done.status_code == 422, done.text
    assert all(r.corrected is None for r in await meridian_store.appraisals([doc_id]))


async def test_a_document_adds_no_query_to_the_report(
    client: httpx.AsyncClient, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    counts = []
    for _ in range(3):
        await judged(deps, meridian_store)
        counts.append(len(await queries(client, meridian_store, URL)))
    assert counts[0] == counts[2], counts
