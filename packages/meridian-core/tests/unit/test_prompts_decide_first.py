from meridian.application.assistants.prompts import REVIEW_SYSTEM, design_note, options_note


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


def test_design_prompt_is_a_round():
    t = design_note()
    for words in (
        "one round",
        "Close",
        "the frontier",
        "The agent's calls",
        "left to the low-level TDD",
        "`not_built`",
    ):
        assert words in t, words


def test_design_prompt_keeps_a_question_reply_open():
    t = design_note()
    assert "When the owner asked a question" in t
    assert "leave the question open" in t


def test_design_prompt_orders_the_levels():
    t = " ".join(design_note().split())
    levels = [
        "the component cut",
        "the contracts between components",
        "the decisions that two components could make incompatibly",
        "how each NFR is allocated, and the rollout",
    ]
    positions = [t.find(level) for level in levels]
    assert -1 not in positions and positions == sorted(positions), positions


def test_design_prompt_checks_what_reused_components_keep():
    assert "what it stores, logs or sends" in " ".join(design_note().split())
