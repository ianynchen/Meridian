"""The review of all plans in the API (MERIDIAN-132, "The pages"): the start route, and the
`/components` reply in each state of the review."""

import asyncio
from uuid import UUID

import httpx
from conftest import FakeEngine
from test_component_dependencies_api import C1, components, put, structured
from test_plan import project, reviewed_all, written
from test_slice2 import detail

from meridian.adapters.api import AppDeps
from meridian.application.identity import agent
from meridian.domain.docmodel import ReviewItem

NOTE = "Store calls read_stock with a field that Api does not take."


def finding(item: str, rating: str = "blocking") -> tuple[str, ReviewItem]:
    return item, ReviewItem.model_validate(
        {"kind": "finding", "rating": rating, "section": "", "class": "conflict", "note": NOTE}
    )


async def review(deps: AppDeps, plan: str, *found: tuple[str, ReviewItem]) -> UUID:
    """A succeeded review of all plans with `found`; returns its run."""
    tdd = (await deps.service.document_view(UUID(plan))).document.parent_id
    assert tdd is not None
    sources = await deps.service.plan_review.review_sources(tdd)
    read = {
        "documents": {str(k): str(v) for k, v in sources.items()},
        "dependencies": 1,
        "scenarios": 1,
    }
    run = await deps.service.start_run(
        UUID(plan), "system-review", sources[UUID(plan)], sources=read
    )
    await deps.service.plan_review.store_system_review(
        run.id, list(found), agent(), attempts=1, usage=None
    )
    return run.id


async def system(client: httpx.AsyncClient, tdd: str) -> dict:  # type: ignore[type-arg]
    return (await components(client, tdd))["system_review"]  # type: ignore[no-any-return]


async def test_the_route_refuses_with_the_start_rules_reason(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    shown = await components(client, p.tdd)
    assert shown["system_review"] is None
    said = "Write the integration plan first"
    assert shown["system_review_ready"] == {"ready": False, "reason": said, "dependencies": 0, "scenarios": 0}  # fmt: skip
    refused = await client.post(f"/documents/{p.tdd}/system-review")
    assert (refused.status_code, refused.json()["detail"]) == (400, said)
    not_tdd = await client.post(f"/documents/{p.plan[C1]}/system-review")
    assert (not_tdd.status_code, not_tdd.json()["detail"]) == (400, "not a TDD")


async def test_ready_gives_the_counts_and_the_start_runs(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    await written(deps, p)
    shown = await components(client, p.tdd)
    assert shown["system_review_ready"] == {"ready": True, "reason": None, "dependencies": 1, "scenarios": 1}  # fmt: skip
    assert shown["system_review"]["state"] == "none"
    engine.gate = asyncio.Event()  # the run works until the gate opens
    started = await client.post(f"/documents/{p.tdd}/system-review")
    assert started.status_code == 202, started.text
    assert started.json()["run"]["verb"] == "system-review"
    assert (await system(client, p.tdd))["state"] == "running"
    engine.gate.set()


async def test_a_review_with_findings_is_done_then_out_of_date(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    iwo = (await structured(deps, plan))["integration-work-orders"][0]["id"]
    await review(deps, plan, finding(p.wo[C1]), finding(iwo, "advisory"))
    shown = await system(client, p.tdd)
    assert (shown["state"], shown["dependencies"], shown["scenarios"]) == ("done", 1, 1)
    assert shown["reviewed_at"] is not None and shown["changed"] == []
    assert shown["closed"] == [] and shown["failed_reason"] is None
    blocks = {f["item"]: f for f in shown["open"]}
    api = blocks[p.wo[C1]]
    assert (api["document_id"], api["document_name"], api["document_type"]) == (p.plan[C1], "Api", "plan")  # fmt: skip
    assert (api["document_state"], api["rating"], api["gates"], api["state"]) == ("ratified", "blocking", True, "open")  # fmt: skip
    assert api["note"] == NOTE and api["reason"] is None and api["block_id"]
    home = blocks[iwo]
    assert (home["document_name"], home["document_type"], home["gates"]) == ("Integration plan", "integration plan", False)  # fmt: skip
    # the item as its home document's page shows it
    [item] = [i for i in (await detail(client, p.plan[C1]))["items"] if i["raised_by"]]
    assert item["raised_by"] == "system-review" and item["block_id"] == api["block_id"]
    assert all(i["raised_by"] is None for i in (await detail(client, p.tdd))["items"])
    refused = await client.post(f"/documents/{p.tdd}/system-review")
    assert (refused.status_code, refused.json()["detail"]) == (400, "Nothing changed since this review")  # fmt: skip
    # a closed finding moves to `closed` with its reason
    thread = next(t for t in await deps.service.plan_review.system_review_threads(UUID(plan)) if t.document_id == UUID(plan))  # fmt: skip
    await deps.service.reject_item(thread.id, "Not a problem.", deps.operator)
    shown = await system(client, p.tdd)
    assert [(f["item"], f["state"], f["reason"]) for f in shown["closed"]] == [(iwo, "rejected", "Not a problem.")]  # fmt: skip
    # a change of a read document makes the review out of date
    one = (await structured(deps, p.plan[C1]))["work-orders"][0]
    await put(deps, p.plan[C1], "work-orders", {"title": "Extra", "goal": "More.", "builds": one["builds"], "proof": one["proof"]})  # fmt: skip
    shown = await system(client, p.tdd)
    assert shown["state"] == "out-of-date"
    assert [(d["id"], d["name"], d["document_type"]) for d in shown["changed"]] == [(p.plan[C1], "Api", "plan")]  # fmt: skip
    assert len(shown["open"]) == 1


async def test_a_failed_run_shows_its_reason_above_the_last_review(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    p = await project(client, engine, deps)
    plan = await written(deps, p)
    await reviewed_all(deps, plan)
    failed = await deps.service.start_run(UUID(plan), "system-review", (await deps.service.plan_review.review_sources(UUID(p.tdd)))[UUID(plan)], sources={"documents": {}, "dependencies": 0, "scenarios": 0})  # fmt: skip
    await deps.service.fail_run(failed.id, "The agent stopped.", 1, None)
    shown = await system(client, p.tdd)
    assert (shown["state"], shown["failed_reason"], shown["reviewed_at"] is not None) == ("failed", "The agent stopped.", True)  # fmt: skip
