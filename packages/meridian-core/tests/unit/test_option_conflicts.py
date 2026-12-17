"""Each option of a design question names its conflicts (docs/components/research.md §17)."""

from meridian.application.assistants.actions.content import option_texts
from meridian.application.assistants.actions.rounds import options_without_conflicts
from meridian.application.assistants.revise import chosen_options, conflicts_text


def test_an_option_with_no_conflicts_line_is_named() -> None:
    text = (
        "Q4. Where the row lives.\n"
        "- A. Empty document_id. Pros: one table. Cons: a migration.\n"
        "  Conflicts: none found.\n"
        "- **B. Hidden PRD first.** Pros: no migration. Cons: no PRD delete today.\n"
        "Recommendation: A. Conflicts: none found."  # the recommendation is not option B
    )
    assert options_without_conflicts(text) == ["B"]


def test_a_question_with_fewer_than_two_options_has_no_option_rule() -> None:
    assert options_without_conflicts("Which markets does the tracker serve?") == []
    assert options_without_conflicts("- A. The only way.") == []


def test_options_that_each_name_their_conflicts_pass() -> None:
    text = (
        "> - **A. In the text.** Pros: x. Cons: y. Conflicts: none found.\n"
        "> - **B. In a field.** Pros: x. Cons: y. Conflicts: REQ-CAT-004.\n"
    )
    assert options_without_conflicts(text) == []
    # the same options, quoted: B names nothing
    assert options_without_conflicts(text.replace(" Conflicts: REQ-CAT-004.", "")) == ["B"]


def test_a_bold_letter_with_the_text_outside_the_bold_is_an_option() -> None:
    text = "- **A.** In the text. Conflicts: none found.\n- **B.** In a field.\n"
    assert options_without_conflicts(text) == ["B"]


_Q = (
    "Q4. Where the row lives.\n"
    "- **A. In the run table.** Pros: one table. Cons: a migration. Conflicts: none found.\n"
    "- **B. In a new table.** Pros: no migration. Cons: two tables."
    " Conflicts: REQ-ACME-001 (the table needs a document).\n"
    "Recommendation: A."
)


def test_the_reply_names_the_chosen_option() -> None:
    for reply in (
        "B: only the lists",
        "B",
        "b) the lists",
        (
            "In a new table. Pros: no migration. Cons: two tables."
            " Conflicts: REQ-ACME-001 (the table needs a document)."
        ),
    ):
        assert chosen_options(_Q, reply) == ["B"], reply
    assert chosen_options(_Q, "A\nB") == ["A", "B"]
    assert chosen_options(_Q, "Both look wrong to me.") == []
    assert chosen_options("Which market?", "B") == []


def test_the_conflicts_text_of_an_option() -> None:
    options = option_texts(_Q)
    assert conflicts_text(options["B"]) == "REQ-ACME-001 (the table needs a document)."
    assert conflicts_text("A. Old question. Pros: x. Cons: y.") is None


_MULTI = (
    "- **A. In the run table.** Pros: one table.\n"
    "  Conflicts: none found.\n"
    "- **B. In a new table.** Pros: no migration.\n"
    "  Conflicts: REQ-ACME-001 (the table needs a document).\n"
    "Recommendation: A."
)


def test_a_portal_reply_for_multi_line_options() -> None:
    assert chosen_options(_MULTI, "B: keep the row in the run table") == ["B"]
    assert chosen_options(_MULTI, "A: one table\nB: a new table") == ["A", "B"]
    # fallback: the option's first line, or its whole text, as the reply
    assert chosen_options(_MULTI, "In a new table. Pros: no migration.") == ["B"]
    whole = " ".join(option_texts(_MULTI)["B"].split())
    assert chosen_options(_MULTI, whole) == ["B"]
