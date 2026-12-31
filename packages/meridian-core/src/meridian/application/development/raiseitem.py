"""One question to the owner on a document, for a run that cannot go on without an answer."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from meridian.application.development.ports import DevelopmentDocuments
from meridian.application.identity import coder
from meridian.application.ports import ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, ReviewItem


async def raise_question(
    documents: DevelopmentDocuments, declaration: Declaration, document_id: UUID,
    named: Sequence[str], note: str,
) -> ThreadRow:  # fmt: skip
    """One blocking question by `agent:coder` on the first item of `named` that the document has
    now, else on its gate section."""
    view = await documents.document_view(document_id)
    row = view.live_proposal or view.latest_revision
    assert row is not None  # a ratified document has a revision
    content = StoredContent.model_validate(row.content)
    place = {
        str(e.get("id")): s for s, items in content.structured.items() for e in items
        if isinstance(e, Mapping)
    }  # fmt: skip
    item = next((i for i in named if i in place), None)
    gate = next(
        s.id for s in declaration.document_type(content.document_type).sections if s.role == "gate"
    )
    question = ReviewItem.model_validate(
        {"kind": "question", "rating": "blocking", "note": note,
         "section": place[item] if item else gate, "item": item}
    )  # fmt: skip
    [thread] = await documents.raise_items(document_id, [question], coder())
    return thread
