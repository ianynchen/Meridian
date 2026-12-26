"""The slice-2 REST surface: blocks, suggestions, revise, review, items, ratify (journey §5)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from conftest import FakeEngine, good, payload
from test_documents import create, settle

from meridian.adapters.api import AppDeps
from meridian.adapters.api.documents import _explain_pending
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.ports import RunRow

REVIEW_ITEM = {
    "kind": "question",
    "rating": "advisory",
    "section": "goals",
    "item": None,
    "note": "Why?",
}


def turn(output: dict[str, Any]) -> EngineTurn:
    return EngineTurn(ok=True, structured_output=output, reason=None, usage={})


def revise_turn(*reasons: str, items: list[dict[str, Any]] = ()) -> EngineTurn:  # type: ignore[assignment]
    return turn(
        {
            "suggestions": [
                {
                    "reason": reason,
                    "changes": [
                        {
                            "section": "business-problem",
                            "action": "replace",
                            "block_id": BLOCK[0],
                            "markdown": f"New text {n}.",
                        }
                    ],
                }
                for n, reason in enumerate(reasons)
            ],
            "review_items": list(items),
        }
    )


BLOCK: list[str] = []  # the business-problem block id of the document under test


async def ready(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    """A document at revision 1."""
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    shown = (await client.get(f"/documents/{doc_id}")).json()
    accepted = await client.post(
        f"/documents/{doc_id}/suggestion/accept", json={"suggestion_id": shown["suggestion"]["id"]}
    )
    assert accepted.json() == {"revision_seq": 1}
    BLOCK[:] = [(await detail(client, doc_id))["sections"][0]["blocks"][0]["block_id"]]
    return doc_id


async def detail(client: httpx.AsyncClient, doc_id: str) -> dict[str, Any]:
    return (await client.get(f"/documents/{doc_id}")).json()


async def revise(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, doc_id: str, turn_: EngineTurn
) -> dict[str, Any]:
    engine.script = [turn_]
    response = await client.post(f"/documents/{doc_id}/revise", json={"note": "tighten"})
    assert response.status_code == 202, response.text
    await settle(deps)
    return await detail(client, doc_id)


async def test_the_detail_shows_sections_and_the_gate(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await detail(client, doc_id)
    first = shown["sections"][0]
    assert first["blocks"][0]["markdown"] == payload()["narrative"]["business-problem"][0]
    assert first["blocks"][0]["label"] == ""
    goals = next(s for s in shown["sections"] if s["id"] == "goals")
    assert goals["blocks"][0]["fields"]["outcome"] == "No lost orders"
    assert goals["blocks"][0]["label"] != ""
    assert shown["gate"]["can_ratify"] is False
    assert "Review needed" in shown["gate"]["reasons"]


async def test_a_block_edit_saves_a_revision_and_a_stale_base_is_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    url = f"/documents/{doc_id}/blocks/{BLOCK[0]}"
    ok = await client.put(url, json={"markdown": "Edited.", "base_seq": 1})
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"revision_seq": 2}
    stale = await client.put(url, json={"markdown": "Again.", "base_seq": 1})
    assert stale.status_code == 409


async def test_revise_then_accept_makes_a_revision(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn("clearer"))
    (suggestion,) = shown["suggestions"]
    assert suggestion["reason"] == "clearer"
    assert suggestion["out_of_date"] is False
    assert "New text 0." in suggestion["changes_markdown"]
    accepted = await client.post(f"/suggestions/{suggestion['id']}/accept")
    assert accepted.json() == {"revision_seq": 2}


async def test_a_suggestion_shows_what_each_change_changes(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    goal = next(s for s in (await detail(client, doc_id))["sections"] if s["id"] == "goals")
    goal_block, goal_id = goal["blocks"][0]["block_id"], goal["blocks"][0]["label"]
    changes = [
        {
            "section": "business-problem",
            "action": "replace",
            "block_id": BLOCK[0],
            "markdown": "Orders vanish.",
        },
        {
            "section": "goals",
            "action": "insert",
            "after": goal_block,
            "item": {"label": "G2", "outcome": "Fast", "success_metric": "1 s"},
        },
        {"section": "goals", "action": "delete", "block_id": goal_block},
    ]
    engine.script = [
        turn({"suggestions": [{"reason": "r", "changes": changes}], "review_items": []})
    ]
    assert (await client.post(f"/documents/{doc_id}/revise", json={"note": "n"})).status_code == 202
    await settle(deps)
    (suggestion,) = (await detail(client, doc_id))["suggestions"]
    assert suggestion["changes_markdown"].splitlines() == [
        "- replace in Business Problem: “Orders get lost.” → Orders vanish.",
        f"- insert in Goals & Success Metrics after {goal_id}: G2 — outcome: Fast; success_metric: 1 s",
        f"- delete in Goals & Success Metrics: {goal_id}",
    ]


async def test_an_item_s_fields_save_back_unchanged(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    goals = next(s for s in (await detail(client, doc_id))["sections"] if s["id"] == "goals")
    assert goals["list_fields"] == []
    block = goals["blocks"][0]
    saved = await client.put(
        f"/documents/{doc_id}/blocks/{block['block_id']}",
        json={"fields": block["fields"], "base_seq": 1},
    )
    assert saved.status_code == 200, saved.text
    after = next(s for s in (await detail(client, doc_id))["sections"] if s["id"] == "goals")
    assert after["blocks"][0]["label"] == block["label"]
    assert after["blocks"][0]["fields"] == block["fields"]


async def test_a_second_suggestion_on_the_same_block_is_out_of_date_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn("a", "b"))
    first, second = shown["suggestions"]
    assert (await client.post(f"/suggestions/{first['id']}/accept")).status_code == 200
    late = await client.post(f"/suggestions/{second['id']}/accept")
    assert late.status_code == 409
    assert late.json()["detail"] == (
        "This suggestion is out of date: its block changed. Ask again with Revise."
    )
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.post(f"/suggestions/{missing}/accept")).status_code == 404


async def test_reject_a_suggestion(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn("a"))
    sid = shown["suggestions"][0]["id"]
    assert (await client.post(f"/suggestions/{sid}/reject", json={"reason": ""})).status_code == 400
    assert (
        await client.post(f"/suggestions/{sid}/reject", json={"reason": "no"})
    ).status_code == 204
    assert (await detail(client, doc_id))["suggestions"] == []


async def test_item_acts(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(
        client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM, REVIEW_ITEM, REVIEW_ITEM])
    )
    one, two, three = (i["id"] for i in shown["items"])
    item = shown["items"][0]
    assert item["kind"] == "question"
    assert item["state"] == "open"
    assert item["reopened"] is False
    assert item["replies"] == [item["text"]]
    assert (await client.post(f"/items/{one}/reply", json={"body": "Because."})).status_code == 204
    assert (await client.post(f"/items/{one}/defer", json={"reason": "later"})).status_code == 204
    assert (await client.post(f"/items/{two}/reject", json={"reason": "no"})).status_code == 204
    # "the parent is right, fix the child" applies only to an item that a child raised
    local = await client.post(f"/items/{three}/reject", json={"reason": "no", "fix_in_child": True})
    assert local.status_code == 400
    assert "only to an item that a child raised" in local.json()["detail"]
    # a question with no owner reply is not accepted
    assert (await client.post(f"/items/{three}/accept")).status_code == 400
    # only a reopened item is overruled
    overrule = await client.post(f"/items/{three}/overrule", json={"reason": "I know"})
    assert overrule.status_code == 400
    left = await detail(client, doc_id)
    # every item shows: the open one first, then the closed ones in their order
    assert [(i["id"], i["state"], i["reason"]) for i in left["items"]] == [
        (three, "open", None),
        (one, "deferred", "later"),
        (two, "rejected", "no"),
    ]


async def test_accept_closes_an_answered_question(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM]))
    (item,) = shown["items"]
    assert item["owner_replied"] is False
    assert (await client.post(f"/items/{item['id']}/accept")).status_code == 400
    assert (
        await client.post(f"/items/{item['id']}/reply", json={"body": "Final."})
    ).status_code == 204
    assert (await detail(client, doc_id))["items"][0]["owner_replied"] is True
    assert (await client.post(f"/items/{item['id']}/accept")).status_code == 204
    (done,) = (await detail(client, doc_id))["items"]
    assert done["state"] == "accepted"


async def test_an_item_says_whether_it_gates_and_who_wrote_each_reply(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    # What needs you (§3.1, §3.2): the page lists the gating items and names who answered.
    doc_id = await ready(client, engine, deps)
    blocking = {
        **REVIEW_ITEM,
        "kind": "finding",
        "class": "missing",
        "rating": "blocking",
        "note": "Wrong.",
    }
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM, blocking]))
    # Both are open: the advisory one (rating "none") does not gate, the blocking one does.
    gates = {i["text"]: (i["state"], i["gates"]) for i in shown["items"]}
    assert gates == {"Wrong.": ("open", True), "Why?": ("open", False)}
    # The newest accepted calls list names the keeper, so each item carries when it came.
    assert all(datetime.fromisoformat(i["created_at"]) for i in shown["items"])
    question = next(i for i in shown["items"] if i["kind"] == "question")
    assert len(question["reply_authors"]) == 1
    await client.post(f"/items/{question['id']}/reply", json={"body": "Because."})
    again = next(i for i in (await detail(client, doc_id))["items"] if i["id"] == question["id"])
    assert again["replies"][1] == "Because."
    assert again["reply_authors"][1] == deps.operator.as_str()
    comment = await client.post(
        f"/documents/{doc_id}/blocks/{BLOCK[0]}/comments", json={"body": "Look."}
    )
    assert comment.status_code == 201, comment.text
    assert comment.json()["reply_authors"] == [deps.operator.as_str()]
    assert comment.json()["gates"] is False


async def test_an_item_on_a_section_newer_than_the_revision_shows_on_the_whole_document(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, meridian_store: MeridianStore
) -> None:
    """A revision saved before the declaration had the section Decisions has no header for it."""
    doc_id = await ready(client, engine, deps)
    async with meridian_store.pool.connection() as conn:
        await conn.execute(
            meridian_store._q(
                "UPDATE {s}.revision SET content = content #- '{{section_headers,decisions}}'"
                " WHERE document_id = %s"
            ),
            (doc_id,),
        )
    item = {**REVIEW_ITEM, "section": "decisions"}
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[item, REVIEW_ITEM]))
    assert [(i["section"], i["text"]) for i in shown["items"]] == [
        ("Whole document", "Why?"),
        ("Goals & Success Metrics", "Why?"),
    ]


async def test_open_items_come_by_section_then_by_rating(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    problem = {**REVIEW_ITEM, "section": "business-problem", "rating": "blocking"}
    blocking = {**REVIEW_ITEM, "rating": "blocking", "note": "Which goal?"}
    shown = await revise(
        client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM, blocking, problem])
    )
    assert [(i["section"], i["severity"]) for i in shown["items"]] == [
        ("Business Problem", "blocking"),
        ("Goals & Success Metrics", "blocking"),
        ("Goals & Success Metrics", "advisory"),
    ]


async def test_an_answer_starts_a_revise_run(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    # on the section the answer changes: an answer run changes only a block it has in full
    on_problem = {**REVIEW_ITEM, "section": "business-problem"}
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[on_problem]))
    (item,) = shown["items"]
    assert (
        await client.post(f"/items/{item['id']}/reply", json={"body": "Zero."})
    ).status_code == 204
    engine.script = [revise_turn("Put the answer in.")]
    started = await client.post(f"/items/{item['id']}/suggest")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "revise"
    await settle(deps)
    assert [s["reason"] for s in (await detail(client, doc_id))["suggestions"]] == [
        "Put the answer in."
    ]
    unknown = await client.post("/items/00000000-0000-0000-0000-000000000000/suggest")
    assert unknown.status_code == 404


async def test_review_starts_a_run_and_a_second_is_409(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    engine.gate = asyncio.Event()
    engine.script = [turn({"new_items": [], "replies": [], "answered": [], "judgements": []})]
    first = await client.post(f"/documents/{doc_id}/review")
    assert first.status_code == 202, first.text
    assert first.json()["run"]["verb"] == "review"
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 409
    engine.gate.set()


async def test_ratify_is_refused_with_the_gate_reason_then_succeeds_after_a_review(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    doc_id = await ready(client, engine, deps)
    refused = await client.post(f"/documents/{doc_id}/ratify", json={"revision_seq": 1})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Review needed"
    engine.script = [turn({"new_items": [], "replies": [], "answered": [], "judgements": []})]
    assert (await client.post(f"/documents/{doc_id}/review")).status_code == 202
    await settle(deps)
    shown = await detail(client, doc_id)
    ok = await client.post(f"/documents/{doc_id}/ratify", json={"revision_seq": 1})
    assert ok.status_code == 200, (ok.text, shown["gate"])
    assert "ratification_id" in ok.json()


async def test_an_item_carries_its_explanation(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """The page shows the explain session's four parts under the note (readable-items §3.5)."""
    doc_id = await ready(client, engine, deps)
    shown = await revise(client, engine, deps, doc_id, revise_turn(items=[REVIEW_ITEM]))
    (item,) = shown["items"]
    assert item["explanation"] is None
    explanation = {"background": "B.", "plain": "P.", "says": [{"id": "G1", "quote": "Q"}],
                   "absent": None, "effect": "E."}  # fmt: skip
    await deps.service.set_explanations([(UUID(item["id"]), explanation)])
    (item,) = (await detail(client, doc_id))["items"]
    # an explanation made before the choices has none
    assert item["explanation"] == explanation | {"choices": []}
    chosen = explanation | {"choices": ["A: 3 days", "B: 7 days"]}
    await deps.service.set_explanations([(UUID(item["id"]), chosen)])
    (item,) = (await detail(client, doc_id))["items"]
    assert item["explanation"]["choices"] == ["A: 3 days", "B: 7 days"]


