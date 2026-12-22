"""The integration plan's checks at the save of an owner's edit and at Ratify (integration
plan spec, "The checks"): a save refuses only a failure that the plan did not have before,
Ratify refuses every failure, and the checks read the latest ratified low-level TDDs and the
plans that are ratified now."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

import pytest
from test_frd import accept_all, latest
from test_low_level_state import C1, C2, C3, READ, edit, service  # noqa: F401
from test_tdd_ratify import add, ratify, reviewed
from test_work_queue_service import W1, W2, a_plan, three

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService, ChecksFailed, RatificationRefused
from meridian.application.identity import agent, operator
from meridian.domain.docmodel import ReviewItem

#: The second work order of the Api plan: set-up that builds nothing new.
W1B = "WO-ACME1-02"
SYS, IWO = "SYS-ACME-01", "IWO-ACME-01"
WAITS = "Integration Work Orders: IWO-ACME-01 waits for {}, which is not a work order of a"
WAITS += " ratified plan of this TDD"


@dataclass
class Integration:
    tdd: UUID
    low: dict[str, UUID]  # by component
    api_plan: UUID
    plan: UUID  # the integration plan


@pytest.fixture
async def design(service: AuthoringService, meridian_store: MeridianStore) -> Integration:  # noqa: F811
    """Api (C1) provides READ, Store (C2) calls it, Web (C3); the TDD's key flow uses READ.
    Each component has a ratified low-level TDD and a ratified plan; the Api plan has W1 and
    W1B. The integration plan has one scenario of the key flow and one work order that waits
    for W1, W1B and W2: no check of the integration plan fails."""
    store = meridian_store
    queue = await three(service, store)
    await add(service, store, queue.tdd, "key-flows",
              {"name": "Read orders", "uses": [READ], "steps": "Store asks Api for the orders."})  # fmt: skip
    await ratify(service, store, queue.tdd)
    api_plan = await a_plan(service, store, queue.low[C1], ratified=False)
    flow = str((await latest(store, queue.low[C1])).structured["flows"][0]["id"])
    await add(service, store, api_plan, "work-orders",
              {"title": "Set up", "goal": "The Api runs.", "builds": [flow], "no_proof": "Set-up."})  # fmt: skip
    await ratify(service, store, api_plan)
    for component in (C2, C3):
        await a_plan(service, store, queue.low[component])
    plan = (await service.start_child(queue.tdd, operator(), child_type="integration-plan")).id
    key_flow = str((await latest(store, queue.tdd)).structured["key-flows"][0]["id"])
    await add(service, store, plan, "integration-summary",
              {"goal": "The system reads orders.", "environment": "Local.", "checks": ["make e2e"]})  # fmt: skip
    await add(service, store, plan, "system-scenarios", {
        "name": "Read orders", "flows": [key_flow], "components": [C1, C2],
        "given": "An order.", "steps": "Store asks Api.", "expected": "The order.",
    })  # fmt: skip
    await add(service, store, plan, "integration-work-orders", {
        "title": "Read orders end to end", "goal": "Store reads orders from Api.",
        "proof": [SYS], "waits": [W1, W1B, W2],
    })  # fmt: skip
    return Integration(queue.tdd, queue.low, api_plan, plan)


async def reviewed_all(
    service: AuthoringService,  # noqa: F811
    plan_id: UUID,
    findings: Sequence[tuple[str, ReviewItem]] = (),
) -> UUID:
    """A succeeded review of all plans of the integration plan with `findings`; its run id."""
    tdd_id = (await service.document_view(plan_id)).document.parent_id
    assert tdd_id is not None
    sources = await service.plan_review.review_sources(tdd_id)
    run = await service.start_run(
        plan_id, "system-review", sources[plan_id],
        sources={"documents": {str(k): str(v) for k, v in sources.items()},
                 "dependencies": 1, "scenarios": 1},
    )  # fmt: skip
    await service.plan_review.store_system_review(run.id, findings, agent(), attempts=1, usage=None)
    return run.id


async def integration_reasons(service: AuthoringService, plan: UUID) -> list[str]:  # noqa: F811
    """The reasons of the integration plan's gate that the integration checks give."""
    return [
        r
        for r in (await service.gate(plan)).reasons
        if r.startswith(("Integration Work Orders:", "System Scenarios:"))
    ]


