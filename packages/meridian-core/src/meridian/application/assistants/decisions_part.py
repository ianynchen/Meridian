"""The decisions part of an authoring prompt: asks `RunDecisions` and formats; it selects
nothing itself (MERIDIAN-222)."""

from uuid import UUID

from meridian.application.assistants.prompts import decisions_apply_part
from meridian.application.decisions.for_run import RunDecisions, decision_line


async def decisions_in_force(decisions: RunDecisions | None, document_id: UUID) -> str | None:
    """The part for a run on a document; None when no `RunDecisions` is wired."""
    if decisions is None:
        return None
    found = await decisions.for_document(document_id)
    return decisions_apply_part("\n".join(decision_line(d) for d in found))
