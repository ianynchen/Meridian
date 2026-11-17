"""Version 6 of the declaration: the FRD as one document of features (DEC-0021)."""

from importlib import resources
from typing import Any

import pytest
from pydantic import ValidationError

from meridian.application.docmodel import (
    DeclarationError,
    check_document,
    format_instructions,
    load_declaration,
    output_schema,
    parse_declaration,
)
from meridian.application.docmodel.template import empty_content
from meridian.domain.docmodel import Field, Item

D = load_declaration()


def _fields(section_id: str) -> dict[str, Field]:
    item = D.document_type("frd").section(section_id).item
    assert item is not None
    return {f.name: f for f in item.fields}


def test_v6_is_the_default_and_the_frd_comes_from_extraction() -> None:
    assert D.version == 6
    assert D.document_type("frd").created_from == "extraction"


def test_the_frd_sections_are_in_order() -> None:
    assert [s.id for s in D.document_type("frd").sections] == [
        "features",
        "parent-prd-link",
        "user-stories",
        "functional-requirements",
        "acceptance-criteria",
        "feature-nfrs",
        "dependencies",
        "out-of-scope",
        "open-questions",
    ]


def test_features_claim_goals_and_cite_prd_blocks() -> None:
    fields = _fields("features")
    assert fields["goals"].covers and fields["goals"].to == "prd.goals"
    assert fields["derived_from"].type == "block"


def test_feature_nfrs_are_numbered_under_what_they_tighten() -> None:
    item = D.document_type("frd").section("feature-nfrs").item
    assert item is not None and item.id_pattern == "NFR-{prefix}-NNN.N"
    assert _fields("feature-nfrs")["tightens"].stem


def test_the_output_schema_lists_derived_from_as_strings() -> None:
    schema: Any = output_schema(D, "frd")
    item = schema["properties"]["structured"]["properties"]["features"]["items"]
    assert item["properties"]["derived_from"] == {"type": "array", "items": {"type": "string"}}


def test_the_instructions_describe_a_block_field() -> None:
    assert "the block id of a passage in the parent" in format_instructions(D, "frd")


def test_an_empty_frd_still_checks() -> None:
    codes = {f.code for f in check_document(D, empty_content(D, "frd", "ACME"))}
    assert "section-missing" in codes


def _field(**kw: Any) -> dict[str, Any]:
    return {"name": "f", "required": True, **kw}


def test_stem_on_a_many_ref_is_an_error() -> None:
    with pytest.raises(ValidationError, match="'stem' needs a single ref"):
        Field.model_validate(_field(type="ref", to="x", many=True, stem=True))


def test_stem_on_a_non_ref_is_an_error() -> None:
    with pytest.raises(ValidationError, match="only for refs"):
        Field.model_validate(_field(type="text", stem=True))


def test_two_stems_in_one_item_are_an_error() -> None:
    fields = tuple(_field(name=n, type="ref", to="x", stem=True) for n in ("a", "b"))
    with pytest.raises(ValidationError, match="at most one"):
        Item.model_validate({"id_pattern": "X-NNN.N", "fields": fields})


def test_stem_on_an_undotted_pattern_is_an_error() -> None:
    fields = (_field(type="ref", to="x", stem=True),)
    with pytest.raises(ValidationError, match="ends in '.N'"):
        Item.model_validate({"id_pattern": "X-NNN", "fields": fields})


def test_a_block_whose_target_is_not_the_parent_is_an_error() -> None:
    text = (resources.files("meridian.domain.docmodel") / "v6.yaml").read_text()
    with pytest.raises(DeclarationError, match="is not the parent of 'frd'"):
        parse_declaration(text.replace("type: block, to: prd", "type: block, to: frd"))


def test_a_feature_ref_in_a_dotted_item_is_not_a_stem_mismatch() -> None:
    content = empty_content(D, "frd", "AB").model_copy(
        update={
            "structured": {
                "features": [{"id": "FEAT-AB-01", "name": "n", "summary": "s",
                              "goals": ["GOAL-AB-001"], "derived_from": ["b1"]}],
                "feature-nfrs": [{"id": "NFR-AB-001.1", "statement": "s", "target": "t",
                                  "feature": "FEAT-AB-01"}],
            }
        }
    )  # fmt: skip
    assert "ref-stem-mismatch" not in {f.code for f in check_document(D, content)}
