"""An answer run sees a slice (design-review-loop §1): the full text of the item's block, the
blocks its messages name and their neighbours, an outline line for every other block, and the
scope check `answer-unseen`."""

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.errors import UndefinedColumn
from test_draft_runner import FakeEngine
from test_low_level_design_runner import low_level
from test_revise_runner import saved_prd, turn
from test_tdd_ratify import add
from yoyo import get_backend, read_migrations

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.store import MIGRATIONS_DIR, _yoyo_uri
from meridian.application.assistants.budget import BUDGET_USED
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

EMPTY = turn({"suggestions": [], "review_items": []})
#: The self-check of an answer run on a low-level item: the summary group and the group of
#: the first contract detail.
GROUPS_OK = [{"group": g, "result": "ok", "note": "It agrees."} for g in ("summary", "CD-ACME1-01")]


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def answered(
    service: AuthoringService, store: MeridianStore, *replies: str
) -> tuple[UUID, UUID, dict[str, str]]:
    """(low_id, item_id, block id by item id): a low-level TDD with two Design Decisions, and
    a comment on the first with `replies`."""
    _, low_id = await low_level(service, store)
    for n, question in ((1, "Which brief does a part draft get?"), (2, "Which queue?")):
        await add(service, store, low_id, "design-decisions",
                  {"question": question, "state": "pending", "alternatives": f"Alternatives of {n}."})  # fmt: skip
    latest = await store.latest_revision(low_id)
    assert latest is not None
    blocks = {
        str(i["id"]): str(i["block_id"]) for i in latest.content["structured"]["design-decisions"]
    }
    first = blocks[min(blocks)]
    thread = await service.comment(low_id, first, "Give it the short brief.", operator())
    for body in replies:
        await service.reply(thread.id, body, operator())
    return low_id, thread.id, blocks


def replace(
    block: str, section: str = "design-decisions", item: dict[str, Any] | None = None
) -> EngineTurn:
    item = item or {"question": "Which queue now?", "state": "pending", "alternatives": "None."}
    return turn(
        {
            "suggestions": [
                {
                    "reason": "The answer.",
                    "changes": [
                        {
                            "section": section,
                            "action": "replace",
                            "block_id": block,
                            "after": None,
                            "item": item,
                        }
                    ],
                }
            ],
            "review_items": [],
            "coherence": GROUPS_OK,
        }
    )


def reading(ids: list[str], then: EngineTurn, out: list[str] | None = None) -> Any:
    """A step that calls `read_items` with `ids`, then answers; the result lands in `out`."""

    async def step(session: Any) -> EngineTurn:
        tools = {t.name: t for t in session.tools}
        result = await tools["read_items"].handler(ids=ids)
        if out is not None:
            out.append(result)
        return then

    return step


async def run_answer(
    service: AuthoringService, item_id: UUID, *script: Any, read_chars: int = 300_000
) -> tuple[FakeEngine, UUID]:
    fake = FakeEngine(list(script))
    runs = DraftRunner(
        service, load_declaration(), fake, settings=RunnerSettings(read_chars=read_chars)
    )
    run = await runs.start_answer(item_id)
    await runs.wait_idle()
    return fake, run.id


