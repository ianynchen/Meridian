"""Authored-text identity: the markdown normalizer and paragraph splitting.

`normalize_markdown` defines the content identity of authored markdown: its
output is what gets hashed and compared, so it is deterministic and idempotent
by contract. The marker classes it strips are declared by the document model
(`Declaration.normalization`), not coded here. `split_paragraphs` is the block
boundary rule. Pure functions; nothing here does I/O.
"""

from meridian.domain.authoring.model import (
    StoredContent,
    canonical_form,
    content_hash,
    mint_block_id,
)
from meridian.domain.authoring.normalize import normalize_markdown, split_paragraphs

__all__ = [
    "StoredContent",
    "canonical_form",
    "content_hash",
    "mint_block_id",
    "normalize_markdown",
    "split_paragraphs",
]
