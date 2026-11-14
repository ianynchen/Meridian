"""The authoring services (document-storage §4, §5, §7).

Driver-free: everything here talks to the `DocumentStore` port. Each act checks before
it stores, so a refused submission leaves nothing behind (FR-1.15).
"""

from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from binnacle_core import Actor
from pydantic import BaseModel, ConfigDict

from meridian.application.docmodel import check_document
from meridian.application.ports import (
    DocumentNotFound,
    DocumentRow,
    DocumentStore,
    NewDocument,
    NewProposal,
    NewRevision,
    NewThread,
    NewThreadMessage,
    ProposalNotLive,
    ProposalRow,
    RevisionRow,
    StaleBase,
    ThreadClose,
    ThreadMessageRow,
    ThreadNotFound,
    ThreadRow,
)
from meridian.domain.authoring import (
    BlockChange,
    ChangeOp,
    IllegalOp,
    ReplaceBlock,
    StoredContent,
    apply_changes,
    build_first_draft,
    content_hash,
    diff,
)
from meridian.domain.docmodel import Declaration, ReviewItem
from meridian.domain.docmodel.content import DocFinding

# The PRD is the only brief-created type until piece 6; it opens the requirements stream.
_STREAMS = {"prd": "requirements"}


class ChecksFailed(Exception):
    """A submission failed `check_document`; nothing was stored. The agent repairs these."""

    def __init__(self, findings: list[DocFinding]) -> None:
        super().__init__(f"{len(findings)} finding(s): " + "; ".join(f.code for f in findings))
        self.findings = findings


