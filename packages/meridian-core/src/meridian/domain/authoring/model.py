"""The stored-content envelope and the content hash (spec §2).

`StoredContent` is what a revision (or proposal) persists: narrative blocks
carrying both layers (`markdown` as authored, `text` normalized) plus
provenance, structured items carrying their block id and author, and one
immutable header block per document and per declared section. The content
hash reads only the normalized layer: provenance (`authored_by`) and
presentation (`markdown`) are not content.

Like `DocumentContent`, these models are frozen and reject unknown keys but
are not strict, because an item's insides are `check_document`'s business.
"""

import hashlib
import json
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, model_validator

from meridian.domain.authoring.normalize import normalize_markdown
from meridian.domain.docmodel import Normalization
from meridian.domain.docmodel.content import DocumentContent, NarrativeBlock

_FROZEN = ConfigDict(frozen=True, extra="forbid")
#: The fields of an item that a save sets; they are not part of its text.
ITEM_META = ("block_id", "authored_by")
_RAW_KEYS = frozenset({"id", "block_id", "authored_by"})


def mint_block_id() -> str:
    """The one place a block id is minted (R2: Meridian mints, never the agent)."""
    return uuid4().hex


class StoredContent(BaseModel):
    """One stored version of a document's content."""

    model_config = _FROZEN

    document_type: str
    prefix: str
    document_header: str
    section_headers: Mapping[str, str]
    narrative: Mapping[str, tuple[NarrativeBlock, ...]]
    structured: Mapping[str, tuple[Mapping[str, object], ...]]

    @model_validator(mode="after")
    def _blocks_are_complete(self) -> "StoredContent":
        """Stored means minted and normalized: every block has id, text and author."""
        for section, blocks in self.narrative.items():
            for index, block in enumerate(blocks, 1):
                if block.block_id is None or block.text is None or block.authored_by is None:
                    raise ValueError(
                        f"narrative {section!r} block #{index} needs block_id, text and authored_by"
                    )
        for section, items in self.structured.items():
            for index, item in enumerate(items, 1):
                if not isinstance(item, Mapping):
                    continue
                for key in ITEM_META:
                    if not isinstance(item.get(key), str):
                        raise ValueError(  # noqa: TRY004 - pydantic wraps ValueError only
                            f"structured {section!r} item #{index} needs a string {key}"
                        )
        return self

    def as_document_content(self) -> DocumentContent:
        """The piece-2 view `check_document` reads (header blocks dropped)."""
        return DocumentContent(
            document_type=self.document_type,
            prefix=self.prefix,
            narrative=self.narrative,
            structured=self.structured,
            review_items=(),
        )

    def block_ids(self) -> frozenset[str]:
        """Every block id: headers, narrative blocks and structured items."""
        ids = {self.document_header, *self.section_headers.values()}
        for blocks in self.narrative.values():
            ids.update(b.block_id for b in blocks if b.block_id is not None)
        for items in self.structured.values():
            for item in items:
                block_id = item.get("block_id")
                if isinstance(block_id, str):
                    ids.add(block_id)
        return frozenset(ids)


def normalize_value(value: object, rules: Normalization) -> object:
    """Normalize the strings inside a field value; anything else passes as-is."""
    if isinstance(value, str):
        return normalize_markdown(value, rules)
    if isinstance(value, list | tuple):
        return [normalize_value(v, rules) for v in value]
    if isinstance(value, Mapping):
        return {k: normalize_value(v, rules) for k, v in value.items()}
    return value


def canonical_form(stored: StoredContent, rules: Normalization) -> dict[str, Any]:
    """The normalized identity of `stored`: ids, structure and normalized text.

    Excludes `authored_by` and the markdown layer. Key order is fixed by
    `content_hash`'s `sort_keys`; section and block order is the stored order.
    """
    narrative = {
        section: [{"block_id": b.block_id, "text": b.text} for b in blocks]
        for section, blocks in stored.narrative.items()
    }
    structured = {
        section: [
            {
                key: value if key in _RAW_KEYS else normalize_value(value, rules)
                for key, value in item.items()
                if key != "authored_by"
            }
            for item in items
        ]
        for section, items in stored.structured.items()
    }
    return {
        "document_type": stored.document_type,
        "prefix": stored.prefix,
        "document_header": stored.document_header,
        "section_headers": dict(stored.section_headers),
        "narrative": narrative,
        "structured": structured,
    }


def renormalized(stored: StoredContent, rules: Normalization) -> StoredContent:
    """`stored` with each narrative block's `text` re-derived from its `markdown` under
    `rules`: content frozen under an older declaration, moving to a newer one at its next
    save (piece-2 §3). Block ids and markdown are kept. Structured fields need nothing:
    they are normalized wherever they are read."""
    narrative = {
        section: tuple(
            block.model_copy(update={"text": normalize_markdown(block.markdown, rules)})
            for block in blocks
        )
        for section, blocks in stored.narrative.items()
    }
    return stored.model_copy(update={"narrative": narrative})


def content_hash(stored: StoredContent, rules: Normalization) -> str:
    """sha256 hex of the canonical form's compact, key-sorted JSON."""
    blob = json.dumps(canonical_form(stored, rules), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def block_hashes(stored: StoredContent, rules: Normalization) -> dict[str, str]:
    """Each narrative block's and each structured item's block id mapped to the sha256 hex
    of its canonical form without `block_id`: the text of a narrative block, every field of
    an item (also one with no `id`). Headers are left out: they are fixed. Two revisions
    differ in a block when its hash differs, or the block is in one only (the changed set of
    the review loop, spec §6; D8)."""
    form = canonical_form(stored, rules)
    found: dict[str, str] = {}
    blocks = [b for bs in form["narrative"].values() for b in bs]
    blocks += [i for items in form["structured"].values() for i in items]
    for block in blocks:
        body = {k: v for k, v in block.items() if k != "block_id"}
        blob = json.dumps(body, sort_keys=True, separators=(",", ":"))
        found[str(block["block_id"])] = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    return found


def item_hashes(stored: StoredContent, rules: Normalization) -> dict[str, str]:
    """Each structured item's id mapped to the sha256 hex of its canonical form without
    `block_id`, so a whitespace-only edit or a new block id keeps the hash. Items with no
    `id` are left out."""
    found: dict[str, str] = {}
    for items in canonical_form(stored, rules)["structured"].values():
        for item in items:
            if isinstance(item_id := item.get("id"), str):
                body = {k: v for k, v in item.items() if k != "block_id"}
                blob = json.dumps(body, sort_keys=True, separators=(",", ":"))
                found[item_id] = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    return found
