"""The research of a document (docs/components/research.md, research-skip spec): its base, its
claims, and the skip of it (MERIDIAN-212). Driver-free: it talks to the `DocumentStore` port
and reads documents through `DocumentReads`; it does not know `AuthoringService`."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from binnacle_core import Actor

from meridian.application.authoring.content import item_ids, new_revision, require_plain
from meridian.application.authoring.reads import DocumentReads
from meridian.application.identity import engine, operator, require_human
from meridian.application.ports import DocumentRow, DocumentStore, RevisionRow
from meridian.domain.authoring import (
    LabelsInvalid,
    StoredContent,
    apply_changes,
    build_first_draft,
    to_change_ops,
)
from meridian.domain.docmodel import Declaration, DocumentType, type_name

#: The verb of the run that fills the Research section, and that section
#: (docs/components/research.md §4.1): only that run's checked claims are stored in it.
RESEARCH_VERB = "research"
RESEARCH_SECTION = "research"
#: The verb of the check run that gives each research subject `research` or `skip`
#: (research-skip spec).
RESEARCH_SKIP_VERB = "research-skip"
#: The types that research takes (research.md §4.7: DEC-0025 lets a PRD research run use
#: tools).
_RESEARCH_TYPES = frozenset({"prd", "tdd"})


def research_refusal(doc_type: DocumentType, state: str) -> str | None:
    """Why a `doc_type` document in `state` takes no research (a run or a skip), or None.
    A ratified document takes none: a new revision would take its ratification off."""
    if all(s.id != RESEARCH_SECTION for s in doc_type.sections):
        return "Only a document with a Research section can be researched"
    if doc_type.id not in _RESEARCH_TYPES:
        return f"A {type_name(doc_type.id)} is not researched"
    if state != "draft":
        return "A ratified document is not researched: its research is part of the ratification"
    return None


def only_research(content: StoredContent) -> bool:
    """Whether `content` has no item and no block outside the Research section: a PRD whose
    revision 1 holds only its research (research.md §4.5) still takes its first draft."""
    return not any(blocks for blocks in content.narrative.values()) and not any(
        items for section, items in content.structured.items() if section != RESEARCH_SECTION
    )


@dataclass(frozen=True)
class ResearchCheck:
    """The newest research-skip check of a document whose research step waits (research-skip
    spec): its run, the run's state, the verdicts (`subject`, `verdict`, `reason`; none unless
    it succeeded), the subjects code always runs, the sources it used, and the reason of a
    failed check."""

    run_id: UUID
    state: str
    verdicts: list[dict[str, str]]
    always: list[str]
    sources: list[str]
    reason: str | None


def skipped_claims(
    declaration: Declaration,
    doc: DocumentRow,
    content: StoredContent,
    reason: str | Mapping[str, str],
    actor: Actor,
    known: frozenset[str],
    used: frozenset[str],
    by_owner: Collection[str] = (),
) -> tuple[StoredContent, list[str]]:
    """`content` with one `skipped` claim for each subject that has no claim, and those
    subjects (none: `content` as it is): with the owner's `reason` (a string: each
    subject), or with the reason of each subject of `reason` (a mapping: only those
    subjects; the owner's wording for the subjects of `by_owner`, else the rule's).
    `known` is the item ids of the document's ancestors and `used` the item ids it uses:
    the caller reads both, so this reads no database. Raises `ValueError` (an unknown
    subject; the reason names an id of no item)."""
    section = declaration.document_type(doc.doc_type).section(RESEARCH_SECTION)
    assert section.item is not None  # the declaration's research section holds claims
    done = {c.get("subject") for c in content.structured.get(RESEARCH_SECTION, ())}
    subjects = next(f.values for f in section.item.fields if f.name == "subject")
    if isinstance(reason, str):
        claims = {s: f"Skipped by the owner: {' '.join(reason.split())}" for s in subjects}
    else:
        if unknown := sorted(set(reason) - set(subjects)):
            raise ValueError(
                f"unknown subject {unknown[0]!r}; the subjects are {', '.join(subjects)}"
            )
        claims = {
            s: f"Skipped by {'the owner' if s in by_owner else 'the rule'}: {r}"
            for s, r in reason.items()
        }
    left = [s for s in subjects if s not in done and s in claims]
    if not left:
        return content, left
    changes = [
        {"section": RESEARCH_SECTION, "action": "insert", "block_id": None, "after": None,
         "item": {"subject": s, "claim": claims[s], "status": "skipped"}}
        for s in left
    ]  # fmt: skip
    try:
        ops = to_change_ops(declaration, doc.doc_type, changes, content, known, used)
    except LabelsInvalid:
        raise ValueError(
            "the reason names an id of no item; write the reason without that id"
        ) from None
    content = apply_changes(content, ops, actor.as_str(), declaration=declaration, by_code=True)
    return content, left


class ResearchService:
    """The research of a document: its base, its claims, and the skip of it."""

    def __init__(
        self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
    ) -> None:
        self._reads = reads
        self._store = store
        self._declaration = declaration

    def research_base(self, doc: DocumentRow, latest: RevisionRow | None) -> StoredContent:
        """The content that research is stored on: the latest revision, or for a document with
        no revision (a PRD before its draft) the empty skeleton of its type, which then holds
        only the Research section (research.md §4.5)."""
        if latest is not None:
            return StoredContent.model_validate(latest.content)
        skeleton, _ = build_first_draft(
            self._declaration, doc.doc_type, doc.prefix, {}, engine().as_str()
        )
        return skeleton

    async def store_research(
        self,
        document_id: UUID,
        run_id: UUID,
        claims: Sequence[Mapping[str, object]],
        subjects: Sequence[str],
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> RevisionRow | None:
        """Meridian stores the checked `claims` of research run `run_id`
        (docs/components/research.md §4.5): the claims that the Research section has for
        `subjects` are replaced, each new claim gets its id (an id is never used again), and
        the result is one revision by `engine:meridian` with no review request, because code
        checked each cite. A document with no revision (a PRD before its draft) gets revision 1,
        which holds only the Research section (research.md §4.5). A claim whose text names an id of no item is not stored; the note
        of the revision gives the count. Each subject of `skipped` with no claim gets one
        `skipped` claim with its reason, in the same revision (research-skip spec): the
        owner's wording for the subjects of `by_owner`, else the rule's.
        None when nothing changes. Raises `ValueError` (the
        type has no Research section, `run_id` is not a
        running research run of the document), `StaleBase`, `DocumentNotFound`."""
        doc = await self._reads.document(document_id)
        if all(
            s.id != RESEARCH_SECTION for s in self._declaration.document_type(doc.doc_type).sections
        ):
            raise ValueError("Only a document with a Research section has research")
        run = await self._store.get_run(run_id)
        if not run.is_a(RESEARCH_VERB) or (run.document_id, run.state) != (document_id, "running"):
            raise ValueError(f"run {run_id} is not a running research run of the document")
        latest = await self._store.latest_revision(document_id)
        content = self.research_base(doc, latest)
        known = item_ids(await self._reads.ancestors_of(doc))
        used = await self._store.used_item_ids(doc.id)
        changes: list[dict[str, object]] = [
            {"section": RESEARCH_SECTION, "action": "delete", "block_id": str(old["block_id"])}
            for old in content.structured.get(RESEARCH_SECTION, ())
            if old.get("subject") in subjects
        ]
        kept, refused = 0, 0
        for claim in claims:
            insert = {"section": RESEARCH_SECTION, "action": "insert", "block_id": None,
                      "after": None, "item": dict(claim)}  # fmt: skip
            try:  # one claim at a time: a text that names an id of no item skips only its claim
                ops = to_change_ops(
                    self._declaration, doc.doc_type, [*changes, insert], content, known, used
                )
            except LabelsInvalid:
                refused += 1
                continue
            content = apply_changes(
                content, ops, engine().as_str(), declaration=self._declaration, by_code=True
            )
            changes, kept = [], kept + 1
        deleted = bool(changes)
        if changes:  # no claim was stored: the old claims of the subjects still go
            ops = to_change_ops(self._declaration, doc.doc_type, changes, content, known, used)
            content = apply_changes(
                content, ops, engine().as_str(), declaration=self._declaration, by_code=True
            )
        content, left = skipped_claims(
            self._declaration, doc, content, skipped or {}, engine(), known, used, by_owner
        )
        if not (kept or deleted or left):
            return None
        note = f"Research: {kept} claim{'s' if kept != 1 else ''} ({', '.join(subjects)})"
        if refused:
            note += f"; {refused} not stored (the text names an id of no item)"
        if left:
            note += f"; skipped: {', '.join(left)}"
        revision = new_revision(
            self._declaration,
            uuid4(),
            doc.id,
            doc.doc_type,
            None if latest is None else latest.seq,
            content,
            engine(),
            attach_note=note,
        )
        return await self._store.attach_revision(revision, run_id)

    async def skip_research(
        self, document_id: UUID, reason: str, actor: Actor
    ) -> RevisionRow | None:
        """The owner skips the research (docs/components/research.md §4.5, the `ask` mode):
        each subject of the type that has no claim gets one claim with the status `skipped`
        and the owner's `reason`, so the gate before the next run passes. A subject with
        claims keeps them. On a document with a revision: one revision by `actor`, with no
        review request (a skip states no fact). On a document with no revision (a PRD before
        its draft): no revision; the skip is a research run that skipped each subject, and
        each first draft carries the `skipped` claims (`creation_skip`, research.md §4.7).
        Raises `ValueError` (not a human, a blank reason, a type that takes no research,
        each subject has research or a skip), `RunInProgress`, `StaleBase`,
        `DocumentNotFound`."""
        doc = await self._reads.document(document_id)
        self.check_skip(doc, reason, actor)
        return await self._skip(doc, " ".join(reason.split()), actor)

    async def skip_by_rule(
        self, document_id: UUID, reasons: Mapping[str, str]
    ) -> RevisionRow | None:
        """The rule skips the research (research-skip spec, `rule` mode): each subject of
        `reasons` that has no claim gets one `skipped` claim with its own reason, by
        `engine:meridian`. Else as `skip_research`: on a document with no revision the skip
        is a research run, and each first draft carries it (`creation_skip`). Raises
        `ValueError` (a blank reason, an unknown subject, a type that takes no research,
        each subject of `reasons` has research or a skip), `RunInProgress`, `StaleBase`,
        `DocumentNotFound`."""
        doc = await self._reads.document(document_id)
        for reason in reasons.values():
            self._check_reason(doc, reason)
        return await self._skip(doc, {s: " ".join(r.split()) for s, r in reasons.items()}, engine())

    async def _skip(
        self, doc: DocumentRow, reason: str | Mapping[str, str], actor: Actor
    ) -> RevisionRow | None:
        """The skip of `skip_research` (the owner's `reason`) and of `skip_by_rule` (the
        rule's reason of each subject)."""
        latest = await self._store.latest_revision(doc.id)
        if latest is None and await self.creation_skip(doc.id) is not None:
            raise ValueError("Each subject has research or a skip; nothing is left to skip")
        known = item_ids(await self._reads.ancestors_of(doc))
        used = await self._store.used_item_ids(doc.id)
        content, left = skipped_claims(
            self._declaration, doc, self.research_base(doc, latest), reason, actor, known, used
        )
        if not left:
            raise ValueError("Each subject has research or a skip; nothing is left to skip")
        if latest is None:
            # shortcut: the run's start and its success are two transactions; a crash between
            # them leaves a running run until the restart sweep (low probability)
            run = await self._store.start_run(doc.id, RESEARCH_VERB, None, None)
            by = "the owner" if isinstance(reason, str) else "the rule"
            usage: dict[str, object] = {
                "research": {
                    "skipped": reason if isinstance(reason, str) else {s: reason[s] for s in left},
                    "by": actor.as_str(),
                },
                "result": f"Research skipped by {by}: {', '.join(left)}.",
            }
            await self._store.succeed_run(run.id, doc.id, 1, usage)
            return None
        revision = new_revision(
            self._declaration,
            uuid4(),
            doc.id,
            doc.doc_type,
            latest.seq,
            content,
            actor,
            attach_note=f"Research skipped: {', '.join(left)}",
        )
        return await self._store.attach_revision(revision)

    async def creation_skip(
        self, document_id: UUID
    ) -> tuple[str | Mapping[str, str], Actor] | None:
        """The skip of the research of a document that has no revision yet (a PRD before its
        draft), from the newest research run that skipped: the owner's reason and the owner
        (`skip_research`), or the rule's reason of each subject and the engine
        (`skip_by_rule`). None when the newest research run did research, or there is none."""
        for run in await self._store.runs_for(document_id):  # newest first
            if not run.is_a(RESEARCH_VERB) or run.state != "succeeded":
                continue
            record = (run.usage or {}).get("research")
            if not isinstance(record, dict):
                return None
            skipped, by = record.get("skipped"), record.get("by")
            if isinstance(skipped, str) and isinstance(by, str):
                return skipped, operator(by)  # the owner's skip is a human's (`check_skip`)
            if isinstance(skipped, dict) and by == engine().as_str():
                return skipped, engine()  # the rule's skip (`skip_by_rule`)
            return None
        return None

    async def skip_reasons(
        self, document_id: UUID, reasons: Mapping[str, str], by_owner: Collection[str] = ()
    ) -> dict[str, str]:
        """The reasons of a research run's skipped subjects (`store_research`), checked before
        the run starts and with their whitespace joined: each is not blank and plain text, the
        type takes research, and no claim they make names an id of no item (tried on the
        latest content, so a refused store cannot lose the run's claims). Raises
        `ValueError`, `DocumentNotFound`."""
        doc = await self._reads.document(document_id)
        for reason in reasons.values():
            self._check_reason(doc, reason)
        joined = {s: " ".join(r.split()) for s, r in reasons.items()}
        latest = await self._store.latest_revision(doc.id)
        known = item_ids(await self._reads.ancestors_of(doc))
        used = await self._store.used_item_ids(doc.id)
        skipped_claims(
            self._declaration,
            doc,
            self.research_base(doc, latest),
            joined,
            engine(),
            known,
            used,
            by_owner,
        )
        return joined

    async def research_check(self, document_id: UUID) -> ResearchCheck | None:
        """The newest research-skip check of the document while its research step waits (no
        claim in the Research section and no skip before any revision), else None. Its
        sources are read back with no repeat, sorted."""
        check = next(
            (r for r in await self._store.runs_for(document_id) if r.is_a(RESEARCH_SKIP_VERB)),
            None,
        )
        if check is None:
            return None
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            if await self.creation_skip(document_id) is not None:
                return None
        elif StoredContent.model_validate(latest.content).structured.get(RESEARCH_SECTION):
            return None
        record = (check.usage or {}).get("research_skip")
        if not isinstance(record, dict):  # running or failed: no verdicts
            record = {}
        return ResearchCheck(
            run_id=check.id,
            state=check.state,
            verdicts=list(record.get("verdicts", [])),
            always=list(record.get("always", [])),
            sources=sorted(set(record.get("sources", []))),
            reason=check.reason,
        )

    def check_skip(self, doc: DocumentRow, reason: str, actor: Actor) -> None:
        """Raises `ValueError` unless `actor` may skip the research of `doc` with `reason`:
        a human, a reason that is not blank and plain text, a document that takes research."""
        require_human(actor, "skip the research")
        self._check_reason(doc, reason)

    def _check_reason(self, doc: DocumentRow, reason: str) -> None:
        """Raises `ValueError` unless `reason` is not blank and plain text and `doc` takes
        research."""
        if not reason.strip():
            raise ValueError("a skip needs a reason")
        require_plain(reason, "the reason")
        if refusal := research_refusal(self._declaration.document_type(doc.doc_type), doc.state):
            raise ValueError(refusal)
