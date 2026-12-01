"""Authored-text identity and the change list: normalizer, ops, first draft, diff.

`normalize_markdown` defines the content identity of authored markdown: its
output is what gets hashed and compared, so it is deterministic and idempotent
by contract. The marker classes it strips are declared by the document model
(`Declaration.normalization`), not coded here. `split_paragraphs` is the block
boundary rule. Pure functions; nothing here does I/O.
"""

from meridian.domain.authoring.changes import (
    BlockChange,
    ChangeOp,
    DeleteBlock,
    IllegalOp,
    InsertAfter,
    LabelsInvalid,
    ReplaceBlock,
    UnknownBlock,
    apply_changes,
    build_first_draft,
    diff,
    successors,
    to_change_ops,
    with_item_ids,
)
from meridian.domain.authoring.model import (
    StoredContent,
    block_hashes,
    canonical_form,
    content_hash,
    item_hashes,
    mint_block_id,
    renormalized,
)
from meridian.domain.authoring.normalize import (
    MAX_BLOCK_LENGTH,
    MAX_STRIP_PASSES,
    MarkersTooDeep,
    normalize_markdown,
    split_paragraphs,
)
from meridian.domain.authoring.suggestions import is_out_of_date, read_hashes

__all__ = [
    "MAX_BLOCK_LENGTH",
    "MAX_STRIP_PASSES",
    "BlockChange",
    "ChangeOp",
    "DeleteBlock",
    "IllegalOp",
    "InsertAfter",
    "LabelsInvalid",
    "MarkersTooDeep",
    "ReplaceBlock",
    "StoredContent",
    "UnknownBlock",
    "apply_changes",
    "block_hashes",
    "build_first_draft",
    "canonical_form",
    "content_hash",
    "diff",
    "is_out_of_date",
    "item_hashes",
    "mint_block_id",
    "normalize_markdown",
    "read_hashes",
    "renormalized",
    "split_paragraphs",
    "successors",
    "to_change_ops",
    "with_item_ids",
]
