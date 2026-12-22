"""The state of a low-level TDD: draft only when an item it cites changes in the TDD
(low-level TDD slice 1, Task 3; DEC-0022 ruling 2)."""

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
import pytest
from test_frd import accept_all, latest, reviewed
from test_tdd_ratify import READ_ORDERS, add, chain, complete_tdd, ratify

from meridian.adapters.store import MeridianStore
from meridian.adapters.store.backfill import backfill_revisions
from meridian.application.authoring import AuthoringService, BlockEdit, RatificationRefused
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator

C1, C2, C3, K1 = "COMP-ACME-01", "COMP-ACME-02", "COMP-ACME-03", "CON-ACME-01"
READ = f"{K1}.read_orders"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def add_scenarios(
    service: AuthoringService,
    store: MeridianStore,
    doc_id: UUID,
    requirements: list[str] = [],  # noqa: B006
) -> None:
    """One integration scenario that covers each contract detail and error item, as a
    complete low-level TDD needs (v15); it names `requirements` (the FRD's requirements that
    the low-level TDD realizes and their criteria)."""
    content = await latest(store, doc_id)
    await add(service, store, doc_id, "integration-scenarios", {
        "name": "Serves.", "kind": "positive", "given": "G.", "input": "I.", "expected": "E.",
        "contracts": [i["id"] for i in content.structured.get("contract-details", ())],
        "errors": [i["id"] for i in content.structured.get("error-handling", ())],
        **({"requirements": requirements} if requirements else {}),
    })  # fmt: skip


async def add_flow(
    service: AuthoringService, store: MeridianStore, doc_id: UUID, **implements: str
) -> None:
    """One flow, as a complete low-level TDD needs (v16, low-level-flows §3.1)."""
    await add(service, store, doc_id, "flows", {
        "name": "serve", "inputs": ["request"], **implements,
        "steps": [{"step": "s1", "actor": "Api", "action": "serves", "uses": ["request"]}],
        "endings": [{"name": "served", "kind": "success", "after": "s1", "writes": "nothing",
                     "returns": "the page"}],
    })  # fmt: skip


@dataclass
class Design:
    frd: UUID
    tdd: UUID
    low: dict[str, UUID]  # by component


@pytest.fixture
async def design(service: AuthoringService, meridian_store: MeridianStore) -> Design:
    """A ratified TDD with C1, C2, C3 and K1 (parties C1 and C2), and a ratified low-level
    TDD per component; those of C1 and C2 detail K1."""
    _, frd_id, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    for label, name in (("C2", "Store"), ("C3", "Web")):
        await add(service, meridian_store, tdd_id, "components",
                  {"label": label, "name": name, "op": "add", "responsibility": "Does.",
                   "module": name, "module_op": "new", "repo": name.lower()})  # fmt: skip
    await add(service, meridian_store, tdd_id, "risks", {"risk": "Load.", "mitigation": "Cache."})
    # C2 details K1 too, so it is a party (a detail needs its component in `parties`); C1
    # provides it
    await edit(service, meridian_store, tdd_id, "contracts", 0, parties=[C1, C2], provider=C1)
    await ratify(service, meridian_store, tdd_id)
    low: dict[str, UUID] = {}
    for component in (C1, C2, C3):
        doc = await service.start_child(tdd_id, operator(), component)
        if component != C3:
            await add(service, meridian_store, doc.id, "contract-details",
                      {"contract": K1, "operations": [READ], "detail": "Fields."})  # fmt: skip
        await add(service, meridian_store, doc.id, "design-summary", {"summary": "It serves."})
        # the provider builds what it provides (component-dependencies: `operation-not-built`)
        await add_flow(
            service, meridian_store, doc.id, **({"implements": READ} if component == C1 else {})
        )
        await add_scenarios(service, meridian_store, doc.id)
        await ratify(service, meridian_store, doc.id)
        low[component] = doc.id
    return Design(frd_id, tdd_id, low)


async def state(store: MeridianStore, doc_id: UUID) -> str:
    doc = await store.get_document(doc_id)
    assert doc is not None
    return doc.state


