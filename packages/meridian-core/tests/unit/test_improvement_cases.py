"""The control cases of the self-improving prompts (MERIDIAN-259): they ship with the package."""

import json
import re

import pytest

from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import ReviewCase, control_cases
from meridian.domain.authoring import StoredContent


def case(name: str) -> ReviewCase:
    return next(c for c in control_cases() if c.name == name)


@pytest.mark.parametrize(
    ("name", "types", "defects", "use"),
    [
        ("import-prd", ["prd"], ["P1", "P2", "P3", "P4"], "learn"),
        ("import-frd", ["prd", "frd"], ["D2", "D3", "D4", "D5", "D6", "D7"], "learn"),
        ("order-tracker", ["prd"], ["D1", "D2", "D3", "D4", "D5"], "check"),
        ("shift-swap-prd", ["prd"], [], "check"),
        ("shift-swap-frd", ["prd", "frd"], [], "check"),
    ],
)
def test_the_control_cases_hold_what_their_defects_say(
    name: str, types: list[str], defects: list[str], use: str
):
    found = case(name)
    assert [d.doc_type for d in found.documents] == types
    assert (list(found.defects), found.use) == (defects, use)


def test_there_is_no_other_control_case():
    assert len(control_cases()) == 5


def test_the_planted_defects_are_in_the_documents():
    def stored(name: str) -> str:
        return str(case(name).documents[-1].content)

    assert "GOAL-PRI-005" in stored("import-prd") and "NFR-PRI-005" in stored("import-prd")
    assert "Meridian accepts the file and starts the import" in stored("import-frd")
    assert "Fast enough." in stored("order-tracker")


def test_the_parent_of_the_frd_has_no_planted_defect():
    assert "GOAL-PRI-005" not in str(case("import-frd").documents[0].content)


def test_each_document_is_stored_content_of_a_declared_type():
    for document in (d for c in control_cases() for d in c.documents):
        content = StoredContent.model_validate(document.content)
        assert content.document_type == document.doc_type
        assert content.prefix == document.prefix
        load_declaration().document_type(document.doc_type)


#: `AC-PRI-008.2`, and the label `G1` of an item that has no id yet.
ITEM_ID = re.compile(r"\b(?:[A-Z]+-[A-Z]+-\d+(?:\.\d+)?|[A-Z]{1,2}\d+)\b")


@pytest.mark.parametrize("found", [c for c in control_cases() if c.defects], ids=lambda c: c.name)
def test_each_id_in_the_text_of_a_defect_is_an_id_in_the_documents(found: ReviewCase):
    documents = json.dumps([dict(d.content) for d in found.documents])
    ids = set(re.findall(r'"id": "([^"]+)"', documents))
    named = {i for text in found.defects.values() for i in ITEM_ID.findall(text)}
    assert named and named <= ids
