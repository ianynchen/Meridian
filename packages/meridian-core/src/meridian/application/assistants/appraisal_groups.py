"""What an appraisal judges (MERIDIAN-256): the items of a document that have no result yet, in
groups on one text, with the texts as the agent of that time saw them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from meridian.application.authoring import (
    CALLS_CLASS,
    RESEARCH_SECTION,
    AuthoringService,
    render_markdown,
)
from meridian.application.authoring.examples import EXAMPLE_CLASS
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.evidence import without_markers
from meridian.application.identity import coder
from meridian.application.ports import (
    AppraisalStore,
    DocumentRow,
    Json,
    RevisionRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

#: Each parent with the revision that the agent read, the top document first.
type _Parents = list[tuple[DocumentRow, RevisionRow]]


@dataclass(frozen=True)
class RaisedItem:
    thread: ThreadRow
    messages: tuple[ThreadMessageRow, ...]
    raised_on: str  # the document type that holds the item


@dataclass(frozen=True)
class Group:
    """What one session judges: items on one text."""

    document_id: UUID
    doc_type: str
    view: Literal["raised", "missed"]
    run_id: UUID | None  # the review run; None: items of drafting and other steps
    text: str  # markdown, as the agent of that time saw it
    parents: tuple[tuple[str, str], ...]  # (type, markdown), the top document first
    items: tuple[RaisedItem, ...]
    #: What was raised on the document before them, the oldest first, with the state of today.
    earlier: tuple[RaisedItem, ...] = ()
    full: bool = True  # False: a narrow review, which read only the changed blocks

    @property
    def as_a_whole(self) -> bool:
        """Whether the session also says what the review as a whole did not ask."""
        return self.view == "raised" and self.run_id is not None and self.full


def judged_items(
    threads: Sequence[ThreadRow], messages: Sequence[ThreadMessageRow], doc_type: str
) -> list[RaisedItem]:
    """The items that can be judged: no confirmation, no list of own calls and no
    example (the owner's answer says what it was worth)."""
    said: dict[UUID, list[ThreadMessageRow]] = {}
    for message in messages:
        said.setdefault(message.thread_id, []).append(message)
    return [
        RaisedItem(t, tuple(said[t.id]), doc_type)
        for t in threads
        if t.kind != "confirmation" and t.class_ not in (CALLS_CLASS, EXAMPLE_CLASS)
    ]


def raised_before(items: Sequence[RaisedItem], at: datetime) -> tuple[RaisedItem, ...]:
    return tuple(i for i in items if i.thread.created_at < at)


def is_full(run: RunRow) -> bool:
    return (run.usage or {}).get("review_scope") == "full"


def _during(run: RunRow, item: RaisedItem) -> bool:
    """Whether the item was made while `run` worked; a running run has no end yet."""
    at = item.thread.created_at
    return run.started_at <= at and (run.ended_at is None or at <= run.ended_at)


def _latest_at(revisions: Sequence[RevisionRow], at: datetime) -> RevisionRow | None:
    return next((r for r in reversed(revisions) if r.created_at <= at), None)


def _markdown(declaration: Declaration, title: str, content: Json) -> str:
    """The document as markdown, with no Research section and no evidence marker."""
    stored = StoredContent.model_validate(content)
    kept = {s: items for s, items in stored.structured.items() if s != RESEARCH_SECTION}
    text = render_markdown(declaration, title, stored.model_copy(update={"structured": kept}))
    return str(without_markers(text))


class Selection:
    """The items of one document that have no result yet, with the texts of their time."""

    def __init__(
        self,
        service: AuthoringService,
        store: AppraisalStore,
        declaration: Declaration,
        document: DocumentRow,
    ) -> None:
        self._service = service
        self._store = store
        self._declaration = declaration
        self._doc = document
        self._revisions: list[RevisionRow] = []
        self._own: list[RaisedItem] = []  # what is on the document, the oldest first

    async def groups(self) -> list[Group]:
        """The rounds, then the items of other steps, then the problems found by others."""
        # The runs before the items: a review that ends now is `running` here, so it waits.
        runs = await self._service.runs_for(self._doc.id)
        reviews = sorted((r for r in runs if r.is_a("review")), key=lambda r: r.started_at)
        self._revisions = await self._service.revisions(self._doc.id)
        rows = await self._store.appraisals([self._doc.id])
        rounds = {r.run_id for r in rows if r.view == "round"}
        done = {(r.view, r.thread_id) for r in rows}
        own = self._own = await self._items(self._doc)
        raised = [i for i in own if i.thread.session_id and not self._from_later(i)]
        above = self._doc
        while above.parent_id is not None:
            above = await self._service.document(above.parent_id)
            raised += [
                i
                for i in await self._items(above)
                if i.thread.session_id and i.thread.origin_document_id == self._doc.id
            ]
        raised.sort(key=lambda i: (i.thread.created_at, i.thread.id))
        others = [
            i
            for i in raised
            if ("raised", i.thread.id) not in done and not any(_during(r, i) for r in reviews)
        ]
        found = [i for i in own if ("missed", i.thread.id) not in done and self._found(i)]
        declared = [r for r in reviews if await self._declared(r)]
        return [
            *[
                await self._of_review(r, "raised", [i for i in raised if _during(r, i)])
                for r in declared
                if r.id not in rounds
            ],
            *await self._of_other_steps(others),
            *await self._missed(found, reviews, declared),
        ]

    async def _items(self, doc: DocumentRow) -> list[RaisedItem]:
        threads = await self._service.threads(doc.id)  # first: each one then has its message
        return judged_items(threads, await self._service.thread_messages(doc.id), doc.doc_type)

    def _from_later(self, item: RaisedItem) -> bool:
        return item.thread.origin_document_id not in (None, self._doc.id)

    def _found(self, item: RaisedItem) -> bool:
        """Whether somebody else found the problem: a person's comment, an agent of a later
        document, or a coding agent."""
        author = item.messages[0].author
        return (
            (self._from_later(item) and item.thread.session_id is not None)
            or author == coder().as_str()
            or (item.thread.kind == "comment" and author.startswith("human:"))
        )

    async def _declared(self, run: RunRow) -> bool:
        """A review that succeeded and whose sessions say their declaration."""
        return run.state == "succeeded" and any(
            s.declaration is not None for s in await self._store.agent_sessions(run.id)
        )

    async def _parents_at(self, at: datetime) -> _Parents:
        """The ratified revisions of the parents that an agent read at that time, the top
        document first."""
        return (await self._service.ancestor_revisions(self._doc, at))[::-1]

    def _group(
        self,
        view: Literal["raised", "missed"],
        run_id: UUID | None,
        text: str,
        parents: _Parents,
        items: Sequence[RaisedItem],
        before: datetime,
        full: bool = True,
    ) -> Group:
        """`before`: the items on the document up to that time are the earlier ones."""
        texts = tuple((doc.doc_type, self._saved(doc.title, row)) for doc, row in parents)
        judged = {i.thread.id for i in items}
        earlier = raised_before([i for i in self._own if i.thread.id not in judged], before)
        return Group(
            self._doc.id, self._doc.doc_type, view, run_id, text, texts, tuple(items), earlier, full
        )  # fmt: skip

    @staticmethod
    def _saved(title: str, row: RevisionRow) -> str:
        return _markdown(load_declaration(row.declaration_version), title, row.content)

    async def _of_review(
        self, run: RunRow, view: Literal["raised", "missed"], items: Sequence[RaisedItem]
    ) -> Group:
        """`items` against the texts that the review `run` read. The earlier items of a round are
        from before the review; those of missed items go up to the last of them."""
        base = next(r for r in self._revisions if r.id == run.base_revision_id)
        text = self._saved(self._doc.title, base)
        parents = await self._parents_at(run.started_at)
        before = run.started_at if view == "raised" else items[-1].thread.created_at
        return self._group(view, run.id, text, parents, items, before, is_full(run))

    async def _of_other_steps(self, items: Sequence[RaisedItem]) -> list[Group]:
        """One group for each text; a parent ratified between two items is another text."""
        found: dict[tuple[UUID, ...], tuple[str, _Parents, list[RaisedItem]]] = {}
        for item in items:
            if (on := await self._raised_on(item)) is None:
                continue
            text_id, text = on
            parents = await self._parents_at(item.thread.created_at)
            key = (text_id, *(row.id for _, row in parents))
            found.setdefault(key, (text, parents, []))[2].append(item)
        return [
            self._group("raised", None, text, parents, own, own[0].thread.created_at)
            for text, parents, own in found.values()
        ]

    async def _raised_on(self, item: RaisedItem) -> tuple[UUID, str] | None:
        """The revision or the proposal of the document that the agent read, with its text."""
        thread = item.thread
        here = thread.document_id == self._doc.id
        if here and thread.raised_on_proposal is not None:
            proposal = await self._service.proposal(thread.raised_on_proposal)
            assert proposal is not None  # a foreign key
            text = _markdown(self._declaration, self._doc.title, proposal.content)
            return proposal.id, text
        row = (
            next((r for r in self._revisions if r.id == thread.raised_on_revision), None)
            if here
            else _latest_at(self._revisions, thread.created_at)
        )
        return None if row is None else (row.id, self._saved(self._doc.title, row))

    async def _missed(
        self, items: Sequence[RaisedItem], reviews: Sequence[RunRow], declared: Sequence[RunRow]
    ) -> list[Group]:
        """The items by the last full review that ended before them: a narrow one reads only the
        changed blocks. An item after a full review with no declared session is left out."""
        full = [r for r in reviews if r.state == "succeeded" and is_full(r)]
        found: dict[UUID, tuple[RunRow, list[RaisedItem]]] = {}
        for item in items:
            before = [r for r in full if r.ended_at and r.ended_at <= item.thread.created_at]
            if before and before[-1] in declared:
                found.setdefault(before[-1].id, (before[-1], []))[1].append(item)
        return [await self._of_review(run, "missed", own) for run, own in found.values()]
