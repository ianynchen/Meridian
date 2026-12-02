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


def test_one_answer_or_none_is_no_choice() -> None:
    # also an explanation of an older session, which has no such keys
    for given in ({}, {"choices": []}, {"choices": ["Only one", "Only one"]}):
        assert choices(**given) is None
