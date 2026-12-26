"""The control cases of the self-improving prompts (MERIDIAN-259): they ship with the package."""

import json
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest

from meridian.application.docmodel import load_declaration
from meridian.application.improvement.cases import (
    ReviewCase,
    SavedDocument,
    chosen_cases,
    control_cases,
)
from meridian.domain.authoring import StoredContent


def case(name: str) -> ReviewCase:
    return next(c for c in control_cases() if c.name == name)


@pytest.mark.parametrize(
    ("name", "types", "defects", "use"),
    [
        ("import-prd", ["prd"], ["P1", "P2", "P3", "P4"], "learn"),
        ("import-frd", ["prd", "frd"], ["D2", "D3", "D4", "D5", "D6", "D7"], "learn"),
        (
            "import-tdd",
            ["prd", "frd", "tdd"],
            ["T1", "T2", "T3", "T4", "T5", "T6"],
            "learn",
        ),
        ("order-tracker", ["prd"], ["D1", "D2", "D3", "D4", "D5"], "check"),
        ("shift-swap-prd", ["prd"], [], "check"),
        ("shift-swap-frd", ["prd", "frd"], [], "check"),
        ("shift-swap-tdd", ["prd", "frd", "tdd"], [], "check"),
    ],
)
def test_the_control_cases_hold_what_their_defects_say(
    name: str, types: list[str], defects: list[str], use: str
):
    found = case(name)
    assert [d.doc_type for d in found.documents] == types
    assert (list(found.defects), found.use) == (defects, use)


def test_there_is_no_other_control_case():
    assert len(control_cases()) == 7


def test_the_shift_swap_tdd_has_the_parents_of_the_shift_swap_frd():
    assert case("shift-swap-tdd").documents[:2] == case("shift-swap-frd").documents


def test_the_planted_defects_are_in_the_documents():
    def stored(name: str) -> str:
        return str(case(name).documents[-1].content)

    assert "GOAL-PRI-005" in stored("import-prd") and "NFR-PRI-005" in stored("import-prd")
    assert "Meridian accepts the file and starts the import" in stored("import-frd")
    assert "Fast enough." in stored("order-tracker")


def test_the_security_gap_is_planted():
    tdd = json.dumps(dict(case("import-tdd").documents[-1].content))
    assert "DD-PRI-39" not in tdd and "enclosed as data" not in tdd
    # nor does a flow or a release test say so for the later runs
    assert "list as data" not in tdd
    assert "upload text is data" not in tdd
    assert "NFR-PRI-003 and NFR-PRI-004 tests" not in tdd
    assert "instruction and recipient tests on each backend" not in tdd


def test_the_script_refuses_an_unknown_case_name():
    script = Path(__file__).parents[2] / "evals" / "make_control_cases.py"
    done = subprocess.run(
        [sys.executable, str(script), "import-tdd", "nope"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert "unknown case: nope" in done.stderr and "order-tracker" in done.stderr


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


def real(doc_type: str, title: str, use: Literal["learn", "check"] = "check") -> ReviewCase:
    name = f"real-{doc_type}" if use == "check" else f"real-learning-{doc_type}"
    return ReviewCase(name, (SavedDocument(doc_type, title, "ACME", None, None, {}),), {}, use)


def test_with_no_real_document_all_control_cases_are_used():
    assert chosen_cases(control_cases(), ()) == control_cases()


def test_a_real_frd_takes_the_place_of_the_shift_swap_frd():
    names = [c.name for c in chosen_cases(control_cases(), [real("frd", "Loans")])]
    assert sorted(names) == [
        "import-frd", "import-prd", "import-tdd", "order-tracker", "real-frd", "shift-swap-prd",
        "shift-swap-tdd",
    ]  # fmt: skip


def test_the_newest_real_document_of_a_type_is_used():
    new, old, other = real("prd", "New"), real("prd", "Old"), real("tdd", "Other")
    found = chosen_cases(control_cases(), [new, old, other])
    assert [c for c in found if c.name.startswith("real-")] == [new, other]


def test_one_real_document_at_most_is_added_to_the_learning():
    new, old = real("frd", "New", "learn"), real("prd", "Old", "learn")
    assert chosen_cases(control_cases(), [new, old]) == (*control_cases(), new)


def test_a_real_family_of_a_control_document_is_not_used():
    """An installation can have the trial documents: their text would be in the check and in the
    learning."""
    top = case("import-tdd").documents[0]
    frd = SavedDocument("frd", "Mine", top.prefix, None, None, {})
    same = ReviewCase("real-frd", (top, frd), {}, "check")
    learning = ReviewCase("real-learning-frd", (top, frd), {}, "learn")
    assert chosen_cases(control_cases(), [same, learning]) == control_cases()
    # the title or the prefix alone is no copy
    for other in (replace(top, title="Other"), replace(top, prefix="OTHER")):
        mine = ReviewCase("real-frd", (other, frd), {}, "check")
        assert mine in chosen_cases(control_cases(), [mine])
