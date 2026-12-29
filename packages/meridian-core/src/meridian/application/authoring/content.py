"""The content rules of authoring that need only the declaration (MERIDIAN-212): the checks
of a content, the revision the store takes, and the threads of review items.

No store and no service: each function takes what it reads.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from uuid import UUID, uuid4

from binnacle_core import Actor

from meridian.application.docmodel import (
    check_against_parent,
    check_document,
    cite_ids,
    load_declaration,
)
from meridian.application.docmodel.checks import COMPLETENESS_CODES, ITEM_CODES
from meridian.application.docmodel.dependencies import ComponentDocs, check_across_components
from meridian.application.docmodel.integration import check_integration
from meridian.application.ports import (
    DocumentRow,
    NewRevision,
    NewThread,
    NewThreadMessage,
    ProposalRow,
    RevisionRow,
)
from meridian.domain.authoring import (
    StoredContent,
    content_hash,
    item_hashes,
    mint_block_id,
    renormalized,
    with_item_ids,
)
from meridian.domain.docmodel import RECORD_KEY, Declaration, DocumentContent, ReviewItem
from meridian.domain.docmodel.content import DocFinding

#: The control characters that no stored text and no reason carries: all of C0 but tab and newline.
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f]")


def component_names(tdd: Mapping[str, Sequence[object]]) -> dict[str, str]:
    """The TDD's component id -> name, in the TDD's order."""
    return {
        str(c["id"]): str(c.get("name", ""))
        for c in tdd.get("components", ())
        if isinstance(c, Mapping)
    }


#: Findings that refuse an agent's save but never the owner's own edit; the gate reads them
#: (fix ruling a: the owner may add a contract before the flow that uses it; an uncited fact
#: about today: the evidence checks read only an agent's cites, design-review-loop §6).
OWNER_GATE_CODES: frozenset[str] = frozenset({"contract-op-unused", "evidence-required"})


class ChecksFailed(Exception):
    """A submission or save failed `check_document` or the door rules (`door-control`,
    `door-forgery`, `door-nesting` findings); nothing was stored. The agent repairs these."""

    def __init__(self, findings: list[DocFinding]) -> None:
        super().__init__(f"{len(findings)} finding(s): " + "; ".join(f.code for f in findings))
        self.findings = findings


def require_plain(text: str, what: str) -> None:
    if CONTROL_CHARS.search(text):
        raise ValueError(f"{what} contains a control character (only tab and newline)")


def item_ids(ancestors: Mapping[str, StoredContent]) -> frozenset[str]:
    """Every item id the ancestors hold: the ids the document's text may cite of them."""
    return frozenset(
        i
        for content in ancestors.values()
        for items in content.structured.values()
        for item in items
        if isinstance(i := item.get("id"), str)
    )


def ancestor_component_names(ancestors: Mapping[str, StoredContent]) -> dict[str, str]:
    """The component names of the TDD in `ancestors`: the TDD's latest ratification, which
    `ratified_parts` reads too; {} without a TDD."""
    tdd = ancestors.get("tdd")
    return {} if tdd is None else component_names(tdd.structured)


def gating_ratings(declaration: Declaration) -> frozenset[str]:
    """The ratings that keep an open item in the way of Ratify."""
    return frozenset(r.id for r in declaration.ratings if r.ratification != "none")


def open_items(version: int | None, items: Iterable[tuple[str | None, str]]) -> int:
    """How many of the open `items` (severity, kind) of a document wait on the owner: the ones
    that gate, then the questions. `version`: the declaration of its latest revision, which
    decides what gates; None when it has no revision."""
    gating = gating_ratings(load_declaration(version))
    return sum(severity in gating or kind == "question" for severity, kind in items)


def save_findings(findings: list[DocFinding]) -> list[DocFinding]:
    """What refuses a save: everything but completeness, which only the gate reads."""
    return [f for f in findings if f.code not in COMPLETENESS_CODES]


def stored_severity(rating: str) -> str:
    """The stored severity: a revision under a declaration before v15 may rate `major`,
    which is stored as `blocking` (migration 0014; both refuse Ratify)."""
    return "blocking" if rating == "major" else rating