class BlockEdit(BaseModel):
    """The operator's new text for one block: `markdown` for a narrative block, `fields`
    (the whole new field set) for a structured item. Never identity: `id`/`block_id` in
    `fields` is refused at save (operator edits change text, not identity)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str
    markdown: str | None = None
    fields: Mapping[str, object] | None = None


class AuthoringService:
    """Create documents, take the agent's proposals, and take the operator's saves,
    comments and item settlements. Every act of the operator's is human-only."""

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
        # TODO(piece 6): other document types arrive with their own stream.
        stream = _STREAMS.get(doc_type)
        if stream is None:
            raise ValueError(f"{doc_type!r} has no stream yet; only the PRD is created here")
        if not brief_problem.strip() or not brief_proposal.strip():
            raise ValueError("both brief boxes (problem and proposal) need text")
        return await self._store.create_document(
            NewDocument(
                id=uuid4(),
                doc_type=doc_type,
                stream=stream,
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

    async def save(
        self,
        document_id: UUID,
        *,
        base_seq: int | None,
        edits: Sequence[BlockEdit] = (),
        actor: Actor,
    ) -> RevisionRow:
        """Save the document as the next revision (spec §4; human-only).

        A live proposal is always the thing saved, `edits` applied on top (DEC-0012): there
        is no way to save around it, which is the independent-edit lock. With none live, a
        pure save of `edits` over the latest revision. `base_seq` must be the latest seq
        (None before the first revision). The final content is re-checked, and the same
        transaction closes the threads the save settles: items on operator-edited blocks
        (`edited`; a question `answered`), comments the proposal's ops cite (`addressed`),
        threads on deleted blocks (`withdrawn`).

        Raises `ValueError` (agent actor, empty pure save, an edit naming a block absent
        from the base -- `UnknownBlock` -- or targeting a header), `IllegalOp` (an edit
        touching `id`/`block_id`), `StaleBase`, `ChecksFailed` (nothing stored),
        `DocumentNotFound`.
        """
        _require_human(actor, "save")
        doc = await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        if live is not None:
            if live.base_revision_id != (latest.id if latest is not None else None):
                raise StaleBase(f"proposal {live.id} is not based on the latest revision")
            base_row: ProposalRow | RevisionRow = live
        elif latest is None:
            raise ValueError("the document has no content yet; nothing to save")
        elif not edits:
            raise ValueError("nothing to save: no live proposal and no edits")
        else:
            base_row = latest
        if base_seq != (latest.seq if latest is not None else None):
            raise StaleBase(f"base_seq {base_seq} is not the latest revision")
        rules = self._declaration.normalization
        before = StoredContent.model_validate(base_row.content)
        final = apply_changes(before, [_edit_op(e) for e in edits], actor.as_str(), rules=rules)
        findings = check_document(self._declaration, final.as_document_content())
        if findings:
            raise ChecksFailed(findings)
        seq = (latest.seq if latest is not None else 0) + 1
        revision_id = uuid4()
        closes = await self._save_closes(
            doc.id, revision_id, seq, final, diff(before, final, rules=rules),
            live,
        )  # fmt: skip
        return await self._store.save_revision(
            NewRevision(
                id=revision_id,
                document_id=doc.id,
                base_seq=base_seq,
                content=final.model_dump(mode="json"),
                content_hash=content_hash(final, rules),
                declaration_version=self._declaration.version,
                saved_by=actor.as_str(),
            ),
            live.id if live is not None else None,
            closes,
        )

    async def _save_closes(
        self,
        document_id: UUID,
        revision_id: UUID,
        seq: int,
        final: StoredContent,
        edited: Sequence[BlockChange],
        live: ProposalRow | None,
    ) -> list[ThreadClose]:
        """The thread closes riding in a save. `edited` is the operator's edits only (final
        against the content before them), so the agent's own change never closes the items
        raised on its proposal. A comment closes by citation or by hand, never by an edit."""
        cited = {
            str(ref)
            for op in (live.change_list or [] if live is not None else [])
            for ref in op.get("addresses", ())
        }
        changed = {c.block_id for c in edited if c.kind == "text_changed"}
        present = final.block_ids()
        closes: dict[UUID, ThreadClose] = {}
        for thread in await self._store.open_threads(document_id):
            if thread.kind == "comment" and str(thread.id) in cited:
                state, reason = "addressed", f"addressed in revision {seq}"
            elif thread.block_id not in present:
                state, reason = "withdrawn", f"block deleted in revision {seq}"
            elif thread.block_id in changed and thread.kind != "comment":
                state = "answered" if thread.kind == "question" else "edited"
                reason = f"{state} in revision {seq}"
            else:
                continue
            closes[thread.id] = ThreadClose(thread.id, state, reason, revision_id)
        return list(closes.values())

    async def comment(self, document_id: UUID, block_id: str, body: str, actor: Actor) -> ThreadRow:
        """An operator comment on any block of the current revision or the live proposal,
        headers included. Raises `ValueError` (agent actor, blank body, unknown block) and
        `DocumentNotFound`."""
        _require_human(actor, "comment")
        if not body.strip():
            raise ValueError("a comment needs text")
        await self._document(document_id)
        live = await self._store.live_proposal(document_id)
        latest = await self._store.latest_revision(document_id)
        known: set[str] = set()
        for row in (live, latest):
            if row is not None:
                known |= StoredContent.model_validate(row.content).block_ids()
        if block_id not in known:
            raise ValueError(f"unknown block {block_id!r}")
        (thread,) = await self._store.insert_threads(
            [NewThread(id=uuid4(), document_id=document_id, block_id=block_id, kind="comment")]
        )
        await self._store.add_message(
            NewThreadMessage(id=uuid4(), thread_id=thread.id, body=body, author=actor.as_str())
        )
        return thread

    async def reply(self, thread_id: UUID, body: str, actor: Actor) -> ThreadMessageRow:
        """A reply on a thread, from the operator or the agent. Raises `ThreadNotFound`
        and `ValueError` for a blank body."""
        if not body.strip():
            raise ValueError("a reply needs text")
        await self._thread(thread_id)
        return await self._store.add_message(
            NewThreadMessage(id=uuid4(), thread_id=thread_id, body=body, author=actor.as_str())
        )

    async def accept_item(self, thread_id: UUID, actor: Actor) -> None:
        """Accept an open review item. A question is answered, rejected or deferred
        (spec §5) and a comment is closed, so both raise `ValueError`."""
        thread = await self._open_thread(thread_id, actor, "accept")
        if thread.kind == "question":
            raise ValueError("a question is answered, rejected or deferred, not accepted")
        if thread.kind == "comment":
            raise ValueError("a comment is closed with close_comment, not accepted")
        await self._store.set_thread_state(
            thread_id, "accepted", f"accepted by {actor.as_str()}", None
        )

    async def reject_item(self, thread_id: UUID, reason: str, actor: Actor) -> None:
        """Reject an open item with a typed reason (`ValueError` when blank)."""
        await self._settle(thread_id, "rejected", reason, actor)

    async def defer_item(self, thread_id: UUID, reason: str, actor: Actor) -> None:
        """Defer an open item of any kind, a blocking one included: the recorded lowering
        that takes it out of the ratification gate (`ValueError` when the reason is blank)."""
        await self._settle(thread_id, "deferred", reason, actor)

    async def close_comment(self, thread_id: UUID, actor: Actor) -> None:
        """Close an open operator comment as addressed (`ValueError` for any other kind)."""
        thread = await self._open_thread(thread_id, actor, "close a comment")
        if thread.kind != "comment":
            raise ValueError(f"{thread.kind} items are settled, not closed; only comments close")
        await self._store.set_thread_state(
            thread_id, "addressed", f"closed by {actor.as_str()}", None
        )

    async def _settle(self, thread_id: UUID, state: str, reason: str, actor: Actor) -> None:
        _require_human(actor, state)
        if not reason.strip():
            raise ValueError(f"{state} needs a typed reason")
        thread = await self._open_thread(thread_id, actor, state)
        if thread.kind == "comment":
            raise ValueError("a comment is closed with close_comment")
        await self._store.set_thread_state(thread_id, state, reason, None)

    async def _open_thread(self, thread_id: UUID, actor: Actor, act: str) -> ThreadRow:
        _require_human(actor, act)
        thread = await self._thread(thread_id)
        if thread.state != "open":
            raise ValueError(f"thread {thread_id} is {thread.state}, not open")
        return thread

    async def _thread(self, thread_id: UUID) -> ThreadRow:
        thread = await self._store.get_thread(thread_id)
        if thread is None:
            raise ThreadNotFound(str(thread_id))
        return thread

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
        proposal_id = uuid4()
        threads = []
        for item, block_id in anchors:
            thread = NewThread(
                id=uuid4(),
                document_id=doc.id,
                block_id=block_id,
                kind=item.kind,
                severity=item.rating,
                raised_on_proposal=proposal_id,
            )
            message = NewThreadMessage(
                id=uuid4(), thread_id=thread.id, body=item.note, author=author.as_str()
            )
            threads.append((thread, message))
        return await self._store.insert_proposal(
            NewProposal(
                id=proposal_id,
                document_id=doc.id,
                base_revision_id=latest.id if latest is not None else None,
                content=content.model_dump(mode="json"),
                authored_by=author.as_str(),
                change_list=change_list,
            ),
            orphans,
            threads,
        )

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


def _require_human(actor: Actor, act: str) -> None:
    if actor.kind != "human":
        raise ValueError(f"only a human can {act}; got {actor.as_str()}")


def _edit_op(edit: BlockEdit) -> ReplaceBlock:
    """An operator edit as a replace op. `apply_changes` bars `block_id` in fields and
    headers; `id` is barred here too, since only the agent may restate an item's id."""
    if edit.fields is not None and "id" in edit.fields:
        raise IllegalOp(f"edit of {edit.block_id!r}: operator edits may not change 'id'")
    return ReplaceBlock(block_id=edit.block_id, markdown=edit.markdown, fields=edit.fields)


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
    raise ValueError(f"review item {item.item!r} not found in section {item.section!r}")
