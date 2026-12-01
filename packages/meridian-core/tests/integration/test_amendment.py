"""The amendment rule of a low-level TDD (docs/components/plan-clarifications.md §4): a save
that only adds a clarification leaves a ratified design ratified; each other save does not."""

# ruff: noqa: F811 (a test names the fixture that it imports)

from typing import Any
from uuid import UUID

import pytest
from test_frd import latest
from test_low_level_state import (  # noqa: F401 (fixtures)
    C3,
    Design,
    design,
    edit,
    service,
    state,
)  # fmt: skip
from test_plan_start import (
    test_a_ratified_low_level_tdd_starts_its_plan_and_the_plan_ratifies_when_whole as plan_made,
)

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.identity import agent, operator

CLARIFICATION = {
    "label": "NEW-1", "about": "LF-ACME3-01", "source": "owner",
    "question": "What is the format of the log line?",
    "answer": "One line: `code=<code> bytes=<n>`.",
}  # fmt: skip


def insert(section: str, item: dict[str, Any]) -> dict[str, Any]:
    return {"section": section, "action": "insert", "block_id": None, "after": None, "item": item}


async def accepted(
    service: AuthoringService, store: MeridianStore, doc_id: UUID, changes: list[dict[str, Any]]
) -> None:
    """An agent's suggestion with `changes` on the document, accepted by the owner."""
    base = await store.latest_revision(doc_id)
    assert base is not None
    run = await service.start_run(doc_id, "revise", base.id)
    [row] = await service.submit_suggestions(
        doc_id, [("The plan needs it.", changes)], [], agent(), run_id=run.id, attempts=1,
        usage=None,
    )  # fmt: skip
    await service.accept_suggestion(row.id, operator())


async def test_a_save_that_only_adds_a_clarification_keeps_the_design_ratified(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    low_id = design.low[C3]
    before = await meridian_store.ratifications(low_id)
    await accepted(service, meridian_store, low_id, [insert("clarifications", CLARIFICATION)])

    assert await state(meridian_store, low_id) == "ratified"
    [entry] = (await latest(meridian_store, low_id)).structured["clarifications"]
    assert (entry["id"], entry["about"]) == ("CL-ACME3-01", "LF-ACME3-01")
    revision = await meridian_store.latest_revision(low_id)
    assert revision is not None and revision.note == "Amendment: 1 clarification added"
    after = await meridian_store.ratifications(low_id)
    assert len(after) == len(before) + 1
    # by the owner who accepted it, on the new revision, with the same pin of the TDD
    assert (after[-1].revision_id, after[-1].ratified_by) == (revision.id, operator().as_str())
    assert after[-1].parent_ratification_id == before[-1].parent_ratification_id
    assert (await service.gate(low_id)).reasons == ()  # no review is needed for it


async def test_two_suggestions_of_one_run_are_two_amendments(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    # The second waits while the first is accepted: it must not stop the ratification.
    low_id = design.low[C3]
    base = await meridian_store.latest_revision(low_id)
    assert base is not None
    run = await service.start_run(low_id, "revise", base.id)
    second = {**CLARIFICATION, "label": "NEW-2", "question": "Which level has the log line?"}
    rows = await service.submit_suggestions(
        low_id,
        [("One.", [insert("clarifications", CLARIFICATION)]),
         ("Two.", [insert("clarifications", second)])],
        [], agent(), run_id=run.id, attempts=1, usage=None,
    )  # fmt: skip
    for row in rows:
        await service.accept_suggestion(row.id, operator())
        assert await state(meridian_store, low_id) == "ratified"
    entries = (await latest(meridian_store, low_id)).structured["clarifications"]
    assert [e["id"] for e in entries] == ["CL-ACME3-01", "CL-ACME3-02"]


async def test_a_change_of_an_old_clarification_is_a_normal_save(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    low_id = design.low[C3]
    await accepted(service, meridian_store, low_id, [insert("clarifications", CLARIFICATION)])
    await edit(service, meridian_store, low_id, "clarifications", 0, answer="No log line.")
    assert await state(meridian_store, low_id) == "draft"


async def test_an_amendment_that_cannot_be_ratified_is_a_normal_save(
    service: AuthoringService, meridian_store: MeridianStore, design: Design,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    async def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("a proposal is live")

    monkeypatch.setattr(meridian_store, "record_ratification", refuse)
    low_id = design.low[C3]
    await accepted(service, meridian_store, low_id, [insert("clarifications", CLARIFICATION)])
    assert await state(meridian_store, low_id) == "draft"
    assert "Review needed" in (await service.gate(low_id)).reasons


async def test_a_save_that_also_changes_the_design_is_a_normal_save(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    low_id = design.low[C3]
    risk = insert("risks", {"risk": "Load.", "mitigation": "A cache."})
    await accepted(service, meridian_store, low_id, [insert("clarifications", CLARIFICATION), risk])
    assert await state(meridian_store, low_id) == "draft"
    assert "Review needed" in (await service.gate(low_id)).reasons


async def test_a_ratified_plan_is_draft_after_an_amendment_of_its_design(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    # The plan must take up the new entry, so the parent-change rule applies to it.
    await plan_made(service, meridian_store, design)
    [plan] = await service.children_of(design.low[C3])
    assert await state(meridian_store, plan.id) == "ratified"
    await accepted(
        service, meridian_store, design.low[C3], [insert("clarifications", CLARIFICATION)]
    )
    assert await state(meridian_store, design.low[C3]) == "ratified"
    assert await state(meridian_store, plan.id) == "draft"
    # and the plan cannot be ratified again with no look at the new entry
    assert (await service.review_requests(plan.id))[-1].reason == "parent_changed"


async def test_a_save_while_a_run_works_on_the_plan_is_a_normal_save(
    service: AuthoringService, meridian_store: MeridianStore, design: Design
) -> None:
    await plan_made(service, meridian_store, design)
    [plan] = await service.children_of(design.low[C3])
    base = await meridian_store.latest_revision(plan.id)
    assert base is not None
    await service.start_run(plan.id, "revise", base.id)
    await accepted(
        service, meridian_store, design.low[C3], [insert("clarifications", CLARIFICATION)]
    )
    assert await state(meridian_store, design.low[C3]) == "draft"
    assert "Review needed" in (await service.gate(design.low[C3])).reasons
