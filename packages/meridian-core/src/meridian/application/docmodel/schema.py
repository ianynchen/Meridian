"""The output schema for a drafting agent (FR-1.15), inside the vendor subset.

The schema constrains the structural JSON shape at the boundary; the exact
rules — id patterns, non-blank text, cardinality, references — belong to
`check_document`, which runs on the parsed result inside the validate-and-
repair loop. The LLM vendors' constrained decoding accepts only a strict
subset of JSON Schema (R4), so this module uses nothing but `type`,
`properties`, `required`, `additionalProperties`, `items`, `enum`, `const` and
`anyOf`; every object lists all of its properties in `required`, and
optionality is a nullable type.

System-populated sections and block ids are absent on purpose: Meridian fills
the former and mints the latter (R2, R6). Item ids are absent too: an item whose
section has an id pattern carries a `label` of the agent's own, and Meridian
assigns the id (journey §2).

`revise_schema` is the later rounds' shape: suggestions of changes that name
existing blocks by block id and label the items they add (DEC-0020 rule 2).
`review_schema` is the review run's: new items of the declared classed kind, replies,
items now answered and judgements on rejection and deferral reasons (journey §3, §4).
"""

from meridian.domain.docmodel import Declaration, DocumentType, Field, Section

_STRING = {"type": "string"}
_OPTIONAL_STRING = {"type": ["string", "null"]}


def output_schema(declaration: Declaration, type_id: str) -> dict[str, object]:
    """JSON Schema (draft 2020-12, vendor-strict subset) for a draft of `type_id`."""
    doc_type = declaration.document_type(type_id)
    narrative: dict[str, object] = {
        section.id: {"type": "array", "items": dict(_STRING)}
        for section in doc_type.sections
        if section.part == "narrative" and section.populated_by == "agent"
    }
    structured: dict[str, object] = {
        section.id: {"type": "array", "items": _item_schema(declaration, section)}
        for section in doc_type.sections
        if section.part == "structured" and section.populated_by == "agent"
    }
    properties: dict[str, object] = {}
    # An object with empty `properties` falls outside some vendors' strict
    # subset, so a type with nothing for the agent in a part omits that part.
    if narrative:
        properties["narrative"] = _object(narrative)
    if structured:
        properties["structured"] = _object(structured)
    properties["review_items"] = {
        "type": "array",
        "items": _review_item_schema(declaration, doc_type),
    }
    return _object(properties)


