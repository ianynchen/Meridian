"""The document-model declaration as pure data (FR-1.16, DEC-0008 step 2).

The declaration itself ships beside this package as `v<N>.yaml`; the loader
and the generators live in `meridian.application.docmodel`. Nothing here reads
a file.
"""

from meridian.domain.docmodel.content import (
    DocFinding,
    DocumentContent,
    NarrativeBlock,
    ReviewItem,
)
from meridian.domain.docmodel.ids import (
    PREFIX_PATTERN,
    format_id,
    id_regex,
    is_prefix,
    stem,
    type_name,
)
from meridian.domain.docmodel.model import (
    RECORD_KEY,
    STREAM_TYPES,
    Condition,
    CreatedFrom,
    CriterionShape,
    Declaration,
    DocumentType,
    Elsewhere,
    Field,
    FieldType,
    ForcedRating,
    Holds,
    Item,
    ItemKind,
    Lane,
    Normalization,
    NormalizationRule,
    Part,
    PopulatedBy,
    RatificationEffect,
    Rating,
    Role,
    Section,
    UnknownDocumentType,
)

__all__ = [
    "PREFIX_PATTERN",
    "RECORD_KEY",
    "STREAM_TYPES",
    "Condition",
    "CreatedFrom",
    "CriterionShape",
    "Declaration",
    "DocFinding",
    "DocumentContent",
    "DocumentType",
    "Elsewhere",
    "Field",
    "FieldType",
    "ForcedRating",
    "Holds",
    "Item",
    "ItemKind",
    "Lane",
    "NarrativeBlock",
    "Normalization",
    "NormalizationRule",
    "Part",
    "PopulatedBy",
    "RatificationEffect",
    "Rating",
    "ReviewItem",
    "Role",
    "Section",
    "UnknownDocumentType",
    "format_id",
    "id_regex",
    "is_prefix",
    "stem",
    "type_name",
]
