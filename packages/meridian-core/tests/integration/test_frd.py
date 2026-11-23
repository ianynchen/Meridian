"""The FRD reads its ratified PRD: extraction, coverage, the parent checks, ratify and the
operator's added item (DEC-0021; journey §6)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, BlockEdit, Coverage
from meridian.application.authoring.service import ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, engine, operator
from meridian.application.ports import ChildExists, DocumentRow
from meridian.domain.authoring import StoredContent

DECL = load_declaration()
GAP = (
    "Extraction decomposed the PRD without knowledge of the current system: no architecture"
    " model and no recorded decisions were available (FR-1.14d)."
)
G1, G2 = "GOAL-ACME-001", "GOAL-ACME-002"


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, DECL)


async def reviewed(service: AuthoringService, doc_id: UUID) -> None:
    for request in await service.review_requests(doc_id):
        if request.completed_at is None:
            await service.complete_review(doc_id, request.id, actor=engine())


async def prd(service: AuthoringService, *, ratify: bool = True) -> UUID:
    """A PRD with goals G1 and G2, saved, reviewed and (by default) ratified."""
    doc = await service.create_document(
        doc_type="prd", title="Acme", prefix="ACME", brief_problem="Orders get lost.",
        brief_proposal="Track every order.", actor=operator(),
    )  # fmt: skip
    payload = {
        "narrative": {
            "business-problem": ["Orders get lost."],
            "product-description": ["A tracker for orders."],
        },
        "structured": {
            "personas": [{"name": "Clerk", "description": "Packs orders."}],
            "goals": [
                {"label": "G1", "outcome": "No lost orders", "success_metric": "0 per week"},
                {"label": "G2", "outcome": "Orders ship on time", "success_metric": "99%"},
            ],
        },
        "review_items": [],
    }
    proposal = await service.submit_draft(doc.id, payload, agent())
    await service.save(doc.id, base_seq=None, proposal_id=proposal.id, actor=operator())
    await reviewed(service, doc.id)
    if ratify:
        await service.ratify(doc.id, revision_seq=1, actor=operator())
    return doc.id


async def latest(store: MeridianStore, doc_id: UUID) -> StoredContent:
    row = await store.latest_revision(doc_id)
    assert row is not None
    return StoredContent.model_validate(row.content)


async def goal_block(store: MeridianStore, prd_id: UUID, goal: str) -> str:
    goals = (await latest(store, prd_id)).structured["goals"]
    return str(next(g["block_id"] for g in goals if g["id"] == goal))


def change(section: str, item: dict[str, Any]) -> dict[str, object]:
    return {"section": section, "action": "insert", "block_id": None, "after": None, "item": item}


async def feature(store: MeridianStore, prd_id: UUID, n: int, goal: str) -> dict[str, object]:
    return change(
        "features",
        {"label": f"F{n}", "name": f"Feature {n}", "summary": f"Delivers {goal}.",
         "goals": [goal], "derived_from": [await goal_block(store, prd_id, goal)]},
    )  # fmt: skip


async def extract(
    service: AuthoringService, store: MeridianStore, prd_id: UUID, goals: Sequence[str] = (G1, G2)
) -> DocumentRow:
    base = await store.latest_revision(prd_id)
    assert base is not None
    run = await service.start_run(prd_id, "extract", base.id)
    return await service.submit_extraction(
        prd_id,
        [(f"Per {g}.", [await feature(store, prd_id, n, g)]) for n, g in enumerate(goals, 1)],
        [],
        agent(),
        operator=operator(),
        run_id=run.id,
        attempts=1,
        usage=None,
    )


async def accept_all(service: AuthoringService, doc_id: UUID) -> None:
    for view in await service.suggestions(doc_id):
        if view.row.state == "waiting":
            await service.accept_suggestion(view.row.id, operator())


async def ids(store: MeridianStore, doc_id: UUID, section: str) -> list[str]:
    return [str(i["id"]) for i in (await latest(store, doc_id)).structured.get(section, ())]


async def test_extraction_creates_the_frd_with_its_link_suggestions_and_gap_report(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    frd = await extract(service, meridian_store, prd_id)
    assert (frd.doc_type, frd.parent_id, frd.title, frd.prefix, frd.created_by) == (
        "frd", prd_id, "Acme", "ACME", operator().as_str()
    )  # fmt: skip
    revision = await meridian_store.latest_revision(frd.id)
    assert revision is not None and (revision.seq, revision.saved_by) == (1, operator().as_str())
    content = StoredContent.model_validate(revision.content)
    [link] = content.structured["parent-prd-link"]
    assert (link["authored_by"], link["prd"]) == ("engine:meridian", str(prd_id))
    assert "features" not in content.structured or not content.structured["features"]
    views = await service.suggestions(frd.id)
    assert [(v.row.state, v.row.reason) for v in views] == [
        ("waiting", f"Per {G1}."), ("waiting", f"Per {G2}.")
    ]  # fmt: skip
    [gap] = await service.threads(frd.id)
    assert (gap.kind, gap.severity, gap.class_, gap.state, gap.block_id) == (
        "finding", "advisory", "missing", "open", content.section_headers["features"]
    )  # fmt: skip
    [message] = await service.thread_messages(frd.id)
    assert (message.body, message.author) == (GAP, "engine:meridian")
    assert [r.state for r in await service.runs_for(prd_id)] == ["succeeded"]


async def test_an_unclaimed_goal_refuses_the_extraction(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    with pytest.raises(ChecksFailed) as err:
        await extract(service, meridian_store, prd_id, goals=(G1,))
    assert [(f.code, f.message) for f in err.value.findings] == [
        ("ref-uncovered", f"no features.goals names {G2}")
    ]
    assert await meridian_store.children_of(prd_id) == []


async def test_extract_needs_a_ratified_prd_and_no_frd(
    service: AuthoringService, meridian_store: MeridianStore
):
    unratified = await prd(service, ratify=False)
    with pytest.raises(ValueError, match="^Extract needs the PRD's latest revision ratified$"):
        await extract(service, meridian_store, unratified)
    prd_id = await prd(service)
    await extract(service, meridian_store, prd_id)
    with pytest.raises(ChildExists):
        await extract(service, meridian_store, prd_id)


async def test_the_frd_journey_features_coverage_details_and_ratify(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    frd = await extract(service, meridian_store, prd_id)
    first, second = await service.suggestions(frd.id)
    await service.accept_suggestion(first.row.id, operator())
    await reviewed(service, frd.id)
    gate = await service.gate(frd.id)
    assert f"Features: no features.goals names {G2}" in gate.reasons
    await service.accept_suggestion(second.row.id, operator())
    assert await ids(meridian_store, frd.id, "features") == ["FEAT-ACME-01", "FEAT-ACME-02"]

    goals = (await latest(meridian_store, prd_id)).structured["goals"]
    assert await service.coverage(frd.id) == [
        Coverage(G1, {"outcome": "No lost orders", "success_metric": "0 per week"},
                 ("FEAT-ACME-01",), "Goals & Success Metrics"),
        Coverage(G2, {"outcome": "Orders ship on time", "success_metric": "99%"},
                 ("FEAT-ACME-02",), "Goals & Success Metrics"),
    ]  # fmt: skip
    assert [g["id"] for g in goals] == [G1, G2]

    # An operator edit naming a goal the PRD does not have is refused at the save level.
    content = await latest(meridian_store, frd.id)
    feat = content.structured["features"][0]
    fields = {k: v for k, v in feat.items() if k not in ("id", "block_id", "authored_by")}
    with pytest.raises(ChecksFailed) as err:
        await service.save(
            frd.id, base_seq=3, proposal_id=None, actor=operator(),
            edits=[BlockEdit(block_id=str(feat["block_id"]),
                             fields={**fields, "goals": ["GOAL-ACME-009"]})],
        )  # fmt: skip
    assert [f.code for f in err.value.findings] == ["ref-unresolved"]

    # Draft details: one requirement with one acceptance criterion for each feature.
    base = await meridian_store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)
    details = [
        (f"Details of FEAT-ACME-0{n}.", [
            change("functional-requirements",
                   {"label": "R1", "statement": f"It does {n}.", "feature": f"FEAT-ACME-0{n}"}),
            change("acceptance-criteria",
                   {"requirement": "R1", "criterion": {"shape": "invariant", "always": f"{n}"}}),
        ])
        for n in (1, 2)
    ]  # fmt: skip
    await service.submit_suggestions(
        frd.id, details, [], agent(), run_id=run.id, attempts=1, usage=None
    )
    await accept_all(service, frd.id)
    assert await ids(meridian_store, frd.id, "functional-requirements") == [
        "REQ-ACME-001", "REQ-ACME-002"
    ]  # fmt: skip
    assert await ids(meridian_store, frd.id, "acceptance-criteria") == [
        "AC-ACME-001.1", "AC-ACME-002.1"
    ]  # fmt: skip

    await reviewed(service, frd.id)
    seq = (await meridian_store.latest_revision(frd.id)).seq  # type: ignore[union-attr]
    row = await service.ratify(frd.id, revision_seq=seq, actor=operator())
    [prd_ratification] = await meridian_store.ratifications(prd_id)
    assert row.parent_ratification_id == prd_ratification.id


async def test_a_details_suggestion_naming_a_goal_that_does_not_exist_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    frd = await extract(service, meridian_store, prd_id)
    await accept_all(service, frd.id)
    base = await meridian_store.latest_revision(frd.id)
    assert base is not None
    run = await service.start_run(frd.id, "detail", base.id)

    def details(goal: str) -> list[tuple[str, list[dict[str, object]]]]:
        item = {"label": "NEW-1", "statement": f"It serves {goal}.", "feature": "FEAT-ACME-01"}
        return [("Details.", [change("functional-requirements", item)])]

    with pytest.raises(ChecksFailed) as err:
        await service.submit_suggestions(
            frd.id, details("GOAL-ACME-009"), [], agent(), run_id=run.id, attempts=1, usage=None
        )
    assert [f.code for f in err.value.findings if "GOAL-ACME-009" in f.message] == [
        "ref-unresolved"
    ]
    await service.submit_suggestions(
        frd.id, details(G1), [], agent(), run_id=run.id, attempts=1, usage=None
    )
    [view] = [v for v in await service.suggestions(frd.id) if v.row.state == "waiting"]
    assert view.row.reason == "Details."


async def test_the_operator_adds_a_feature(
    service: AuthoringService, meridian_store: MeridianStore
):
    prd_id = await prd(service)
    frd = await extract(service, meridian_store, prd_id)
    await accept_all(service, frd.id)
    block = await goal_block(meridian_store, prd_id, G2)
    item = {"name": "Late alerts", "summary": "Warns of late orders.", "goals": [G2],
            "derived_from": [block]}  # fmt: skip
    revision = await service.add_item(frd.id, "features", item, base_seq=3, actor=operator())
    assert revision.seq == 4
    assert await ids(meridian_store, frd.id, "features") == [
        "FEAT-ACME-01", "FEAT-ACME-02", "FEAT-ACME-03"
    ]  # fmt: skip
    with pytest.raises(ValueError, match="parent-prd-link"):
        await service.add_item(
            frd.id, "parent-prd-link", {"prd": "x"}, base_seq=4, actor=operator()
        )


async def test_coverage_is_empty_without_a_parent(service: AuthoringService):
    assert await service.coverage(await prd(service)) == []
    assert await service.parent_content(await prd(service)) is None
