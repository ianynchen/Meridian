"""The steps of `plan` and `plan-fix` (MERIDIAN-200), on a plan and on an integration plan."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from test_writing_actions import DECL, answer, context

from meridian.application.assistants.actions.base import Answer, RunContext
from meridian.application.assistants.actions.table import writing
from meridian.application.docmodel.integration import INTEGRATION_CODES
from meridian.domain.docmodel import ReviewItem

BOTH = ("plan", "plan-fix")


def on(verb: str, doc_type: str) -> RunContext:
    """A `verb` run on an empty document of `doc_type`."""
    ctx = context(verb)
    return replace(
        ctx,
        document=replace(ctx.document, doc_type=doc_type),
        doc_type=DECL.document_type(doc_type),
        stored=ctx.stored.model_copy(update={"document_type": doc_type}),
    )


def question(note: str) -> ReviewItem:
    return ReviewItem.model_validate(
        {"kind": "question", "rating": "blocking", "section": "work-orders", "item": None,
         "note": note}
    )  # fmt: skip


@pytest.mark.parametrize("verb", BOTH)
def test_the_document_decides_the_sections(verb: str):
    action = writing(verb)
    assert action.sections(on(verb, "plan")) == ("work-orders", "clarifications")
    assert action.sections(on(verb, "integration-plan")) == (
        "system-scenarios",
        "integration-work-orders",
    )


@pytest.mark.parametrize("verb", BOTH)
def test_the_check_names_the_gaps_that_the_save_would_name_again(verb: str):
    assert writing(verb).gap_codes == {"work-order-cycle-across", *INTEGRATION_CODES}


@pytest.mark.parametrize(("doc_type", "parts"), [("plan", 2), ("integration-plan", 1)])
async def test_only_a_plan_gets_the_answered_questions(doc_type: str, parts: int):
    """An integration plan has no section for the answers."""
    asked = SimpleNamespace(id=uuid4(), kind="question", state="accepted")
    said = SimpleNamespace(thread_id=asked.id, author="human:o", body="Port 80.")
    service = AsyncMock()
    service.threads.return_value = [asked]
    service.thread_messages.return_value = [said]
    ctx = replace(on("plan", doc_type), service=service)
    given = await writing("plan").prompt_parts(ctx, ["\n\ngroups"])
    assert (given[0], len(given)) == ("\n\ngroups", parts)
    assert all(f"- {str(asked.id)[:8]}:\n  human:o: Port 80." in p for p in given[1:])


async def test_a_plan_that_asks_drops_its_suggestion():
    """The plan is written after the answers: a refusal made the planner drop its questions."""
    given = answer("work-orders")
    given.items.append(question("Which port?\nHome: plan"))
    assert await writing("plan").check(on("plan", "plan"), given) == []
    assert given.suggestions == []
    assert given.calls is None


async def test_the_list_of_the_agents_calls_needs_no_home():
    items = [question("The agent's calls\n- A port."), question("Which port?")]
    given = Answer(output={}, suggestions=[], items=items)
    found = await writing("plan").check(on("plan", "plan"), given)
    assert [f.code for f in found] == ["plan-home"]
    assert given.calls is given.items[0]


@pytest.mark.parametrize(
    ("verb", "doc_type", "codes"),
    [
        ("plan", "plan", ["plan-empty"]),
        ("plan", "integration-plan", ["plan-empty"]),
        ("plan-fix", "plan", []),  # a fix can find no fault
        ("plan-fix", "integration-plan", []),
    ],
)
async def test_an_empty_answer(verb: str, doc_type: str, codes: list[str]):
    empty = Answer(output={}, suggestions=[], items=[])
    found = await writing(verb).check(on(verb, doc_type), empty)
    assert [f.code for f in found] == codes
