"""The prompts and the output form of the session that finds surprising examples
(MERIDIAN-295): the four conditions, the good example, and the cases that must not be given."""

from meridian.application.assistants.prompts import (
    examples_prompt,
    examples_repair_prompt,
    examples_system,
)
from meridian.application.docmodel import examples_schema


def system() -> str:
    return " ".join(examples_system().split())


def test_an_example_has_seven_texts_and_no_other_field() -> None:
    schema = examples_schema()
    assert schema["required"] == ["examples"]
    entry = schema["properties"]["examples"]["items"]  # type: ignore[index]
    fields = ["requirement", "quote", "given", "when", "then", "why", "proposal"]
    assert entry["required"] == fields and entry["additionalProperties"] is False
    assert entry["properties"] == {name: {"type": "string"} for name in fields}


def test_the_agent_follows_the_text_with_values_at_an_edge() -> None:
    t = system()
    steps = ["at an edge of the rule", "Follow the text word by word to its result",
             "Look for a surprise in the result", "Check the four conditions"]  # fmt: skip
    at = [t.find(step) for step in steps]
    assert -1 not in at and at == sorted(at), at
    assert "four tests" not in t  # one name for the four conditions


def test_a_case_needs_all_four_conditions_and_none_is_a_good_answer() -> None:
    t = system()
    for words in (
        "Keep a case only when all four are true",
        "**One clear result.**",
        "**A real user can reach it.**",
        '**A reasonable owner could say "I did not want that".**',
        "**Nothing says the result already.**",
        "None is a good answer",
        "at most five",
        "at most one for a requirement",
    ):
        assert words in t, words


def test_the_result_is_the_one_of_the_text_and_the_proposal_can_be_sent_alone() -> None:
    t = system()
    assert "the result that the text gives now, never the better one" in t
    assert "the owner can send with no other word" in t
    assert "Write each one on one line, with no line break" in t


def test_one_case_is_good_and_each_wrong_case_has_its_reason() -> None:
    t = system()
    good, wrong = t.split("## Cases that you must not give")
    assert "Tuesday at 00:01" in good and "one full day" in good
    for name in ("**A dull case.**", "**A case that is decided already.**", "**A gap.**"):
        assert name in wrong, name
    assert wrong.count("fails") == 3


def test_the_first_prompt_has_each_part_and_the_rule_of_an_earlier_example() -> None:
    t = examples_prompt("DOC $5", "PARENT", '["REQ-LIB-007"]', "ITEMS", "EARLIER")
    for part in ("DOC $5", "PARENT", '["REQ-LIB-007"]', "ITEMS", "EARLIER"):
        assert part in t, part
    words = " ".join(t.split())
    assert "Do not give an example that the owner answered again" in words
    assert "`state_reason`" in words and "for each requirement of the list" in words


def test_the_repair_prompt_has_the_problems_and_asks_for_no_weak_replacement() -> None:
    t = examples_repair_prompt("- example 1: the quote is not in the text")
    assert "- example 1: the quote is not in the text" in t
    assert "leave it out" in " ".join(t.split())
