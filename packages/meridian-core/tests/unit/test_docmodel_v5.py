"""Version 5 of the declaration: the `finding` kind and its classes (FR-2.2)."""

from typing import Any

import pytest

from meridian.application.docmodel import check_document, load_declaration, output_schema
from meridian.application.docmodel.template import empty_content
from meridian.domain.docmodel import Declaration, DocumentContent, ReviewItem

D = load_declaration()


def doc(**item: object) -> DocumentContent:
    base = {"kind": "finding", "rating": "major", "section": "goals", "note": "n"}
    empty = empty_content(D, "prd", "ACME")
    return empty.model_copy(update={"review_items": (ReviewItem.model_validate({**base, **item}),)})


def codes(content: DocumentContent) -> list[str]:
    return [f.code for f in check_document(D, content) if f.code.startswith("review-")]


def test_v5_is_the_default_and_declares_finding_classes() -> None:
    assert D.version == 5
    assert D.finding_classes == ("ambiguous", "conflict", "missing")
    assert "finding" in {k.id for k in D.item_kinds}


def test_a_finding_with_a_declared_class_passes() -> None:
    assert codes(doc(**{"class": "conflict"})) == []


@pytest.mark.parametrize("cls", [None, "typo"])
def test_a_finding_without_a_declared_class_is_invalid(cls: str | None) -> None:
    assert codes(doc(**{"class": cls})) == ["review-class-invalid"]


def test_another_kind_must_not_carry_a_class() -> None:
    assert codes(doc(kind="question", **{"class": "conflict"})) == ["review-class-invalid"]


def _items(declaration: Declaration) -> dict[str, Any]:
    schema: dict[str, Any] = output_schema(declaration, "prd")
    return schema["properties"]["review_items"]["items"]  # type: ignore[no-any-return]


def test_the_output_schema_allows_a_nullable_class_enum() -> None:
    items = _items(D)
    assert items["properties"]["class"]["anyOf"][0] == {
        "enum": ["ambiguous", "conflict", "missing"]
    }
    assert "class" in items["required"]
    assert "class" not in _items(load_declaration(4))["properties"]
