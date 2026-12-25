"""Version 31 of the declaration (MERIDIAN-256): each document type says what it owns."""

from meridian.application.docmodel import (
    format_instructions,
    load_declaration,
    review_criteria_part,
)

OWNS = {
    "prd": (
        (
            "promises to the user, limits that the user meets, rights (who may do what), "
            "and whether something is a must, a wish or not needed"
        ),
        "the writer of the FRD",
    ),
    "frd": (
        "the behaviour in each case that the user can see, and how it is verified",
        "the writer of the TDD",
    ),
    "tdd": (
        "the approach, the components, the contracts between them, and what each one owns",
        "the writer of each low-level TDD",
    ),
    "low-level-tdd": (
        "the inside of one component: its steps, data, errors and its own scenarios",
        "the writer of the plan, then a coding agent",
    ),
    "plan": ("the cut of the work into work orders, and their order", "a coding agent"),
    "integration-plan": ("the system tests across components", "a coding agent"),
}


def test_v31_is_the_default() -> None:
    assert load_declaration().version == 31


def test_each_type_says_what_it_owns() -> None:
    declared = {t.id: (t.owns, t.next_writer) for t in load_declaration(31).document_types}
    assert declared == OWNS
    assert {(t.owns, t.next_writer) for t in load_declaration(30).document_types} == {(None, None)}


def test_v31_changes_nothing_else() -> None:
    old = load_declaration(30).model_dump()
    new = load_declaration(31).model_dump()
    for declaration in (old, new):
        del declaration["version"]
        for doc_type in declaration["document_types"]:
            del doc_type["owns"], doc_type["next_writer"]
    assert old == new


def test_no_prompt_reads_the_two_keys() -> None:
    old, new = load_declaration(30), load_declaration(31)
    for type_id in OWNS:
        assert format_instructions(old, type_id) == format_instructions(new, type_id)
        assert review_criteria_part(old, type_id) == review_criteria_part(new, type_id)
