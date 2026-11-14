"""The declaration's loader and generators (FR-1.16).

One YAML file in `meridian.domain.docmodel` declares the document model; the
functions here read it and produce everything that must agree with it — the
template, the single-document checks, the output schema and the format part of
the agent instructions. None of them names a document type or a section: a
rule lives in the declaration or it does not exist.
"""

from meridian.application.docmodel.checks import check_document, describe_checks
from meridian.application.docmodel.loader import (
    DeclarationError,
    available_versions,
    load_declaration,
    parse_declaration,
)

__all__ = [
    "DeclarationError",
    "available_versions",
    "check_document",
    "describe_checks",
    "load_declaration",
    "parse_declaration",
]
