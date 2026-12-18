"""The review of all plans of a TDD (MERIDIAN-132, MERIDIAN-213): what it reads, its result and
its status. Driver-free: it talks to the `DocumentStore` port and reads documents through
`DocumentReads`; it does not know `AuthoringService`."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from binnacle_core import Actor

from meridian.application.authoring.content import ChecksFailed, agent_finding, item_threads
from meridian.application.authoring.reads import DocumentReads
from meridian.application.ports import DocumentStore, RevisionRow, RunRow, ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration, ReviewItem

#: The verb of the review of all plans of a TDD, run on its integration plan (MERIDIAN-132).
SYSTEM_REVIEW_VERB = "system-review"


class SourcesChanged(Exception):
    """A document that the review of all plans read has a newer revision now; nothing was
    stored (MERIDIAN-132, "The run")."""


@dataclass(frozen=True)
class SystemReviewStatus:
    """The review of all plans of an integration plan (MERIDIAN-132): `last` is the latest
    succeeded run, `failed` a failed run newer than it, `current` whether `last` read the
    revisions that are the latest now, `changed` the documents whose revision differs."""

    last: RunRow | None
    failed: RunRow | None
    current: bool
    changed: tuple[UUID, ...]


def from_system_review(thread: ThreadRow) -> bool:
    """Whether a review of all plans raised the item (its `anchor_meta`)."""
    meta = thread.anchor_meta
    return isinstance(meta, dict) and meta.get("raised_by") == SYSTEM_REVIEW_VERB


def _homes(
    latest: Mapping[UUID, RevisionRow],
) -> tuple[dict[str, tuple[UUID, UUID]], frozenset[str]]:
    """Each item id of the revisions, mapped to (its document id, its block id), the first
    holder kept; and the ids that two items hold."""
    homes: dict[str, tuple[UUID, UUID]] = {}
    twice: set[str] = set()
    for doc, revision in latest.items():
        for entries in StoredContent.model_validate(revision.content).structured.values():
            for entry in entries:
                if (item := entry.get("id")) is None:
                    continue
                if str(item) in homes:
                    twice.add(str(item))
                else:
                    homes[str(item)] = (doc, UUID(str(entry["block_id"])))
    return homes, frozenset(twice)


class PlanReviewService:
    """The review of all plans of a TDD: what it reads, its result, its status."""

    def __init__(
        self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
    ) -> None:
        self._reads = reads
        self._store = store
        self._declaration = declaration

    async def tdd_item_homes(
        self, tdd_id: UUID
    ) -> tuple[dict[str, tuple[UUID, UUID]], frozenset[str]]:
        """Each item id of the latest revisions of the TDD, its low-level TDDs, their plans
        and its integration plan, mapped to (its document id, its block id); and the ids
        that two of these items hold (the first keeps the map). Raises `DocumentNotFound`."""
        return _homes(await self._reads.tdd_latest(tdd_id))

    async def review_sources(self, tdd_id: UUID) -> dict[UUID, UUID]:
        """Document id -> latest revision id of the documents `tdd_item_homes` reads: what a
        review of all plans reads now. Raises `DocumentNotFound`."""
        return {doc: latest.id for doc, latest in (await self._reads.tdd_latest(tdd_id)).items()}

    async def system_review_status(self, integration_plan_id: UUID) -> SystemReviewStatus:
        """The integration plan's review of all plans (MERIDIAN-132, "The gate"): the latest
        succeeded run, a failed run newer than it, and the documents whose latest revision is
        not the one that run read. Raises `DocumentNotFound`."""
        plan = await self._reads.document(integration_plan_id)
        runs = [r for r in await self._store.runs_for(plan.id) if r.is_a(SYSTEM_REVIEW_VERB)]
        last = next((r for r in runs if r.state == "succeeded"), None)
        newer = runs[: runs.index(last)] if last is not None else runs
        failed = next((r for r in newer if r.state == "failed"), None)
        if last is None or plan.parent_id is None:
            return SystemReviewStatus(last, failed, False, ())
        read = (last.sources or {}).get("documents")
        assert isinstance(read, dict)  # a system-review run stores its sources at its start
        changed = tuple(
            doc
            for doc, revision in (await self.review_sources(plan.parent_id)).items()
            if read.get(str(doc)) != str(revision)
        )
        return SystemReviewStatus(last, failed, not changed, changed)

    async def store_system_review(
        self,
        run_id: UUID,
        findings: Sequence[tuple[str, ReviewItem]],
        author: Actor,
        *,
        attempts: int,
        usage: dict[str, object] | None,
    ) -> list[ThreadRow]:
        """The review of all plans' result (MERIDIAN-132, "The findings"): each finding, by
        its item id, as a thread on the item's home document at that item, checked at the
        item level there, with the integration plan as its origin (none on the integration
        plan itself) and `anchor_meta` naming the review and the run; the home keeps its
        state. The threads and the run marked succeeded land in one transaction. Raises
        `SourcesChanged` when a document read has a newer revision, `ChecksFailed` (an id
        that no document or two documents hold, `review-anchor-unresolved`; a failed item
        check) -- nothing stored, the run stays running -- and `RunInProgress` while another
        run works on a home document, `LookupError` (unknown run)."""
        run = await self._store.get_run(run_id)
        plan = await self._reads.document(run.document_id)
        assert plan.parent_id is not None  # an integration plan's parent is its TDD
        latest = await self._reads.tdd_latest(plan.parent_id)
        read = (run.sources or {}).get("documents")
        if {str(doc): str(revision.id) for doc, revision in latest.items()} != read:
            raise SourcesChanged("A document changed while the review ran")
        homes, twice = _homes(latest)
        problems = [
            agent_finding(
                "review-anchor-unresolved",
                "item",
                f"two documents hold item {item}"
                if item in twice
                else f"no document has item {item}",
            )
            for item, _ in findings
            if item not in homes or item in twice
        ]
        meta = {"raised_by": SYSTEM_REVIEW_VERB, "run": str(run_id)}
        pairs = []
        for item, finding in findings if not problems else ():
            home = homes[item][0]
            content = StoredContent.model_validate(latest[home].content)
            section = next(s for s, entries in content.structured.items()
                           if any(str(e.get("id")) == item for e in entries))  # fmt: skip
            anchored = finding.model_copy(
                update={"section": section, "item": item, "parent_item": None}
            )
            try:
                [(thread, message)] = item_threads(
                    self._declaration, home, content, [anchored], author, revision=latest[home]
                )
            except ChecksFailed as failed:
                problems += failed.findings
                continue
            origin = None if home == plan.id else plan.id
            pairs.append((replace(thread, origin_document_id=origin, anchor_meta=meta), message))
        if problems:
            raise ChecksFailed(problems)
        return await self._store.insert_threads(
            [t for t, _ in pairs],
            [m for _, m in pairs],
            run_id,
            succeed_on=plan.id,
            attempts=attempts,
            usage=usage,
        )

    async def system_review_threads(self, integration_plan_id: UUID) -> list[ThreadRow]:
        """Every item, open or closed, that a review of all plans raised on the TDD of the
        integration plan or a document under it. Raises `DocumentNotFound`."""
        plan = await self._reads.document(integration_plan_id)
        assert plan.parent_id is not None  # an integration plan's parent is its TDD
        return [
            t
            for doc in await self._reads.tdd_documents(plan.parent_id)
            for t in await self._store.threads(doc.id)
            if from_system_review(t)
        ]
