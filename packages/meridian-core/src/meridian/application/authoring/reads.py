"""The reads of documents that more than one service needs (MERIDIAN-197). Nothing here
writes."""

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from opentelemetry import trace
from opentelemetry.trace import Span

from meridian.application.authoring.content import component_names
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.dependencies import ComponentDocs
from meridian.application.docmodel.placement import Placement, Ratified, has_placement, placement
from meridian.application.docmodel.queue import Status
from meridian.application.ports import (
    DocumentNotFound,
    DocumentRow,
    DocumentStore,
    Json,
    ProposalRow,
    RatificationRow,
    RevisionRow,
    ThreadRow,
)
from meridian.domain.authoring import StoredContent

logger = logging.getLogger(__name__)


@contextmanager
def _loading(document_id: UUID) -> Iterator[Span]:
    """A system span (no LangFuse): the queries of the block lie under it. It has the id; the type
    follows with `_loaded`. Never a title or a text."""
    with trace.get_tracer(__name__).start_as_current_span(
        "load document", attributes={"meridian.document.id": str(document_id)}
    ) as span:
        yield span


def _loaded(span: Span, doc: DocumentRow) -> DocumentRow:
    span.update_name(f"load document: {doc.doc_type}")
    span.set_attribute("meridian.document.type", doc.doc_type)
    return doc


@dataclass(frozen=True)
class DocumentView:
    """A document and what is pending on it (spec §7): the row (with derived state), the
    latest revision, the live proposal, and the open threads."""

    document: DocumentRow
    latest_revision: RevisionRow | None
    live_proposal: ProposalRow | None
    open_threads: tuple[ThreadRow, ...]


@dataclass(frozen=True)
class QueueSources:
    """What a queue is built from now: the TDD's latest ratification, each component's
    low-level TDD at its latest ratification, the plan id and revision of each ratified plan,
    and each component's status and name, in the TDD's order; the integration plan's id (None:
    there is none) and its revision while it is ratified."""

    tdd: RatificationRow | None
    low_level: Mapping[str, RatificationRow]
    plans: Mapping[str, tuple[UUID, UUID]]
    status: Mapping[str, Status]
    names: Mapping[str, str]
    integration_id: UUID | None
    integration: tuple[UUID, UUID] | None

    def json(self) -> Json:
        """The `sources` stored with the queue: what a read compares, and the status."""
        return {
            "tdd": None if self.tdd is None else str(self.tdd.revision_id),
            "low_level": {c: str(r.revision_id) for c, r in self.low_level.items()},
            "status": dict(self.status),
            "integration_plan": None
            if self.integration_id is None
            else {
                "id": str(self.integration_id),
                "revision": None if self.integration is None else str(self.integration[1]),
            },
        }


