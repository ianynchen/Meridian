"""Comments on blocks: start, reply, suggest, close (TDD slice 2, task 2)."""

import asyncio

import httpx
from conftest import FakeEngine
from test_documents import settle
from test_slice2 import BLOCK, REVIEW_ITEM, detail, ready, revise, revise_turn, turn

from meridian.adapters.api import AppDeps


async def comment(
    client: httpx.AsyncClient, doc_id: str, body: str = "Why this?"
) -> httpx.Response:
    return await client.post(f"/documents/{doc_id}/blocks/{BLOCK[0]}/comments", json={"body": body})


async def test_comment_on_a_block_appears_in_items_with_no_rating(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    made = await comment(client, doc_id)
    assert made.status_code == 201, made.text
    item = made.json()
    assert (item["kind"], item["severity"], item["state"]) == ("comment", None, "open")
    assert (item["block_id"], item["text"], item["replies"]) == (
        BLOCK[0],
        "Why this?",
        ["Why this?"],
    )
    assert (await detail(client, doc_id))["items"] == [item]


async def test_comment_on_an_unknown_block_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    unknown = await client.post(f"/documents/{doc_id}/blocks/nope/comments", json={"body": "Hello"})
    assert unknown.status_code == 400
    assert (await comment(client, doc_id, "  ")).status_code == 400


async def test_a_comment_while_a_run_works_is_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    engine.gate = asyncio.Event()
    engine.script = [turn({"new_items": [], "replies": [], "answered": [], "judgements": []})]
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 202
    assert (await comment(client, doc_id)).status_code == 409
    engine.gate.set()
    await settle(deps)


async def test_close_comment_sets_addressed(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    item = (await comment(client, doc_id)).json()
    assert (await client.post(f"/items/{item['id']}/close")).status_code == 204
    (shown,) = (await detail(client, doc_id))["items"]
    assert shown["state"] == "addressed"
    assert (await client.post(f"/items/{item['id']}/close")).status_code == 400


async def test_close_on_a_finding_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM]))
    (finding,) = shown["items"]
    assert (await client.post(f"/items/{finding['id']}/close")).status_code == 400


async def test_a_comment_never_gates_ratify(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    assert (await comment(client, doc_id)).status_code == 201
    engine.script = [turn({"new_items": [], "replies": [], "answered": [], "judgements": []})]
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 202
    await settle(deps)
    assert (await detail(client, doc_id))["gate"]["can_ratify"] is True
    ok = await client.post(f"/documents/{doc_id}/ratify", json={"revision_seq": 1})
    assert ok.status_code == 200, ok.text


async def test_reply_and_suggest_work_on_a_comment(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    item = (await comment(client, doc_id)).json()
    reply = await client.post(f"/items/{item['id']}/reply", json={"body": "Make it shorter."})
    assert reply.status_code == 204, reply.text
    engine.script = [revise_turn("Shorten it.")]
    started = await client.post(f"/items/{item['id']}/suggest")
    assert started.status_code == 202, started.text
    await settle(deps)
