"""The owner's judged documents as review cases (MERIDIAN-264). It only reads them."""

import logging
from collections.abc import Sequence
from typing import Final, Literal

from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase, SavedDocument
from meridian.application.improvement.ports import JudgedDocument, JudgedDocuments
from meridian.application.improvement.replay import check_copy
from meridian.application.ports import DocumentRow, RevisionRow

logger = logging.getLogger(__name__)

#: The types that a replay can copy.
_TYPES: Final = ("prd", "frd", "tdd")


class RealDocuments:
    """Each judged PRD, FRD and TDD of the owner, as its first judged full review read it."""

    def __init__(self, judged: JudgedDocuments, service: AuthoringService) -> None:
        self._judged = judged
        self._service = service

    async def cases(self) -> tuple[ReviewCase, ...]:
        """One case for each name, the newest judged first: an older document of a name that is
        found is not read. A document that a replay cannot copy is left out, with a warning. A
        name has no title: it goes to the metrics, the traces and the logs."""
        judged = [j for j in await self._judged.first_judged() if j.doc_type in _TYPES]
        # the results are never deleted, so a family keeps its place, and with it its use
        families = list(dict.fromkeys(j.root_id for j in judged))
        found: dict[str, ReviewCase] = {}
        for document in reversed(judged):
            use: Literal["check", "learn"] = (
                "learn" if families.index(document.root_id) % 2 else "check"
            )
            name = f"real-{'learning-' if use == 'learn' else ''}{document.doc_type}"
            if name in found:
                continue
            documents = await self._documents(document)
            try:
                check_copy(load_declaration(), documents)
            except (ValueError, LookupError) as error:
                # the message of the error can have text of the document
                logger.warning(
                    "The document %s is not used in the improvement: it does not fit the"
                    " declaration (%s)", document.document_id, type(error).__name__,
                )  # fmt: skip
                continue
            found[name] = ReviewCase(name, documents, {}, use)
        return tuple(found.values())

    async def _documents(self, judged: JudgedDocument) -> tuple[SavedDocument, ...]:
        """The revisions that the review read, the top document first."""
        document = await self._service.document(judged.document_id)
        run = await self._service.get_run(judged.run_id)
        revisions = await self._service.revisions(document.id)
        read = next(r for r in revisions if r.id == run.base_revision_id)
        nearest_first = [
            (document, read),
            *await self._service.ancestor_revisions(document, run.started_at),
        ]
        return _saved(nearest_first[::-1])


def _saved(read: Sequence[tuple[DocumentRow, RevisionRow]]) -> tuple[SavedDocument, ...]:
    return tuple(
        SavedDocument(
            doc_type=document.doc_type,
            title=document.title,
            prefix=document.prefix,
            brief_problem=document.brief_problem,
            brief_proposal=document.brief_proposal,
            content=revision.content,
        )
        for document, revision in read
    )