class DocumentReads:
    """The reads of documents that more than one service needs. It writes nothing."""

    def __init__(self, store: DocumentStore) -> None:
        self._store = store

    async def document_view(self, document_id: UUID) -> DocumentView:
        """The document with its derived state, latest revision, live proposal and open
        threads. Raises `DocumentNotFound`."""
        with _loading(document_id) as span:
            return DocumentView(
                document=_loaded(span, await self.document(document_id)),
                latest_revision=await self._store.latest_revision(document_id),
                live_proposal=await self._store.live_proposal(document_id),
                open_threads=tuple(await self._store.open_threads(document_id)),
            )

    async def latest_ratification(self, document_id: UUID) -> RatificationRow | None:
        """The document's latest ratification, or None. Raises `DocumentNotFound`."""
        await self.document(document_id)
        ratified = await self._store.ratifications(document_id)
        return ratified[-1] if ratified else None

    async def ratified_revision(self, document_id: UUID) -> RevisionRow | None:
        """The revision of the document's latest ratification, or None. Raises
        `DocumentNotFound`."""
        ratification = await self.latest_ratification(document_id)
        return (
            None
            if ratification is None
            else await self._store.get_revision(ratification.revision_id)
        )

    async def ratified_design(self, document_id: UUID) -> Ratified | None:
        """The document at its latest ratification, with the placement of the revision that it
        covers; None when it has no ratification, or its type has no placement under the
        declaration of that revision. Raises `DocumentNotFound`."""
        return await self._ratified(await self.document(document_id))

    async def latest_placement(self, document_id: UUID) -> Placement | None:
        """The placement of the document's latest revision, under the declaration of that
        revision; None when it has no revision or its type has no placement. Raises
        `DocumentNotFound`."""
        doc = await self.document(document_id)
        row = await self._store.latest_revision(doc.id)
        if row is None:
            return None
        declaration = load_declaration(row.declaration_version)
        if not has_placement(declaration.document_type(doc.doc_type)):
            return None
        content = StoredContent.model_validate(row.content).as_document_content()
        return placement(declaration, content)

    async def ratified_designs(self) -> list[Ratified]:
        """`ratified_design` of each document that has one."""
        found = []
        for doc in await self._store.list_documents():
            try:
                found.append(await self._ratified(doc))
            except Exception:  # one document that does not parse must not hide the others
                logger.exception("the ratified design of %s was not read", doc.id)
        return [r for r in found if r is not None]

    async def _ratified(self, doc: DocumentRow) -> Ratified | None:
        ratified = await self._store.ratifications(doc.id)
        if not ratified:
            return None
        row = await self._store.get_revision(ratified[-1].revision_id)
        assert row is not None  # a ratification names a revision
        declaration = load_declaration(row.declaration_version)
        if not has_placement(declaration.document_type(doc.doc_type)):
            return None
        content = StoredContent.model_validate(row.content).as_document_content()
        return Ratified(doc.id, ratified[-1].id, placement(declaration, content))

    async def stored_revision(self, revision_id: UUID) -> StoredContent:
        """The content of revision `revision_id`. Raises `LookupError` for an unknown one."""
        row = await self._store.get_revision(revision_id)
        if row is None:
            raise LookupError(f"no revision {revision_id}")
        return StoredContent.model_validate(row.content)

    async def revisions(self, document_id: UUID) -> list[RevisionRow]:
        """Every revision of the document, oldest first."""
        return await self._store.revisions(document_id)

    async def proposal(self, proposal_id: UUID) -> ProposalRow | None:
        """The proposal, in any state, or None."""
        return await self._store.get_proposal(proposal_id)

    async def component_children(self, tdd_id: UUID) -> list[DocumentRow]:
        """The TDD's low-level TDDs (its children without the integration plan), oldest
        first."""
        return [c for c in await self._store.children_of(tdd_id) if c.doc_type == "low-level-tdd"]

    async def integration_plan_of(self, tdd_id: UUID) -> DocumentRow | None:
        """The TDD's integration plan, or None."""
        children = await self._store.children_of(tdd_id)
        return next((c for c in children if c.doc_type == "integration-plan"), None)

    async def ratified_parts(self, tdd_id: UUID) -> tuple[list[ComponentDocs], dict[str, str]]:
        """What the work queue reads now (`queue_sources`): each component's low-level TDD at
        its latest ratification and its plan only while it is ratified, and the component
        names, in the TDD's order. Raises `DocumentNotFound`."""
        sources = await self.queue_sources(tdd_id)
        return await self.sourced_parts(sources), dict(sources.names)

    async def queue_preview(self, tdd_id: UUID) -> tuple[Mapping[str, Status], Mapping[str, str]]:
        """What a build would read now: each component's status and name, in the TDD's order,
        from the TDD's latest ratified revision. Raises `ValueError` ("not a TDD")."""
        await self.tdd(tdd_id)
        sources = await self.queue_sources(tdd_id)
        return sources.status, sources.names

    async def tdd(self, tdd_id: UUID) -> DocumentRow:
        """The TDD `tdd_id`. Raises `DocumentNotFound`, `ValueError` ("not a TDD")."""
        doc = await self.document(tdd_id)
        if doc.doc_type != "tdd":
            raise ValueError("not a TDD")
        return doc

    async def queue_sources(self, tdd_id: UUID) -> QueueSources:
        """What the TDD's queue is built from now: the components of the TDD's latest ratified
        revision (a low-level TDD of a component no longer in it is left out). A low-level TDD
        counts at its latest ratification, as a child reads its parent; a plan only while it is
        ratified (one back to draft is not ratified)."""
        tdd, names = await self._tdd_components(tdd_id)
        lows = {d.component: d for d in await self.component_children(tdd_id) if d.component}
        status: dict[str, Status] = {}
        low_level: dict[str, RatificationRow] = {}
        plans: dict[str, tuple[UUID, UUID]] = {}
        for c in names:
            low = lows.get(c)
            ratification = None if low is None else await self.latest_ratification(low.id)
            if low is None or ratification is None:
                status[c] = "no-low-level" if low is None else "low-level-not-ratified"
                continue
            low_level[c] = ratification
            plan = next(iter(await self._store.children_of(low.id)), None)
            ratified = await self.latest_ratification(plan.id) if plan else None
            if plan is None:
                status[c] = "no-plan"
            elif plan.state != "ratified" or ratified is None:
                status[c] = "plan-not-ratified"
            else:
                status[c] = "queued"
                plans[c] = (plan.id, ratified.revision_id)
        doc = await self.integration_plan_of(tdd_id)
        ratified = await self.latest_ratification(doc.id) if doc else None
        integration = None
        if doc is not None and doc.state == "ratified" and ratified is not None:
            integration = (doc.id, ratified.revision_id)
        return QueueSources(
            tdd, low_level, plans, status, names, None if doc is None else doc.id, integration
        )

    async def sourced_parts(self, sources: QueueSources) -> list[ComponentDocs]:
        """The structured content of the revisions `sources` names, per component."""
        parts = []
        for component, ratification in sources.low_level.items():
            low = await self.stored_revision(ratification.revision_id)
            plan = sources.plans.get(component)
            parts.append(
                ComponentDocs(
                    component,
                    low.structured,
                    None if plan is None else (await self.stored_revision(plan[1])).structured,
                )
            )
        return parts

    async def ratified_content(self, ratification: RatificationRow | None) -> StoredContent | None:
        """The content of the revision `ratification` covers."""
        if ratification is None:
            return None
        row = await self._store.get_revision(ratification.revision_id)
        assert row is not None  # a ratification names a revision
        return StoredContent.model_validate(row.content)

    async def parent_ratification(
        self, doc: DocumentRow, at: datetime | None = None
    ) -> RatificationRow | None:
        """The parent's latest ratification (at the time `at`), or None (no parent, or none
        ratified)."""
        if doc.parent_id is None:
            return None
        ratified = await self._store.ratifications(doc.parent_id)
        return next((r for r in reversed(ratified) if at is None or r.ratified_at <= at), None)

    async def parent_of(self, doc: DocumentRow) -> StoredContent | None:
        """What the document reads of its parent: its latest ratified revision."""
        return await self.ratified_content(await self.parent_ratification(doc))

    async def ancestor_revisions(
        self, doc: DocumentRow, at: datetime | None = None
    ) -> list[tuple[DocumentRow, RevisionRow]]:
        """What the document reads (with `at`: read at that time) of its ancestors, parent first:
        the parent's latest ratified revision, then each higher one as the ratification below
        pins it. Stops at a document without a parent, or a pinned ratification that is
        missing."""
        found: list[tuple[DocumentRow, RevisionRow]] = []
        ratification = await self.parent_ratification(doc, at)
        while ratification is not None and doc.parent_id is not None:
            with _loading(doc.parent_id) as span:
                doc = _loaded(span, await self.document(doc.parent_id))
                row = await self._store.get_revision(ratification.revision_id)
                assert row is not None  # a ratification names a revision
                found.append((doc, row))
                pinned = ratification.parent_ratification_id
                ratification = None
                if doc.parent_id is not None and pinned is not None:
                    ratification = next(
                        (
                            r
                            for r in await self._store.ratifications(doc.parent_id)
                            if r.id == pinned
                        ),
                        None,
                    )
        return found

    async def ancestors_of(self, doc: DocumentRow) -> dict[str, StoredContent]:
        """The contents of `ancestor_revisions`, by type id, parent first."""
        return {
            above.doc_type: StoredContent.model_validate(row.content)
            for above, row in await self.ancestor_revisions(doc)
        }

    async def ancestors(self, document_id: UUID) -> dict[str, StoredContent]:
        """The ratified ancestors the document is checked against, by type id, parent
        first. Raises `DocumentNotFound`."""
        return await self.ancestors_of(await self.document(document_id))

    async def tdd_documents(self, tdd_id: UUID) -> list[DocumentRow]:
        """The TDD, then each child (a low-level TDD with its plan, the integration plan),
        oldest first: what the review of all plans reads. A low-level TDD of a component that
        the TDD's latest ratified revision no longer has is left out, as in `queue_sources`."""
        found = [await self.document(tdd_id)]
        _, names = await self._tdd_components(tdd_id)
        for child in await self._store.children_of(tdd_id):
            if child.doc_type != "low-level-tdd" or child.component in names:
                found += [child, *await self._store.children_of(child.id)]
        return found

    async def tdd_latest(self, tdd_id: UUID) -> dict[UUID, RevisionRow]:
        """The latest revision of each of `tdd_documents` that has one."""
        found: dict[UUID, RevisionRow] = {}
        for doc in await self.tdd_documents(tdd_id):
            if (latest := await self._store.latest_revision(doc.id)) is not None:
                found[doc.id] = latest
        return found

    async def _tdd_components(self, tdd_id: UUID) -> tuple[RatificationRow | None, dict[str, str]]:
        """The TDD's latest ratification and the component id -> name of its revision: the
        components that the work queue and the review of all plans read."""
        tdd = await self.latest_ratification(tdd_id)
        content = await self.ratified_content(tdd)
        return tdd, component_names({} if content is None else content.structured)

    async def children_of(self, document_id: UUID) -> list[DocumentRow]:
        """The document's children, in the order they were made."""
        return await self._store.children_of(document_id)

    async def document(self, document_id: UUID) -> DocumentRow:
        """The document `document_id`. Raises `DocumentNotFound`."""
        doc = await self._store.get_document(document_id)
        if doc is None:
            raise DocumentNotFound(str(document_id))
        return doc
