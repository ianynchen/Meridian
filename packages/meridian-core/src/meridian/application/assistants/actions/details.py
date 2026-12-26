"""The action `design-details` (high-level TDD §4; design-review-loop §2): it drafts the details of
a TDD in two phases, and asks the owner nothing but the decision of an area that has none."""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal

from meridian.application.assistants.actions.base import (
    Answer,
    RunContext,
    StartContext,
    WritingAction,
)
from meridian.application.assistants.actions.content import (
    DELTA_SECTION,
    NFR_SECTION,
    SUMMARY_SECTION,
    Phase,
    header_finding,
    phase_missing,
    sections_after,
)
from meridian.application.assistants.prompts import design_details_note
from meridian.application.authoring import ChecksFailed, parent_covers
from meridian.application.docmodel import choice_section, settle_section
from meridian.domain.docmodel import DocFinding, DocumentType, ReviewItem

#: The runner's finding, on the Architecture Delta header, of every design-details run in
#: phase details 2, the delta (global constraints; FR-2.1, FR-3.5).
_NO_SEXTANT_NOTE = (
    "Sextant is absent: every delta entry is review-only, and no entry is checked against"
    " the code (FR-2.1, FR-3.5)."
)
#: The phases, by their scope key.
PHASES = {
    "design-details-1": Phase(
        may_change=("nfr-conformance", "cross-cutting-concerns", "risks"),
        # not NFR Conformance: `details_missing` needs one entry for each NFR, and there can be none
        must_have=("cross-cutting-concerns", "risks"),
    ),
    "design-details-2": Phase(
        may_change=("rollout", "architecture-delta"),
        must_have=("rollout", "architecture-delta"),
    ),
}
#: The section whose item ends phase details 1.
_AREAS_SECTION = "cross-cutting-concerns"
#: The section that the run needs an item of: the design phase writes it.
_FLOWS_SECTION = "key-flows"
#: The check of both phases: the output holds one suggestion.
_ONE_SUGGESTION = DocFinding(
    code="design-one",
    section=None,
    item=None,
    field=None,
    message="A design-details run makes one suggestion",
)


def details_phase(
    structured: Mapping[str, Sequence[Mapping[str, object]]],
) -> Literal["details-1", "details-2"] | None:
    """The phase of a design-details run, from the document state (design-review-loop §2):
    "details-1" while Cross-cutting Concerns has no item, "details-2" while Architecture
    Delta has no item, else None (the details are drafted)."""
    if not structured.get(_AREAS_SECTION):
        return "details-1"
    return None if structured.get(DELTA_SECTION) else "details-2"


