"""The evidence of a document: its gaps, the cites that code attaches, and the evidence checks
of a review run (design-evidence, design-review-loop §6; MERIDIAN-213). Driver-free: it talks
to the `DocumentStore` port and reads documents through `DocumentReads`; it does not know
`AuthoringService`."""

import re
from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from meridian.application.authoring.content import checks, new_revision
from meridian.application.authoring.reads import DocumentReads
from meridian.application.authoring.render import Place, folded, quotable_places
from meridian.application.identity import engine
from meridian.application.ports import DocumentStore, EvidenceCheck, RevisionRow, StaleBase
from meridian.domain.authoring import ReplaceBlock, StoredContent, apply_changes
from meridian.domain.docmodel import Declaration

#: The end of a sentence: a stop before white space or the end, or the end of a line.
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|(?=\n)")


def _after_sentence(text: str, quote: str, marker: str) -> str:
    """`text` with `marker` after the sentence that holds `quote`."""
    at = text.find(quote)
    if at < 0:
        # shortcut: a quote that matches only when normalized (folded space, emphasis) gets
        # the marker at the end of its text; find it in the raw text when a trial shows it.
        return f"{text.rstrip()} {marker}"
    found = _SENTENCE_END.search(text, at + len(quote) - 1)
    cut = found.end() if found is not None else len(text)
    return f"{text[:cut]} {marker}{text[cut:]}"


def _attach_op(
    declaration: Declaration,
    content: StoredContent,
    block: str,
    place: Place | None,
    quote: str,
    cite: str,
    gap: str | None,
) -> ReplaceBlock:
    """The replace that attaches `cite` to `block` (`attach_evidence`). Raises `ValueError`
    when the quote is not in the block."""
    marker = f"[evidence: {cite}]"
    for blocks in content.narrative.values():
        for blk in blocks:
            if blk.block_id == block:
                if place is None:
                    raise ValueError(f"the quote {quote!r} is not in block {block}")
                return ReplaceBlock(
                    block_id=block, markdown=_after_sentence(blk.markdown, quote, marker)
                )
    for section_id, items in content.structured.items():
        for item in items:
            if item.get("block_id") != block:
                continue
            fields = {k: v for k, v in item.items() if k not in ("id", "block_id", "authored_by")}
            if gap is not None and place != (gap,):  # the cite goes where the gate needs it
                section = declaration.document_type(content.document_type).section(section_id)
                assert section.item is not None
                many = any(f.name == gap and f.many for f in section.item.fields)
                value = fields.get(gap)
                if isinstance(value, list) or (value is None and many):
                    fields[gap] = [*(value or []), cite]  # a bare cite, as `evidence_in` reads it
                else:
                    fields[gap] = f"{str(value or '').rstrip()} {marker}".strip()
            elif place is None or not place:
                raise ValueError(f"the quote {quote!r} is not in block {block}")
            elif len(place) == 1:
                fields[str(place[0])] = _after_sentence(str(fields[str(place[0])]), quote, marker)
            else:
                name, n, sub = str(place[0]), int(place[1]), str(place[2])
                records = [dict(r) for r in fields[name]]  # type: ignore[attr-defined]
                records[n][sub] = _after_sentence(str(records[n][sub]), quote, marker)
                fields[name] = records
            return ReplaceBlock(block_id=block, fields=fields)
    raise ValueError(f"no block {block}")


class EvidenceService:
    """The evidence of a document: the gaps, the cites that code attaches, the checks."""

    def __init__(
        self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
    ) -> None:
        self._reads = reads
        self._store = store
        self._declaration = declaration

    async def evidence_gaps(self, document_id: UUID) -> dict[str, str]:
        """The `evidence-required` gaps of the latest revision ({} for none): each block id
        with the field that needs a cite (design-review-loop §6; owner ruling 2026-11-26:
        the review must claim each, the owner's own items too)."""
        doc = await self._reads.document(document_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None:
            return {}
        stored = StoredContent.model_validate(latest.content)
        return self._evidence_gaps(stored, await self._reads.ancestors_of(doc))

    def _evidence_gaps(
        self, stored: StoredContent, ancestors: Mapping[str, StoredContent]
    ) -> dict[str, str]:
        content = stored.as_document_content()
        gaps: dict[str, str] = {}
        for f in checks(self._declaration, content, ancestors):
            if f.code != "evidence-required" or f.section is None or f.field is None:
                continue
            items: Sequence[Mapping[str, object]] = stored.structured.get(f.section, [])
            item = next(
                (i for n, i in enumerate(items, 1) if f.item in (i.get("id"), f"#{n}")), None
            )
            if item is not None:
                gaps.setdefault(str(item["block_id"]), f.field)
        return gaps

    async def attach_evidence(
        self, document_id: UUID, run_id: UUID, attaches: Sequence[tuple[str, str, str]]
    ) -> RevisionRow | None:
        """Meridian attaches the cites that review run `run_id` found true
        (design-review-loop §6): each `(block id, quote, cite)` puts `[evidence: <cite>]`
        after the sentence that holds the quote; on a block with an `evidence-required` gap,
        in the field that needs it (a list field, as Current Architecture's `evidence`,
        gets the bare cite). One revision by `engine:meridian` on the run's revision, with
        the note "Meridian attached N evidence markers (review <run>)", and no review
        request (else the loop never ends) and no owner Accept (owner ruling). None for no
        attach. Raises `StaleBase` when a revision came after the run's, `LookupError`."""
        if not attaches:
            return None
        doc = await self._reads.document(document_id)
        run = await self._store.get_run(run_id)
        latest = await self._store.latest_revision(document_id)
        if latest is None or latest.id != run.base_revision_id:
            raise StaleBase(f"a revision came after the one that run {run_id} reviewed")
        stored = StoredContent.model_validate(latest.content)
        gaps = self._evidence_gaps(stored, await self._reads.ancestors_of(doc))
        rules = self._declaration.normalization
        places = quotable_places(self._declaration, stored)
        content = stored
        for block, quote, cite in attaches:
            normalized = folded(quote, rules)  # as `_check_claims` found it
            place = next(
                (p for b, p, t in places if b == block and normalized in t.replace("`", "")), None
            )
            op = _attach_op(self._declaration, content, block, place, quote, cite, gaps.get(block))
            content = apply_changes(content, [op], engine().as_str(), declaration=self._declaration)
        n = len(attaches)
        note = f"Meridian attached {n} evidence marker{'s' if n > 1 else ''} (review {run_id})"
        revision = new_revision(
            self._declaration,
            uuid4(),
            doc.id,
            doc.doc_type,
            latest.seq,
            content,
            engine(),
            attach_note=note,
        )
        return await self._store.attach_revision(revision)

    async def insert_evidence_checks(self, rows: Sequence[EvidenceCheck]) -> None:
        """Store a review run's evidence rows (design-evidence §1.4 rule 4)."""
        await self._store.insert_evidence_checks(rows)

    async def verified_evidence(
        self, document_id: UUID
    ) -> dict[tuple[str, str | None], str | None]:
        """Each (cite, block hash) that a review read and found true, with the commit it was
        read at."""
        return await self._store.verified_evidence(document_id)

    async def open_evidence_findings(self, document_id: UUID) -> dict[tuple[str, str | None], UUID]:
        """Each (cite, block hash) with an open finding item, and that item."""
        return await self._store.open_evidence_findings(document_id)

    async def latest_evidence_checks(self, document_id: UUID) -> list[EvidenceCheck]:
        """The evidence rows of the document's latest succeeded review run ([] for none)."""
        return await self._store.latest_evidence_checks(document_id)
