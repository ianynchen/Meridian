"""The review of all plans in the service (MERIDIAN-132, "The findings", "The gate"): each
finding's home on any document under the TDD, the stored findings, the review's status and
the integration plan's gate."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from uuid import UUID

import pytest
from psycopg.types.json import Jsonb
from test_frd import latest
from test_integration_plan_checks import IWO, Integration, design, reviewed_all  # noqa: F401
from test_low_level_state import C1, C2, edit, service  # noqa: F401 (fixture)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed, SourcesChanged
from meridian.application.identity import agent, operator
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import ReviewItem

NOT_REVIEWED = "The plans are not reviewed together: review all plans"
CHANGED = "The {} changed after the review of all plans: review all plans again"
STORE_LOW = "The Store low-level TDD has 1 open item from this document"


async def item_of(store: MeridianStore, doc_id: UUID, prefix: str) -> tuple[str, UUID]:
    """The first item of the document's latest revision whose id starts with `prefix`."""
    for entries in (await latest(store, doc_id)).structured.values():
        for entry in entries:
            if str(entry.get("id", "")).startswith(prefix):
                return str(entry["id"]), UUID(str(entry["block_id"]))
    raise AssertionError(f"no {prefix} item")


def finding(rating: str = "blocking") -> ReviewItem:
    return ReviewItem.model_validate(
        {"kind": "finding", "rating": rating, "section": "", "class": "conflict",
         "note": "Store calls read_orders with a field that Api does not take."}
    )  # fmt: skip


