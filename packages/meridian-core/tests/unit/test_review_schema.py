"""The review output's schema (journey §3, §4): new items of the classed kind, replies,
answered items and judgements, inside the vendor-strict subset (R4)."""

import pytest

from meridian.application.docmodel import load_declaration, review_schema

V = load_declaration()


def test_the_review_schema_accepts_a_review_and_refuses_another_kind() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    finding = {"kind": "finding", "rating": "blocking", "section": "goals", "item": None,
               "note": "No goal is measurable.", "class": "missing"}  # fmt: skip
    output = {
        "new_items": [finding],
        "replies": [{"item": "t1", "body": "See the goals."}],
        "answered": [{"item": "t2", "quote": "0 per week"}],
        "judgements": [{"item": "t3", "verdict": "reopen", "evidence": "No measure."}],
    }
    validator = jsonschema.Draft202012Validator(review_schema(V, "prd"))
    validator.validate(output)
    assert not validator.is_valid({**output, "new_items": [{**finding, "kind": "question"}]})
    assert not validator.is_valid({**output, "new_items": [{**finding, "class": None}]})


def test_the_review_schema_requires_every_property() -> None:  # R4: strict-mode invariant
    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "properties" in node:
                assert sorted(node["required"]) == sorted(node["properties"]), node
                assert node["additionalProperties"] is False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for type_id in ("prd", "frd"):
        walk(review_schema(V, type_id))