def revise_schema(
    declaration: Declaration,
    type_id: str,
    *,
    rounds: bool = False,
    coherence: bool = False,
    quotes: bool = False,
) -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a revise run's output on `type_id`: each
    suggestion a reason and its changes, one `anyOf` variant per agent-populated section.
    With `rounds` (a design round) it also has the review's `answered` and `replies`; with
    `coherence` (a writing run that checks its groups, design-review-loop §3) one answer
    `{group, result, note}` for each group; with `quotes` (a round that answers the group of every
    Design Decision) each answer also has `quotes`, the exact words of a conflict."""
    doc_type = declaration.document_type(type_id)
    variants = [
        _object(
            {
                "section": {"const": section.id},
                "action": {"enum": ["replace", "delete", "insert"]},
                "block_id": dict(_OPTIONAL_STRING),
                "after": dict(_OPTIONAL_STRING),
                # The payload is null on a delete; a replace or insert without one is refused.
                **(
                    {"markdown": dict(_OPTIONAL_STRING)}
                    if section.part == "narrative"
                    else {"item": {"anyOf": [_item_schema(declaration, section), {"type": "null"}]}}
                ),
                # The record keys a replace deletes (owner ruling B, design-review-loop §2a).
                **(
                    {"remove": {"type": ["array", "null"], "items": dict(_STRING)}}
                    if section.item and any(f.type == "records" for f in section.item.fields)
                    else {}
                ),
            }
        )
        for section in doc_type.sections
        if section.populated_by == "agent"
    ]
    suggestion = _object(
        {"reason": dict(_STRING), "changes": {"type": "array", "items": {"anyOf": variants}}}
    )
    properties: dict[str, object] = {
        "suggestions": {"type": "array", "items": suggestion},
        "review_items": {"type": "array", "items": _review_item_schema(declaration, doc_type)},
    }
    if rounds:
        answered = _object({"item": dict(_STRING), "quote": dict(_STRING)})
        properties["answered"] = {"type": "array", "items": answered}
        reply = _object({"item": dict(_STRING), "body": dict(_STRING)})
        properties["replies"] = {"type": "array", "items": reply}
    if coherence:
        properties["coherence"] = _coherence(quotes=quotes)
    return _object(properties)


def _coherence(*, quotes: bool = False) -> dict[str, object]:
    """The self-check's answers: one `{group, result, note}` for each coherence group; with
    `quotes` also the `quotes` array (empty for `ok`)."""
    fields: dict[str, object] = {
        "group": dict(_STRING),
        "result": {"enum": ["ok", "conflict"]},
        "note": dict(_STRING),
    }
    if quotes:
        fields["quotes"] = {"type": "array", "items": dict(_STRING)}
    answer = _object(fields)
    return {"type": "array", "items": answer}


def review_schema(
    declaration: Declaration, type_id: str, *, coherence: bool = False, builder: bool = False
) -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a review run's output on `type_id`. A new item
    is of the declaration's `classed_kind` and carries one of its `finding_classes`, and
    its `quote` and `quote_other`; the other parts name existing items by thread id. With
    `coherence` (a document with coherence groups, design-review-loop §3) one answer
    `{group, result, note}` for each group. With `builder` (the review after a builder pass,
    design-review-loop §5) one `builder_sort` entry `{n, pile, quote, call}` for each
    planner's question. A type with the `verified` criterion also gets `evidence_checks` and
    `claims` (`{quote, verdict, cite, note}`, design-review-loop §6). Raises `ValueError`
    when the declaration has no classed kind (a review raises nothing else)."""
    doc_type = declaration.document_type(type_id)
    if declaration.classed_kind is None:
        raise ValueError(f"declaration v{declaration.version} has no classed kind to review with")
    new_item = _object(
        {
            "kind": {"const": declaration.classed_kind},
            "rating": {"enum": [rating.id for rating in declaration.ratings]},
            "section": {"enum": [section.id for section in doc_type.sections]},
            "item": dict(_OPTIONAL_STRING),
            "note": dict(_STRING),
            "class": {"enum": list(declaration.finding_classes)},
            **_parent_item(doc_type),
            "quote": dict(_OPTIONAL_STRING),
            "quote_other": dict(_OPTIONAL_STRING),
        }
    )
    reply = _object({"item": dict(_STRING), "body": dict(_STRING)})
    answered = _object({"item": dict(_STRING), "quote": dict(_STRING)})
    judgement = _object(
        {
            "item": dict(_STRING),
            "verdict": {"enum": ["reason_answers", "reopen"]},
            "evidence": dict(_STRING),
        }
    )
    parts: dict[str, object] = {
        "new_items": {"type": "array", "items": new_item},
        "replies": {"type": "array", "items": reply},
        "answered": {"type": "array", "items": answered},
        "judgements": {"type": "array", "items": judgement},
    }
    if any(c.id == "verified" for c in doc_type.review_criteria):
        # the answer for each piece of evidence that changed since its commit (design-evidence §1.4)
        answer = _object({"evidence": dict(_STRING), "result": {"enum": ["verified", "finding"]}})
        parts["evidence_checks"] = {"type": "array", "items": answer}
        # each statement about today's system with its cite or none (design-review-loop §6)
        claim = _object(
            {
                "quote": dict(_STRING),
                "verdict": {"enum": ["cited", "true", "false"]},
                "cite": dict(_OPTIONAL_STRING),
                "note": dict(_STRING),
            }
        )
        parts["claims"] = {"type": "array", "items": claim}
    if coherence:
        parts["coherence"] = _coherence()
    if builder:
        entry = _object(
            {
                "n": {"type": "integer"},
                # `parent`: a plan's review, for a fault of the design (plan §5.3)
                # `asked`: an item of the document asks it already (`item`: its id)
                "pile": {"enum": ["answered", "asked", "agent-call", "owner", "parent"]},
                "item": dict(_OPTIONAL_STRING),
                "quote": dict(_OPTIONAL_STRING),
                "call": dict(_OPTIONAL_STRING),
                "parent_item": dict(_OPTIONAL_STRING),
                # of an `owner` entry of a plan's review: design or plan (plan-clarifications §3)
                "home": dict(_OPTIONAL_STRING),
            }
        )
        parts["builder_sort"] = {"type": "array", "items": entry}
    return _object(parts)


def system_review_schema(declaration: Declaration) -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a review of all plans' output (MERIDIAN-132,
    "The output"): one `{item, rating, class, note, call}` for each finding, `item` the full
    id of an item of a document under the TDD, `call` the change that the agent proposes or
    null."""
    finding = _object(
        {
            "item": dict(_STRING),
            "rating": {"enum": [rating.id for rating in declaration.ratings]},
            "class": {"enum": list(declaration.finding_classes)},
            "note": {"type": "string", "minLength": 1},
            "call": dict(_OPTIONAL_STRING),
        }
    )
    return _object({"findings": {"type": "array", "items": finding}})


def builder_schema() -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a builder run's output (design-review-loop §5):
    the planner's questions, each `{question, why, block}` (`block`: a block id)."""
    question = _object({"question": dict(_STRING), "why": dict(_STRING), "block": dict(_STRING)})
    return _object({"questions": {"type": "array", "items": question}})


