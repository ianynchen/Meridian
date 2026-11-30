"""The consistency pass's output is one text field of labelled records (BLOCK, TEXT, WHY) or
NONE, parsed and checked by code as the decisions output is (consistency-pass §4.2)."""

from docmodel_fixtures import _stored

from meridian.application.assistants.consistency import Stale, _block_labels, _stale_records
from meridian.application.assistants.prompts import consistency_fix_note
from meridian.application.docmodel import load_declaration
from meridian.domain.docmodel import DocFinding

LABELS = {"CD-ACME3-01": "b1", "internal-structure: Assembler": "b2", "IS-ACME3-04": "b3"}
CHANGED = {"b1"}


def _finding(message: str) -> DocFinding:
    return DocFinding(
        code="consistency-format", section=None, item=None, field=None, message=message
    )


def test_none_means_no_stale_block() -> None:
    assert _stale_records("NONE", LABELS, CHANGED) == ([], [])
    assert _stale_records("**NONE**", LABELS, CHANGED) == ([], [])


def test_records_parse_to_stale_blocks() -> None:
    text = """Here are the stale blocks.

BLOCK: internal-structure: Assembler
TEXT: assemble(parts)
WHY: CD-ACME3-01 added fmt

**Block:** IS-ACME3-04
**Text:** the call has one argument
and returns a list
**Why:** CD-ACME3-01 added a second argument
"""
    assert _stale_records(text, LABELS, CHANGED) == (
        [
            Stale(
                "b2", "internal-structure: Assembler", "assemble(parts)", "CD-ACME3-01 added fmt"
            ),
            Stale(
                "b3",
                "IS-ACME3-04",
                "the call has one argument\nand returns a list",
                "CD-ACME3-01 added a second argument",
            ),
        ],
        [],
    )


def test_an_unknown_label_is_a_finding() -> None:
    stale, findings = _stale_records("BLOCK: Splitter\nTEXT: t\nWHY: w", LABELS, CHANGED)
    assert stale == []
    assert findings == [_finding("Splitter is not a block label of the list")]


def test_a_changed_block_is_a_finding() -> None:
    stale, findings = _stale_records("BLOCK: CD-ACME3-01\nTEXT: t\nWHY: w", LABELS, CHANGED)
    assert stale == []
    assert findings == [
        _finding("CD-ACME3-01 is a block that the changes changed; name only other blocks")
    ]


def test_a_record_without_why_is_a_finding() -> None:
    stale, findings = _stale_records("BLOCK: IS-ACME3-04\nTEXT: t", LABELS, CHANGED)
    assert stale == []
    assert findings == [_finding("IS-ACME3-04 has no WHY")]


def test_the_same_block_twice_is_one_stale_block() -> None:
    text = (
        "BLOCK: internal-structure: Assembler\nTEXT: t1\nWHY: w1\n\n"
        "BLOCK: internal-structure: Assembler\nTEXT: t2\nWHY: w2\n"
    )
    assert _stale_records(text, LABELS, CHANGED) == (
        [Stale("b2", "internal-structure: Assembler", "t1\nt2", "w1\nw2")],
        [],
    )


def test_no_record_and_no_none_is_a_finding() -> None:
    assert _stale_records("All good.", LABELS, CHANGED) == (
        [],
        [_finding("the output has no BLOCK: line and no NONE")],
    )


def test_block_labels_name_each_block_once() -> None:
    stored = _stored(
        "low-level-tdd",
        "ACME3",
        {
            "internal-structure": [
                {"module": "Assembler", "responsibility": "r", "name": "a"},
                {"module": "Assembler", "responsibility": "r2", "name": "a2"},
                {"module": "x" * 80, "responsibility": "r", "name": "long"},
            ],
            "contract-details": [{"id": "CD-ACME3-01", "contract": "CON-X-01", "detail": "d"}],
        },
    )
    ids = {"CD-ACME3-01": "blk-CD-ACME3-01", "CON-X-01": "blk-elsewhere"}
    assert _block_labels(load_declaration(), stored, ids) == {
        "internal-structure: Assembler": "blk-a",
        "internal-structure: Assembler (2)": "blk-a2",
        "internal-structure: " + "x" * 60: "blk-long",
        "CD-ACME3-01": "blk-CD-ACME3-01",
    }


def test_block_labels_number_narrative_paragraphs() -> None:
    declaration = load_declaration()
    section = next(s.id for s in declaration.document_type("prd").sections if s.part == "narrative")
    stored = _stored("prd", "ACME", {}, {section: [("n1", "one"), ("n2", "two")]})
    assert _block_labels(declaration, stored, {}) == {
        f"{section} paragraph 1": "n1",
        f"{section} paragraph 2": "n2",
    }


def test_the_fix_note_lists_the_records() -> None:
    note = consistency_fix_note("BLOCK: IS-ACME3-04\nTEXT: t\nWHY: w")
    assert note.startswith(
        "These blocks no longer agree with the latest accepted changes. Make each agree."
        " Change only these blocks."
    )
    assert note.endswith("BLOCK: IS-ACME3-04\nTEXT: t\nWHY: w")


def test_prose_after_the_last_record_is_not_part_of_why() -> None:
    text = "BLOCK: IS-ACME3-04\nTEXT: t\nWHY: w\n\nNote: these are all.\nI checked the rest.\n"
    assert _stale_records(text, LABELS, CHANGED) == ([Stale("b3", "IS-ACME3-04", "t", "w")], [])


def test_a_fenced_text_keeps_all_its_lines() -> None:
    text = "BLOCK: IS-ACME3-04\nTEXT:\n```\ndef f(a)\nreturn a\n```\nWHY: w"
    assert _stale_records(text, LABELS, CHANGED) == (
        [Stale("b3", "IS-ACME3-04", "def f(a)\nreturn a", "w")],
        [],
    )


def test_a_label_with_backticks_resolves_when_copied_exactly() -> None:
    labels = {"internal-structure: `Assembler`": "b4"}
    text = "BLOCK: internal-structure: `Assembler`\nTEXT: t\nWHY: w"
    assert _stale_records(text, labels, CHANGED) == (
        [Stale("b4", "internal-structure: `Assembler`", "t", "w")],
        [],
    )
