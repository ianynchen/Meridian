from meridian.application.assistants.prompts import REVIEW_SYSTEM, options_note


def test_options_asks_two_or_three():
    t = options_note()
    assert "2 or 3 approaches" in t and "3 to 5" not in t
    assert "`reuses`" in t
    assert "Stakes if we pick wrong" in t and "what it gives up" in t


def test_review_system_has_the_decide_first_rules():
    t = REVIEW_SYSTEM
    assert "on the decision, not as a patch to the text that depends on it" in t
    assert "left to the low-level TDD" in t
    assert "the fix did not land" in t
    assert "`not_built`" in t