async def test_homes_reach_every_document_under_the_tdd(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    homes, twice = await service.plan_review.tdd_item_homes(design.tdd)
    cd, block = await item_of(meridian_store, design.low[C2], "CD-")
    assert homes[cd] == (design.low[C2], block)
    assert homes[IWO][0] == design.plan
    assert twice == frozenset()
    sources = await service.plan_review.review_sources(design.tdd)
    assert design.api_plan in sources and design.plan in sources and design.tdd in sources


async def test_an_id_two_documents_hold_is_in_the_second_value(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    # an id carries its component's prefix; a revision written by hand can still repeat one
    revision = await meridian_store.latest_revision(design.low[C1])
    assert revision is not None
    content = StoredContent.model_validate(revision.content).model_dump(mode="json")
    next(e for entries in content["structured"].values() for e in entries)["id"] = cd
    async with meridian_store._tx() as conn:
        await conn.execute(
            meridian_store._q("UPDATE {s}.revision SET content = %s WHERE id = %s"),
            (Jsonb(content), revision.id),
        )
    _, twice = await service.plan_review.tdd_item_homes(design.tdd)
    assert twice == {cd}


async def test_a_finding_is_stored_on_its_home(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    cd, block = await item_of(meridian_store, design.low[C2], "CD-")
    run_id = await reviewed_all(service, design.plan, [(cd, finding()), (IWO, finding())])
    meta = {"raised_by": "system-review", "run": str(run_id)}
    [home] = [t for t in await service.threads(design.low[C2]) if t.anchor_meta == meta]
    assert (UUID(home.block_id), home.origin_document_id, home.kind) == (
        block,
        design.plan,
        "finding",
    )
    [own] = [t for t in await service.threads(design.plan) if t.anchor_meta == meta]
    assert own.origin_document_id is None
    assert (await meridian_store.get_document(design.low[C2])).state == "ratified"  # type: ignore[union-attr]
    assert (await service.get_run(run_id)).state == "succeeded"
    assert {t.id for t in await service.plan_review.system_review_threads(design.plan)} == {
        home.id,
        own.id,
    }
    status = await service.plan_review.system_review_status(design.plan)
    assert status.last is not None and status.last.id == run_id
    assert (status.failed, status.current, status.changed) == (None, True, ())


async def test_nothing_is_stored_when_a_source_changed(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    sources = await service.plan_review.review_sources(design.tdd)
    run = await service.start_run(
        design.plan, "system-review", sources[design.plan],
        sources={"documents": {str(k): str(v) for k, v in sources.items()},
                 "dependencies": 1, "scenarios": 1},
    )  # fmt: skip
    await edit(service, meridian_store, design.api_plan, "work-orders", 0, title="Serve")
    with pytest.raises(SourcesChanged):
        await service.plan_review.store_system_review(
            run.id, [(cd, finding())], agent(), attempts=1, usage=None
        )
    assert await service.plan_review.system_review_threads(design.plan) == []
    assert (await service.get_run(run.id)).state == "running"


async def test_the_gate_holds_the_integration_plan_until_a_current_review(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    assert NOT_REVIEWED in (await service.gate(design.plan)).reasons
    assert NOT_REVIEWED not in (await service.gate(design.api_plan)).reasons
    cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    await reviewed_all(service, design.plan, [(cd, finding())])
    reasons = (await service.gate(design.plan)).reasons
    assert NOT_REVIEWED not in reasons and STORE_LOW in reasons
    [thread] = await service.plan_review.system_review_threads(design.plan)
    with pytest.raises(ValueError) as refused:
        await service.defer_item(thread.id, "Later.", operator())
    assert str(refused.value) == (
        "A blocking item from another document is answered or rejected, not deferred"
    )

    # Review Focus 5: a plan changed after the review
    await edit(service, meridian_store, design.api_plan, "work-orders", 0, title="Serve")
    reasons = (await service.gate(design.plan)).reasons
    assert CHANGED.format("Api plan") in reasons
    status = await service.plan_review.system_review_status(design.plan)
    assert (status.current, status.changed) == (False, (design.api_plan,))


async def test_a_finding_on_the_tdd_counts_once_and_a_reject_stands(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    """Review Focus 1 and 2."""
    flow, _ = await item_of(meridian_store, design.tdd, "FLOW-")
    await reviewed_all(service, design.plan, [(flow, finding())])
    reasons = (await service.gate(design.plan)).reasons
    assert [r for r in reasons if "from this document" in r] == [
        "The TDD has 1 open item from this document"
    ]
    asked = len(await service.review_requests(design.tdd))
    [thread] = await service.plan_review.system_review_threads(design.plan)
    await service.reject_item(thread.id, "The TDD is right.", operator())
    assert len(await service.review_requests(design.tdd)) == asked  # no review request
    reasons = (await service.gate(design.plan)).reasons
    assert not [r for r in reasons if "from this document" in r or "review all plans" in r]
    assert (await service.plan_review.system_review_status(design.plan)).current


async def test_the_integration_plans_own_review_does_not_see_the_findings(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    """`raised_on_parent` feeds the integration plan's own review: no system-review finding."""
    flow, _ = await item_of(meridian_store, design.tdd, "FLOW-")
    await reviewed_all(service, design.plan, [(flow, finding())])
    assert await service.raised_on_parent(design.plan) == []
    assert len(await service.raised_elsewhere(design.plan)) == 1


async def test_an_item_routed_above_the_tdd_still_holds_the_gate(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration
) -> None:
    frd_id = (await service.document_view(design.tdd)).document.parent_id
    assert frd_id is not None
    criterion, _ = await item_of(meridian_store, frd_id, "AC-")
    routed = finding().model_copy(update={"parent_item": criterion})
    await service.raise_items(design.plan, [routed], agent())
    reasons = (await service.gate(design.plan)).reasons
    assert "The FRD has 1 open item from this document" in reasons
    assert len(await service.raised_elsewhere(design.plan)) == 1


@pytest.mark.parametrize("twice", [False, True])
async def test_an_unknown_or_repeated_id_stores_nothing(
    service: AuthoringService, meridian_store: MeridianStore, design: Integration, twice: bool
) -> None:
    cd, _ = await item_of(meridian_store, design.low[C2], "CD-")
    if twice:
        await test_an_id_two_documents_hold_is_in_the_second_value(service, meridian_store, design)
    sources = await service.plan_review.review_sources(design.tdd)
    run = await service.start_run(
        design.plan, "system-review", sources[design.plan],
        sources={"documents": {str(k): str(v) for k, v in sources.items()},
                 "dependencies": 1, "scenarios": 1},
    )  # fmt: skip
    item = cd if twice else "CD-ACME9-99"
    with pytest.raises(ChecksFailed) as failed:
        await service.plan_review.store_system_review(
            run.id, [(item, finding())], agent(), attempts=1, usage=None
        )
    assert [f.code for f in failed.value.findings] == ["review-anchor-unresolved"]
    assert await service.plan_review.system_review_threads(design.plan) == []
    assert (await service.get_run(run.id)).state == "running"
