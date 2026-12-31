"""The declaration's loader and generators (FR-1.16).

One YAML file in `meridian.domain.docmodel` declares the document model; the
functions here read it and produce everything that must agree with it — the
template, the single-document checks, the output schema and the format part of
the agent instructions. None of them names a document type or a section: a
rule lives in the declaration or it does not exist.
"""

from meridian.application.docmodel.checks import (
    check_against_parent,
    check_contracts,
    check_document,
    check_flows,
    choice_section,
    cite_ids,
    describe_checks,
    flow_coverage,
    op_refs,
    settle_section,
)
from meridian.application.docmodel.graph import ItemGraph, item_graph
from meridian.application.docmodel.instructions import format_instructions, review_criteria_part
from meridian.application.docmodel.loader import (
    DeclarationError,
    available_versions,
    load_declaration,
    parse_declaration,
)
from meridian.application.docmodel.schema import (
    builder_schema,
    complete_schema,
    examples_schema,
    explain_schema,
    output_schema,
    rate_schema,
    review_schema,
    revise_schema,
    system_review_schema,
)
from meridian.application.docmodel.template import empty_content, render_template
from meridian.application.docmodel.work_orders import work_order_section

__all__ = [
    "DeclarationError",
    "ItemGraph",
    "available_versions",
    "builder_schema",
    "check_against_parent",
    "check_contracts",
    "check_document",
    "check_flows",
    "choice_section",
    "cite_ids",
    "complete_schema",
    "describe_checks",
    "empty_content",
    "examples_schema",
    "explain_schema",
    "flow_coverage",
    "format_instructions",
    "item_graph",
    "load_declaration",
    "op_refs",
    "output_schema",
    "parse_declaration",
    "rate_schema",
    "render_template",
    "review_criteria_part",
    "review_schema",
    "revise_schema",
    "settle_section",
    "system_review_schema",
    "work_order_section",
]
