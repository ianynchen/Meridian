"""The action `design` (TDD decide-first §2; design-evidence §3): the rounds and the design of a
TDD."""

from meridian.application.assistants.actions.content import Phase
from meridian.application.assistants.actions.rounds import RoundAction
from meridian.application.assistants.budget import Limits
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


class _Design(RoundAction):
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
    limits=Limits(tool_calls=150),
    form="design",
    web=True,
    phases=PHASES,
)