async def test_an_owner_edit_that_adds_a_failure_is_refused(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,
) -> None:
    with pytest.raises(ChecksFailed) as err:
        await edit(service, meridian_store, design.plan, "integration-work-orders", 0,
                   waits=[W1, W1B, W2, "WO-PRI4-99"])  # fmt: skip
    assert [(f.code, f.item, f.message) for f in err.value.findings] == [
        ("wait-unknown", IWO, (f"{IWO} waits for WO-PRI4-99, which is not a work order of a"
                               " ratified plan of this TDD")),
    ]  # fmt: skip

    # the flow the Api plan builds changes: the plan is a draft, so W1 and W1B are no work
    # orders of a ratified plan now; an edit that keeps these failures is saved
    await edit(service, meridian_store, design.low[C1], "flows", 0, name="serve all")
    await edit(service, meridian_store, design.plan, "integration-work-orders", 0,
               title="Read the orders end to end")  # fmt: skip
    assert (await latest(meridian_store, design.plan)).structured["integration-work-orders"][0][
        "title"
    ] == "Read the orders end to end"
    assert WAITS.format(W1) in await integration_reasons(service, design.plan)


async def test_ratify_is_refused_while_a_check_fails(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,
) -> None:
    """Review Focus 3: the Api plan is ratified again after the integration plan, without
    the work order that the integration plan waits for."""
    assert await integration_reasons(service, design.plan) == []
    await reviewed_all(service, design.plan)
    await ratify(service, meridian_store, design.plan)

    gone = (await latest(meridian_store, design.api_plan)).structured["work-orders"][1]
    assert gone["id"] == W1B
    base = await meridian_store.latest_revision(design.api_plan)
    assert base is not None
    run = await service.start_run(design.api_plan, "revise", base.id)
    drop = {"section": "work-orders", "action": "delete", "block_id": gone["block_id"]}
    await service.submit_suggestions(
        design.api_plan, [("Set-up is in W1.", [drop])], [], agent(), run_id=run.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await accept_all(service, design.api_plan)
    await ratify(service, meridian_store, design.api_plan)

    assert await integration_reasons(service, design.plan) == [WAITS.format(W1B)]
    seq = (await meridian_store.latest_revision(design.plan)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused, match=re.escape(f"{W1B}, which is not a work order")):
        await service.ratify(design.plan, revision_seq=seq, actor=operator())


async def test_the_checks_read_ratified_revisions(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,
) -> None:
    """A low-level TDD counts at its latest ratification: a newer draft revision that says a
    criterion is proven elsewhere gives no finding until it is ratified."""
    criterion = str((await service.ancestors(design.tdd))["frd"].structured[
        "acceptance-criteria"][0]["id"])  # fmt: skip
    await edit(service, meridian_store, design.low[C3], "design-summary", 0, proven_elsewhere=[
        {"entry": "e1", "criterion": criterion, "reason": "Only the whole system shows it."},
    ])  # fmt: skip
    assert await integration_reasons(service, design.plan) == []

    await ratify(service, meridian_store, design.low[C3])
    assert await integration_reasons(service, design.plan) == [
        f"System Scenarios: {criterion} (proven elsewhere by the Web) is in no system scenario"
    ]


async def test_a_criterion_with_no_path_refuses_ratify_until_the_path_exists(
    service: AuthoringService,  # noqa: F811
    meridian_store: MeridianStore,
    design: Integration,
) -> None:
    """The Api's low-level TDD stops realizing the requirements, so no ratified low-level TDD
    realizes them and their criteria have no path to a work order; when it realizes them
    again, and its scenario names them, the gate is clear."""
    store, api = meridian_store, design.low[C1]
    structured = (await latest(store, api)).structured
    reqs = list(structured["design-summary"][0]["realizes"])
    named = list(structured["integration-scenarios"][0]["requirements"])
    frd = (await service.ancestors(design.tdd))["frd"].structured["acceptance-criteria"]
    gaps = [
        f"System Scenarios: {ac['id']} has no path to a work order: no ratified low-level TDD"
        f" realizes {ac['requirement']}"
        for ac in frd
    ]
    assert await integration_reasons(service, design.plan) == []

    await edit(service, store, api, "design-summary", 0, realizes=[])
    await edit(service, store, api, "integration-scenarios", 0, requirements=[])
    await ratify(service, store, api)
    await ratify(service, store, design.api_plan)  # a new ratification of the low-level TDD
    assert await integration_reasons(service, design.plan) == gaps
    await reviewed_all(service, design.plan)  # so that no review is missing: only the checks
    await reviewed(service, design.plan)
    seq = (await store.latest_revision(design.plan)).seq  # type: ignore[union-attr]
    with pytest.raises(RatificationRefused, match=re.escape(gaps[0])):
        await service.ratify(design.plan, revision_seq=seq, actor=operator())

    await edit(service, store, api, "integration-scenarios", 0, requirements=named)
    await edit(service, store, api, "design-summary", 0, realizes=reqs)
    await ratify(service, store, api)
    await ratify(service, store, design.api_plan)
    assert await integration_reasons(service, design.plan) == []
    await reviewed_all(service, design.plan)
    await ratify(service, store, design.plan)
