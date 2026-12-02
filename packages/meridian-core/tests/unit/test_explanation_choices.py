"""The choices of an explanation (the page shows them as buttons): what the explain
session offers, cleaned by code."""

from meridian.application.assistants.passes import _explanation
from meridian.application.docmodel import load_declaration

RULES = load_declaration().normalization
ENTRY = {"background": "B.", "plain": "P.", "says": [], "absent": None, "effect": "E."}


def choices(**given: object) -> object:
    explanation, _ = _explanation({**ENTRY, **given}, [], lambda _id, _quote: False, RULES)
    return explanation.get("choices")


def test_the_choices_are_kept_in_order_without_empty_ones() -> None:
    assert choices(choices=[" A: 3 days ", "", "B: 7 days", "A: 3 days"]) == [
        "A: 3 days", "B: 7 days",
    ]  # fmt: skip


def test_no_answer_is_no_choice() -> None:
    # also an explanation of an older session, which has no such keys
    for given in ({}, {"choices": []}, {"choices": ["", "  "]}):
        assert choices(**given) is None


# Intent (owner, 2026-12-01): the page adds "Other:" with a text box itself, so a choice
# that only means "another answer" must not show. The two lists are the real choices of
# two questions of the plan trial.
def test_a_choice_that_means_another_answer_is_dropped() -> None:
    call = "Send the extension in lower case with its leading dot, for example `.pdf`."
    assert choices(
        choices=[call, "Use another form: the owner gives the exact extension and format values."]
    ) == [call]
    assert choices(
        choices=[
            'Use `{"entries": [...]}`. The key `warning_line` is always present.',
            "Leave the key `warning_line` out of the report when the format has no line.",
            "Use another shape: the owner gives the fields of each entry.",
            "Other",
            "Something else: say what.",
            "None of these.",
        ]
    ) == [
        'Use `{"entries": [...]}`. The key `warning_line` is always present.',
        "Leave the key `warning_line` out of the report when the format has no line.",
    ]


def test_a_real_answer_that_starts_like_one_is_kept() -> None:
    real = ["Use another thread for the join.", "Use the same thread for the join."]
    assert choices(choices=real) == real


def test_one_real_answer_is_a_choice_because_the_page_adds_other() -> None:
    # an item with one proposed call: the owner takes it, or writes another answer
    assert choices(choices=["Keep the proposed call."]) == ["Keep the proposed call."]
