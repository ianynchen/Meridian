"""The low-level-design run against the real scratch store, with the scripted fake engine
(low-level TDD slice 2, Task 2): the note, the refusal, the one-suggestion check through the
repair loop, the system section and the migration."""

from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, prompts_used
from test_frd import change
from test_low_level_start import C1, ratified_tdd
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.assistants.prompts import low_level_design_note
from meridian.application.assistants.runner import DraftRunner, can_low_level_design
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

ONE = "A low-level-design run makes exactly one suggestion"
SUMMARY = change(
    "design-summary",
    {"summary": "Serves orders.", "realizes": ["REQ-ACME-001"], "follows": ["DD-ACME-01"]},
)
CONTRACT = change("contract-details", {"contract": "CON-ACME-01", "detail": "GET /orders."})
DELTA = change(
    "architecture-delta",
    {"label": "X1", "parent_entry": "DELTA-ACME-001", "op": "add", "kind": "component",
     "subject": "Api", "driven_by": ["REQ-ACME-001"], "verification": "review-only"},
)  # fmt: skip
RISK = change("risks", {"risk": "Slow reads.", "mitigation": "A cache."})


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def suggest(*suggestions: list[dict[str, Any]]) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "The design.", "changes": s} for s in suggestions],
            "review_items": [],
        }
    )


def runner(service: AuthoringService, *script: EngineTurn) -> tuple[FakeEngine, DraftRunner]:
    fake = FakeEngine(list(script))
    return fake, DraftRunner(service, load_declaration(), fake)


async def low_level(service: AuthoringService, store: MeridianStore) -> tuple[UUID, UUID]:
    """(tdd_id, low_id): a ratified TDD and the started low-level TDD of its C1."""
    _, tdd_id = await ratified_tdd(service, store)
    return tdd_id, (await service.start_child(tdd_id, operator(), C1)).id


def test_the_note_is_fixed_text():
    note = low_level_design_note()
    assert "$" not in note
    for word in ("Parent TDD link", "follows", "parent_entry", "`pending`"):
        assert word in note


def test_can_low_level_design_is_the_per_item_rule(service: AuthoringService):
    declaration = load_declaration()
    assert can_low_level_design(service, declaration.document_type("low-level-tdd"))
    for type_id in ("prd", "frd", "tdd"):
        assert not can_low_level_design(service, declaration.document_type(type_id))


async def test_start_refuses_on_a_tdd(service: AuthoringService, meridian_store: MeridianStore):
    tdd_id, _ = await low_level(service, meridian_store)
    _, runs = runner(service)
    with pytest.raises(
        ValueError, match="^Only a document that designs one item of its parent can draft this"
    ):
        await runs.start_low_level_design(tdd_id)
    assert await service.runs_for(tdd_id) == []


async def test_a_run_fills_the_sections_in_one_suggestion(
    service: AuthoringService, meridian_store: MeridianStore
):
    tdd_id, low_id = await low_level(service, meridian_store)
    assert await service.unclaimed(tdd_id) == ["COMP-ACME-02", "CON-ACME-01", "DELTA-ACME-001"]
    _, runs = runner(service, suggest([SUMMARY, CONTRACT, DELTA]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert run.verb == "low-level-design"
    assert (await service.get_run(run.id)).state == "succeeded"
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "low-level-design.md"} <= used
    [waiting] = [s for s in await service.suggestions(low_id) if s.row.state == "waiting"]
    await service.accept_suggestion(waiting.row.id, operator())
    assert await service.unclaimed(tdd_id) == ["COMP-ACME-02"]


async def repaired(service: AuthoringService, store: MeridianStore, first: EngineTurn) -> None:
    """A run whose `first` turn is not one suggestion succeeds on its repair turn."""
    _, low_id = await low_level(service, store)
    fake, runs = runner(service, first, suggest([SUMMARY, RISK]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert f"low-level-design-one — -/-/- — {ONE}" in session.prompts[1]
    assert len(await service.suggestions(low_id)) == 1


async def test_two_suggestions_get_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    await repaired(service, meridian_store, suggest([SUMMARY], [RISK]))


async def test_zero_suggestions_get_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore
):
    await repaired(service, meridian_store, suggest())


async def test_a_change_to_the_parent_tdd_link_is_refused(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    link = change("parent-tdd-link", {"tdd": str(low_id), "component": "COMP-ACME-02"})
    fake, runs = runner(service, suggest([SUMMARY, link]), suggest([SUMMARY]))
    run = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(run.id)).attempts == 2
    ((_, _, _, session),) = fake.sessions
    assert "parent-tdd-link" in session.prompts[1]


async def test_it_runs_again_on_a_designed_document(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    _, runs = runner(service, suggest([SUMMARY]), suggest([RISK]))
    await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    [waiting] = await service.suggestions(low_id)
    await service.accept_suggestion(waiting.row.id, operator())
    again = await runs.start_low_level_design(low_id)
    await runs.wait_idle()
    assert (await service.get_run(again.id)).state == "succeeded"


async def test_the_migration_accepts_the_verb(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, low_id = await low_level(service, meridian_store)
    base = await meridian_store.latest_revision(low_id)
    assert base is not None
    run = await service.start_run(low_id, "low-level-design", base.id)
    await service.fail_run(run.id, "test", 0, None)