async def states(store: MeridianStore, design: Design) -> dict[str, str]:
    return {c: await state(store, i) for c, i in design.low.items()}


async def edit(
    service: AuthoringService, store: MeridianStore, doc_id: UUID, section: str, index: int,
    **fields: object,
) -> None:  # fmt: skip
    """An operator save of one structured item with `fields` changed."""
    item = (await latest(store, doc_id)).structured[section][index]
    kept = {k: v for k, v in item.items() if k not in ("id", "block_id", "authored_by")}
    await service.save(
        doc_id, base_seq=(await store.latest_revision(doc_id)).seq,  # type: ignore[union-attr]
        proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(item["block_id"]), fields=kept | fields)],
    )  # fmt: skip


async def parent_changed(service: AuthoringService, doc_id: UUID) -> int:
    return sum(
        r.reason == "parent_changed" and r.completed_at is None
        for r in await service.review_requests(doc_id)
    )


async def test_a_changed_contract_makes_only_its_citers_draft(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    assert await states(meridian_store, design) == {C1: "ratified", C2: "ratified", C3: "ratified"}
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Writes orders.")
    assert await states(meridian_store, design) == {C1: "draft", C2: "draft", C3: "ratified"}


async def test_ratify_again_keeps_the_others_ratified(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Writes orders.")
    await ratify(service, meridian_store, design.tdd)
    assert await states(meridian_store, design) == {C1: "draft", C2: "draft", C3: "ratified"}


async def test_whitespace_edit_keeps_ratified(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Reads   orders. ")
    assert await states(meridian_store, design) == {C1: "ratified", C2: "ratified", C3: "ratified"}


async def test_removed_cited_item_makes_draft(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    content = await latest(meridian_store, design.tdd)
    base = await meridian_store.latest_revision(design.tdd)
    assert base is not None
    run = await service.start_run(design.tdd, "revise", base.id)
    # K1 goes, and with it the delta entry that names it.
    deletes = [
        {
            "section": section,
            "action": "delete",
            "block_id": content.structured[section][0]["block_id"],
        }
        for section in ("architecture-delta", "contracts")
    ]
    await service.submit_suggestions(
        design.tdd, [("K1 goes.", deletes)], [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, design.tdd)
    assert K1 not in str((await latest(meridian_store, design.tdd)).structured)
    assert await states(meridian_store, design) == {C1: "draft", C2: "draft", C3: "ratified"}


async def test_parent_ratify_raises_a_conflict_on_a_child_detail_that_names_a_deleted_operation(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    """Design-review-loop §2a: a reference into the parent that no longer resolves."""
    renamed = [{**READ_ORDERS, "name": "list_orders"}]
    await edit(service, meridian_store, design.tdd, "contracts", 0, operations=renamed)
    await ratify(service, meridian_store, design.tdd)
    for component in (C1, C2):
        low_id = design.low[component]
        [detail] = (await latest(meridian_store, low_id)).structured["contract-details"]
        bodies = {m.thread_id: m.body for m in await service.thread_messages(low_id)}
        # C1's flow implements the operation too, so it gets its own conflicts: the detail's
        [conflict] = [
            t
            for t in await service.threads(low_id)
            if t.class_ == "conflict" and t.block_id == detail["block_id"]
        ]
        assert conflict.severity == "blocking"
        assert READ in bodies[conflict.id]
    assert not [t for t in await service.threads(design.low[C3]) if t.class_ == "conflict"]


async def test_uncited_change_while_parent_draft(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    await edit(service, meridian_store, design.tdd, "risks", 0, mitigation="Shed load.")
    assert await state(meridian_store, design.tdd) == "draft"
    assert await states(meridian_store, design) == {C1: "ratified", C2: "ratified", C3: "ratified"}


async def test_only_affected_children_get_parent_changed(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    before = {c: await parent_changed(service, i) for c, i in design.low.items()}
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Writes orders.")
    await ratify(service, meridian_store, design.tdd)
    after = {c: await parent_changed(service, i) - before[c] for c, i in design.low.items()}
    assert after == {C1: 1, C2: 1, C3: 0}


async def test_a_never_ratified_child_gets_parent_changed_at_parent_ratify(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    await add(service, meridian_store, design.tdd, "components",
              {"label": "C4", "name": "Queue", "op": "add", "responsibility": "Does.",
               "module": "Queue", "module_op": "new", "repo": "queue"})  # fmt: skip
    await ratify(service, meridian_store, design.tdd)
    fresh = (await service.start_child(design.tdd, operator(), "COMP-ACME-04")).id
    assert await state(meridian_store, fresh) == "draft"
    before = await parent_changed(service, fresh)
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Writes orders.")
    await ratify(service, meridian_store, design.tdd)
    assert await parent_changed(service, fresh) - before == 1


async def test_an_edited_child_gets_parent_changed_at_parent_ratify(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    child = design.low[C3]  # cites no changed item, so only the edit makes it unsettled
    await edit(service, meridian_store, child, "design-summary", 0, summary="It serves more.")
    before = await parent_changed(service, child)
    await edit(service, meridian_store, design.tdd, "contracts", 0, description="Writes orders.")
    await ratify(service, meridian_store, design.tdd)
    assert await parent_changed(service, child) - before == 1


async def test_an_frd_child_keeps_dec_0016(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    assert await state(meridian_store, design.tdd) == "ratified"
    await edit(service, meridian_store, design.frd, "functional-requirements", 0,
               statement="It does 1, again.")  # fmt: skip
    assert await state(meridian_store, design.tdd) == "draft"


async def test_backfill_fills_old_revisions(meridian_store: MeridianStore, design: Design):
    def run() -> tuple[list[Any], list[Any]]:
        with psycopg.connect(meridian_store._dsn) as conn:
            conn.execute(f"SET search_path TO {meridian_store.schema_name}")
            query = "SELECT id, item_hashes, cites FROM revision ORDER BY id"
            saved = conn.execute(query).fetchall()
            conn.execute("UPDATE revision SET item_hashes = '{}', cites = '[]'")
            backfill_revisions(conn)
            return saved, conn.execute(query).fetchall()

    saved, filled = await asyncio.to_thread(run)
    assert any(cites for _, _, cites in saved)
    assert any(hashes for _, hashes, _ in saved)
    assert filled == saved


async def test_a_prd_save_gives_every_document_below_the_frd_a_notice(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    frd = await meridian_store.get_document(design.frd)
    assert frd is not None and frd.parent_id is not None
    await edit(service, meridian_store, frd.parent_id, "goals", 0, outcome="Changed.")
    notice = (
        "The FRD is draft until a change above it is ratified; this document may be out of date"
    )
    assert await state(meridian_store, design.frd) == "draft"
    for doc_id in (design.tdd, *design.low.values()):
        assert await service.parent_notice(doc_id) == notice
        assert notice in (await service.gate(doc_id)).reasons
    # The notice only warns: the TDD and the low-level TDDs keep their state.
    assert await state(meridian_store, design.tdd) == "ratified"
    assert set((await states(meridian_store, design)).values()) == {"ratified"}
    # Step 2: the PRD is ratified; the FRD waits for its own Ratify, so the notice stays.
    await ratify(service, meridian_store, frd.parent_id)
    assert await service.parent_notice(design.frd) is None
    assert await service.parent_notice(design.tdd) == notice
    # Step 3: the FRD is ratified; the TDD is draft, and the low-level TDDs name it.
    await ratify(service, meridian_store, design.frd)
    assert await state(meridian_store, design.tdd) == "draft"
    assert await service.parent_notice(design.tdd) is None
    low_notice = (
        "The TDD is draft until a change above it is ratified; this document may be out of date"
    )
    c3 = design.low[C3]
    assert await service.parent_notice(c3) == low_notice
    await add(service, meridian_store, c3, "risks", {"risk": "Load.", "mitigation": "Cache."})
    with pytest.raises(RatificationRefused, match="^The TDD is draft until"):
        await ratify(service, meridian_store, c3)
    # Step 4: the TDD is ratified again; no cited item changed, so the notice is gone.
    await ratify(service, meridian_store, design.tdd)
    assert await service.parent_notice(c3) is None


async def test_an_uncovered_contract_detail_saves_and_blocks_ratify(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """v15: a contract detail with no Integration Scenario is a gap at the gate, not at save."""
    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    await ratify(service, meridian_store, tdd_id)
    doc = await service.start_child(tdd_id, operator(), C1)
    await add(
        service,
        meridian_store,
        doc.id,
        "contract-details",
        {"contract": K1, "operations": [READ], "detail": "F."},
    )
    await add(service, meridian_store, doc.id, "design-summary", {"summary": "It serves."})
    await reviewed(service, doc.id)
    gaps = (
        "Contracts (detail): no integration-scenarios.contracts names CD-ACME1-01",
        "Integration Scenarios: required section has no items",
    )
    reasons = (await service.gate(doc.id)).reasons
    assert set(gaps) <= set(reasons), reasons
    seq = (await meridian_store.latest_revision(doc.id)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused):
        await service.ratify(doc.id, revision_seq=seq, actor=operator())
    await add_scenarios(service, meridian_store, doc.id)
    await reviewed(service, doc.id)
    assert not set(gaps) & set((await service.gate(doc.id)).reasons)


async def test_a_contract_detail_of_a_contract_that_needs_a_cite_needs_one_too(
    service: AuthoringService, meridian_store: MeridianStore
):
    """design-review-loop §6, the Contracts (detail) row: an agent's detail with no cite is
    refused; the owner's is saved, and the gate names it."""
    from test_frd import change

    from meridian.application.authoring import ChecksFailed

    _, _, tdd_id = await chain(service, meridian_store)
    await complete_tdd(service, meridian_store, tdd_id)
    cite = "[evidence: github.com/acme/shop@4f2a91c:orders/api.py#L1-L9]"
    await edit(service, meridian_store, tdd_id, "contracts", 0, op="change",
               description=f"Reads orders. {cite}")  # fmt: skip
    await ratify(service, meridian_store, tdd_id)
    doc = await service.start_child(tdd_id, operator(), C1)
    detail = {"contract": K1, "operations": [READ], "detail": "Fields."}
    base = await meridian_store.latest_revision(doc.id)
    assert base is not None
    run = await service.start_run(doc.id, "revise", base.id)
    with pytest.raises(ChecksFailed) as caught:
        await service.submit_suggestions(
            doc.id, [("A detail.", [change("contract-details", {**detail, "label": "X"})])], [],
            agent(), run_id=run.id, attempts=1, usage=None,
        )  # fmt: skip
    assert [f.code for f in caught.value.findings] == ["evidence-required"]
    await service.fail_run(run.id, "test", 0, None)
    await add(service, meridian_store, doc.id, "contract-details", detail)
    await reviewed(service, doc.id)
    item = (await latest(meridian_store, doc.id)).structured["contract-details"][0]["id"]
    assert (
        f"Contracts (detail): {item} detail states a fact about today: cite it with [evidence: …]"
    ) in (await service.gate(doc.id)).reasons


async def test_read_items_of_a_low_level_tdd_reads_its_ratified_siblings_only(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
):
    """MERIDIAN-107: a caller can read the builder's ratified low-level TDD; never a draft."""
    from test_draft_runner import FakeEngine

    from meridian.application.assistants.budget import ReadBudget
    from meridian.application.assistants.runner import DraftRunner

    runs = DraftRunner(service, load_declaration(), FakeEngine([]))
    title = {c: (await service.document_view(i)).document.title for c, i in design.low.items()}
    reads = await runs._item_reads(design.low[C1], ReadBudget())
    assert reads is not None
    description = reads.tool().description
    assert f"{title[C2]}: " in description and f"{title[C3]}: " in description
    assert f"{title[C1]}: " not in description  # not itself
    c2 = (await latest(meridian_store, design.low[C2])).structured["contract-details"][0]
    assert "Unknown ids" not in await reads.read_items([str(c2["id"])])  # C2's own item
    await edit(service, meridian_store, design.low[C2], "design-summary", 0, summary="Changed.")
    assert await state(meridian_store, design.low[C2]) == "draft"
    reads = await runs._item_reads(design.low[C1], ReadBudget())
    assert reads is not None
    assert f"{title[C2]}: " not in reads.tool().description  # a draft sibling is not read
