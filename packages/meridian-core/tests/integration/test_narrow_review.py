"""The narrow re-check (design-review-loop §4): after a full review with no blocking item, the
next review reads the changed blocks and their neighbours in full, answers only the touched
coherence groups, checks by code that each answer fix landed, and lists its advisory items."""

import json
from typing import Any
from uuid import UUID

import pytest
from test_design_runner import detailing, runner
from test_review_coherence import GROUPS, answers, reviewed
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.service import BlockEdit
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.domain.authoring import StoredContent

ADVISORY = {"kind": "finding", "rating": "advisory", "section": "design-decisions",
            "item": None, "note": "The rationale is thin.", "class": "weak",
            "quote": "Managed."}  # fmt: skip
CHOICE_OK = [{"group": "choice", "result": "ok", "note": "One line."}]


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


async def latest(store: MeridianStore, doc_id: UUID) -> tuple[int, StoredContent]:
    row = await store.latest_revision(doc_id)
    assert row is not None
    return row.seq, StoredContent.model_validate(row.content)


async def one(store: MeridianStore, doc_id: UUID, section: str) -> dict[str, Any]:
    [item] = (await latest(store, doc_id))[1].structured[section]
    return dict(item)


async def hand_edit(
    service: AuthoringService, store: MeridianStore, doc_id: UUID, section: str, **fields: object
) -> None:
    item = await one(store, doc_id, section)
    kept = {k: v for k, v in item.items() if k not in ("id", "block_id", "authored_by")}
    await service.save(
        doc_id, base_seq=(await latest(store, doc_id))[0], proposal_id=None, actor=operator(),
        edits=[BlockEdit(block_id=str(item["block_id"]), fields=kept | fields)],
    )  # fmt: skip


async def fixed(
    service: AuthoringService, store: MeridianStore, rating: str = "advisory"
) -> tuple[UUID, UUID]:
    """(tdd_id, item id): a designed TDD after a full review that raised one item of `rating`
    on its Design Decision (a blocking one: and a second, clean full review), and an accepted
    answer fix of that item (a new rationale)."""
    tdd_id = await detailing(service, store)
    script = [reviewed(answers(), {**ADVISORY, "rating": rating})]
    if rating == "blocking":
        script.append(reviewed(answers()))
    for step in script:
        await service.request_review(tdd_id, operator())
        _, run = await narrow(service, tdd_id, step)
        assert run.usage["review_scope"] == "full"
    [item] = await service.threads(tdd_id)
    revision = await store.latest_revision(tdd_id)
    assert revision is not None
    answer = await service.start_run(tdd_id, "revise", revision.id, item_id=item.id)
    decision = await one(store, tdd_id, "design-decisions")
    fields = {k: v for k, v in decision.items() if k not in ("id", "block_id", "authored_by")}
    change = {"section": "design-decisions", "action": "replace",
              "block_id": decision["block_id"], "after": None,
              "item": {**fields, "rationale": "Managed, and the team runs it already."}}  # fmt: skip
    [suggestion] = await service.submit_suggestions(
        tdd_id, [("The answer.", [change])], [], agent(), run_id=answer.id, attempts=1, usage={}
    )
    await service.accept_suggestion(suggestion.id, operator())
    return tdd_id, item.id


def changed_part(prompt: str) -> list[str]:
    """The changed set that the prompt lists (a JSON list on its own lines)."""
    scope = prompt.split("# The document")[0]
    return json.loads(scope[scope.rindex("\n[") :])


async def narrow(service: AuthoringService, tdd_id: UUID, *script: Any) -> tuple[Any, Any]:
    """(fake, run): the next review of `tdd_id`, which plays `script`."""
    fake, runs = runner(service, *script)
    chains = RunCoordinator(runs)
    run = await chains.start_review(tdd_id)
    await chains.wait_idle()
    return fake, await service.get_run(run.id)


async def test_narrow_prompt_has_changed_blocks_in_full_and_others_as_outline(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store)
    fake, run = await narrow(service, tdd_id, reviewed(CHOICE_OK))

    assert run.state == "succeeded" and run.usage["review_scope"] == "narrow"
    session = fake.sessions[0][3]
    assert "read_items" in [t.name for t in session.tools]  # D6
    document = session.prompts[0].split("# The parent document")[0]
    assert "Managed, and the team runs it already." in document  # the changed block, in full
    assert "- id: CON-ACME-01; name: orders…" in document  # an unchanged block: one line
    assert "An order." not in document
    assert changed_part(session.prompts[0]) == ["DD-ACME-01"]  # the changed set, by item id


