"""The empty document and the human-readable template (FR-1.9).

Both are functions of the declaration: the template renders every section's
title and guidance (the guidance's one home, §2.1) and one line stating what a
structured item carries. It names no document type and no section — everything
it prints, it read.
"""

from meridian.domain.docmodel import Declaration, DocumentContent, Field


def empty_content(declaration: Declaration, type_id: str, prefix: str) -> DocumentContent:
    """A content skeleton: every declared section present and empty."""
    doc_type = declaration.document_type(type_id)
    return DocumentContent(
        document_type=type_id,
        prefix=prefix,
        narrative={s.id: () for s in doc_type.sections if s.part == "narrative"},
        structured={s.id: () for s in doc_type.sections if s.part == "structured"},
        review_items=(),
    )


def render_template(declaration: Declaration, type_id: str) -> str:
    """The markdown template: heading, then per section its guidance and item line."""
    doc_type = declaration.document_type(type_id)
    parts = [f"# {doc_type.title}"]
    for section in doc_type.sections:
        parts.append(f"## {section.title}")
        guidance = section.guidance
        if section.populated_by == "system" and "Filled in by Meridian" not in guidance:
            guidance = f"{guidance} Filled in by Meridian."
        parts.append(f"_{guidance}_")
        if section.item is not None:
            lead = "One item" if section.holds == "record" else "Each item"
            fields = []
            if section.item.id_pattern is not None:
                fields.append(f"id ({section.item.id_pattern})")
            fields.extend(_field_label(field) for field in section.item.fields)
            parts.append(f"{lead}: {', '.join(fields)}.")
    return "\n\n".join(parts) + "\n"


def _field_label(field: Field) -> str:
    notes = []
    if field.type == "tag":
        notes.append(f"one of {', '.join(field.values)}")
    if field.type == "records":
        notes.append(f"records of {', '.join(_field_label(sub) for sub in field.fields)}")
    if not field.required:
        notes.append("optional")
    return f"{field.name} ({', '.join(notes)})" if notes else field.name


__all__ = ["empty_content", "render_template"]