def op_anchor(item: ReviewItem) -> ReviewItem:
    """An item on an operation (`CON-PRI-06.add_failed_cleanups` in `item` or `parent_item`)
    anchored on its contract item, with the operation's name kept in the note
    (design-review-loop §2a). A dotted id (`AC-ACME-01.1`) ends in digits: it stays."""
    for key in ("item", "parent_item"):
        head, dot, name = (getattr(item, key) or "").rpartition(".")
        if dot and head and RECORD_KEY.fullmatch(name):
            item = item.model_copy(update={key: head, "note": f"Operation {name}: {item.note}"})
    return item


def item_anchor(content: StoredContent, item: ReviewItem) -> str:
    """The block id a review item's `(section, item)` anchor names (spec §5)."""
    if item.item is None:
        # A revision saved before the declaration had the section holds no header for it: the
        # item is on the whole document. The callers' checks refuse an undeclared section.
        return content.section_headers.get(item.section, content.document_header)
    structured = content.structured.get(item.section, ())
    for position, entry in enumerate(structured, 1):
        if item.item in (entry.get("id"), f"#{position}"):
            return str(entry["block_id"])
    raise ValueError(f"review item {item.item!r} not found in section {item.section!r}")


def note_findings(items: Iterable[ReviewItem]) -> list[DocFinding]:
    """The door's control-character rule on each review item's note, located at the item's
    anchor, so the agent that wrote it (a CRLF, say) has a finding to repair."""
    return [
        DocFinding(
            code="door-control",
            section=item.section,
            item=item.item,
            field="note",
            message="a review item's note contains a control character (only tab and newline)",
        )
        for item in items
        if CONTROL_CHARS.search(item.note)
    ]


def review_item_findings(
    declaration: Declaration,
    content: StoredContent,
    items: Sequence[ReviewItem | Mapping[str, object]],
) -> list[DocFinding]:
    """The item-level checks of a review's new `items` on `content`, the reviewed revision:
    each validated as a `ReviewItem` (raises `ValidationError` on a wrong shape) and anchored
    by `op_anchor`, then the note rule (`note_findings`) and the `ITEM_CODES` findings of
    `check_document`. `apply_review` checks its local items with it, and the completeness pass
    each gap (completeness-pass §3.4), so a gap that passes here is never refused there."""
    checked = [op_anchor(ReviewItem.model_validate(i)) for i in items]
    view = content.as_document_content().model_copy(update={"review_items": tuple(checked)})
    return note_findings(checked) + [
        f for f in check_document(declaration, view) if f.code in ITEM_CODES
    ]


def current(
    declaration: Declaration, content: StoredContent, latest: RevisionRow | None
) -> StoredContent:
    """`content` with its narrative text re-derived under this declaration's rules
    when the latest revision was saved under another version: a draft moves to the
    latest version at its next save (piece-2 §3), so its untouched blocks must not keep
    the old rules' text. A proposal records no version; one with no revision under it
    is re-derived too, a no-op when it was written under these rules."""
    # An item of a section that got its id pattern in a later version gets its id here.
    # Also for a revision of this version: a save that does not come through here (a
    # review's evidence marks) can move a document to this version with no ids.
    content = with_item_ids(declaration, content)
    if latest is not None and latest.declaration_version == declaration.version:
        return content
    return renormalized(content, declaration.normalization)


def new_revision(
    declaration: Declaration,
    revision_id: UUID,
    document_id: UUID,
    doc_type: str,
    base_seq: int | None,
    content: StoredContent,
    saved_by: Actor,
    *,
    attach_note: str | None = None,
) -> NewRevision:
    """Every revision the service stores: `content` under `declaration`,
    with its content hash, its item hashes and its cites. An attach revision (with its
    `attach_note`) opens no review request."""
    rules = declaration.normalization
    # a document drafted under an older declaration has no header for a section that this
    # one adds; without it, the payload of a ratification cannot name the section
    missing = [
        s.id
        for s in declaration.document_type(doc_type).sections
        if s.id not in content.section_headers
    ]
    if missing:
        headers = {**content.section_headers, **{s: mint_block_id() for s in missing}}
        content = content.model_copy(update={"section_headers": headers})
    return NewRevision(
        id=revision_id,
        document_id=document_id,
        base_seq=base_seq,
        content=content.model_dump(mode="json"),
        content_hash=content_hash(content, rules),
        declaration_version=declaration.version,
        saved_by=saved_by.as_str(),
        review_request_id=uuid4() if attach_note is None else None,
        item_hashes=item_hashes(content, rules),
        cites=cite_ids(declaration, declaration.document_type(doc_type), content),
        note=attach_note,
    )


