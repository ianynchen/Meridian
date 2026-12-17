"""The action `design` (TDD decide-first §2; design-evidence §3): the rounds and the design of a
TDD."""

from collections.abc import Mapping, Sequence

from meridian.application.assistants.actions.base import StartContext
from meridian.application.assistants.actions.content import SUMMARY_SECTION, Phase
from meridian.application.assistants.actions.rounds import RoundAction
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.prompts import design_note
from meridian.application.docmodel import choice_section
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocumentType

PHASES = {
    "design-round": Phase(may_change=("design-decisions",)),
    # the choice section is an options run's
    "design": Phase(
        may_change=("design-summary", "components", "design-decisions", "key-flows", "contracts"),
        must_have=("key-flows", "contracts"),
    ),
}


def _design_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design run is not available for `doc_type` with `structured` content, or None:
    its choice section needs exactly one chosen item and its Design Summary no item."""
    section = choice_section(doc_type)
    if section is None or section.choice is None:
        return "Only a document with a choice section can be designed"
    rule = section.choice
    chosen = [i for i in structured.get(section.id, ()) if i.get(rule.field) == rule.chosen]
    if len(chosen) != 1:
        return f"{section.title} has no {rule.chosen} item"
    if structured.get(SUMMARY_SECTION):
        return f"{doc_type.section(SUMMARY_SECTION).title} has an item; the design is drafted"
    return None


def can_design(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` of a `doc_type` document allows a design run:
    exactly one chosen option and no Design Summary item. The revision and the run lock are
    the caller's."""
    return _design_refusal(doc_type, structured) is None


class _Design(RoundAction):
    async def refusal(self, start: StartContext) -> str | None:
        return _design_refusal(start.doc_type, start.structured)

    def settled(self, doc_type: DocumentType, stored: StoredContent) -> frozenset[str]:
        """The block ids (header and items) of the choice section once it has exactly one
        chosen item, else none. A question on them, such as the options question, is settled by
        the choice (controller ruling, 2026-11-26)."""
        section = choice_section(doc_type)
        if section is None or section.choice is None:
            return frozenset()
        rule = section.choice
        items = stored.structured.get(section.id, ())
        if sum(i.get(rule.field) == rule.chosen for i in items) != 1:
            return frozenset()
        return frozenset({stored.section_headers[section.id], *(str(i["block_id"]) for i in items)})

    def phase_line(self, phase: str) -> str:
        """A TDD has one design phase, so the line has no number."""
        return "Phase: rounds" if phase == "rounds" else "Phase: design"


DESIGN = _Design(
    name="design",
    agent_type="designer",
    doing="running a design round",
    noun="design round",
    note=design_note,
    limits=Limits(tool_calls=150),
    form="design",
    web=True,
    phases=PHASES,
)
