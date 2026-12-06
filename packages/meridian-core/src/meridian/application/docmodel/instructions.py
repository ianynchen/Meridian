"""The format part of a drafting agent's instructions (FR-1.16).

Plain text stating what a document of this type is made of: sections,
fields, item labels, tags, shapes, the lane, and the review-item vocabulary.
Nothing here describes behaviour — when to recommend, ask or assume is the
assistant's own prompt (spec §5). Like every generator, it names no document
type and no section: the declaration speaks, this module only phrases it.
"""

from meridian.domain.docmodel import Declaration, DocumentType, Field, format_id, type_name

#: How a lane target that is not a declared type is named to the agent (DEC-0013).
_DISPLAY = {"tdd": "TDD (technical design document)"}


def format_instructions(declaration: Declaration, type_id: str, *, reviewing: bool = False) -> str:
    """The instruction text for one document type, blocks separated by blank lines.

    `reviewing` opens with the reviewer's role instead of the writer's.
    """
    doc_type = declaration.document_type(type_id)
    blocks = [
        _opening(declaration, doc_type, reviewing),
        _covers(doc_type),
        _does_not_cover(declaration, doc_type),
        _sections(declaration, doc_type),
        _shapes(declaration, doc_type),
        _kinds(declaration),
        _ratings(declaration, doc_type),
        (
            "When you raise a review item, give its kind, its rating, the section and item "
            "it is about, and a short note. Name the section that holds the item, and the "
            "item by its id; "
            "an item with no id yet, in a first draft, by its label. In a section whose "
            "items have no id or label, name the first item #1, the second #2, and so on. "
            "For a review item about a whole section, give no item."
        ),
    ]
    return "\n\n".join(block for block in blocks if block) + "\n"


def _opening(declaration: Declaration, doc_type: DocumentType, reviewing: bool) -> str:
    text = f"You are {'reviewing' if reviewing else 'writing'} a {doc_type.title}."
    if doc_type.parent is not None:
        parent = declaration.document_type(doc_type.parent)
        text += f" Its parent is a {parent.title}."
    return text


def _covers(doc_type: DocumentType) -> str:
    lines = [f"- {entry}" for entry in doc_type.lane.belongs]
    return "It covers:\n" + "\n".join(lines)


def _does_not_cover(declaration: Declaration, doc_type: DocumentType) -> str:
    if not doc_type.lane.does_not_belong:
        return ""
    declared = {t.id: t.title for t in declaration.document_types}
    lines = [
        f"- {entry.what} (that belongs in the {declared.get(entry.goes_to, _DISPLAY.get(entry.goes_to, entry.goes_to))})"
        for entry in doc_type.lane.does_not_belong
    ]
    return "It does not cover:\n" + "\n".join(lines)


def _sections(declaration: Declaration, doc_type: DocumentType) -> str:
    lines = []
    for section in doc_type.sections:
        if section.populated_by != "agent":
            lines.append(f"- {section.title} (filled in by Meridian; do not write it)")
            continue
        need = "required" if section.required else "optional"
        lines.append(f"- {section.title} ({need}, {section.part}): {section.guidance}")
        if section.item is None:
            continue
        if section.item.id_pattern is not None:
            lines.append(
                "  - label: NEW-1, NEW-2 and so on, each used once in your whole output. "
                "Refer to an item of this document by its label, also inside text. "
                "Meridian assigns the real ids and writes them in place of the labels."
            )
        for field in section.item.fields:
            lines.append(f"  - {field.name}: {_field_description(declaration, doc_type, field)}")
            lines.extend(
                f"    - {sub.name}: {_field_description(declaration, doc_type, sub)}"
                for sub in field.fields
            )
        if section.choice is not None:
            rule = section.choice
            lines.append(
                f"  - At most one item is `{rule.chosen}`. When an item becomes `{rule.chosen}`, "
                f"set every other item to `{rule.rejected}` and write why in `{rule.reason}`. "
                f"When a later part of the document cannot work with the `{rule.chosen}` item, "
                f"raise a finding of class `conflict`, rated `blocking`, on the `{rule.chosen}` "
                "item. Do not change the later part to hide it."
            )
        if section.settle is not None:
            settle = section.settle
            needs = ", ".join(f"`{n}`" for n in settle.needs)
            lines.append(
                f"  - An item stays `{settle.open}` until the owner settles it. "
                f"When it becomes `{settle.settled}`, fill {needs}. "
                f"When the owner asks about an item that is `{settle.open}`, "
                "compare each alternative with the requirements, the NFRs and the constraints, "
                "and recommend one."
            )
    return "Sections, in this order:\n" + "\n".join(lines)


