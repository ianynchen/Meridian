import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
from drive_eval import decided, numbered


def test_each_open_item_gets_the_owners_decision_by_number() -> None:
    open_items = [{"id": "a"}, {"id": "b"}]
    decisions = [
        {"n": 2, "action": "reject", "text": "Not a real problem."},
        {"n": 1, "action": "answer", "text": "Band 5 only."},
    ]
    assert decided(open_items, decisions) == [
        ({"id": "a"}, "answer", "Band 5 only."),
        ({"id": "b"}, "reject", "Not a real problem."),
    ]


def test_an_item_with_no_decision_is_an_error() -> None:
    with pytest.raises(KeyError):
        decided([{"id": "a"}, {"id": "b"}], [{"n": 1, "action": "answer", "text": "Yes."}])


def test_an_unknown_action_or_a_blank_text_is_an_error() -> None:
    with pytest.raises(ValueError):
        decided([{"id": "a"}], [{"n": 1, "action": "defer", "text": "Later."}])
    with pytest.raises(ValueError):
        decided([{"id": "a"}], [{"n": 1, "action": "reject", "text": " "}])


def test_a_repeated_n_is_an_error() -> None:
    with pytest.raises(ValueError, match="repeated n"):
        decided(
            [{"id": "a"}],
            [
                {"n": 1, "action": "answer", "text": "Yes."},
                {"n": 1, "action": "reject", "text": "No."},
            ],
        )


def test_numbered_gives_the_entries_in_order_and_refuses_a_missing_or_repeated_n() -> None:
    a, b = {"n": 1, "relevant": True}, {"n": 2, "relevant": False}
    assert numbered([b, a], 2) == [a, b]
    with pytest.raises(KeyError):
        numbered([a], 2)
    with pytest.raises(ValueError, match="repeated n"):
        numbered([a, a, b], 2)