async def test_the_first_prompt_has_the_slice_and_outline_lines(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, item_id, blocks = await answered(service, meridian_store)
    one, two = sorted(blocks)
    fake, run_id = await run_answer(service, item_id, EMPTY)

    run = await service.get_run(run_id)
    assert (run.state, run.item_id) == ("succeeded", item_id)
    session = fake.sessions[0][3]
    assert "read_items" in [t.name for t in session.tools]
    document = session.prompts[0].split("# The parent document")[0]
    assert f"<!-- mdid:{blocks[one]} -->\n- id: {one}; question: Which brief" in document
    assert "Alternatives of 1." in document  # the item's block in full
    assert f"<!-- mdid:{blocks[two]} -->\n- id: {two}; question: Which queue?…" in document
    assert "Alternatives of 2." not in document  # an outline line only


async def test_a_replace_of_an_outline_block_is_answer_unseen(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, item_id, blocks = await answered(service, meridian_store)
    two = max(blocks)
    fake, run_id = await run_answer(service, item_id, replace(blocks[two]), EMPTY)

    run = await service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 2)
    repair = fake.sessions[0][3].prompts[1]
    assert f"read {two} with read_items before you change it" in repair


async def test_the_same_replace_after_read_items_passes(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, item_id, blocks = await answered(service, meridian_store)
    two = max(blocks)
    out: list[str] = []
    _, run_id = await run_answer(service, item_id, reading([two], replace(blocks[two]), out))

    run = await service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 1)
    assert "Alternatives of 2." in out[0]
    [view] = await service.suggestions(low_id)
    assert view.row.changes[0]["block_id"] == blocks[two]


async def test_read_items_shares_the_read_budget_of_the_run(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, item_id, blocks = await answered(service, meridian_store)
    out: list[str] = []
    await run_answer(service, item_id, reading([max(blocks)], EMPTY, out), read_chars=10)
    assert out == [BUDGET_USED]


async def test_a_parent_item_named_in_the_messages_is_in_the_parent_part(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, item_id, _ = await answered(service, meridian_store, "Use CON-ACME-01 for it.")
    detail = {"contract": "CON-ACME-01", "operations": ["CON-ACME-01.read_orders"],
              "detail": "Reads orders by id."}  # fmt: skip
    await add(service, meridian_store, low_id, "contract-details", detail)
    latest = await meridian_store.latest_revision(low_id)
    assert latest is not None
    [cd] = latest.content["structured"]["contract-details"]
    # the contract detail is in the full set only through the parent item that the reply names
    change = {**detail, "detail": "Reads orders by id and by date."}
    fake, run_id = await run_answer(
        service, item_id, replace(str(cd["block_id"]), "contract-details", change)
    )

    run = await service.get_run(run_id)
    assert (run.state, run.attempts) == ("succeeded", 1)  # no answer-unseen
    assert "Reads orders by id." in fake.sessions[0][3].prompts[0]  # the detail in full
    parent = fake.sessions[0][3].prompts[0].split("# The parent document")[1]
    assert (
        "- id: CON-ACME-01; name: Orders API; kind: api; op: add; parties: COMP-ACME-01" in parent
    )  # in full
    assert "- id: DD-ACME-01; question: Which queue?…" in parent  # not named: an outline line
    assert "Quality 1." in parent  # the PRD's NFRs are always in full


async def test_the_items_part_holds_only_the_item_and_open_items_of_the_full_set(
    service: AuthoringService, meridian_store: MeridianStore
):
    low_id, item_id, blocks = await answered(service, meridian_store)
    one, two = blocks[min(blocks)], blocks[max(blocks)]
    near = await service.comment(low_id, one, "Also short.", operator())
    closed = await service.comment(low_id, one, "Old note.", operator())
    await service.close_comment(closed.id, operator())
    await service.comment(low_id, two, "Elsewhere.", operator())
    fake, _ = await run_answer(service, item_id, EMPTY)

    prompt = fake.sessions[0][3].prompts[0]
    part = prompt.split("Do not raise again an item that is already settled.\n\n")[1]
    items = json.loads(part.split("\n\n# ")[0])
    assert {i["id"] for i in items} == {str(item_id), str(near.id)}


@pytest.mark.fresh_schema
async def test_migration_0018_adds_the_item_id_and_rolls_back(meridian_store: MeridianStore):
    def run(action: str) -> None:
        backend = get_backend(_yoyo_uri(meridian_store._dsn, meridian_store.schema_name))
        last = read_migrations(str(MIGRATIONS_DIR)).filter(lambda m: m.id == "0018-run-item")
        with backend.lock():
            if action == "rollback":
                backend.rollback_migrations(backend.to_rollback(last))
            else:
                backend.apply_migrations(backend.to_apply(last))

    async def has_column() -> bool:
        try:
            await meridian_store.runs_for(uuid4())
        except UndefinedColumn:
            return False
        return True

    assert await has_column()
    await asyncio.to_thread(run, "rollback")
    assert not await has_column()
    await asyncio.to_thread(run, "apply")
    assert await has_column()


async def test_a_prd_answer_run_with_a_used_read_budget_adds_the_tool_limit_item(
    service: AuthoringService,
):
    doc_id = await saved_prd(service)
    (thread,) = (await service.document_view(doc_id)).open_threads
    before = {t.id for t in await service.threads(doc_id)}
    await run_answer(service, thread.id, reading([thread.block_id], EMPTY), read_chars=10)

    [limit] = [t for t in await service.threads(doc_id) if t.id not in before]
    header = (await service.document_view(doc_id)).latest_revision.content["section_headers"]  # type: ignore[union-attr]
    assert (limit.kind, limit.class_, limit.block_id) == (
        "finding", "missing", header["open-questions"]
    )  # fmt: skip
