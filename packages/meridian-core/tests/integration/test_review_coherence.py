"""The coherence step of a review (design-review-loop §3): a full review answers every
coherence group, and a `conflict` answer needs a `conflict` finding that quotes two blocks of
the group (or the parent)."""

from typing import Any
from uuid import UUID

import pytest
from test_design_runner import detailing, runner
from test_review_runner import review
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import EngineTurn
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

GROUPS = ("COMP-ACME-01", "CON-ACME-01", "choice")


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def answers(*conflicts: str) -> list[dict[str, str]]:
    return [
        {"group": g, "result": "conflict" if g in conflicts else "ok", "note": "One line."}
        for g in GROUPS
    ]


def conflict(quote: str | None, quote_other: str | None) -> dict[str, Any]:
    return {"kind": "finding", "rating": "blocking", "section": "key-flows", "item": None,
            "note": "The flow and the contract disagree.", "class": "conflict",
            "quote": quote, "quote_other": quote_other}  # fmt: skip


def reviewed(coherence: list[dict[str, str]], *new: dict[str, Any]) -> EngineTurn:
    return turn(review(new_items=list(new), coherence=coherence))


async def reviewing(service: AuthoringService, store: MeridianStore, *script: EngineTurn) -> Any:
    """(fake, run): a full review of a designed TDD (groups COMP-ACME-01, CON-ACME-01 and
    choice) that plays `script`."""
    tdd_id: UUID = await detailing(service, store)
    await service.request_review(tdd_id, operator())
    fake, runs = runner(service, *script)
    run = await runs.start_review(tdd_id)
    await runs.wait_idle()
    return fake, await service.get_run(run.id)


async def test_full_review_must_answer_every_group(
    service: AuthoringService, meridian_store: MeridianStore
):
    fake, run = await reviewing(
        service, meridian_store, reviewed([answers()[2]]), reviewed(answers())
    )

    assert (run.state, run.attempts) == ("succeeded", 2)
    ((_, _, schema, session),) = fake.sessions
    assert "coherence" in schema["properties"]  # type: ignore[operator]
    repair = session.prompts[1]
    assert "coherence-unanswered" in repair
    assert "the group COMP-ACME-01;" in repair and "the group CON-ACME-01;" in repair
    assert "the group choice;" not in repair


async def test_conflict_answer_needs_a_conflict_finding_with_quotes_from_the_group(
    service: AuthoringService, meridian_store: MeridianStore
):
    """The contract's operation input and the flow's step are in the component group; the
    decision's rationale ("Managed.") is not."""
    fake, run = await reviewing(
        service,
        meridian_store,
        reviewed(answers("COMP-ACME-01")),
        reviewed(answers("COMP-ACME-01"), conflict("An order.", "Managed.")),
        reviewed(answers("COMP-ACME-01"), conflict("An order.", "1. The web calls x.")),
    )

    assert (run.state, run.attempts) == ("succeeded", 3)
    session = fake.sessions[0][3]
    for repair in session.prompts[1:3]:
        assert "coherence-conflict" in repair
        assert "the group COMP-ACME-01 has a conflict" in repair
        assert "`quote_other`" in repair
    [thread] = await service.threads(run.document_id)
    assert (thread.class_, thread.severity) == ("conflict", "blocking")


async def test_conflict_quote_other_may_come_from_the_parent(
    service: AuthoringService, meridian_store: MeridianStore
):
    _, run = await reviewing(
        service,
        meridian_store,
        reviewed(answers("COMP-ACME-01"), conflict("1. The web calls x.", "It does 1.")),
    )

    assert (run.state, run.attempts) == ("succeeded", 1)


async def test_tdd_component_group_is_in_the_prompt_as_the_child_preview(
    service: AuthoringService, meridian_store: MeridianStore
):
    fake, run = await reviewing(service, meridian_store, reviewed(answers()))

    assert run.state == "succeeded"
    ((_, system, _, session),) = fake.sessions
    prompt = session.prompts[0]
    line = next(x for x in prompt.splitlines() if x.startswith("- COMP-ACME-01 (component): "))
    assert "CON-ACME-01" in line and "FLOW-ACME-01" in line
    assert "the child preview" in prompt
    assert "as the low-level parent check of that component would" in " ".join(system.split())