def _field_description(declaration: Declaration, doc_type: DocumentType, field: Field) -> str:
    if field.type == "text":
        description = "text"
    elif field.type == "records":
        description = (  # the form of model.py `RECORD_KEY`
            f"a list of records, each with the sub-fields below; the {field.key} of each "
            "record is unique in the item, a lowercase letter then lowercase letters, digits "
            "and underscores (such as add_entry). A replace writes every record of the field; "
            "copy the records you do not change exactly as they are. To delete a record, put "
            f"its {field.key} in the `remove` list of the change; a replace that leaves out a "
            "record and does not list it is refused."
        )
    elif field.type == "tag":
        description = f"one of {', '.join(field.values)}"
        if field.covers:
            description += "; every value appears in exactly one item"
    elif field.type == "mention":
        description = (  # the form of checks.py `_MENTION`
            "a #mention: # then a lowercase letter or digit, then lowercase letters, digits "
            "and hyphens, such as #search-api"
        )
    elif field.type == "shape":
        description = "one of the criterion shapes"
    elif field.type == "block":
        description = (
            "the block id of a passage in the parent (the id in its <!-- mdid:… --> marker)"
        )
    else:
        assert field.to is not None  # refs carry a target (model rule)
        ancestor, target, records = doc_type.ref_target(field.targets[0])
        if records is not None:  # an operation (design-review-loop §2a)
            target_type = declaration.document_type(ancestor) if ancestor else doc_type
            section = target_type.section(target)
            assert section.item is not None and section.item.id_pattern is not None
            spec = next(f for f in section.item.fields if f.name == records)
            place = section.title if ancestor is None else f"the parent's {section.title}"
            example = format_id(section.item.id_pattern, "LIB", 2) + ".loan_closed"
            description = (
                f"an operation of an item in {place}: the item's "
                + ("label or id" if ancestor is None else "id")
                + f", a dot, then the {spec.key} of one record of its {records}, such as "
                + example
            )
        elif ancestor is not None:
            places = []
            for to in field.targets:
                type_id, _, section_id = to.partition(".")
                title = declaration.document_type(type_id).section(section_id).title
                places.append(
                    f"the parent's {title}"
                    if type_id == doc_type.parent
                    else f"the {type_name(type_id)}'s {title}"
                )
            description = "the id of an item in " + " or ".join(places)
            if field.covers_from is not None:
                others = [p for to, p in zip(field.targets, places, strict=True)
                          if to not in _source(doc_type, field.covers_from).targets]  # fmt: skip
                section_id, _, name = field.covers_from.partition(".")
                description += (
                    f"; name each item that the {doc_type.section(section_id).title}'s "
                    f"`{name}` names"
                )
                if others:
                    description += f", and each item of {' and '.join(others)} that refers to one"
                if field.covers_except is not None:
                    description += f", except an item that `{field.covers_except}` names"
        else:
            description = f"the label of an item in {doc_type.section(field.targets[0]).title}"
    if not field.required:
        description += " (optional)"
    if field.many:
        description += " (one or more)"
    return description


def _source(doc_type: DocumentType, covers_from: str) -> Field:
    """The field that a `covers_from` names ("section.field" of the same type)."""
    section_id, _, name = covers_from.partition(".")
    item = doc_type.section(section_id).item
    assert item is not None
    return next(f for f in item.fields if f.name == name)


def _shapes(declaration: Declaration, doc_type: DocumentType) -> str:
    if not any(
        field.type == "shape"
        for section in doc_type.sections
        if section.populated_by == "agent" and section.item is not None
        for field in section.item.fields
    ):
        return ""
    lines = [f"- {shape.id}: {', '.join(shape.fields)}" for shape in declaration.criterion_shapes]
    return "Criterion shapes:\n" + "\n".join(lines)


def _kinds(declaration: Declaration) -> str:
    lines = [f"- {kind.id}: {kind.meaning}" for kind in declaration.item_kinds]
    text = "Kinds of review item:\n" + "\n".join(lines)
    if declaration.finding_classes:
        text += (
            f"\nA {declaration.classed_kind} carries a class: "
            + ", ".join(declaration.finding_classes)
            + "."
        )
    return text


def _ratings(declaration: Declaration, doc_type: DocumentType) -> str:
    lines = [f"- {rating.id}: {rating.meaning}" for rating in declaration.ratings]
    forced = [r for r in declaration.forced_ratings if r.document_type == doc_type.id]
    for rule in forced:
        lines.append(f"A {rule.kind} whose {rule.field} is {rule.equals} is always {rule.rating}.")
    if forced:
        # The check's section-level rule (`_Checker` "rating-forced"): an item on a whole
        # section takes the forced rating when any of its items matches.
        lines.append("This also holds for one about a whole section when any of its items matches.")
    return "Ratings:\n" + "\n".join(lines)


def _covers_areas(doc_type: DocumentType) -> bool:
    """True when a section holds a `covers` tag of the quality areas."""
    return any(
        f.type == "tag" and f.covers and f.values_from == "quality_areas"
        for s in doc_type.sections
        if s.item
        for f in s.item.fields
    )


def review_criteria_part(declaration: Declaration, type_id: str, *, drafting: bool = False) -> str:
    """The criteria a review judges a document of this type against; "" when it has none.

    With `drafting`, the same criteria are framed for the author to check its work.
    """
    doc_type = declaration.document_type(type_id)
    if not doc_type.review_criteria:
        return ""
    lines = [
        "Before you finish, check what you wrote against these criteria. Skip a criterion"
        " about a part that this step does not write. Do not invent a fact to meet a"
        " criterion: raise an item instead. Keep what the owner stated; do not replace it"
        " to meet a criterion."
        if drafting
        else "Review criteria:"
    ]
    for criterion in doc_type.review_criteria:
        lines.append(f"- {criterion.id}: {criterion.question}")
        if criterion.areas:
            lines.extend(
                f"  - {area.id}: {area.question}"
                for area in declaration.quality_areas
                if type_id in area.types
            )
            if drafting and _covers_areas(doc_type):
                lines.append(
                    "  The decide rounds ask an area with a real choice as a normal question."
                    " Design details writes one entry for each area."
                )
            elif drafting:
                lines.append(
                    "  Ask only about the areas that the input clearly touches. Ask them"
                    " together in one question item, rated advisory, on the section where the"
                    " answers go (not Open Questions), with no item, that lists each area and"
                    " its question; add no Open Questions entry for them. Do not write a"
                    " target, rule or assumption that the owner did not give."
                )
    text = "\n".join(lines)
    given = [s.title for s in doc_type.sections if s.role == "context"]
    if given and drafting:
        text += "\nContext sections: " + ", ".join(given) + "."
    elif given:
        text += "\nGiven in this document (never questioned): " + ", ".join(given) + "."
    return text


__all__ = ["format_instructions", "review_criteria_part"]
