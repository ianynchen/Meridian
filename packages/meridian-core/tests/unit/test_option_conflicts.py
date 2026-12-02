"""Each option of a design question names its conflicts (docs/components/research.md §17)."""

from meridian.application.assistants.revise import options_without_conflicts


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