def _details_refusal(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> str | None:
    """Why a design-details run is not available, or None: the Design Summary and Key Flows
    need an item, no item of the settle section may be open, and a phase must be left
    (`details_phase`)."""
    if choice_section(doc_type) is None:
        return "Only a document with a choice section can have details"
    section = settle_section(doc_type)
    if section is None or section.settle is None:
        return "Only a document with a settle section can have details"
    if not structured.get(SUMMARY_SECTION):
        return f"{doc_type.section(SUMMARY_SECTION).title} has no item"
    rule = section.settle
    if any(i.get(rule.field) == rule.open for i in structured.get(section.id, ())):
        return f"{section.title} has an item that is {rule.open}"
    if not structured.get(_FLOWS_SECTION):
        return f"{doc_type.section(_FLOWS_SECTION).title} has no item"
    if details_phase(structured) is None:
        return f"{doc_type.section(DELTA_SECTION).title} has an item; the details are drafted"
    return None


def can_design_details(
    doc_type: DocumentType, structured: Mapping[str, Sequence[Mapping[str, object]]]
) -> bool:
    """Whether the content `structured` allows a design-details run: a Design Summary and a
    Key Flows item, no `pending` decision, and a phase left (`details_phase`). The revision
    and the run lock are the caller's."""
    return _details_refusal(doc_type, structured) is None


def _phase_asks(key: str) -> DocFinding:
    """The finding of a run that raises an item on its own document that it may not
    (`_asks`). An item with `parent_item` (a defect of the parent) stays allowed."""
    return DocFinding(
        code=f"{key}-scope",
        section=None,
        item=None,
        field=None,
        message=f"a {key} run raises no item on this document, except in details 1 a"
        " question item on Design Decisions for an area that no decision answers; raise a"
        " defect of the parent with parent_item",
    )


def _asks(key: str, items: Sequence[ReviewItem]) -> bool:
    """Whether a run of the phase `key` raises a local item that it may not: details 1 may
    raise a question on Design Decisions."""
    return any(
        item.parent_item is None
        and not (
            key == "design-details-1"
            and item.kind == "question"
            and item.section == "design-decisions"
        )
        for item in items
    )


def details_missing(
    key: str,
    doc_type: DocumentType,
    after: Mapping[str, Sequence[Mapping[str, object]]],
    nfrs: Collection[str] = (),
) -> list[DocFinding]:
    """`phase_missing` of the phase `key`; in details 1 also each id of `nfrs` (the ancestors'
    NFRs) with no NFR Conformance item."""
    named = {item.get("nfr") for item in after.get(NFR_SECTION, ())}
    return phase_missing(key, PHASES[key], doc_type, after) + [
        DocFinding(
            code=f"{key}-missing",
            section=NFR_SECTION,
            item=nfr,
            field=None,
            message=f"add one NFR Conformance item for {nfr}",
        )
        for nfr in nfrs
        if nfr not in named
    ]


async def _ancestor_nfrs(ctx: RunContext) -> list[str]:
    """The ids of the ancestors' NFRs that NFR Conformance covers (the gate's `covers`
    targets)."""
    ancestors = await ctx.service.ancestors(ctx.run.document_id)
    nfrs: list[str] = []
    for type_id, _, section_id in (
        t.partition(".")
        for section, field in parent_covers(ctx.doc_type)
        if section.id == NFR_SECTION
        for t in field.targets
    ):
        if (content := ancestors.get(type_id)) is not None:
            nfrs += [str(i["id"]) for i in content.structured.get(section_id, ())]
    return nfrs


class _Details(WritingAction):
    async def refusal(self, start: StartContext) -> str | None:
        return _details_refusal(start.doc_type, start.structured)

    def phase_of(self, ctx: RunContext) -> str:
        # `refusal` refused a document with no phase left.
        return details_phase(ctx.stored.structured) or "details-2"

    async def prompt_parts(self, ctx: RunContext, groups: list[str]) -> list[str]:
        return ["\n\nPhase: " + ctx.phase.replace("-", " "), *groups]

    def scope_key(self, ctx: RunContext) -> str:
        return f"design-{ctx.phase}"

    def sections(self, ctx: RunContext) -> tuple[str, ...]:
        return PHASES[self.scope_key(ctx)].may_change

    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        if len(answer.suggestions) > 1:
            raise ChecksFailed([_ONE_SUGGESTION])
        key = self.scope_key(ctx)
        found = [_phase_asks(key)] if _asks(key, answer.items) else []
        found += await super().check(ctx, answer)
        changes = [c for _, cs in answer.suggestions for c in cs]
        after = sections_after(ctx.declaration, ctx.stored, changes)
        nfrs = await _ancestor_nfrs(ctx) if ctx.phase == "details-1" else []
        return found + details_missing(key, ctx.doc_type, after, nfrs)

    async def own_items(self, ctx: RunContext) -> list[ReviewItem]:
        """The runner's finding of every run that writes the delta."""
        if ctx.phase != "details-2":
            return []
        return [header_finding(DELTA_SECTION, _NO_SEXTANT_NOTE)]


DESIGN_DETAILS = _Details(
    name="design-details",
    agent_type="designer",
    doing="drafting the details",
    noun="details draft",
    note=design_details_note,
)
