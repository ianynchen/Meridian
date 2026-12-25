"""A document's content, as the checks read it, and the findings they return.

Blocks, not strings (R2): a narrative section is a sequence of narrative
blocks, and every structured item is a block too. A `block_id` is minted by
Meridian when a block is first stored — the drafting agent never writes one,
which is why it is optional here and absent from the output schema.

These models are frozen and reject unknown keys, but they are deliberately not
strict about what sits *inside* a structured item: an item is `object`, because
a malformed item is `check_document`'s business — a finding, never a parse
error (FR-1.15 repairs findings; it cannot repair an exception).
"""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class NarrativeBlock(BaseModel):
    """One block of a narrative section (a paragraph, in markdown)."""

    model_config = _FROZEN

    block_id: str | None = None
    markdown: str
    text: str | None = None
    authored_by: str | None = None


class ReviewItem(BaseModel):
    """One item the drafting agent raised about its own draft (§2.4, R2).

    `item` anchors inside a structured section: a domain id when the section's
    items carry one, `#<index from 1>` otherwise, or `None` for the section as
    a whole. Block-id anchoring replaces this with storage (piece 3).

    `parent_item` names an item of an ancestor's latest revision: the item is raised on
    that ancestor, anchored on that item (design-evidence §2), and `section` and `item`
    are not used.

    `quote` and `quote_other` are exact words of the document (a review's finding;
    `quote_other` of a `conflict`, from the document or the parent), checked by code
    (design-review-loop §3, §6).

    `session` is the agent session that wrote the item: code sets it, never the agent
    (None: code wrote the item).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    kind: str
    rating: str
    section: str
    item: str | None = None
    note: str
    class_: str | None = Field(None, alias="class")
    parent_item: str | None = None
    quote: str | None = None
    quote_other: str | None = None
    session: str | None = None


class DocumentContent(BaseModel):
    """What a document says: narrative blocks, structured items, review items."""

    model_config = _FROZEN

    document_type: str
    prefix: str
    narrative: Mapping[str, tuple[NarrativeBlock, ...]]
    structured: Mapping[str, tuple[object, ...]]
    review_items: tuple[ReviewItem, ...] = ()


class DocFinding(BaseModel):
    """One finding from the single-document checks.

    `code` is stable and kebab-case; the full set is the table in the plan and
    in `describe_checks`. `item` is the item's id when it has a well-formed
    one, else `#<index from 1>`.
    """

    model_config = _FROZEN

    code: str
    section: str | None
    item: str | None
    field: str | None
    message: str