def checks(
    declaration: Declaration,
    content: DocumentContent,
    ancestors: Mapping[str, StoredContent],
    parts: Sequence[ComponentDocs] = (),
) -> list[DocFinding]:
    """Every finding of `content`: its own checks, then those against `ancestors`, then
    those across the other components `parts` (an integration plan's checks read them)."""
    return (
        check_document(declaration, content)
        + check_against_parent(declaration, content, ancestors)
        + check_across_components(declaration, content, ancestors, parts)
        + check_integration(
            declaration, content, ancestors, parts, ancestor_component_names(ancestors)
        )
    )


def new_failures(
    declaration: Declaration,
    final: StoredContent,
    base: StoredContent,
    ancestors: Mapping[str, StoredContent],
    parts: Sequence[ComponentDocs] = (),
    *,
    owner: bool = False,
) -> list[DocFinding]:
    """The save-level findings of `final` that `base` does not already have. The owner's
    own edit is not refused for an `OWNER_GATE_CODES` finding: the gate reads it."""
    had = set(save_findings(checks(declaration, base.as_document_content(), ancestors, parts)))
    return [
        f
        for f in save_findings(checks(declaration, final.as_document_content(), ancestors, parts))
        if f not in had and not (owner and f.code in OWNER_GATE_CODES)
    ]


def amendment(
    declaration: Declaration, doc: DocumentRow, before: StoredContent, final: StoredContent
) -> int:
    """The number of items that `final` adds to `before`, when the save is an amendment
    of a ratified document (plan-clarifications §4): `doc` is ratified, and the only
    change is new items at the end of a section that the declaration marks
    `amendment`. Else 0: the save is a normal one, and the document is draft after it."""
    doc_type = declaration.document_type(doc.doc_type)
    marked = {s.id for s in doc_type.sections if s.amendment}
    if doc.state != "ratified" or not marked or before.narrative != final.narrative:
        return 0
    added = 0
    for section in {*before.structured, *final.structured}:
        old, new = before.structured.get(section, ()), final.structured.get(section, ())
        if section not in marked:
            if old != new:
                return 0
        elif tuple(new[: len(old)]) != tuple(old):
            return 0
        else:
            added += len(new) - len(old)
    return added


def item_threads(
    declaration: Declaration,
    document_id: UUID,
    content: StoredContent,
    review_items: Sequence[ReviewItem],
    author: Actor,
    *,
    proposal: ProposalRow | None = None,
    revision: RevisionRow | None = None,
) -> list[tuple[NewThread, NewThreadMessage]]:
    """The items checked at the item level (kinds, ratings, anchors, forced ratings)
    against `content`, as threads with their first messages, raised on `proposal` when
    given, else on `revision`. An item on an operation is anchored on its contract first
    (`op_anchor`), so the checks and the threads use the same anchor. Raises
    `ChecksFailed`."""
    review_items = [op_anchor(i) for i in review_items]
    findings = review_item_findings(declaration, content, review_items)
    if findings:
        raise ChecksFailed(findings)
    pairs = []
    for item in review_items:
        thread = NewThread(
            id=uuid4(),
            document_id=document_id,
            block_id=item_anchor(content, item),
            kind=item.kind,
            severity=stored_severity(item.rating),
            class_=item.class_,
            raised_on_proposal=proposal.id if proposal is not None else None,
            raised_on_revision=(revision.id if proposal is None and revision is not None else None),
            session_id=item.session,
        )
        message = NewThreadMessage(
            id=uuid4(), thread_id=thread.id, body=item.note, author=author.as_str()
        )
        pairs.append((thread, message))
    return pairs


def agent_finding(code: str, where: str, message: str) -> DocFinding:
    """A finding on a part of an agent's output, named by `where` ("answered 2")."""
    return DocFinding(code=code, section=None, item=None, field=None, message=f"{where}: {message}")
