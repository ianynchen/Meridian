"""`output_schema` over the synthetic declaration, and its vendor-subset limits (R4)."""

import json

import pytest
from docmodel_fixtures import SYNTHETIC

from meridian.application.docmodel import output_schema, parse_declaration
from meridian.domain.docmodel import UnknownDocumentType

D = parse_declaration(SYNTHETIC)


def test_schema_shape_for_the_synthetic_type() -> None:
    s = output_schema(D, "saga")
    assert s["required"] == ["narrative", "structured", "review_items"]
    assert s["additionalProperties"] is False
    narrative = s["properties"]["narrative"]  # type: ignore[index]
    assert narrative["properties"]["preface"] == {"type": "array", "items": {"type": "string"}}
    structured = s["properties"]["structured"]  # type: ignore[index]
    heroes = structured["properties"]["heroes"]
    assert heroes["items"]["required"] == ["label", "name", "epithets"]
    assert heroes["items"]["properties"]["label"] == {"type": "string"}
    assert heroes["items"]["properties"]["epithets"] == {
        "type": ["array", "null"],
        "items": {"type": "string"},
    }
    deeds = structured["properties"]["deeds"]["items"]
    proof = deeds["properties"]["proof"]
    assert [branch["properties"]["shape"] for branch in proof["anyOf"]] == [
        {"const": "ritual"},
        {"const": "tally"},
    ]
    assert proof["anyOf"][0]["required"] == ["shape", "omen", "rite"]
    riddles = structured["properties"]["riddles"]["items"]
    assert riddles["properties"]["weight"] == {"enum": ["HEAVY", "LIGHT"]}


def test_review_items_are_in_the_schema() -> None:  # R2
    items = output_schema(D, "saga")["properties"]["review_items"]["items"]  # type: ignore[index]
    assert items["properties"]["kind"] == {"enum": ["hunch"]}
    assert items["properties"]["rating"] == {"enum": ["halt", "nod", "note"]}
    assert items["properties"]["item"] == {"type": ["string", "null"]}
    assert items["required"] == ["kind", "rating", "section", "item", "note"]


def test_system_sections_are_not_in_the_schema() -> None:  # R6
    s = output_schema(D, "ballad")
    structured = s["properties"]["structured"]  # type: ignore[index]
    assert "origin" not in structured["properties"]
    assert "verses" in structured["properties"]
    # the agent may still anchor a review item to a system section:
    review = s["properties"]["review_items"]["items"]  # type: ignore[index]
    assert review["properties"]["section"] == {"enum": ["origin", "verses"]}


def test_an_empty_part_is_omitted() -> None:  # review fix 10
    s = output_schema(D, "ballad")  # ballad has no narrative sections
    assert "narrative" not in s["properties"]  # type: ignore[operator]
    assert s["required"] == ["structured", "review_items"]


def test_an_optional_shape_field_is_nullable() -> None:  # review fix 9
    relaxed = parse_declaration(
        SYNTHETIC.replace(
            "- {name: proof, type: shape, required: true}",
            "- {name: proof, type: shape, required: false}",
        )
    )
    deeds = output_schema(relaxed, "saga")["properties"]["structured"]["properties"]["deeds"]  # type: ignore[index]
    proof = deeds["items"]["properties"]["proof"]
    assert {"type": "null"} in proof["anyOf"]
    assert proof["anyOf"][0]["properties"]["shape"] == {"const": "ritual"}


def test_schema_stays_inside_the_vendor_subset() -> None:  # Review Focus 6
    forbidden = {"oneOf", "pattern", "minLength", "minItems", "maxItems"}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            assert not (forbidden & node.keys()), node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for type_id in ("saga", "ballad"):
        walk(output_schema(D, type_id))


def test_every_object_requires_all_its_properties() -> None:  # R4: strict-mode invariant
    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "properties" in node:
                assert sorted(node["required"]) == sorted(node["properties"]), node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(output_schema(D, "saga"))
    walk(output_schema(D, "ballad"))


def test_schema_is_json_serialisable_and_stable() -> None:
    once = json.dumps(output_schema(D, "saga"), sort_keys=True)
    again = json.dumps(output_schema(D, "saga"), sort_keys=True)
    assert once == again


def test_unknown_type_raises() -> None:
    with pytest.raises(UnknownDocumentType):
        output_schema(D, "epic")


def test_schema_of_a_records_field() -> None:  # R2
    from docmodel_fixtures import RECORDS

    s = output_schema(parse_declaration(RECORDS), "saga")
    oath = s["properties"]["structured"]["properties"]["oaths"]["items"]  # type: ignore[index]
    assert oath["properties"]["terms"] == {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "name": {"type": "string"},
                "price": {"type": "string"},
                "witnesses": {"type": ["array", "null"], "items": {"type": "string"}},
                "seal": {"anyOf": [{"enum": ["WAX", "BLOOD"]}, {"type": "null"}]},
            },
            "required": ["name", "price", "witnesses", "seal"],
        },
    }
