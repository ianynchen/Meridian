"""The authoring services (document-storage §4, §5, §7).

Driver-free: everything here talks to the `DocumentStore` port. Each act checks before
it stores, so a refused submission leaves nothing behind (FR-1.15).
"""

from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from binnacle_core import Actor

from meridian.application.docmodel import check_document
from meridian.application.ports import (
    DocumentNotFound,
    DocumentRow,
    DocumentStore,
    NewDocument,
    NewProposal,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ProposalRow,
    RevisionRow,
    ThreadClose,
)
from meridian.domain.authoring import ChangeOp, StoredContent, apply_changes, build_first_draft
from meridian.domain.docmodel import Declaration, ReviewItem
from meridian.domain.docmodel.content import DocFinding

# The PRD is the only brief-created type until piece 6; it opens the requirements stream.
_PRD_STREAM = "requirements"


class ChecksFailed(Exception):
    """A submission failed `check_document`; nothing was stored. The agent repairs these."""

    def __init__(self, findings: list[DocFinding]) -> None:
        super().__init__(f"{len(findings)} finding(s): " + "; ".join(f.code for f in findings))
        self.findings = findings


class AuthoringService:
    """Create documents and take the agent's proposals; the operator's acts live elsewhere."""

    def __init__(self, store: DocumentStore, declaration: Declaration) -> None:
        self._store = store
        self._declaration = declaration

    async def create_document(
        self,
        *,
        doc_type: str,
        title: str,
        prefix: str,
        brief_problem: str,
        brief_proposal: str,
        actor: Actor,
    ) -> DocumentRow:
        """A document with no revisions. Raises `ValueError` for a type not created from a
        brief (PRD-only until piece 6) or a blank brief box."""
        if self._declaration.document_type(doc_type).created_from != "brief":
            raise ValueError(f"{doc_type!r} is not created from a brief")
        if not brief_problem.strip() or not brief_proposal.strip():
            raise ValueError("both brief boxes (problem and proposal) need text")
        return await self._store.create_document(
            NewDocument(
                id=uuid4(),
                doc_type=doc_type,
                stream=_PRD_STREAM,
                prefix=prefix,
                title=title,
                created_by=actor.as_str(),
                brief_problem=brief_problem,
                brief_proposal=brief_proposal,
            )
        )

    async def submit_draft(
        self, document_id: UUID, agent_payload: Mapping[str, object], author: Actor
    ) -> ProposalRow:
        """The first draft as full content. Raises `ChecksFailed` (nothing stored),
        `DocumentNotFound`, or `ValueError` once the document has a revision: every later
        round is a change list (spec §4)."""
        doc = await self._document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is not None:
            raise ValueError("the document has a revision; submit a change list, not a draft")
        content, items = build_first_draft(
            self._declaration, doc.doc_type, doc.prefix, agent_payload, author.as_str()
        )
        return await self._propose(doc, content, items, None, author)

    async def submit_changes(
        self,
        document_id: UUID,
        changes: Sequence[ChangeOp],
        review_items: Sequence[ReviewItem],
        author: Actor,
    ) -> ProposalRow:
        """A change list applied to the live proposal, else to the current revision.
        Raises `ChecksFailed` (nothing stored), `DocumentNotFound`, `UnknownBlock`,
        `IllegalOp`, or `ValueError` when there is nothing to change (submit a draft)."""
        doc = await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        base_row = live if live is not None else latest
        if base_row is None:
            raise ValueError("the document has no content yet; submit a draft first")
        content = apply_changes(
            StoredContent.model_validate(base_row.content),
            changes,
            author.as_str(),
            rules=self._declaration.normalization,
        )
        return await self._propose(
            doc, content, review_items, [op.model_dump(mode="json") for op in changes], author, live
        )

    async def reject_proposal(self, document_id: UUID, reason: str, actor: Actor) -> None:
        """Close the live proposal as rejected with the typed reason and withdraw the
        threads only it carried. Raises `ValueError` for a blank reason and
        `ProposalNotLive` when nothing is live."""
        if not reason.strip():
            raise ValueError("a rejection needs a reason")
        await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        if live is None:
            raise ProposalNotLive(f"document {document_id} has no live proposal")
        latest = await self._store.latest_revision(document_id)
        orphans = await self._orphans(document_id, live, latest, None, "rejected")
        await self._store.reject_proposal(live.id, reason, orphans)

    async def _document(self, document_id: UUID) -> DocumentRow:
        doc = await self._store.get_document(document_id)
        if doc is None:
            raise DocumentNotFound(str(document_id))
        return doc

    async def _propose(
        self,
        doc: DocumentRow,
        content: StoredContent,
        items: Sequence[ReviewItem],
        change_list: list[dict[str, object]] | None,
        author: Actor,
        live: ProposalRow | None = None,
    ) -> ProposalRow:
        """Check, translate the items to threads, then store; refuses before storing."""
        view = content.as_document_content().model_copy(update={"review_items": tuple(items)})
        findings = check_document(self._declaration, view)
        if findings:
            raise ChecksFailed(findings)
        anchors = [(item, _anchor(content, item)) for item in items]
        latest = await self._store.latest_revision(doc.id)
        live = live if live is not None else await self._store.live_proposal(doc.id)
        orphans = (
            await self._orphans(doc.id, live, latest, content, "superseded")
            if live is not None
            else []
        )
        proposal = await self._store.insert_proposal(
            NewProposal(
                id=uuid4(),
                document_id=doc.id,
                base_revision_id=latest.id if latest is not None else None,
                content=content.model_dump(mode="json"),
                authored_by=author.as_str(),
                change_list=change_list,
            ),
            orphans,
        )
        threads = await self._store.insert_threads(
            [
                NewThread(
                    id=uuid4(),
                    document_id=doc.id,
                    block_id=block_id,
                    kind=item.kind,
                    severity=item.rating,
                    raised_on_proposal=proposal.id,
                )
                for item, block_id in anchors
            ]
        )
        for thread, (item, _) in zip(threads, anchors, strict=True):
            await self._store.add_message(
                NewThreadMessage(
                    id=uuid4(), thread_id=thread.id, body=item.note, author=author.as_str()
                )
            )
        return proposal

    async def _orphans(
        self,
        document_id: UUID,
        live: ProposalRow,
        latest: RevisionRow | None,
        successor: StoredContent | None,
        fate: str,
    ) -> list[ThreadClose]:
        """Open threads anchored to a block only `live` holds: not in the latest revision,
        not in the successor proposal (when there is one)."""
        kept: set[str] = set()
        if latest is not None:
            kept |= StoredContent.model_validate(latest.content).block_ids()
        if successor is not None:
            kept |= successor.block_ids()
        only_live = StoredContent.model_validate(live.content).block_ids() - kept
        reason = f"withdrawn: proposal {live.id} was {fate}"
        return [
            ThreadClose(thread.id, "withdrawn", reason, None)
            for thread in await self._store.open_threads(document_id)
            if thread.block_id in only_live
        ]


def _anchor(content: StoredContent, item: ReviewItem) -> str:
    """The block id a review item's `(section, item)` anchor names (spec §5)."""
    if item.section not in content.section_headers:
        raise ValueError(f"review item names unknown section {item.section!r}")
    if item.item is None:
        return content.section_headers[item.section]
    structured = content.structured.get(item.section, ())
    for position, entry in enumerate(structured, 1):
        if item.item in (entry.get("id"), f"#{position}"):
            return str(entry["block_id"])
    narrative = content.narrative.get(item.section, ())
    for position, block in enumerate(narrative, 1):
        if item.item == f"#{position}" and block.block_id is not None:
            return block.block_id
    raise ValueError(f"review item {item.item!r} not found in section {item.section!r}")
