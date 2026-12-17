"""The writing actions with few rules of their own: `revise`, `detail`, `describe` and
`options`."""

from meridian.application.assistants.actions.base import RunContext, StartContext, WritingAction
from meridian.application.assistants.actions.content import (
    DESCRIBE_SECTION,
    header_finding,
    research_waits,
)
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.prompts import options_note
from meridian.application.docmodel import choice_section
from meridian.domain.docmodel import ReviewItem

#: The runner's finding, on the choice section's header, when an options run's document has
#: no Current Architecture entries (global constraints).
_NO_CURRENT_NOTE = "No current architecture: the options do not know the current system."

REVISE = WritingAction(name="revise", agent_type="editor", doing="revising", noun="revision")
DETAIL = WritingAction(
    name="detail", agent_type="drafter", doing="drafting details", noun="details draft"
)
#: It has no `scope`: the evidence check holds it to `DESCRIBE_SECTION`.
DESCRIBE = WritingAction(
    name="describe",
    agent_type="researcher",
    doing="describing the current architecture",
    noun="description",
    limits=Limits(tool_calls=150),
    sources_part=False,
    evidence_required=True,
)


class _Options(WritingAction):
    async def refusal(self, start: StartContext) -> str | None:
        """A choice that is closed needs no research, so the research comes last."""
        section = choice_section(start.doc_type)
        if section is None or section.choice is None:
            return "Only a document with a choice section can have options"
        rule = section.choice
        if any(i.get(rule.field) == rule.chosen for i in start.structured.get(section.id, ())):
            return f"{section.title} has a {rule.chosen} item; options are closed"
        threads = await start.service.threads(start.document.id)
        return research_waits(start.doc_type, start.stored, threads)

    def sections(self, ctx: RunContext) -> tuple[str, ...]:
        section = choice_section(ctx.doc_type)
        assert section is not None  # `refusal` refused a type without it
        return (section.id,)

    async def own_items(self, ctx: RunContext) -> list[ReviewItem]:
        """The runner's finding when Current Architecture is empty."""
        if ctx.stored.structured.get(DESCRIBE_SECTION):
            return []
        [section] = self.sections(ctx)
        return [header_finding(section, _NO_CURRENT_NOTE)]


OPTIONS = _Options(
    name="options",
    agent_type="designer",
    doing="proposing options",
    noun="options",
    note=options_note,
)
