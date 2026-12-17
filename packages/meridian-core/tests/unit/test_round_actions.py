"""The steps of `design`, `low-level-design` and `design-details` (MERIDIAN-200): the phase
names the scope of the run, and each phase has its sections."""

from dataclasses import replace

import pytest
from test_writing_actions import answer, context

from meridian.application.assistants.actions.details import PHASES as DETAILS_PHASES
from meridian.application.assistants.actions.rounds import RoundAction
from meridian.application.assistants.actions.table import writing
from meridian.domain.docmodel import ReviewItem

#: verb, phase -> the key, the sections that the run may change, those it must leave an item in
KEYS = [
    ("design", "rounds", "design-round", ("design-decisions",), ()),
    (
        "design",
        "design-1",
        "design",
        ("design-summary", "components", "design-decisions", "key-flows", "contracts"),
        ("key-flows", "contracts"),
    ),
    ("low-level-design", "rounds", "low-level-round", ("design-decisions",), ()),
    (
        "low-level-design",
        "design-1",
        "low-level-design-1",
        ("design-decisions", "design-summary", "internal-structure", "data-model",
         "contract-details", "error-handling", "flows"),
        ("design-summary", "internal-structure", "error-handling", "flows"),
    ),
    (
        "low-level-design",
        "design-2",
        "low-level-design-2",
        ("design-decisions", "design-summary", "integration-scenarios", "nfr-conformance",
         "risks", "architecture-delta"),
        ("integration-scenarios", "risks", "architecture-delta"),
    ),
    (
        "design-details",
        "details-1",
        "design-details-1",
        ("nfr-conformance", "cross-cutting-concerns", "risks"),
        ("nfr-conformance", "cross-cutting-concerns", "risks"),
    ),
    (
        "design-details",
        "details-2",
        "design-details-2",
        ("rollout", "architecture-delta"),
        ("rollout", "architecture-delta"),
    ),
]  # fmt: skip


@pytest.mark.parametrize(("verb", "phase", "key", "may_change", "must_have"), KEYS)
def test_the_phase_names_the_scope(
    verb: str, phase: str, key: str, may_change: tuple[str, ...], must_have: tuple[str, ...]
):
    action = writing(verb)
    ctx = replace(context(verb), phase=phase)
    assert action.scope_key(ctx) == key
    assert action.sections(ctx) == may_change
    phases = action.phases if isinstance(action, RoundAction) else DETAILS_PHASES
    assert phases[key].must_have == must_have


@pytest.mark.parametrize(
    ("verb", "phase", "line"),
    [
        ("design", "rounds", "Phase: rounds"),
        ("design", "design-1", "Phase: design"),  # a TDD has one design phase
        ("low-level-design", "rounds", "Phase: rounds"),
        ("low-level-design", "design-1", "Phase: design 1"),
        ("low-level-design", "design-2", "Phase: design 2"),
    ],
)
def test_the_phase_line_of_the_prompt(verb: str, phase: str, line: str):
    action = writing(verb)
    assert isinstance(action, RoundAction)
    assert action.phase_line(phase) == line


def test_the_content_gives_the_phase():
    entry = {"entity": "#x", "block_id": "blk-1", "authored_by": "agent:x"}
    assert writing("design").phase_of(context("design")) == "rounds"  # no kept calls list
    written = context("low-level-design", design_summary=(entry,))
    assert writing("low-level-design").phase_of(written) == "design-2"
    details = writing("design-details")
    assert details.phase_of(context("design-details")) == "details-1"
    areas = context("design-details", cross_cutting_concerns=(entry,))
    assert details.phase_of(areas) == "details-2"


async def test_details_2_says_that_no_entry_is_checked_against_the_code():
    details = writing("design-details")
    ctx = context("design-details")
    assert await details.own_items(replace(ctx, phase="details-1")) == []
    [item] = await details.own_items(replace(ctx, phase="details-2"))
    assert (item.section, item.rating, item.class_) == (
        "architecture-delta", "advisory", "missing",
    )  # fmt: skip
    assert item.note.startswith("Sextant is absent: ")


async def test_the_options_rule_is_the_last_finding_of_a_round():
    """MERIDIAN-200, step 4 of the move: it came after the evidence findings before."""
    asked = ReviewItem.model_validate(
        {"kind": "question", "rating": "blocking", "section": "design-decisions",
         "note": "Which queue?\n- A. SQS.\n- B. Kafka. Conflicts: none found."}
    )  # fmt: skip
    given = answer("components")
    given.items.append(asked)
    ctx = replace(context("design"), phase="rounds")
    ctx.service = NoItems()  # type: ignore[assignment]
    found = await writing("design").check(ctx, given)
    assert [f.code for f in found] == ["design-round-scope", "option-conflicts"]


class NoItems:
    """A store with no item on the document."""

    async def threads(self, document_id: object) -> list[object]:
        return []

    async def thread_messages(self, document_id: object) -> list[object]:
        return []