async def test_owner_hand_edit_is_in_the_changed_set(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store)
    await hand_edit(service, meridian_store, tdd_id, "components", responsibility="It sells.")
    fake, run = await narrow(
        service,
        tdd_id,
        reviewed(answers()),  # the component's group, the contract's (a party) and choice
    )

    assert (run.state, run.attempts) == ("succeeded", 1)
    prompt = fake.sessions[0][3].prompts[0]
    assert "It sells." in prompt
    assert changed_part(prompt) == ["COMP-ACME-01", "DD-ACME-01"]


async def test_narrow_review_answers_only_touched_groups(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store)
    fake, run = await narrow(service, tdd_id, reviewed(CHOICE_OK))

    assert (run.state, run.attempts) == ("succeeded", 1)
    prompt = fake.sessions[0][3].prompts[0]
    assert "- choice (choice): " in prompt
    assert not any(f"- {g} (" in prompt for g in GROUPS if g != "choice")


async def test_narrow_review_with_no_blocking_closes_the_request(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store)
    _, run = await narrow(service, tdd_id, reviewed(CHOICE_OK, {**ADVISORY, "note": "Other."}))

    assert run.state == "succeeded" and run.usage["new_blocking"] == 0
    assert all(r.completed_at is not None for r in await service.review_requests(tdd_id))
    assert "Review needed" not in (await service.gate(tdd_id)).reasons


async def test_result_line_counts_listed_advisory_items(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store)
    two = [{**ADVISORY, "note": "One."}, {**ADVISORY, "note": "Two."}]
    _, run = await narrow(service, tdd_id, reviewed(CHOICE_OK, *two))

    assert run.usage["result"] == (
        "Narrow re-check: 0 blocking; 2 advisory listed (not required for Ratify)"
    )


async def test_a_fix_undone_by_hand_is_a_code_finding(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, item_id = await fixed(service, meridian_store)
    await hand_edit(service, meridian_store, tdd_id, "design-decisions", rationale="Managed.")
    fake, run = await narrow(service, tdd_id, turn(review()))  # no group: no coherence

    assert run.state == "succeeded"
    assert changed_part(fake.sessions[0][3].prompts[0]) == []  # back to the reviewed text
    found = [t for t in await service.threads(tdd_id) if t.id != item_id]
    assert [(t.severity, t.class_) for t in found] == [("advisory", "missing")]
    note = (await service.thread_messages(tdd_id))[-1].body
    assert note == f"the fix of item {item_id} did not land: DD-ACME-01 rationale changed after it"
    assert run.usage["result"] == (
        "Narrow re-check: 0 blocking; 1 advisory listed (not required for Ratify)"
    )


async def test_new_blocking_counts_blocking_items_but_not_routed_ones(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id = await detailing(service, meridian_store)
    await service.request_review(tdd_id, operator())
    blocking = {**ADVISORY, "rating": "blocking"}
    routed = {**blocking, "parent_item": "REQ-ACME-001", "note": "The REQ is wrong."}
    _, run = await narrow(service, tdd_id, reviewed(answers(), blocking, routed))

    assert run.state == "succeeded"
    assert (run.usage["review_scope"], run.usage["new_blocking"]) == ("full", 1)


async def test_a_finding_the_owner_rejected_is_not_raised_again(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, item_id = await fixed(service, meridian_store)
    await hand_edit(service, meridian_store, tdd_id, "design-decisions", rationale="Managed.")
    await narrow(service, tdd_id, turn(review()))
    [code] = [t for t in await service.threads(tdd_id) if t.id != item_id]
    await service.reject_item(code.id, "The short rationale is enough.", operator())
    await service.request_review(tdd_id, operator())

    _, run = await narrow(service, tdd_id, turn(review()))

    assert run.state == "succeeded" and run.usage["review_scope"] == "narrow"
    assert len(await service.threads(tdd_id)) == 2  # the answered item and the rejected one


async def test_a_blocking_fix_that_did_not_land_makes_the_next_review_full(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, _ = await fixed(service, meridian_store, "blocking")
    await hand_edit(service, meridian_store, tdd_id, "design-decisions", rationale="Managed.")
    _, run = await narrow(service, tdd_id, turn(review()))

    assert (run.usage["review_scope"], run.usage["new_blocking"]) == ("narrow", 1)
    await service.request_review(tdd_id, operator())
    _, after = await narrow(service, tdd_id, reviewed(answers()))
    assert after.usage["review_scope"] == "full"