async def test_the_view_carries_the_newest_owner_brief_with_its_revision(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """The page shows it above "What needs you" and says when it is from an older revision
    (owner-brief §3.5)."""
    doc_id = await ready(client, engine, deps)
    assert (await detail(client, doc_id))["owner_brief"] is None
    cite = {"document_id": doc_id, "section_id": "business-problem", "block_id": BLOCK[0]}
    said = {"text": "S.", "cites": [cite]}
    brief = {"what": [said], "how": [said], "risks": [], "not_built": [],
             "decisions": [{"id": "DD-X-01", "block": cite, "background": "B.", "choice": "C.",
                            "effect": "E.", "cites": [cite]}]}  # fmt: skip
    view = await deps.service.document_view(UUID(doc_id))
    assert view.latest_revision is not None
    await deps.service.set_owner_brief(view.latest_revision.id, brief)
    await revise(client, engine, deps, doc_id, revise_turn("r"))
    shown = await detail(client, doc_id)
    assert shown["owner_brief"] == {**brief, "revision_seq": 1}


def test_an_owner_brief_session_that_still_runs_keeps_the_page_waiting() -> None:
    """The explain session's time rule (owner-brief §3.1); a restart loses it."""
    now = datetime.now(UTC)
    run = RunRow(
        id=uuid4(), document_id=uuid4(), verb="review", base_revision_id=None,
        state="succeeded", reason=None, attempts=1, started_at=now, ended_at=now,
        usage={"owner_brief": {"state": "running"}, "explain": {"state": "ok"}},
    )  # fmt: skip
    assert _explain_pending(run, "owner_brief") and not _explain_pending(run)
    assert not _explain_pending(replace(run, ended_at=now - timedelta(minutes=6)), "owner_brief")
