"""An item id is never given to a second item (MERIDIAN-116): the id of a deleted item
stays a gap, also when it was the highest of its section."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import asyncio

import psycopg
import pytest
from psycopg.types.json import Jsonb
from test_frd import accept_all, latest
from test_low_level_state import C3, Design, design, service  # noqa: F401 (fixtures)
from test_tdd_ratify import add

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator


async def test_the_id_of_a_deleted_last_item_is_not_given_again(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    low = await latest(meridian_store, design.low[C3])
    flow = str(low.structured["flows"][0]["id"])
    scenario = str(low.structured["integration-scenarios"][0]["id"])
    plan_id = (await service.start_child(design.low[C3], operator())).id
    assert await meridian_store.used_item_ids(plan_id) == frozenset()
    order = {"title": "Serve", "goal": "The web serves a page.", "builds": [flow]}
    await add(service, meridian_store, plan_id, "work-orders", order | {"proof": [scenario]})
    await add(service, meridian_store, plan_id, "work-orders", order | {"no_proof": "Set-up."})
    first, second = (await latest(meridian_store, plan_id)).structured["work-orders"]
    assert (first["id"], second["id"]) == ("WO-ACME3-01", "WO-ACME3-02")

    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    drop = {"section": "work-orders", "action": "delete", "block_id": second["block_id"]}
    await service.submit_suggestions(
        plan_id, [("It goes.", [drop])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan_id)
    assert await meridian_store.used_item_ids(plan_id) == {"WO-ACME3-01", "WO-ACME3-02"}

    # by the owner's hand, and by an agent's suggestion: the two ways to a new item
    await add(service, meridian_store, plan_id, "work-orders", order | {"no_proof": "Set-up."})
    base = await meridian_store.latest_revision(plan_id)
    assert base is not None
    run = await service.start_run(plan_id, "revise", base.id)
    new = {"section": "work-orders", "action": "insert", "block_id": None, "after": None,
           "item": order | {"label": "NEW-1", "no_proof": "More set-up."}}  # fmt: skip
    await service.submit_suggestions(
        plan_id, [("One more.", [new])], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, plan_id)
    ids = [o["id"] for o in (await latest(meridian_store, plan_id)).structured["work-orders"]]
    assert ids == ["WO-ACME3-01", "WO-ACME3-03", "WO-ACME3-04"]


async def _strip_module_ids(store: MeridianStore, doc_id: object, version: int) -> None:
    """Make the latest revision as one saved before v18: no id on a module, and `version`."""

    def run() -> None:
        with psycopg.connect(store._dsn) as conn:
            conn.execute(f"SET search_path TO {store.schema_name}")
            row = conn.execute(
                "SELECT id, content FROM revision WHERE document_id = %s ORDER BY seq DESC LIMIT 1",
                (doc_id,),
            ).fetchone()
            assert row is not None
            revision_id, content = row
            modules = content["structured"]["internal-structure"]
            content["structured"]["internal-structure"] = [
                {k: v for k, v in m.items() if k != "id"} for m in modules
            ]
            conn.execute(
                "UPDATE revision SET content = %s, declaration_version = %s WHERE id = %s",
                (Jsonb(content), version, revision_id),
            )

    await asyncio.to_thread(run)


@pytest.mark.parametrize("version", [17, None])
async def test_a_module_saved_before_it_had_an_id_gets_one_at_the_next_save(
    service: AuthoringService, meridian_store: MeridianStore, design: Design, version: int | None
) -> None:
    # 17: a design of an older declaration. None: one that a save outside the usual path (a
    # review's evidence marks) moved to the newest declaration with no ids.
    newest = load_declaration().version
    low_id = design.low[C3]
    module = {"module": "Pages", "responsibility": "Serves a page."}
    await add(service, meridian_store, low_id, "internal-structure", module)
    await _strip_module_ids(meridian_store, low_id, version or newest)
    [before] = (await latest(meridian_store, low_id)).structured["internal-structure"]
    assert "id" not in before

    await add(service, meridian_store, low_id, "risks", {"risk": "Load.", "mitigation": "A cache."})
    [after] = (await latest(meridian_store, low_id)).structured["internal-structure"]
    assert (after["id"], after["block_id"]) == ("MOD-ACME3-01", before["block_id"])
    saved = await meridian_store.latest_revision(low_id)
    assert saved is not None and saved.declaration_version == newest
