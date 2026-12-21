"""The one rule for a new domain name."""

from meridian.application.domains.model import name_problem, registered_as


def test_a_good_free_name_has_no_problem():
    assert name_problem("security", ["architecture"]) is None


def test_a_bad_name_is_bad():
    for name in ("", "Security", "1a", "a_b", "a" * 41):
        assert name_problem(name, []) == "bad"


def test_a_registered_name_is_taken_in_any_letter_case():
    assert name_problem("security", ["Security"]) == "taken"
    assert name_problem("security", ["security"]) == "taken"


def test_bad_wins_over_taken():
    assert name_problem("Security", ["security"]) == "bad"


def test_registered_as_gives_the_registered_spelling():
    assert registered_as("security", ["Architecture", "Security"]) == "Security"
    assert registered_as("security", ["architecture"]) is None