def rate_schema(declaration: Declaration) -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a rater session's output (rating-pass §3.4): one
    `{n, rating, why}` for each finding, `rating` a declared one."""
    entry = _object(
        {
            "n": {"type": "integer"},
            "rating": {"enum": [rating.id for rating in declaration.ratings]},
            "why": dict(_STRING),
        }
    )
    return _object({"ratings": {"type": "array", "items": entry}})


def explain_schema() -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for an explain session's output (readable-items
    §3.4): one `{n, background, plain, says, absent, effect, choices}` for each item, each
    `says` entry a quote with the id of its item (null for a narrative block). `choices` are
    the answers that the item offers the owner ([] for none)."""
    quote = _object({"id": dict(_OPTIONAL_STRING), "quote": dict(_STRING)})
    entry = _object(
        {
            "n": {"type": "integer"},
            "background": dict(_STRING),
            "plain": dict(_STRING),
            "says": {"type": "array", "items": quote},
            "absent": dict(_OPTIONAL_STRING),
            "effect": dict(_STRING),
            # the answers that the item offers the owner, for the page's buttons
            "choices": {"type": "array", "items": dict(_STRING)},
        }
    )
    return _object({"items": {"type": "array", "items": entry}})


def complete_schema(declaration: Declaration, type_id: str) -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for a completeness session's output on `type_id`
    (completeness-pass §3.4): one `{section, item, note, quote, rating}` for each gap. Code
    sets its kind and its class (`missing`)."""
    doc_type = declaration.document_type(type_id)
    gap = _object(
        {
            "section": {"enum": [section.id for section in doc_type.sections]},
            "item": dict(_OPTIONAL_STRING),
            "note": dict(_STRING),
            "quote": dict(_OPTIONAL_STRING),
            "rating": {"enum": [rating.id for rating in declaration.ratings]},
        }
    )
    return _object({"gaps": {"type": "array", "items": gap}})


def examples_schema() -> dict[str, object]:
    """JSON Schema (vendor-strict subset) for the output of a session that finds surprising
    examples (MERIDIAN-295): the seven texts of each example."""
    names = ("requirement", "quote", "given", "when", "then", "why", "proposal")
    example = _object({name: dict(_STRING) for name in names})
    return _object({"examples": {"type": "array", "items": example}})


def _parent_item(doc_type: DocumentType) -> dict[str, object]:
    """The review item's `parent_item` (design-evidence §2), for a type with a parent."""
    return {} if doc_type.parent is None else {"parent_item": dict(_OPTIONAL_STRING)}


def _object(properties: dict[str, object]) -> dict[str, object]:
    """An object in strict-mode style: closed, with every property required."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


def _item_schema(declaration: Declaration, section: Section) -> dict[str, object]:
    assert section.item is not None  # only structured sections reach here
    properties: dict[str, object] = {}
    if section.item.id_pattern is not None:
        properties["label"] = dict(_STRING)
    for field in section.item.fields:
        properties[field.name] = _field_schema(declaration, field)
    return _object(properties)


def _field_schema(declaration: Declaration, field: Field) -> dict[str, object]:
    if field.type == "records":  # R2: an array of closed records, nullable when optional
        record = _object({sub.name: _field_schema(declaration, sub) for sub in field.fields})
        return {"type": "array" if field.required else ["array", "null"], "items": record}
    if field.type == "shape":
        element: dict[str, object] = {
            "anyOf": [
                _object(
                    {
                        "shape": {"const": shape.id},
                        **{name: dict(_STRING) for name in shape.fields},
                    }
                )
                for shape in declaration.criterion_shapes
            ]
        }
    elif field.type == "tag":
        element = {"enum": list(field.values)}
    else:
        element = dict(_STRING)
    if field.many:
        array_type = ["array", "null"] if not field.required else "array"
        return {"type": array_type, "items": element}
    if not field.required:
        if "type" in element and element["type"] == "string":
            return dict(_OPTIONAL_STRING)
        branches = element.get("anyOf", [element])
        return {"anyOf": [*branches, {"type": "null"}]}  # type: ignore[misc]
    return element


def _review_item_schema(declaration: Declaration, doc_type: DocumentType) -> dict[str, object]:
    properties: dict[str, object] = {
        "kind": {"enum": [kind.id for kind in declaration.item_kinds]},
        "rating": {"enum": [rating.id for rating in declaration.ratings]},
        "section": {"enum": [section.id for section in doc_type.sections]},
        "item": dict(_OPTIONAL_STRING),
        "note": dict(_STRING),
        **_parent_item(doc_type),
    }
    if declaration.finding_classes:
        # Strict mode requires every property, so "optional" is a nullable enum.
        properties["class"] = {
            "anyOf": [{"enum": list(declaration.finding_classes)}, {"type": "null"}]
        }
    return _object(properties)


__all__ = ["builder_schema", "output_schema", "review_schema", "revise_schema"]
