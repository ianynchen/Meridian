"""The steps of the writing actions (MERIDIAN-200): each action answers for itself what the
shared run code asks."""

from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

import pytest

from meridian.application.assistants.actions.base import Answer, RunContext, WritingAction
from meridian.application.assistants.actions.table import writing
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.ports import DocumentRow, RunRow
from meridian.domain.authoring import StoredContent

DECL = load_declaration()
NOW = datetime(2026, 12, 17, tzinfo=UTC)
ENTRY: dict[str, object] = {"entity": "#app", "block_id": "blk-1", "authored_by": "agent:x"}
NINE = (
    "revise", "detail", "describe", "options", "design", "design-details", "low-level-design",
    "plan", "plan-fix",
)  # fmt: skip
#: These override steps; the rules of the design actions are still in the shared code.
OWN_STEPS = ("options", "plan", "plan-fix")


def context(verb: str, **structured: tuple[dict[str, object], ...]) -> RunContext:
    """A `verb` run on a TDD with the items `structured` (`_` in a section id for `-`)."""
    document = DocumentRow(
        id=uuid4(), doc_type="tdd", stream="design", parent_id=None, prefix="ACME", title="T",
        brief_problem=None, brief_proposal=None, created_by="operator", created_at=NOW,
        updated_at=NOW, state="draft", component=None,
    )  # fmt: skip
    run = RunRow(
        id=uuid4(), document_id=document.id, verb=verb, base_revision_id=None, state="running",
        reason=None, attempts=0, usage=None, started_at=NOW, ended_at=None,
    )  # fmt: skip

    async def parent_items() -> str:
        return ""

    return RunContext(
        service=cast(AuthoringService, None),  # no step of these tests reads the store
        declaration=DECL,
        run=run,
        document=document,
        doc_type=DECL.document_type("tdd"),
        stored=StoredContent(
            document_type="tdd",
            prefix="ACME",
            document_header="hdr",
            section_headers={},
            narrative={},
            structured={k.replace("_", "-"): v for k, v in structured.items()},
        ),
        parent_items=parent_items,
    )


def answer(*sections: str) -> Answer:
    """One suggestion with one change in each of `sections`."""
    changes = [{"action": "insert", "section": s, "item": {}} for s in sections]
    return Answer(output={}, suggestions=[("Why.", changes)], items=[])


def test_the_nine_writing_actions():
    assert [writing(verb).name for verb in NINE] == list(NINE)
    with_rounds = [v for v in NINE if writing(v).form == "design"]
    assert with_rounds == ["design", "low-level-design"]
    assert [v for v in NINE if writing(v).web] == with_rounds


@pytest.mark.parametrize("verb", ["review", "rate", "no-such-action"])
def test_another_action_has_no_steps(verb: str):
    with pytest.raises(ValueError, match=f"^{verb} is not a writing action$"):
        writing(verb)


def test_describe_gives_its_own_sources_and_needs_evidence():
    describe = writing("describe")
    assert describe.evidence_required
    assert not describe.sources_part
    others = [writing(v) for v in NINE if v != "describe"]
    assert all(a.sources_part and not a.evidence_required for a in others)


def test_options_changes_the_choice_section():
    assert writing("options").sections(context("options")) == ("solution-options",)


async def test_a_change_outside_the_options_is_a_finding():
    found = await writing("options").check(
        context("options"), answer("solution-options", "open-questions", "components")
    )
    assert [(f.code, f.section, f.message) for f in found] == [
        (
            "options-scope",
            "components",
            "an options run changes only Solution Options and Open Questions",
        )
    ]


async def test_an_action_with_a_scope_is_held_to_it_by_the_default_check():
    """Data alone is enough: the key of the finding is the action's name."""
    simplify = WritingAction(name="simplify", agent_type="editor", scope=("design-summary",))
    found = await simplify.check(context("simplify"), answer("design-summary", "components"))
    assert [(f.code, f.message) for f in found] == [
        ("simplify-scope", "a simplify run changes only Design Summary and Open Questions")
    ]


async def test_options_with_no_current_architecture_says_so():
    options = writing("options")
    [item] = await options.own_items(context("options"))
    assert (item.kind, item.rating, item.class_) == ("finding", "advisory", "missing")
    assert (item.section, item.item) == ("solution-options", None)
    assert item.note == "No current architecture: the options do not know the current system."
    described = context("options", current_architecture=(ENTRY,))
    assert await options.own_items(described) == []


@pytest.mark.parametrize("verb", [v for v in NINE if v not in OWN_STEPS])
async def test_the_default_steps_add_nothing(verb: str):
    """So a branch of the shared code that still holds a rule has no second one beside it."""
    action, ctx = writing(verb), context(verb)
    assert action.phase_of(ctx) == ""
    assert await action.prompt_parts(ctx, ["groups"]) == ["groups"]
    assert await action.check(ctx, answer("components")) == []
    assert await action.own_items(ctx) == []
